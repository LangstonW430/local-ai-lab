"""The template and the worked example run as documented."""

import json

import pytest

from harness_helpers import FIXED, bugfix_bench, call, run
from lab.clients.fake import FakeClient
from lab.tasks.study.bench import StudyBench

GOOD = json.dumps({"answer": "newt", "document": "quillmarsh-handbook.md", "page": 1})


@pytest.mark.parametrize("harness", ["template", "example"])
def test_study(harness):
    rows, _ = run(harness, StudyBench(), FakeClient(lambda r: GOOD))
    assert len(rows) == 5 and rows[0]["passed"] is True


def test_example_retries_a_malformed_reply():
    replies = iter(["newt, page 1", GOOD])
    client = FakeClient(lambda r: next(replies, GOOD))
    rows, _ = run("example", StudyBench(), client)
    assert rows[0]["passed"] is True and rows[0]["steps"] == 2
    assert "cannot be used" in client.requests[1].messages[-1].content


@pytest.mark.slow
def test_example_retries_until_the_checks_pass():
    buggy_but_broken = "export function formatNames(names: string[]): number { return 1; }\n"
    client = FakeClient([
        call("write_file", path="src/format.ts", content=buggy_but_broken), "done",
        call("write_file", path="src/format.ts", content=FIXED), "done",
    ])
    rows, entries = run("example", bugfix_bench(), client)
    assert rows[0]["passed"] is True and rows[0]["steps"] == 4, rows[0]["details"]
    assert "A check still fails" in client.requests[2].messages[-1].content


@pytest.mark.slow
def test_template_on_bugfix_loads_and_is_graded():
    rows, _ = run("template", bugfix_bench(), FakeClient(["nothing to do"]))
    assert rows[0]["status"] == "done" and rows[0]["error_type"] == "no_change"
