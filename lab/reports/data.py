"""Loading a batch for reporting: access rules, excluded runs and owner rulings."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from lab.core.access import require_access
from lab.core.types import ErrorType
from lab.grading.study import apply_ruling
from lab.storage import Store
from lab.tasks.study.store import load_rulings

# A check batch over very few tasks would report single tasks in all but name.
MIN_CHECK_TASKS = 5


class ReportError(ValueError):
    pass


def printable(text: Any, limit: int = 80) -> str:
    return "".join(c if c.isprintable() else " " for c in str(text))[:limit]


@dataclass
class Batch:
    id: str
    bench: str
    split: str
    config: dict[str, Any]
    rows: list[dict[str, Any]]  # every row, rulings applied
    harnesses: list[str] = field(default_factory=list)

    def hidden_reason(self) -> str | None:
        """Why no pass rate of this batch may be shown, or None. A check rate over part of
        the plan would, run by run, reveal single tasks: it is shown only once every planned
        (task, harness, repeat) is done and the plan covers the whole split."""
        if self.split != "check":
            return None
        tasks = set(self.config.get("tasks", {}))
        if len(tasks) < MIN_CHECK_TASKS:
            return f"a check result over fewer than {MIN_CHECK_TASKS} tasks would reveal single tasks"
        whole = self.config.get("split_tasks")
        if not whole or not set(whole) <= tasks:
            return "the batch plan does not cover the whole check split (run the batch again)"
        done = {(r["task_id"], r["harness"], r["repeat"]) for r in self.rows if r["status"] == "done"}
        planned = [(t, h, r) for t in tasks for h in self.config.get("harnesses", {})
                   for r in range(self.config.get("repeats", 1))]
        missing = sum(key not in done for key in planned)
        if missing:
            return f"{missing} of {len(planned)} planned runs are not done (run the batch again)"
        return None


@dataclass
class Side:
    """One harness in one batch."""

    batch: Batch
    harness: str
    version: str
    harness_hash: str
    done: list[dict[str, Any]]
    infra_errors: int
    unfinished: int
    not_run: int
    hidden: str | None = None  # set: `done` is left empty, so no rate can be computed

    @property
    def label(self) -> str:
        return f"{printable(self.batch.id)}:{printable(self.harness)} v{printable(self.version, 20)}"

    @property
    def excluded(self) -> int:
        return self.infra_errors + self.unfinished + self.not_run

    def by_task(self) -> dict[str, list[dict[str, Any]]]:
        tasks: dict[str, list[dict[str, Any]]] = {}
        for row in self.done:
            tasks.setdefault(row["task_id"], []).append(row)
        return dict(sorted(tasks.items()))

    def task_hashes(self) -> dict[str, str]:
        return {row["task_id"]: row["task_hash"] for row in self.done}

    def rates(self) -> dict[str, float]:
        return {task: sum(bool(r["passed"]) for r in rows) / len(rows) for task, rows in self.by_task().items()}

    def pass_rate(self) -> float | None:
        """Mean of per-task pass rates, so a task run more often does not count for more."""
        rates = self.rates().values()
        return sum(rates) / len(rates) if rates else None


def _apply_rulings(rows: list[dict[str, Any]], locked: bool) -> None:
    rulings = load_rulings(locked)
    for row in rows:
        if row["status"] != "done" or row["error_type"] not in (None, ErrorType.WRONG_ANSWER):
            continue
        ruled = apply_ruling(row["details"], rulings)
        if ruled is not None:
            row["passed"], row["score"] = ruled
            row["error_type"] = None if row["passed"] else ErrorType.WRONG_ANSWER
            row["review_flag"] = False


def load_batch(store: Store, batch_id: str, *, allow_locked: bool = False, action: str = "report") -> Batch:
    record = store.get_batch(batch_id)
    if record is None:
        raise ReportError(f"no batch named {printable(batch_id)!r}")
    split = record["split"]
    require_access(split, allow_locked=allow_locked, action=action, note=f"batch {printable(batch_id)}")
    rows = store.query_runs(batch=batch_id, allow_locked=split == "locked")
    if record["bench"] == "study":
        _apply_rulings(rows, split == "locked")
    config = record["config"]
    harnesses = sorted(set(config.get("harnesses", {})) | {r["harness"] for r in rows})
    return Batch(batch_id, record["bench"], split, config, rows, harnesses)


def side(batch: Batch, harness: str) -> Side:
    rows = [r for r in batch.rows if r["harness"] == harness]
    if harness not in batch.harnesses:
        raise ReportError(f"batch {printable(batch.id)} has no harness {printable(harness)!r}; "
                          f"it has {', '.join(map(printable, batch.harnesses))}")
    recorded = batch.config.get("harnesses", {}).get(harness)
    version, digest = recorded or (rows[0]["harness_version"], rows[0]["harness_hash"])
    planned = len(batch.config.get("tasks", {})) * batch.config.get("repeats", 1)
    hidden = batch.hidden_reason()
    return Side(
        batch, harness, str(version), digest, hidden=hidden,
        done=[] if hidden else [r for r in rows if r["status"] == "done"],
        infra_errors=sum(r["status"] == "infra_error" for r in rows),
        unfinished=sum(r["status"] == "running" for r in rows),
        not_run=max(0, planned - len(rows)),
    )


def exclusion_warning(s: Side) -> str | None:
    if not s.excluded:
        return None
    if s.batch.split == "check":
        return f"WARNING {s.label}: {s.excluded} planned run(s) are not in the result (run the batch again)"
    return (f"WARNING {s.label}: excluded {s.infra_errors} infrastructure error(s), {s.unfinished} unfinished "
            f"and {s.not_run} not yet run. Run the batch again to complete it.")
