import json
import os
import time

import pytest

from fakes import Bench, write_harness
from lab.clients.fake import FakeClient
from lab.core.access import LockedSplitError
from lab.core.config import data_dir
from lab.core.types import ClientError, ContextOverflow
from lab.runner.batch import BatchError, BatchSpec, derive_seed, plan_runs, run_batch, load_configs
from lab.runner.lock import LockHeld, model_lock
from lab.storage import Store


@pytest.fixture
def plain(tmp_path):
    return write_harness(tmp_path, "plain")


def run(harnesses, client=None, bench=None, hang_grace_s=30.0, store=None, **spec):
    lines: list[str] = []
    spec.setdefault("batch", "b1")
    spec.setdefault("split", "tune")
    bench = bench or Bench()
    store = store or Store()
    summary = run_batch(
        BatchSpec(bench="study", harnesses=harnesses, **spec), bench,
        client or FakeClient(lambda r: "yes"), store, out=lines.append, hang_grace_s=hang_grace_s,
    )
    return summary, store.query_runs(batch=spec["batch"], allow_locked=spec["split"] == "locked"), lines


def test_runs_are_saved_with_server_facts(plain):
    summary, rows, lines = run([plain], repeats=2, seed=5)
    assert summary.exit_code == 0 and len(rows) == 6
    row = rows[0]
    assert row["status"] == "done" and row["passed"] is True and row["error_type"] is None
    assert (row["model_id"], row["context_length"], row["engine"]) == ("fake-model", 32768, "fake")
    assert row["model_file_hash"] is None and row["cost_usd"] is None
    assert row["steps"] == 1 and row["tokens_written"] == 0 and row["thinking"] is False
    assert {r["seed"] for r in rows} == {derive_seed(5, 0), derive_seed(5, 1)}
    transcripts = {r["transcript_path"] for r in rows}
    assert len(transcripts) == 6
    assert all((data_dir().parent / p).is_file() for p in transcripts)
    assert any("pass rate 100% (6/6" in line for line in lines)


def test_harness_order_alternates(tmp_path):
    configs = load_configs([write_harness(tmp_path, "a"), write_harness(tmp_path, "b")], "study")
    plan = plan_runs(Bench(2).tasks, configs, 2)
    assert [(p.task.id[-1], p.config.name, p.repeat) for p in plan] == [
        ("0", "a", 0), ("0", "b", 0), ("1", "b", 0), ("1", "a", 0),
        ("0", "b", 1), ("0", "a", 1), ("1", "a", 1), ("1", "b", 1),
    ]


def test_resume_redoes_only_unfinished_runs(plain):
    replies = iter(["yes", ClientError("down"), "no"])
    client = FakeClient(lambda r: next(replies))
    summary, rows, _ = run([plain], client=client)
    assert summary.exit_code == 1
    assert [r["status"] for r in rows] == ["done", "infra_error", "done"]
    calls = FakeClient(lambda r: "yes")
    summary, rows, _ = run([plain], client=calls)
    assert len(calls.requests) == 1 and summary.skipped_done == 2
    assert [r["status"] for r in rows].count("done") == 3


def test_consecutive_infrastructure_errors_stop_the_batch(plain):
    client = FakeClient(lambda r: ClientError("down"))
    summary, rows, _ = run([plain], client=client, bench=Bench(6))
    assert len(rows) == 3 and "in a row" in summary.stopped


def test_swallowed_client_error_still_counts(tmp_path):
    harness = write_harness(tmp_path, "swallow", (
        "try:\n    ctx.chat([Message('user', 'q')])\nexcept Exception:\n    pass\nreturn HarnessResult('yes')"
    ))
    _, rows, _ = run([harness], client=FakeClient(lambda r: ClientError("down")), bench=Bench(1))
    assert rows[0]["status"] == "infra_error" and rows[0]["passed"] is None


@pytest.mark.parametrize("change", ["seed", "task", "harness", "context", "model"])
def test_resume_is_refused_when_something_changed(tmp_path, change):
    harness = write_harness(tmp_path, "plain")
    run([harness])
    kwargs, bench, client = {}, Bench(), FakeClient(lambda r: "yes")
    if change == "seed":
        kwargs["seed"] = 1
    if change == "task":
        bench = Bench(version="2")
    if change == "harness":
        write_harness(tmp_path, "plain", "return HarnessResult('no')")
    if change == "context":
        client.context_length = 4096
    if change == "model":
        original = client.server_info
        import dataclasses
        client.server_info = lambda: dataclasses.replace(original(), model_id="other")
    with pytest.raises(BatchError, match="cannot resume"):
        run([harness], client=client, bench=bench, **kwargs)


