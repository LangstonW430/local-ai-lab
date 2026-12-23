"""The frozen 60 tune / 20 check / 70 locked split.

Public part:  data/internships/splits.json  (tune and check ids)
Locked part:  locked/internships/           (ids, labels and posting texts)
"""

from __future__ import annotations

import hashlib
import math
import shutil
from pathlib import Path
from typing import Any

from lab.core.access import require_access
from lab.tasks.internships import store

SEED = 20261222
SIZES = {"tune": 60, "check": 20, "locked": 70}
TOTAL = sum(SIZES.values())


def _pattern(sizes: dict[str, int]) -> tuple[str, ...]:
    """The shortest repeating block in these proportions, each part spread evenly through
    it, so that any run of similar labels is shared out between the splits."""
    step = math.gcd(*sizes.values())
    counts = {name: size // step for name, size in sizes.items()}
    length = sum(counts.values())
    given = dict.fromkeys(counts, 0)
    block = []
    for position in range(1, length + 1):
        # The part furthest behind its fair share goes next.
        name = max(counts, key=lambda n: counts[n] * position / length - given[n])
        given[name] += 1
        block.append(name)
    return tuple(block)


PATTERN = _pattern(SIZES)


def split_file() -> Path:
    return store.data_root() / "splits.json"


def _rank(pid: str) -> str:
    return hashlib.sha256(f"{SEED}:split:{pid}".encode()).hexdigest()


def assign(labels: dict[str, dict[str, Any]]) -> dict[str, list[str]]:
    """Deterministic and stratified on (fit, eligible). Returns ids per split."""
    if len(labels) < TOTAL:
        raise ValueError(f"need at least {TOTAL} labeled postings, have {len(labels)}")
    ordered = sorted(
        labels,
        key=lambda p: (rubric_order(labels[p]["fit"]), labels[p]["eligible"], _rank(p)),
    )
    # Systematic sampling over the sorted list keeps each stratum's share of TOTAL.
    chosen = [ordered[i * len(ordered) // TOTAL] for i in range(TOTAL)]
    result: dict[str, list[str]] = {name: [] for name in SIZES}
    for index, pid in enumerate(chosen):
        result[PATTERN[index % len(PATTERN)]].append(pid)
    result["unused"] = sorted(set(labels) - set(chosen))
    return result


def rubric_order(fit: str) -> int:
    return ("strong", "maybe", "no").index(fit)


def _locked_labels() -> store.Labels:
    return store.Labels(store.locked_root() / "labels.json")


def _locked_relabels() -> store.Labels:
    return store.Labels(store.locked_root() / "relabels.json")


def locked_ids() -> list[str]:
    """Reads locked data: the caller must have passed require_access()."""
    return store.read_json(store.locked_root() / "split.json", {}).get("locked", [])


def _move_entries(source: store.Labels, target: store.Labels, ids: set[str]) -> None:
    """Write the target first, so a crash never loses a label."""
    have = source.all()
    moving = {p: have[p] for p in ids if p in have}
    if not moving:
        return
    store.write_json(target.path, {**target.all(), **moving})
    store.write_json(source.path, {p: v for p, v in have.items() if p not in moving})


def _copy_posting(pid: str, source: Path, target: Path) -> None:
    origin, copy = store.posting_path(pid, source), store.posting_path(pid, target)
    if origin.is_file() and not copy.is_file():
        copy.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(origin, copy)


def _finish(public: dict[str, Any]) -> None:
    """Remove every trace of the locked items' answers and text from data/. Repeatable."""
    ids = set(locked_ids())
    data, locked = store.data_root(), store.locked_root()
    _move_entries(store.Labels(data / "labels.json"), _locked_labels(), ids)
    _move_entries(store.Labels(data / "relabels.json"), _locked_relabels(), ids)
    for pid in ids:
        _copy_posting(pid, data, locked)
        if store.posting_path(pid, locked).is_file():
            store.posting_path(pid, data).unlink(missing_ok=True)
    store.write_json(split_file(), {**public, "complete": True})


def _restore() -> None:
    """Undo a split: bring the locked items back into data/."""
    ids = set(locked_ids())
    data, locked = store.data_root(), store.locked_root()
    for pid in ids:
        _copy_posting(pid, locked, data)
    _move_entries(_locked_labels(), store.Labels(data / "labels.json"), ids)
    _move_entries(_locked_relabels(), store.Labels(data / "relabels.json"), ids)
    split_file().unlink(missing_ok=True)
    (locked / "split.json").unlink(missing_ok=True)
    for pid in ids:
        store.posting_path(pid, locked).unlink(missing_ok=True)


def make_split(*, force: bool = False, allow_locked: bool = False) -> dict[str, int]:
    """Freeze the split. Returns the number of items in each part."""
    public = store.read_json(split_file(), None)
    if public is not None:
        if not public.get("complete"):
            _finish(public)  # an earlier run was interrupted
            if not force:
                return _counts(store.read_json(split_file(), {}))
        if not force:
            raise ValueError(
                "the split is already made and frozen. --force --allow-locked redoes it, "
                "and results from before cannot be compared with results after."
            )
        require_access("locked", allow_locked=allow_locked, action="internships split --force")
        _restore()

    data = store.data_root()
    have = set(store.stored_ids())
    labels = {p: v for p, v in store.Labels(data / "labels.json").all().items() if p in have}
    parts = assign(labels)
    require_access("locked", allow_locked=True, action="internships split (create)")
    locked_root = store.locked_root()
    store.write_json(_locked_labels().path, {p: labels[p] for p in parts["locked"]})
    store.write_json(locked_root / "split.json", {"seed": SEED, "locked": parts["locked"]})
    for pid in parts["locked"]:
        _copy_posting(pid, data, locked_root)
    public = {"seed": SEED, "tune": parts["tune"], "check": parts["check"],
              "unused": parts["unused"], "locked_count": len(parts["locked"]), "complete": False}
    store.write_json(split_file(), public)
    _finish(public)
    return _counts(public)


def _counts(public: dict[str, Any]) -> dict[str, int]:
    return {"tune": len(public["tune"]), "check": len(public["check"]),
            "locked": public["locked_count"], "unused": len(public["unused"])}


def load_split(name: str) -> tuple[list[str], dict[str, dict[str, Any]], Path]:
    """(ids, gold labels, folder holding the postings). Gate "locked" before calling."""
    public = store.read_json(split_file(), None)
    if public is None or not public.get("complete"):
        raise FileNotFoundError(
            f"benchmark A has no split yet: label at least {TOTAL} postings, then run "
            "`python -m lab internships split`"
        )
    if name == "locked":
        return locked_ids(), _locked_labels().all(), store.locked_root()
    return public[name], store.Labels(store.data_root() / "labels.json").all(), store.data_root()
