import json

import pytest

from lab.cli import main
from lab.tasks.internships import collector, simplify, store

UUID = "0f8fad5b-d9cb-469f-a165-70867728950{}"


@pytest.mark.parametrize("url,expected", [
    ("https://job-boards.greenhouse.io/Acme/jobs/123?gh_src=x", ("greenhouse", "acme", "123")),
    ("https://boards.greenhouse.io/acme/jobs/123", ("greenhouse", "acme", "123")),
    ("https://boards.greenhouse.io/embed/job_app?for=acme&token=55", ("greenhouse", "acme", "55")),
    (f"https://jobs.lever.co/acme/{UUID.format(1)}/apply", ("lever", "acme", UUID.format(1))),
    (f"https://jobs.ashbyhq.com/Acme%20Labs/{UUID.format(2)}", ("ashby", "acme labs", UUID.format(2))),
])
def test_urls_that_name_a_board_and_job(url, expected):
    assert simplify.parse_url(url) == expected


@pytest.mark.parametrize("url", [
    "https://acme.com/careers?gh_jid=123", "https://jobs.lever.co/acme", "https://jobs.lever.co/acme/nope",
    "https://job-boards.eu.greenhouse.io/acme/jobs/1", "https://boards.greenhouse.io.evil.com/a/jobs/1",
    "https://boards.greenhouse.io/..%2F..%2Fx/jobs/1", "file://boards.greenhouse.io/a/jobs/1",
    "https://[", "", None, 7,
])
def test_other_urls_are_skipped(url):
    assert simplify.parse_url(url) is None


HINTS = {"category": "HINT-category", "degrees": ["HINT-degree"], "sponsorship": "HINT-sponsorship",
         "company_name": "HINT-name", "title": "HINT-title"}


def listing(board, job_id, **changes):
    return {**HINTS, "url": f"https://boards.greenhouse.io/{board}/jobs/{job_id}",
            "active": True, "is_visible": True, "terms": ["Summer 2027"], **changes}


def description(n):
    return f"<p>This is the description of role number {n} and the team it is part of. " + "We make tools. " * 20


def fetcher(listings, boards):
    def transport(url, headers):
        if url == simplify.LISTINGS_URL:
            return 200, {}, json.dumps(listings).encode()
        board = url.split("/boards/")[1].split("/")[0]
        if board not in boards:
            return 404, {}, b""
        jobs = [{"id": j, "title": t, "content": description(j), "location": {"name": "Rochester"}}
                for j, t in boards[board].items()]
        return 200, {}, json.dumps({"jobs": jobs}).encode()

    return collector.Fetcher(transport, sleep=lambda s: None)


def test_only_live_2027_roles_are_used():
    listings = [listing("a", 1), listing("a", 2, active=False), listing("a", 3, is_visible=False),
                listing("a", 4, terms=["Summer 2026"]), listing("a", 5, terms="2027"),
                listing("a", 6, url="https://example.com/x"), "junk", listing("a", 1)]
    assert simplify.roles(listings) == [("greenhouse", "a", "1")]


def test_adds_from_the_feeds_and_keeps_nothing_from_the_list(tmp_path):
    boards = {"a": {1: "Software Intern", 2: "Data Intern", 3: "ML Intern"},
              "b": {4: "Software Engineering Intern", 9: "Marketing Intern"}, "c": {5: "Finance Intern"}}
    listings = [listing(b, j) for b, jobs in boards.items() for j in jobs]
    listings += [listing("b", 999), listing("gone", 1)]
    result = simplify.add(20, fetcher=fetcher(listings, boards))  # 2 places for other roles
    assert result["added"] == 5 and result["most_per_company"] == 2  # three at board a, two taken
    assert result["software_data_ai"] == 3 and result["other"] == 2
    assert result["skipped"] == {"no longer in the feed": 2}
    stored = "".join(p.read_text(encoding="utf-8") for p in store.data_root().rglob("*") if p.is_file())
    assert "description of role number" in stored
    assert "HINT" not in stored and "HINT" not in json.dumps(result)


def test_existing_postings_are_kept_and_not_duplicated():
    boards = {"a": {1: "Software Intern", 2: "Data Intern"}}
    listings = [listing("a", 1), listing("a", 2)]
    simplify.add(1, fetcher=fetcher(listings, boards))
    first = {p: store.read_posting(p) for p in store.stored_ids()}
    result = simplify.add(5, fetcher=fetcher(listings, boards))
    assert result["added"] == 1
    assert all(store.read_posting(p) == text for p, text in first.items())
    assert simplify.add(5, fetcher=fetcher(listings, boards))["added"] == 0


def test_same_text_under_another_title_is_a_duplicate(monkeypatch):
    boards = {"a": {1: "Software Intern"}, "b": {1: "Data Intern"}}
    result = simplify.add(5, fetcher=fetcher([listing("a", 1), listing("b", 1)], boards))
    assert result["added"] == 1 and result["skipped"] == {"duplicate": 1}


def test_an_unreadable_list_is_an_error_not_an_empty_success():
    with pytest.raises(ValueError):
        simplify.add(5, fetcher=collector.Fetcher(lambda u, h: (404, {}, b""), sleep=lambda s: None))


def test_command(monkeypatch, capsys):
    boards = {"a": {1: "Software Intern"}}
    fake = fetcher([listing("a", 1)], boards)
    monkeypatch.setattr(collector, "Fetcher", lambda: fake)
    assert main(["internships", "simplify", "--add", "3"]) == 0
    out = capsys.readouterr().out
    assert "added 1 postings from 1 companies" in out and "HINT" not in out