def test_preflight_blocks_tasks_that_do_not_fit(plain):
    client = FakeClient(context_length=1000)
    with pytest.raises(BatchError, match="at least 4096"):
        run([plain], client=client, bench=Bench(tokens=3000))
    assert client.requests == []


@pytest.mark.parametrize("body,limits,error", [
    ("ctx.chat([Message('user','a')])\nctx.chat([Message('user','b')])\nreturn HarnessResult('yes')",
     "max_steps = 1", "step_limit"),
    ("time.sleep(0.4)\nctx.chat([Message('user','a')])\nreturn HarnessResult('yes')", "timeout_s = 0.2", "timeout"),
    ("time.sleep(0.4)\nreturn HarnessResult('yes')", "timeout_s = 0.2", "timeout"),
    ("raise RuntimeError('boom')", "", "harness_error"),
    ("return 'yes'", "", "harness_error"),
])
def test_limits_and_crashes_are_failed_runs(tmp_path, body, limits, error):
    harness = write_harness(tmp_path, "h", body, limits)
    _, rows, _ = run([harness], bench=Bench(1))
    assert (rows[0]["status"], rows[0]["passed"], rows[0]["error_type"]) == ("done", False, error)


def test_context_overflow_is_a_failed_run(plain):
    _, rows, _ = run([plain], client=FakeClient(lambda r: ContextOverflow("too big")), bench=Bench(1))
    assert (rows[0]["status"], rows[0]["error_type"]) == ("done", "context_overflow")


def test_workspace_is_graded_after_a_limit_but_still_fails(tmp_path):
    harness = write_harness(tmp_path, "h", "ctx.chat([])\nctx.chat([])", "max_steps = 1")
    bench = Bench(1, workspace=tmp_path)
    _, rows, _ = run([harness], bench=bench)
    assert len(bench.graded) == 1 and rows[0]["passed"] is False
    assert "graded_anyway" in rows[0]["details"]


def test_hung_harness_is_abandoned(tmp_path):
    harness = write_harness(tmp_path, "h", "time.sleep(20)", "timeout_s = 0.2")
    started = time.monotonic()
    _, rows, lines = run([harness], bench=Bench(1), hang_grace_s=0.2)
    assert time.monotonic() - started < 10
    assert rows[0]["error_type"] == "timeout" and rows[0]["details"]["hung"]
    assert any("hung" in line for line in lines)


def test_check_split_shows_only_the_pass_rate(tmp_path):
    loud = write_harness(tmp_path, "loud", "print('SECRET', ctx.task.id)\nreturn HarnessResult('yes')")
    _, _, lines = run([loud], split="check", bench=Bench(split="check"))
    text = "\n".join(lines)
    assert "task-" not in text and "PASS" not in text and "SECRET" not in text and "DETAIL" not in text
    assert "pass rate 100%" in text


def test_locked_split_needs_the_flag_and_is_logged(plain):
    bench = Bench(split="locked")
    bench.load_tasks = lambda split: pytest.fail("loaded before permission")
    with pytest.raises(LockedSplitError):
        run([plain], split="locked", bench=bench)
    run([plain], split="locked", bench=Bench(split="locked"), allow_locked=True)
    assert "batch b1" in (data_dir().parent / "locked" / "access.log").read_text(encoding="utf-8")


def test_max_hours_stops_starting_runs(plain):
    summary, rows, _ = run([plain], max_hours=0)
    assert rows == [] and summary.stopped.startswith("--max-hours") and summary.exit_code == 0


@pytest.mark.parametrize("name", ["../x", "a/b", "", "con", "x.", "a" * 70])
def test_batch_names_are_safe(plain, name):
    with pytest.raises(BatchError):
        run([plain], batch=name)


def test_model_lock_excludes_a_second_holder():
    with model_lock() as path:
        assert path.read_bytes()[:len(str(os.getpid()))] == str(os.getpid()).encode()
        with pytest.raises(LockHeld, match=str(os.getpid())):
            with model_lock():
                pass
    with model_lock():
        pass


def test_leftover_lock_file_is_reclaimed():
    (data_dir()).mkdir(parents=True, exist_ok=True)
    (data_dir() / "model.lock").write_text("999999", encoding="ascii")
    with model_lock():
        pass
