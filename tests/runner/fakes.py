"""A fake benchmark and harnesses, used in-process and by the kill test's subprocess."""

from __future__ import annotations

import contextlib
import hashlib
import time
from pathlib import Path

from lab.clients.fake import FakeClient
from lab.core.types import GradeResult, Task


class Attempt:
    tools = None

    def __init__(self, task, workspace, log):
        self.task, self.workspace, self.resources, self.log = task, workspace, {}, log

    def grade(self, answer):
        self.log.append((self.task.id, answer))
        passed = answer == "yes"
        return GradeResult(passed, error_type=None if passed else "wrong_answer", details={"secret": "DETAIL"})


class Bench:
    id = "study"

    def __init__(self, count=3, workspace: Path | None = None, tokens=100, version="1", split="tune"):
        self.tasks = [
            Task(f"task-{i}", "study", split, "answer", f"question {i}",
                 fingerprint=hashlib.sha256(f"{i}-{version}".encode()).hexdigest())
            for i in range(count)
        ]
        self.workspace, self.tokens, self.graded = workspace, tokens, []

    def load_tasks(self, split):
        return self.tasks

    @contextlib.contextmanager
    def open_attempt(self, task):
        yield Attempt(task, self.workspace, self.graded)

    def estimate_prompt_tokens(self, task):
        return self.tokens


class SlowClient(FakeClient):
    """Takes a while per call and records every call in a file."""

    def __init__(self, log: Path, delay: float):
        super().__init__(lambda request: "yes")
        self.log, self.delay = log, delay

    def chat(self, request, timeout_s):
        with self.log.open("a", encoding="utf-8") as f:
            f.write(f"{request.messages[-1].content}|{request.seed}\n")
        time.sleep(self.delay)
        return super().chat(request, timeout_s)


def write_harness(folder: Path, name: str, body: str = "", limits: str = "", version: str = "1") -> str:
    """A harness folder with a hooks.py. body is the body of run(self, ctx)."""
    directory = folder / name
    directory.mkdir(parents=True, exist_ok=True)
    body = body or (
        "reply = ctx.chat([Message('user', ctx.task.content)])\n"
        "return HarnessResult(reply.content)"
    )
    indented = "\n".join("        " + line for line in body.splitlines())
    (directory / "hooks.py").write_text(
        "import time\n"
        "from lab.core.types import HarnessResult, Message\n\n"
        f"class H:\n    def run(self, ctx):\n{indented}\n",
        encoding="utf-8",
    )
    (directory / "harness.toml").write_text(
        f'name = "{name}"\nversion = "{version}"\nentry = "hooks.py:H"\nbenches = ["study"]\n'
        f"[limits]\n{limits}\n",
        encoding="utf-8",
    )
    return str(directory)
