"""Collect public postings from Greenhouse, Lever and Ashby job-board feeds.

Docs: docs.greenhouse.io/job-board.html, github.com/lever/postings-api,
developers.ashbyhq.com/docs/public-job-posting-api. No authentication is needed.

The keyword heuristics below only choose a DIVERSE set of postings. They are never
stored and never shown per posting: they are not labels.
"""

from __future__ import annotations

import hashlib
import html
import http.client
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from html.parser import HTMLParser
from typing import Any, Callable

from lab.tasks.internships import store

USER_AGENT = "job-board-feed-reader/1.0"
MIN_INTERVAL_S = 1.0
MAX_BYTES = 60_000_000
# Postings longer than this are left out, so nothing is ever truncated for anyone.
MAX_CHARS, MIN_CHARS = 24_000, 200

COMPANIES: dict[str, tuple[str, ...]] = {
    "greenhouse": (
        "airbnb", "stripe", "databricks", "figma", "robinhood", "coinbase", "discord", "reddit",
        "pinterest", "lyft", "instacart", "cloudflare", "datadog", "mongodb", "twilio", "asana",
        "dropbox", "gitlab", "duolingo", "roblox", "samsara", "affirm", "brex", "scaleai",
        "andurilindustries", "spacex", "nuro", "waymo", "rocketlab", "appliedintuition",
        "janestreet", "drweng", "imc", "point72", "akunacapital", "jumptrading",
        "towerresearchcapital", "fivetran", "benchling", "checkr", "chime", "gusto", "flexport",
        "squarespace", "zscaler", "okta", "elastic", "sofi", "toast", "epicgames", "riotgames",
        "purestorage", "nutanix", "sigmacomputing", "tanium", "verkada", "hudsonrivertrading",
    ),
    "lever": ("palantir", "spotify", "plaid", "zoox", "mistral", "veeva", "matchgroup",
              "shieldai", "neuralink", "wealthfront", "quantco", "binance"),
    "ashby": ("openai", "ramp", "notion", "linear", "snowflake", "vanta", "posthog", "replit",
              "cursor", "perplexity", "harvey", "sierra", "decagon", "elevenlabs", "supabase",
              "confluent", "deel", "cohere", "benchling", "quora"),
}


# ---------------------------------------------------------------- HTTP


def _transport(url: str, headers: dict[str, str]) -> tuple[int, dict[str, str], bytes]:
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return response.status, dict(response.headers), response.read(MAX_BYTES)
    except urllib.error.HTTPError as error:
        return error.code, dict(error.headers or {}), b""


class Fetcher:
    """One request per host per second at most; backs off when told to."""

    def __init__(self, transport=_transport, sleep=time.sleep, clock=time.monotonic):
        self.transport, self.sleep, self.clock = transport, sleep, clock
        self._last: dict[str, float] = {}

    def get_json(self, url: str) -> Any:
        """The parsed body, or None if this board is not available."""
        host = urllib.parse.urlsplit(url).netloc
        for attempt in range(4):
            wait = self._last.get(host, -1e9) + MIN_INTERVAL_S - self.clock()
            if wait > 0:
                self.sleep(wait)
            try:
                status, headers, body = self.transport(
                    url, {"User-Agent": USER_AGENT, "Accept": "application/json"})
            except (OSError, ValueError, http.client.HTTPException):
                status, headers, body = 0, {}, b""
            self._last[host] = self.clock()
            if status == 200:
                try:
                    return json.loads(body)
                except (ValueError, RecursionError):
                    return None
            if status not in (0, 429, 500, 502, 503, 504):
                return None
            asked = next((v for k, v in headers.items() if k.lower() == "retry-after"), "")
            delay = float(asked) if asked.strip().isdigit() else 5.0 * 2**attempt
            if delay > 120:
                return None  # asked to stay away for long: skip rather than push
            self.sleep(delay)
        return None


def feed_url(source: str, company: str) -> str:
    name = urllib.parse.quote(company, safe="")
    return {
        "greenhouse": f"https://boards-api.greenhouse.io/v1/boards/{name}/jobs?content=true",
        "lever": f"https://api.lever.co/v0/postings/{name}?mode=json",
        "ashby": f"https://api.ashbyhq.com/posting-api/job-board/{name}",
    }[source]


# ---------------------------------------------------------------- parsing


