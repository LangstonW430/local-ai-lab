"""plain and careful, end to end on all three benches."""

import json

import pytest

from harness_helpers import FIXED, bugfix_bench, run
from internships_helpers import labeled_set
from lab.clients.fake import FakeClient
from lab.core.harness import load_config
from lab.harnesses.prompt import parse_files
from lab.tasks.internships import split, store
from lab.tasks.internships.bench import InternshipsBench
from lab.tasks.study.bench import StudyBench

BASELINES = ("plain", "careful")


@pytest.mark.parametrize("harness", BASELINES)
def test_study_run_retrieves_pages_from_the_question(harness):
    answer = json.dumps({"answer": "newt", "document": "quillmarsh-handbook.md", "page": 1})
    client = FakeClient(lambda request: answer)
    rows, entries = run(harness, StudyBench(), client)
    assert len(rows) == 5 and all(r["status"] == "done" and r["steps"] == 1 for r in rows)
    assert rows[0]["passed"] is True
    prompt = client.requests[0].messages[-1].content
    assert "--- document: quillmarsh-handbook.md | page: 1 ---" in prompt and "emblem" in prompt
    assert [e["event"] for e in entries if e["kind"] == "log"] == ["retrieved"]


@pytest.mark.parametrize("harness", BASELINES)
def test_internships_run(harness):
    labeled_set(150)
    split.make_split()
    gold = store.Labels(store.data_root() / "labels.json").all()

    def reply(request):
        return json.dumps({"eligible": "yes", "deadline": "not stated", "fit": "strong", "reason": "r"})

    client = FakeClient(reply)
    rows, _ = run(harness, InternshipsBench(), client)
    assert len(rows) == len(split.load_split("tune")[0])
    for row in rows:
        expected = gold[row["task_id"]]
        assert row["passed"] is (expected["fit"] == "strong" and expected["eligible"] == "yes")


@pytest.mark.slow
@pytest.mark.parametrize("harness", BASELINES)
def test_bugfix_one_shot_writes_the_files(harness):
    client = FakeClient([f"Fixed.\n\nFILE: src/format.ts\n```ts\n{FIXED}```\n"])
    rows, _ = run(harness, bugfix_bench(), client)
    assert rows[0]["passed"] is True and rows[0]["steps"] == 1, rows[0]["details"]
    prompt = client.requests[0].messages[-1].content
    assert "=== src/format.ts ===" in prompt and "names.length - 2" in prompt
    assert "=== tests/list.test.tsx ===" in prompt and "you have no tools" in prompt
    assert "1| export" not in prompt and client.requests[0].tools == ()


@pytest.mark.slow
def test_bugfix_one_shot_cannot_write_outside_src():
    client = FakeClient(["FILE: tests/list.test.tsx\n```\nx\n```\nFILE: ../evil.ts\n```\nx\n```\n"])
    rows, entries = run("plain", bugfix_bench(), client)
    writes = [e for e in entries if e["kind"] == "tool" and e["call"]["name"] == "write_file"]
    assert len(writes) == 2 and all(w["result"]["denied"] for w in writes)
    assert rows[0]["error_type"] == "no_change"


@pytest.mark.slow
def test_plain_and_careful_get_the_same_information():
    seen = {}
    for harness in BASELINES:
        client = FakeClient(["nothing"])
        run(harness, bugfix_bench(), client, batch=harness)
        seen[harness] = client.requests[0].messages
    assert seen["plain"][-1] == seen["careful"][-1]
    assert [m.role for m in seen["plain"]] == ["user"]
    assert [m.role for m in seen["careful"]] == ["system", "user"]
    assert load_config("plain").options == load_config("careful").options
    for field in ("max_steps", "timeout_s", "max_tokens", "temperature", "thinking"):
        assert getattr(load_config("plain"), field) == getattr(load_config("careful"), field)


def test_parse_files():
    reply = (
        "<think>FILE: src/no.ts\n```\nx\n```</think>\n"
        "### FILE: `src/a.ts`\n\n```ts\nconst a = `${1}`;\n```\n"
        "**FILE: src/b.tsx**\n````tsx\n```not the end\n````\n"
        "```ts\nstray block\n```\n"
        "FILE: src/cut.ts\n```ts\nunfinished"
    )
    assert parse_files(reply) == {"src/a.ts": "const a = `${1}`;\n", "src/b.tsx": "```not the end\n"}


def test_parse_files_accepts_a_reply_without_any_fence():
    reply = "Here.\n\nFILE: src/a.ts\n\nexport const a = 1;\n\nFILE: src/b.ts\nexport const b = 2;\n"
    assert parse_files(reply) == {"src/a.ts": "export const a = 1;\n", "src/b.ts": "export const b = 2;\n"}
    assert parse_files("FILE: src/a.ts\n") == {} and parse_files("No change is needed.") == {}
