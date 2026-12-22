"""Feed parsing and collection against invented data. No network."""

import html
import json

from lab.tasks.internships import collector, store

ABOUT = "This is the invented description of the role at the example company. " * 5


def greenhouse(*jobs):
    return {"jobs": [{"id": i, "title": t, "location": {"name": "Nowhere"}, "absolute_url": "u",
                      "content": html.escape(f"<p>{ABOUT}</p><ul><li>{extra}</li></ul>")}
                     for i, t, extra in jobs]}


def test_parse_greenhouse_lever_and_ashby():
    job, = collector.parse_feed("greenhouse", "x", greenhouse((1, "Data Intern", "Be kind")))
    assert job["body"].endswith("- Be kind") and "<p>" not in job["body"]
    lever = [{"id": "a", "text": "Software Intern", "categories": {"location": "Here"},
              "descriptionPlain": "Intro", "additionalPlain": "Outro", "hostedUrl": "u",
              "lists": [{"text": "Needs", "content": "<li>Python</li>"}]}, {"broken": True}]
    job, = collector.parse_feed("lever", "x", lever)
    assert job["body"] == "Intro\n\nNeeds\n- Python\n\nOutro"
    ashby = {"jobs": [
        {"id": "1", "title": "\x1b[31mML Intern", "location": "There", "jobUrl": "u",
         "descriptionPlain": "Plain\x1b]0;t\x07 text\u202e", "employmentType": "Intern"},
        {"id": "2", "title": "Hidden", "isListed": False, "descriptionPlain": "x"},
    ]}
    job, = collector.parse_feed("ashby", "x", ashby)
    assert job["title"] == "ML Intern" and job["body"] == "Employment type: Intern\n\nPlain text"
    for junk in (None, {}, [], {"jobs": "no"}, {"jobs": [None, 3]}):
        assert collector.parse_feed("greenhouse", "x", junk) == []


def test_heuristics():
    def kind(title, body):
        return collector.category({"title": title, "body": body})

    assert kind("Research Intern (PhD)", "") == "phd"
    assert kind("Software Intern", "Graduating by June 2027") == "wrong_year"
    assert kind("Software Intern", "Join us") == "vague"
    assert kind("Software Engineer Intern", "Pursuing a degree") == "intern_tech"
    assert kind("Marketing Intern", "Pursuing a degree") == "intern_other"
    assert kind("Senior Engineer", "You will mentor interns") == "senior_mentions_intern"
    assert kind("Senior Internal Tools Engineer", "") == "senior_mentions_intern"
    assert kind("Engineer", "international internal") is None


class Web:
    def __init__(self, replies):
        self.replies, self.calls, self.slept, self.now = replies, [], [], 0.0

    def transport(self, url, headers):
        self.calls.append((url, headers))
        return self.replies.pop(0)

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds

    def fetcher(self):
        return collector.Fetcher(self.transport, self.sleep, lambda: self.now)


def ok(payload):
    return 200, {}, json.dumps(payload).encode()


def test_fetcher_is_polite():
    web = Web([(429, {"Retry-After": "7"}, b""), ok({"a": 1}), ok({}), (404, {}, b"")])
    fetch = web.fetcher()
    assert fetch.get_json("https://h.example/1") == {"a": 1}
    fetch.get_json("https://h.example/2")
    assert fetch.get_json("https://h.example/3") is None
    assert web.slept == [7.0, 1.0, 1.0]
    assert "@" not in web.calls[0][1]["User-Agent"]
    web = Web([(429, {"Retry-After": "3600"}, b"")])
    assert web.fetcher().get_json("https://h.example/") is None and not web.slept


def test_collect_only_adds_and_caps_companies():
    jobs = [(n, f"Software Intern {n}", f"Pursuing a degree, team {n}") for n in range(12)]
    def run(target, listed):
        web = Web([ok(greenhouse(*listed))])
        return collector.collect(target=target, per_company=8, fetcher=web.fetcher(),
                                 companies={"greenhouse": ("examplecorp",)})

    assert run(5, jobs)["total"] == 5
    before = {p: store.read_posting(p) for p in store.stored_ids()}
    changed = [(n, t, extra + " EDITED") for n, t, extra in jobs]
    assert run(50, changed)["total"] == 8  # the company cap
    assert all(store.read_posting(p) == text for p, text in before.items())
    assert len(store.load_manifest()) == 8


def test_overlong_postings_are_left_out():
    job = {"title": "Software Intern", "company": "x", "location": "", "body": "the word " * 5000}
    assert not collector.usable(job)
    assert collector.usable({**job, "body": ABOUT})


def test_torn_manifest_line_is_tolerated():
    from internships_helpers import add

    first = add(1)
    with store.manifest_path().open("ab") as f:
        f.write(b'{"id": "p_')
    second = add(2)
    assert set(store.load_manifest()) == {first, second}
