"""Choosing what to label, and measuring self-agreement."""

from __future__ import annotations

from typing import Any

from lab.core.access import require_access
from lab.tasks.internships import split, store
from lab.tasks.internships.labeler import Item, order

FIELDS = ("eligible", "deadline", "fit")


def _data(name: str) -> store.Labels:
    return store.Labels(store.data_root() / name)


def _locked(name: str) -> store.Labels:
    return store.Labels(store.locked_root() / name)


def label_items() -> list[Item]:
    """Postings still open to labeling, in the seeded order.

    Once the split is made, its labels are frozen, so those postings are left out.
    Locked texts are not in data/ at all.
    """
    manifest = store.load_manifest()
    labels = _data("labels.json")
    public = store.read_json(split.split_file(), None)
    if public and not public.get("complete"):
        raise ValueError("a split was interrupted: run `internships split` again first")
    frozen = set(public["tune"]) | set(public["check"]) if public else set()
    ids = [p for p in store.stored_ids() if p in manifest and p not in frozen]
    return [Item(p, store.read_posting(p, manifest=manifest), labels) for p in order(ids)]


def relabel_items(count: int, *, allow_locked: bool) -> list[Item]:
    """A fixed random sample of labeled postings, without their earlier answers."""
    manifest = store.load_manifest()
    relabels = _data("relabels.json")
    where = {p: (store.data_root(), relabels) for p in _data("labels.json").all()
             if p in set(store.stored_ids())}
    if allow_locked:
        require_access("locked", allow_locked=True, action="internships label --relabel")
        for pid in split.locked_ids():
            where[pid] = (store.locked_root(), _locked("relabels.json"))
    sample = order(list(where), "relabel")[:count]
    return [Item(p, store.read_posting(p, where[p][0], manifest), where[p][1]) for p in sample]


def agreement(*, allow_locked: bool = False) -> dict[str, Any]:
    """Self-agreement between first labels and blind relabels, per field."""
    first, second = _data("labels.json").all(), _data("relabels.json").all()
    if allow_locked:
        require_access("locked", allow_locked=True, action="internships agreement")
        first |= _locked("labels.json").all()
        second |= _locked("relabels.json").all()
    both = sorted(set(first) & set(second))
    result: dict[str, Any] = {"compared": len(both), "fields": {}}
    for name in FIELDS:
        if not both:
            break
        pairs = [(first[p][name], second[p][name]) for p in both]
        observed = sum(a == b for a, b in pairs) / len(pairs)
        chance = sum(
            sum(a == value for a, _ in pairs) * sum(b == value for _, b in pairs)
            for value in {v for pair in pairs for v in pair}
        ) / len(pairs) ** 2
        kappa = None if chance >= 1 else (observed - chance) / (1 - chance)
        result["fields"][name] = {"agree": observed, "kappa": kappa}
    return result
