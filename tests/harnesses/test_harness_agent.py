import json

import pytest

from harness_helpers import FIXED, bugfix_bench, call, run, tool_results, variant
from lab.clients.fake import FakeClient
from lab.core.types import ChatResponse, ContextOverflow, Message, ToolCall
from lab.harnesses.agent import DROPPED, size, trim

pytestmark = pytest.mark.slow


def test_reads_fixes_and_tests_the_fixture():
    client = FakeClient([
        call("list_files"), call("read_file", path="src/format.ts"),
        call("write_file", path="src/format.ts", content=FIXED), call("run_tests"), "Fixed.",
    ])
    rows, entries = run("agent", bugfix_bench(), client)
    assert rows[0]["passed"] is True and rows[0]["steps"] == 5, rows[0]["details"]
    assert [ok for _, ok, _ in tool_results(entries)] == [True] * 4
    assert client.requests[-1].messages[-1].role == "tool"


def test_bad_arguments_and_unknown_tools_are_answered_not_fatal():
    garbage = ChatResponse("", tool_calls=(ToolCall("x", "read_file", None, "{oops"),))
    client = FakeClient([garbage, call("shell", cmd="dir"), call("read_file", path=7),
                         call("read_file", path="../../secret.txt"), "giving up"])
    rows, entries = run("agent", bugfix_bench(), client)
    outputs = [o for _, _, o in tool_results(entries)]
    assert "not valid JSON" in outputs[0] and "not available" in outputs[1]
    assert "must be a string" in outputs[2] and outputs[3].startswith("Denied")
    assert rows[0]["error_type"] == "no_change"


def test_repeated_calls_are_noted_then_skipped_then_it_stops():
    client = FakeClient(lambda request: call("read_file", path="src/format.ts"))
    rows, entries = run("agent", bugfix_bench(), client)
    assert len(tool_results(entries)) == 2  # later repeats are not executed
    assert rows[0]["steps"] == 6 and rows[0]["error_type"] == "no_change"
    assert "nothing has changed" in client.requests[2].messages[-1].content


def test_a_change_resets_the_repeat_count():
    test = call("run_tests")
    client = FakeClient([test, test, call("write_file", path="src/format.ts", content=FIXED), test, "ok"])
    rows, entries = run("agent", bugfix_bench(), client)
    assert len(tool_results(entries)) == 4 and rows[0]["passed"]


def test_step_limit_still_runs_the_last_tools_and_grades(tmp_path):
    harness = variant(tmp_path, "agent", max_steps="2")
    client = FakeClient([call("read_file", path="src/format.ts"),
                         call("write_file", path="src/format.ts", content=FIXED)])
    rows, entries = run(harness, bugfix_bench(), client)
    assert rows[0]["passed"] is True and rows[0]["steps"] == 2
    assert entries[-2]["event"] == "stopped" and entries[-2]["why"] == "step limit"


def test_context_overflow_trims_once_and_retries():
    client = FakeClient([call("read_file", path="src/format.ts"), ContextOverflow("full"), "done"])
    rows, _ = run("agent", bugfix_bench(), client)
    assert rows[0]["error_type"] == "no_change"

    client = FakeClient([ContextOverflow("full"), ContextOverflow("full")])
    rows, _ = run("agent", bugfix_bench(), client, batch="b2")
    assert rows[0]["error_type"] == "context_overflow"


def test_trim_drops_old_tool_output_first_and_keeps_recent():
    messages = [Message("system", "s"), Message("user", "u")]
    for i in range(10):
        args = {"path": "src/a.ts", "content": "c" * 1000}
        messages.append(Message("assistant", "", (ToolCall(str(i), "write_file", args, json.dumps(args)),)))
        messages.append(Message("tool", "o" * 1000, tool_call_id=str(i)))
    out = trim(messages, budget=10_000, keep_recent=2)
    assert size(out) <= 10_000 and len(out) == len(messages)
    assert out[1] == messages[1] and out[3].content == DROPPED and out[-1].content == "o" * 1000
    assert out[2].tool_calls[0].arguments["content"] == "[removed]"
    assert trim(messages, budget=10**6) is messages
