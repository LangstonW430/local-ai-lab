"""A broken toolchain found during a tool call is not the model's failure."""

from contextlib import nullcontext

from lab.clients.fake import FakeClient
from lab.core.harness import HarnessConfig
from lab.core.types import Task
from lab.runner import batch
from lab.tools.sandbox import SandboxError


class _Harness:
    def run(self, ctx):
        raise SandboxError("toolchain missing")


class _Attempt:
    tools, workspace, resources = None, None, {}

    def grade(self, answer):
        raise AssertionError("must not be graded")


class _Bench:
    def open_attempt(self, task):
        return nullcontext(_Attempt())


def test_sandbox_error_is_retried_not_scored(tmp_path, monkeypatch):
    monkeypatch.setattr(batch, "create_harness", lambda config: _Harness())
    config = HarnessConfig(name="h", version="1", entry="x:Y", benches=("bugfix",), directory=tmp_path)
    task = Task(id="t", bench="bugfix", split="tune", instructions="", content="")
    outcome = batch.execute_run(_Bench(), batch.Planned(task, config, 0), FakeClient(), 1, tmp_path / "t.jsonl")
    assert outcome.status == "infra_error"
