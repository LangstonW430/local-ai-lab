"""Failures that must not turn into wrong results."""

import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from fakes import Bench, write_harness
from lab.clients.fake import FakeClient
from lab.clients.openai_compat import classify_error, stream_chat
from lab.core.context import Transcript
from lab.core.types import ChatResponse, ClientError, ClientTimeout, ToolCall
from lab.runner.batch import BatchError, BatchSpec, load_configs, plan_runs, run_batch
from lab.runner.lock import LockHeld, model_lock
from lab.storage import Store


@pytest.fixture
def plain(tmp_path):
    return write_harness(tmp_path, "plain")


def run(harnesses, client=None, bench=None, **spec):
    lines: list[str] = []
    spec.setdefault("batch", "b1")
    spec.setdefault("split", "tune")
    store = Store()
    summary = run_batch(
        BatchSpec(bench="study", harnesses=harnesses, **spec), bench or Bench(split=spec["split"]),
        client or FakeClient(lambda r: "yes"), store, out=lines.append,
    )
    return summary, store.query_runs(batch=spec["batch"]), "\n".join(lines)


# -- 1: the check split


def test_check_shows_no_pass_rate_until_every_planned_run_is_done(plain):
    replies = iter(["yes"] * 5 + [ClientError("down")])
    _, rows, text = run([plain], FakeClient(lambda r: next(replies)), Bench(6, split="check"), split="check")
    assert [r["status"] for r in rows].count("done") == 5
    assert "%" not in text and "5/5" not in text and "hidden" in text
    _, _, text = run([plain], bench=Bench(6, split="check"), split="check")
    assert "pass rate 100%" in text


def test_check_max_hours_cannot_reveal_one_task_at_a_time(plain):
    _, _, text = run([plain], bench=Bench(6, split="check"), split="check", max_hours=0)
    assert "%" not in text and "hidden" in text


def test_check_hides_again_when_repeats_are_raised(plain):
    run([plain], bench=Bench(6, split="check"), split="check")
    _, _, text = run([plain], bench=Bench(6, split="check"), split="check", repeats=2, max_hours=0)
    assert "%" not in text and "hidden" in text


# -- 2: errors the model provokes


def parse_failure():
    return classify_error(500, "Failed to parse tool call arguments")


def provoking(request):
    return parse_failure() if request.messages[-1].content == "question 0" else "yes"


def test_a_repeated_server_error_becomes_a_failed_run(plain):
    for attempt in range(1, 4):
        client = FakeClient(provoking)
        summary, rows, _ = run([plain], client)
        bad = next(r for r in rows if r["task_id"] == "task-0")
        if attempt < 3:
            assert bad["status"] == "infra_error" and bad["server_failures"] == attempt
        if attempt == 2:  # retried after everything that was never tried
            assert client.requests[-1].messages[-1].content == "question 0"
    assert (bad["status"], bad["passed"], bad["error_type"]) == ("done", False, "server_error")
    assert summary.exit_code == 0


def test_infra_runs_are_retried_last(plain):
    replies = iter([parse_failure(), "yes"])
    run([plain], FakeClient(lambda r: next(replies)), max_hours=None, bench=Bench(2))
    client = FakeClient(lambda r: "yes")
    run([plain], client, Bench(2), repeats=2)
    assert client.requests[-1].messages[-1].content == "question 0"
    assert len(client.requests) == 3


@pytest.mark.parametrize("error", [ClientError("cannot connect"), classify_error(503, "loading"),
                                   classify_error(500, "failed to load model")])
def test_other_server_trouble_never_becomes_a_result(plain, error):
    for _ in range(4):
        _, rows, _ = run([plain], FakeClient(lambda r: error), Bench(1))
    assert rows[0]["status"] == "infra_error"


def test_a_server_error_does_not_count_when_the_server_is_unhealthy(plain):
    class Dies(FakeClient):
        dead = False

        def chat(self, request, timeout_s):
            self.dead = True
            raise parse_failure()

        def server_info(self):
            from lab.core.types import ServerInfo

            return ServerInfo("fake", False, detail="gone") if self.dead else super().server_info()

    for _ in range(4):
        _, rows, _ = run([plain], Dies(), Bench(1))
    assert rows[0]["status"] == "infra_error" and rows[0]["server_failures"] == 0


def test_a_version_1_database_is_migrated():
    Store().close()
    from lab.core.config import db_path

    db = sqlite3.connect(db_path())
    db.execute("ALTER TABLE runs DROP COLUMN server_failures")
    db.execute("PRAGMA user_version=1")
    db.close()
    with Store() as store:
        assert store.query_runs() == []
    db = sqlite3.connect(db_path())
    assert "server_failures" in [c[1] for c in db.execute("PRAGMA table_info(runs)")]
    db.close()


# -- 4: a hung server


def hung(received):
    error = ClientTimeout("model call passed its deadline")
    error.received = received
    return error


def test_a_server_that_sends_nothing_is_infrastructure(plain):
    _, rows, _ = run([plain], FakeClient(lambda r: hung(False)), Bench(1))
    assert rows[0]["status"] == "infra_error"


def test_a_slow_model_is_still_a_timeout(plain):
    _, rows, _ = run([plain], FakeClient(lambda r: hung(True)), Bench(1))
    assert (rows[0]["status"], rows[0]["error_type"]) == ("done", "timeout")


