"""Kill a real batch mid-way (TerminateProcess on Windows), resume, repeat nothing."""

import os
import subprocess
import sys
import time
from pathlib import Path

from fakes import write_harness
from lab.core.config import data_dir
from lab.storage import Store

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]

CHILD = """
import sys
from pathlib import Path
from fakes import Bench, SlowClient
from lab.runner.batch import BatchSpec, run_batch
from lab.storage import Store

harness, log, delay = sys.argv[1], Path(sys.argv[2]), float(sys.argv[3])
with Store() as store:
    summary = run_batch(
        BatchSpec(batch="killed", bench="study", split="tune", harnesses=[harness], repeats=2, seed=3),
        Bench(4), SlowClient(log, delay), store,
    )
raise SystemExit(summary.exit_code)
"""


def start(harness, log, delay):
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(REPO), str(HERE)])}
    return subprocess.Popen([sys.executable, "-c", CHILD, harness, str(log), str(delay)], env=env, cwd=REPO)


def rows():
    with Store() as store:
        return store.query_runs(batch="killed")


def test_killed_batch_resumes_without_repeating_finished_runs(tmp_path):
    harness = write_harness(tmp_path, "plain")
    Store().close()
    first_log, second_log = tmp_path / "first.log", tmp_path / "second.log"

    child = start(harness, first_log, 0.5)
    try:
        deadline = time.monotonic() + 60
        while True:
            statuses = [r["status"] for r in rows()]
            if statuses.count("done") >= 3 and "running" in statuses:
                break
            assert child.poll() is None and time.monotonic() < deadline, statuses
            time.sleep(0.02)
    finally:
        child.kill()  # TerminateProcess: no cleanup runs
        child.wait(timeout=30)

    finished = {r["id"]: r for r in rows() if r["status"] == "done"}
    assert 3 <= len(finished) < 8
    assert [r["status"] for r in rows()].count("running") == 1
    assert (data_dir() / "model.lock").read_bytes()  # the dead holder left its PID behind

    assert start(harness, second_log, 0.0).wait(timeout=60) == 0

    after = rows()
    assert len(after) == 8 and all(r["status"] == "done" for r in after)
    assert len({(r["task_id"], r["repeat"]) for r in after}) == 8
    for row in after:
        if row["id"] in finished:
            assert row == finished[row["id"]]  # untouched
    # The second process called the model only for what was unfinished.
    assert len(second_log.read_text(encoding="utf-8").splitlines()) == 8 - len(finished)
