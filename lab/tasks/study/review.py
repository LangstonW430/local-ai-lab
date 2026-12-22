"""Ruling on flagged answers. Reads the runs table read-only; writes rulings.json."""

from __future__ import annotations

import json
import sqlite3
from typing import Any, Callable

from lab.core.access import require_access, shows_task_detail
from lab.core.config import db_path
from lab.grading.study import apply_ruling, ruling_key
from lab.tasks.study import store


def _connect() -> sqlite3.Connection:
    path = db_path()
    if not path.is_file():
        raise FileNotFoundError("no results database yet")
    return sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)


def review_batch(
    batch: str, ask: Callable[[str], str], out: Callable[[str], None], *, allow_locked: bool = False
) -> int:
    """Show each flagged, unruled answer once. Returns how many were ruled."""
    connection = _connect()
    try:
        row = connection.execute(
            "SELECT bench, split FROM batches WHERE id = ?", (batch,)
        ).fetchone()
        if row is None:
            raise ValueError(f"no batch named {batch!r}")
        bench, split = row
        if bench != "study":
            raise ValueError("that batch is not a study batch")
        if not shows_task_detail(split):
            out("check split: only the pass rate is visible, so there is nothing to review.")
            return 0
        locked = split == "locked"
        require_access(split, allow_locked=allow_locked, action="study review", note=f"batch {batch}")
        rows = connection.execute(
            "SELECT task_id, details_json FROM runs WHERE batch_id = ? AND split = ? "
            "AND status = 'done' AND review_flag = 1 ORDER BY task_id, id",
            (batch, split),
        ).fetchall()
    finally:
        connection.close()

    from lab.tasks.study.bench import load_sample

    known: dict[str, dict[str, Any]] = {f"study-{q['id']}": q for q in store.load_questions(locked)}
    known.update({f"study-sample-{q['id']}": q for q in load_sample()[0]})
    rulings = store.load_rulings(locked)
    pending: dict[str, tuple[str, dict[str, Any]]] = {}
    for task_id, details_json in rows:
        details = json.loads(details_json or "{}")
        if "question_fp" not in details:
            continue
        key = ruling_key(details["question_fp"], details.get("normalized_answer", ""))
        if apply_ruling(details, rulings) is None:
            pending.setdefault(key, (task_id, details))
    if not pending:
        out("nothing to review.")
        return 0
    ruled = 0
    for number, (key, (task_id, details)) in enumerate(pending.items(), 1):
        question = known.get(task_id, {})
        out(f"\n=== {number}/{len(pending)}  {store.one_line(task_id)} ===")
        out(f"  question: {store.one_line(question.get('question', '(no longer on file)'))}")
        accepted = [question.get("answer", ""), *question.get("variants", [])]
        out(f"  accepted: {store.one_line('; '.join(accepted))}")
        out(f"  model said: {store.one_line(details.get('given_answer', ''))}")
        out(f"  flagged because: {store.one_line(details.get('reason', ''))}")
        try:
            choice = ""
            while choice not in ("r", "w", "s", "q"):
                choice = ask("r right, w wrong, s skip, q quit: ").strip().lower()
        except EOFError:
            break
        if choice == "q":
            break
        if choice in ("r", "w"):
            rulings[key] = choice == "r"
            store.write_json(store.rulings_path(locked), rulings)
            ruled += 1
    return ruled
