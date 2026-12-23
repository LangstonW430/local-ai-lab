"""Finding roles through the SimplifyJobs/Summer2027-Internships list.

The list is used ONLY to learn which boards and job ids exist. Posting text comes from
the same public feeds as every other posting. The file is untrusted data, and its
category, degree and sponsorship fields could hint at labels, so nothing but `url`,
`active`, `is_visible` and `terms` is ever read from it, and nothing from it is stored.
"""

from __future__ import annotations

import hashlib
import re
import time
import urllib.parse
from collections import Counter
from typing import Any, Callable

from lab.tasks.internships import collector, store

LISTINGS_URL = ("https://raw.githubusercontent.com/SimplifyJobs/Summer2027-Internships/"
                "dev/.github/scripts/listings.json")
TECH_SHARE = 0.9  # of the added postings: software, data and AI/ML

_BOARD = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._-]{0,99}")
_NUMBER = re.compile(r"\d{1,20}")
_UUID = re.compile(r"[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
_TECH = re.compile(
    r"software|developer|\bswe\b|\bdata\b|machine learning|\bml\b|\bai\b|artificial intelligence"
    r"|back.?end|front.?end|full.?stack|computer (science|vision)|analytics|\bsecurity\b"
    r"|infrastructure|\bplatform\b|\bcloud\b|devops|\bweb\b|mobile|\bios\b|android|\bquant", re.I)
_NOT_TECH = re.compile(r"mechanical|electrical|civil|chemical|manufacturing|hardware", re.I)


def parse_url(url: Any) -> tuple[str, str, str] | None:
    """(source, board, job id) if the URL names all three on a supported public board."""
    if not isinstance(url, str):
        return None
    try:
        parts = urllib.parse.urlsplit(url)
        host = (parts.hostname or "").lower()
    except ValueError:
        return None
    if parts.scheme not in ("http", "https"):
        return None
    path = [urllib.parse.unquote(p) for p in parts.path.split("/") if p]
    if host in ("boards.greenhouse.io", "job-boards.greenhouse.io"):
        if path[:2] == ["embed", "job_app"]:
            query = urllib.parse.parse_qs(parts.query)
            found = "greenhouse", query.get("for", [""])[0], query.get("token", [""])[0]
        elif len(path) >= 3 and path[1] == "jobs":
            found = "greenhouse", path[0], path[2]
        else:
            return None
        ident = _NUMBER
    elif host in ("jobs.lever.co", "jobs.ashbyhq.com") and len(path) >= 2:
        found = "lever" if host == "jobs.lever.co" else "ashby", path[0], path[1]
        ident = _UUID
    else:
        return None
    source, board, job_id = found
    if not (_BOARD.fullmatch(board) and ident.fullmatch(job_id)):
        return None
    return source, board.lower(), job_id.lower()


def roles(listings: Any) -> list[tuple[str, str, str]]:
    """Active, visible 2027 roles with a usable URL, once each, in a fixed shuffled order."""
    if not isinstance(listings, list):
        raise ValueError("the listings file is not a list")
    found = set()
    for entry in listings:
        if not isinstance(entry, dict):
            continue
        terms = entry.get("terms")
        if not (entry.get("active") is True and entry.get("is_visible") is True
                and isinstance(terms, list) and any("2027" in str(t) for t in terms)):
            continue
        if role := parse_url(entry.get("url")):
            found.add(role)
    return sorted(found, key=lambda r: hashlib.sha256("\0".join(r).encode()).hexdigest())


def _digest(text: str) -> str:
    """Of the description alone: the same text under another title is still a duplicate."""
    return hashlib.sha256(text.split("\n\n", 1)[-1].strip().encode()).hexdigest()


def add(count: int = 50, *, per_company: int = 2, fetcher: collector.Fetcher | None = None,
        log: Callable[[str], None] = lambda s: None) -> dict[str, Any]:
    """Store up to `count` new postings. Existing ones are never changed."""
    fetcher = fetcher or collector.Fetcher()
    listed = roles(fetcher.get_json(LISTINGS_URL))
    if not listed:
        raise ValueError("no usable roles in the listings file (or it could not be fetched)")
    existing = store.load_manifest()
    ids = set(existing)
    titles = {(e["company"].lower(), e["title"].lower()) for e in existing.values()}
    bodies = {_digest(store.read_posting(p, manifest=existing))
              for p in store.stored_ids() if p in existing}
    held = Counter(e["company"].lower() for e in existing.values())
    # Companies not held yet come first; the sort is stable, so the shuffle stays.
    listed.sort(key=lambda r: held[r[1]])

    boards: dict[tuple[str, str], dict[str, dict[str, str]]] = {}
    used: Counter[str] = Counter()
    skipped: Counter[str] = Counter()
    added = {"tech": 0, "other": 0}
    chosen: list[dict[str, str]] = []

    def job_for(source: str, board: str, job_id: str) -> dict[str, str] | None:
        if (source, board) not in boards:
            feed = fetcher.get_json(collector.feed_url(source, board))
            boards[source, board] = {j["job_id"].lower(): j
                                     for j in collector.parse_feed(source, board, feed)}
            log(f"{source}/{board}: {len(boards[source, board])} jobs")
        return boards[source, board].get(job_id)

    def take(want_tech: bool, limit: int) -> None:
        kind = "tech" if want_tech else "other"
        for source, board, job_id in listed:
            if added[kind] >= limit or sum(added.values()) >= count:
                return
            pid = store.posting_id(source, board, job_id)
            if pid in ids or used[board] >= per_company:
                continue
            job = job_for(source, board, job_id)
            if job is None:
                skipped["no longer in the feed"] += 1
                ids.add(pid)
                continue
            if bool(_TECH.search(job["title"]) and not _NOT_TECH.search(job["title"])) != want_tech:
                continue
            key = (board, job["title"].lower())
            text = collector.posting_text(job)
            if not collector.usable(job):
                skipped["too short, too long or not English"] += 1
            elif key in titles or _digest(text) in bodies:
                skipped["duplicate"] += 1
            else:
                entry = {"id": pid, **{k: job[k] for k in ("source", "company", "job_id", "title", "url")},
                         "collected_at": time.strftime("%Y-%m-%d"), "via": "simplify"}
                if store.add_posting(entry, text):
                    added[kind] += 1
                    used[board] += 1
                    titles.add(key)
                    bodies.add(_digest(text))
                    chosen.append(job)
            ids.add(pid)

    other = count - round(count * TECH_SHARE)
    take(True, count - other)
    take(False, other)
    take(True, count)  # fill up if there were too few of the rest
    return {"added": len(chosen), "software_data_ai": added["tech"], "other": added["other"],
            "companies": len(used), "most_per_company": max(used.values(), default=0),
            "by_source": dict(Counter(j["source"] for j in chosen)),
            "roles_listed": len(listed), "skipped": dict(skipped)}
