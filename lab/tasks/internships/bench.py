"""Benchmark A as a Bench: one posting per task, no tools, a JSON answer."""

from __future__ import annotations

import hashlib
import json
from contextlib import contextmanager
from typing import Any, Iterator

from lab.core.types import SPLITS, GradeResult, Task
from lab.grading import internships as grading
from lab.tasks.internships import rubric, split, store


class _Attempt:
    tools = None
    workspace = None

    def __init__(self, gold: dict[str, Any]):
        self.resources: dict[str, Any] = {}
        self._gold = gold

    def grade(self, answer: str | None) -> GradeResult:
        return grading.grade(self._gold, answer)


class InternshipsBench:
    id = "internships"

    def __init__(self) -> None:
        self._gold: dict[str, dict[str, Any]] = {}

    def load_tasks(self, split_name: str) -> list[Task]:
        """The caller runs require_access() first."""
        if split_name not in SPLITS:
            raise ValueError(f"unknown split {split_name!r}")
        ids, labels, root = split.load_split(split_name)
        manifest = store.load_manifest()
        instructions = rubric.instructions()
        tasks = []
        for pid in ids:
            content = store.read_posting(pid, root, manifest)
            gold = {k: labels[pid][k] for k in ("eligible", "deadline", "fit")}
            fingerprint = hashlib.sha256(
                json.dumps([manifest[pid]["sha256"], gold, instructions], sort_keys=True).encode()
            ).hexdigest()
            self._gold[pid] = gold
            tasks.append(Task(id=pid, bench=self.id, split=split_name, instructions=instructions,
                              content=content, fingerprint=fingerprint))
        return tasks

    @contextmanager
    def open_attempt(self, task: Task) -> Iterator[_Attempt]:
        yield _Attempt(self._gold[task.id])

    def estimate_prompt_tokens(self, task: Task) -> int:
        # About 4 characters a token in English; 3 makes this an upper bound.
        return (len(task.instructions) + len(task.content)) // 3 + 512


def create() -> InternshipsBench:
    return InternshipsBench()