class _Text(HTMLParser):
    BLOCKS = {"p", "div", "br", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6", "tr"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.hidden += 1
        elif tag in self.BLOCKS:
            self.parts.append("\n- " if tag == "li" else "\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.hidden = max(0, self.hidden - 1)
        elif tag in self.BLOCKS:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def html_to_text(markup: str) -> str:
    parser = _Text()
    parser.feed(markup or "")
    parser.close()
    return tidy("".join(parser.parts))


def tidy(text: str) -> str:
    text = store.sanitize(text).replace("\xa0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n-\n+", "\n- ", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _one_line(value: Any) -> str:
    return " ".join(store.sanitize(str(value or "")).split())[:300]


def parse_feed(source: str, company: str, payload: Any) -> list[dict[str, str]]:
    """Common shape: source, company, job_id, title, location, url, body."""
    if source == "lever":
        jobs = payload
    else:
        jobs = payload.get("jobs") if isinstance(payload, dict) else None
    if not isinstance(jobs, list):
        return []
    found = []
    for job in jobs:
        try:
            if source == "greenhouse":
                title, location = job["title"], (job.get("location") or {}).get("name")
                url = job.get("absolute_url")
                body = html_to_text(html.unescape(job.get("content") or ""))
            elif source == "lever":
                title, location = job["text"], (job.get("categories") or {}).get("location")
                url = job.get("hostedUrl")
                parts = [job.get("descriptionPlain") or html_to_text(job.get("description") or "")]
                for block in job.get("lists") or []:
                    parts.append(f"{block.get('text', '')}\n{html_to_text(block.get('content', ''))}")
                parts.append(job.get("additionalPlain") or "")
                body = tidy("\n\n".join(parts))
            else:
                if job.get("isListed") is False:
                    continue
                title, location, url = job["title"], job.get("location"), job.get("jobUrl")
                body = tidy(job.get("descriptionPlain") or "") or html_to_text(
                    job.get("descriptionHtml") or "")
                if job.get("employmentType"):
                    body = f"Employment type: {_one_line(job['employmentType'])}\n\n{body}"
            job_id = str(job.get("id") or url or "")
            if job_id and _one_line(title) and body:
                found.append({"source": source, "company": company, "job_id": job_id,
                              "title": _one_line(title), "location": _one_line(location),
                              "url": _one_line(url), "body": body})
        except (KeyError, TypeError, AttributeError):
            continue  # one malformed job must not stop the run
    return found


def posting_text(job: dict[str, str]) -> str:
    """Exactly what the labeler and the model will both read."""
    return (f"Title: {job['title']}\nCompany: {job['company']}\n"
            f"Location: {job['location'] or 'not given'}\n\n{job['body']}\n")


def usable(job: dict[str, str]) -> bool:
    text = posting_text(job)
    letters = [c for c in text if c.isalpha()]
    english = bool(letters) and sum(c.isascii() for c in letters) / len(letters) > 0.97
    return MIN_CHARS <= len(text) <= MAX_CHARS and english and " the " in text.lower()


# ---------------------------------------------------------------- diversity heuristics

_INTERN_TITLE = re.compile(r"\b(intern|interns|internship|internships|co-?op)\b", re.I)
_TECH_TITLE = re.compile(
    r"software|developer|engineer|\bdata\b|machine learning|\bml\b|\bai\b|back-?end|front-?end"
    r"|full.?stack|analytics|computer|security|infrastructure|platform|quant", re.I)
_OTHER_ENGINEERING = re.compile(r"mechanical|electrical|civil|chemical|manufacturing|hardware", re.I)
_PHD = re.compile(r"\bph\.?\s?d\b", re.I)
_PHD_REQUIRED = re.compile(
    r"(pursuing|enrolled in|working towards?|completing)[^.\n]{0,60}\bph\.?\s?d\b"
    r"|\bph\.?\s?d\.? (student|candidate)", re.I)
_EARLY_GRAD = re.compile(r"(graduat\w+|class of)[^.\n]{0,90}\b(2025|2026|2027)\b", re.I)
_SCHOOL_WORDS = re.compile(
    r"graduat|pursuing|enrolled|degree|bachelor|master|ph\.?d|undergrad|sophomore|junior year"
    r"|senior year", re.I)
_SENIOR_TITLE = re.compile(r"senior|\bsr\b|staff|principal|\blead\b|manager|director", re.I)
_MENTIONS_INTERN = re.compile(r"\binterns?\b|\binternships?\b", re.I)

QUOTAS = {"vague": 13, "phd": 15, "wrong_year": 22, "senior_mentions_intern": 22,
          "intern_other": 13, "intern_tech": 65}


def category(job: dict[str, str]) -> str | None:
    title, body = job["title"], job["body"]
    if _INTERN_TITLE.search(title):
        if _PHD.search(title) or _PHD_REQUIRED.search(body):
            return "phd"
        if _EARLY_GRAD.search(body):
            return "wrong_year"
        if not _SCHOOL_WORDS.search(body):
            return "vague"
        if _TECH_TITLE.search(title) and not _OTHER_ENGINEERING.search(title):
            return "intern_tech"
        return "intern_other"
    # Not an internship by title, yet the word is in there.
    if _MENTIONS_INTERN.search(body) or (
        _SENIOR_TITLE.search(title) and re.search(r"\binternal\b", title, re.I)
    ):
        return "senior_mentions_intern"
    return None


def _stable(job: dict[str, str]) -> str:
    return hashlib.sha256(f"{job['source']}\0{job['company']}\0{job['job_id']}".encode()).hexdigest()


def _same(company: str, title: str) -> str:
    return f"{company}\0{title}".lower()


def select(jobs: list[dict[str, str]], *, target: int, per_company: int,
           existing: dict[str, dict[str, Any]]) -> list[dict[str, str]]:
    """Fill the category quotas, spreading over companies. Deterministic."""
    wanted = max(0, target - len(existing))
    used = Counter(e["company"] for e in existing.values())
    titles = {_same(e["company"], e["title"]) for e in existing.values()}
    bodies: set[str] = set()
    pools: dict[str, list[dict[str, str]]] = {name: [] for name in QUOTAS}
    for job in sorted(jobs, key=_stable):
        name = category(job)
        pid = store.posting_id(job["source"], job["company"], job["job_id"])
        if name and pid not in existing and usable(job):
            pools[name].append(job)

    chosen: list[dict[str, str]] = []

    def take(name: str, limit: int) -> None:
        taken = 0
        while taken < limit and len(chosen) < wanted:
            # the least-represented company that still has something in this pool
            best = None
            for job in pools[name]:
                if used[job["company"]] < per_company and (
                    best is None or used[job["company"]] < used[best["company"]]
                ):
                    best = job
            if best is None:
                return
            pools[name].remove(best)
            key = _same(best["company"], best["title"])
            body = hashlib.sha256(best["body"].encode()).hexdigest()
            if key in titles or body in bodies:
                continue
            titles.add(key)
            bodies.add(body)
            used[best["company"]] += 1
            chosen.append(best)
            taken += 1

    total = sum(QUOTAS.values())
    for name, quota in QUOTAS.items():  # rare kinds first
        take(name, round(quota * wanted / total))
    for name in ("intern_tech", "wrong_year", "intern_other", "phd", "vague",
                 "senior_mentions_intern"):
        take(name, wanted - len(chosen))
    return chosen


# ---------------------------------------------------------------- running


def _report(entries: list[tuple[str, str, dict[str, str]]]) -> dict[str, Any]:
    """Aggregate counts only, never per posting."""
    return {
        "total": len(entries),
        "by_source": dict(Counter(source for source, _, _ in entries)),
        "companies": len({company for _, company, _ in entries}),
        "by_heuristic": dict(Counter(category(job) or "none" for _, _, job in entries)),
    }


def stored_report() -> dict[str, Any]:
    """Counts over the unlocked postings."""
    manifest, entries = store.load_manifest(), []
    for pid in store.stored_ids():
        if pid in manifest:
            entry = manifest[pid]
            body = store.read_posting(pid, manifest=manifest).split("\n\n", 1)[-1]
            entries.append((entry["source"], entry["company"],
                            {"title": entry["title"], "body": body}))
    return _report(entries)


def format_report(report: dict[str, Any]) -> str:
    lines = [f"postings: {report['total']} from {report['companies']} companies"]
    for heading, key in (("by source", "by_source"), ("by selection heuristic (not labels)",
                                                      "by_heuristic")):
        lines.append(f"{heading}:")
        lines += [f"  {name:24s} {n}" for name, n in sorted(report[key].items())]
    return "\n".join(lines)


def collect(*, target: int = 150, per_company: int = 8, companies=None,
            fetcher: Fetcher | None = None, log: Callable[[str], None] = lambda s: None
            ) -> dict[str, Any]:
    existing = store.load_manifest()
    if len(existing) >= target:
        log(f"already holding {len(existing)} postings; nothing to add (raise --target for more)")
        return stored_report()
    fetcher = fetcher or Fetcher()
    jobs: list[dict[str, str]] = []
    for source, names in (companies or COMPANIES).items():
        for name in names:
            found = parse_feed(source, name, fetcher.get_json(feed_url(source, name)))
            # Keep only candidates, so memory stays small across many large boards.
            jobs += [j for j in found if category(j) and usable(j)]
            log(f"{source}/{name}: {len(found)} jobs")
    added = 0
    for job in select(jobs, target=target, per_company=per_company, existing=existing):
        entry = {"id": store.posting_id(job["source"], job["company"], job["job_id"]),
                 **{k: job[k] for k in ("source", "company", "job_id", "title", "url")},
                 "collected_at": time.strftime("%Y-%m-%d")}
        added += store.add_posting(entry, posting_text(job))
    log(f"added {added} postings")
    return stored_report()