def test_a_failed_health_check_after_a_timeout_is_infrastructure(plain):
    class Dies(FakeClient):
        dead = False

        def chat(self, request, timeout_s):
            self.dead = True
            raise hung(True)

        def server_info(self):
            from lab.core.types import ServerInfo

            return ServerInfo("fake", False, detail="gone") if self.dead else super().server_info()

    _, rows, _ = run([plain], Dies(), Bench(1))
    assert rows[0]["status"] == "infra_error"


@pytest.mark.parametrize("events,received", [([], False), ([{"choices": [{"delta": {"content": "a"}}]}], True)])
def test_the_client_says_whether_anything_arrived(events, received):
    sys.path.insert(0, str(Path(__file__).parents[1] / "clients"))
    from fake_server import FakeServer, Reply

    with FakeServer({("POST", "/c"): Reply(events=events, stall=2.0)}) as server:
        with pytest.raises(ClientTimeout) as caught:
            stream_chat(server.url + "/c", {}, 0.5)
    assert caught.value.received is received


# -- 5: transcript I/O


@pytest.mark.parametrize("swallow", [False, True])
def test_a_transcript_write_error_is_infrastructure(tmp_path, monkeypatch, swallow):
    body = "reply = ctx.chat([Message('user', 'q')])\nreturn HarnessResult(reply.content)"
    if swallow:
        body = ("try:\n    ctx.log('x')\nexcept BaseException:\n    pass\nreturn HarnessResult('yes')")
    harness = write_harness(tmp_path, "h", body)
    real = Path.open

    failed = []

    def broken(self, mode="r", *args, **kwargs):
        if self.suffix == ".jsonl" and "a" in mode and not failed:  # one passing fault
            failed.append(True)
            raise OSError(28, "No space left on device")
        return real(self, mode, *args, **kwargs)

    monkeypatch.setattr(Path, "open", broken)
    _, rows, _ = run([harness], bench=Bench(1))
    assert rows[0]["status"] == "infra_error" and rows[0]["passed"] is None


# -- 6: lone surrogates


def test_a_lone_surrogate_in_model_output_is_stored_cleanly(tmp_path):
    harness = write_harness(tmp_path, "h", (
        "reply = ctx.chat([Message('user', 'q')])\n"
        "ctx.call_tool(reply.tool_calls[0])\n"
        "ctx.log('x', text='\\udc00')\n"
        "return HarnessResult(reply.content + '\\udfff')"
    ))
    reply = ChatResponse("a\ud800b", reasoning="\udc00", tool_calls=(
        ToolCall("c", "t\ud800", {"k\ud800": ["\udc00"]}, "x"),))
    bench = Bench(1)
    _, rows, _ = run([harness], FakeClient(lambda r: reply), bench)
    assert rows[0]["status"] == "done", rows
    bench.graded[0][1].encode("utf-8")
    path = Path(Store().path).parent.parent / rows[0]["transcript_path"]
    for line in path.read_text(encoding="utf-8").splitlines():
        json.loads(line)


def test_storage_sanitises_details(plain):
    class Grading(Bench):
        def open_attempt(self, task):
            import contextlib

            from lab.core.types import GradeResult

            class A:
                tools = workspace = None
                resources = {}

                def grade(self, answer):
                    return GradeResult(False, error_type="wrong_answer", details={"got": "\ud800"})

            return contextlib.nullcontext(A())

    _, rows, _ = run([plain], bench=Grading(1))
    assert rows[0]["status"] == "done"


def test_a_surrogate_pair_split_across_chunks_is_rejoined(tmp_path):
    transcript = Transcript(tmp_path / "t.jsonl")
    transcript.write("x", text="\ud83d" + "\ude00")
    assert "\U0001f600" in (tmp_path / "t.jsonl").read_text(encoding="utf-8")


# -- 8: one model lock per user


def test_the_model_lock_is_shared_between_lab_roots(monkeypatch, tmp_path):
    with model_lock():
        monkeypatch.setenv("LAB_ROOT", str(tmp_path / "other"))
        with pytest.raises(LockHeld):
            with model_lock():
                pass


def test_the_default_lock_is_under_local_app_data(monkeypatch, tmp_path):
    monkeypatch.delenv("LAB_LOCK", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    with model_lock() as path:
        assert path == tmp_path / "appdata" / "local-ai-lab" / "model.lock"


# -- 9


def test_run_summary_averages_over_tasks(plain):
    run([plain], FakeClient(lambda r: "yes" if r.messages[-1].content == "question 0" else "no"), Bench(2))
    _, _, text = run([plain], FakeClient(lambda r: "yes"), Bench(2), task_ids=["task-0"], repeats=3)
    assert "pass rate 50%" in text  # not 3 of 4 runs


@pytest.mark.parametrize("count", [3, 4])
def test_harness_order_is_balanced(tmp_path, count):
    names = "abcd"[:count]
    configs = load_configs([write_harness(tmp_path, n) for n in names], "study")
    plan = plan_runs(Bench(12).tasks, configs, 1)
    orders = [tuple(p.config.name for p in plan[i:i + count]) for i in range(0, len(plan), count)]
    for position in range(count):
        seen = [order[position] for order in orders]
        assert len({seen.count(n) for n in names}) == 1
    follows = [(a, b) for order in orders for a, b in zip(order, order[1:])]
    assert len(set(follows)) == count * (count - 1)  # not one fixed cycle
    assert len({follows.count(pair) for pair in set(follows)}) == 1


def test_batch_names_differing_in_case_are_refused(plain):
    run([plain], batch="Study")
    with pytest.raises(BatchError, match="case"):
        run([plain], batch="study")
