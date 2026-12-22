"""Freezing the 24 tune / 12 check / 24 locked split."""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any

from lab.core.access import require_access
from lab.tasks.study import store

TARGETS = {"tune": 24, "check": 12, "locked": 24}
TOTAL = sum(TARGETS.values())


def _order_key(question: dict[str, Any]) -> str:
    return hashlib.sha256(f"{question['question']}\0{question['answer']}".encode()).hexdigest()


def targets_for(count: int) -> dict[str, int]:
    """24/12/24, scaled down in the same proportions when there are fewer."""
    if count >= TOTAL:
        return dict(TARGETS)
    tune = round(count * TARGETS["tune"] / TOTAL)
    check = round(count * TARGETS["check"] / TOTAL)
    return {"tune": tune, "check": check, "locked": count - tune - check}


def assign(questions: list[dict[str, Any]]) -> dict[str, str]:
    """{id: split}. Deterministic, and each document is shared out in proportion."""

    ordered = sorted(questions, key=_order_key)[:TOTAL]
    ordered.sort(key=lambda q: (q["doc_sha"], _order_key(q)))
    targets = targets_for(len(ordered))
    used = dict.fromkeys(targets, 0)
    result = {}
    for position, question in enumerate(ordered, 1):
        open_splits = [s for s in targets if used[s] < targets[s]]
        chosen = max(open_splits, key=lambda s: targets[s] * position / len(ordered) - used[s])
        used[chosen] += 1
        result[question["id"]] = chosen
    return result


def freeze(*, allow_locked: bool, allow_fewer: bool = False) -> dict[str, int]:
    """Assign splits once and move locked questions out of data/. Returns counts."""
    if store.is_split() or store.questions_path(locked=True).is_file():
        raise ValueError("already split; the split is frozen")
    require_access("locked", allow_locked=allow_locked, action="study split")
    questions = store.load_questions()
    approved = [q for q in questions if q["status"] == "approved"]
    if len(approved) < TOTAL and not allow_fewer:
        raise ValueError(
            f"{len(approved)} approved questions; {TOTAL} are wanted (--allow-fewer to split anyway)"
        )
    if len(approved) < 5:
        raise ValueError("at least 5 approved questions are needed")
    chosen = assign(approved)
    for question in questions:
        question["split"] = chosen.get(question["id"])
    locked = [q for q in questions if q["split"] == "locked"]
    rest = [q for q in questions if q["split"] != "locked"]
    # Rulings made before the split follow their question out of data/.
    rulings = store.load_rulings()
    moved = {_fingerprint(q) for q in locked}
    locked_rulings = {k: v for k, v in rulings.items() if k.split("\t")[0] in moved}
    store.save_questions(locked, locked=True)
    if locked_rulings:
        store.write_json(store.rulings_path(locked=True), locked_rulings)
        store.write_json(
            store.rulings_path(), {k: v for k, v in rulings.items() if k not in locked_rulings}
        )
    store.save_questions(rest)
    counts = {s: sum(1 for v in chosen.values() if v == s) for s in TARGETS}
    store.write_json(
        store.split_marker(),
        {"frozen_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "counts": counts},
    )
    return counts


def _fingerprint(q: dict[str, Any]) -> str:
    from lab.grading.study import question_fingerprint

    return question_fingerprint(q["question"], q["answer"], q.get("variants", []), q["type"])
