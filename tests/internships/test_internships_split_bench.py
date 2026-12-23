import json
from collections import Counter

import pytest

from lab.core.access import LockedSplitError
from lab.tasks.internships import split, store
from lab.tasks.internships.bench import create

from internships_helpers import labeled_set


def test_split_needs_150_labels():
    labeled_set(149)
    with pytest.raises(ValueError, match="at least 150"):
        split.make_split()


def test_split_is_balanced_deterministic_and_frozen():
    ids = labeled_set(180)
    labels = store.Labels(store.data_root() / "labels.json").all()
    parts = split.assign(labels)
    assert parts == split.assign(dict(reversed(list(labels.items()))))
    assert split.make_split() == {"tune": 60, "check": 20, "locked": 70, "unused": 30}
    used = parts["tune"] + parts["check"] + parts["locked"]
    assert len(set(used)) == 150 and set(used) | set(parts["unused"]) == set(ids)
    share = Counter(v["fit"] for v in labels.values())
    for name, size in split.SIZES.items():
        got = Counter(labels[p]["fit"] for p in parts[name])
        for fit, count in share.items():
            assert abs(got[fit] - size * count / len(labels)) <= 1.5
    with pytest.raises(ValueError, match="frozen"):
        split.make_split()
    with pytest.raises(LockedSplitError):
        split.make_split(force=True)
    assert split.make_split(force=True, allow_locked=True)["locked"] == 70


def test_nothing_locked_stays_in_data():
    labeled_set(150)
    split.make_split()
    locked = split.locked_ids()
    assert len(locked) == 70
    labels = store.Labels(store.data_root() / "labels.json").all()
    public = split.split_file().read_text(encoding="utf-8")
    for pid in locked:
        assert pid not in labels and pid not in public
        assert not store.posting_path(pid).exists()
        assert store.read_posting(pid, store.locked_root())


def test_interrupted_split_is_finished_on_the_next_run(monkeypatch):
    labeled_set(150)
    monkeypatch.setattr(split, "_finish", lambda public: (_ for _ in ()).throw(KeyboardInterrupt))
    with pytest.raises(KeyboardInterrupt):
        split.make_split()
    monkeypatch.undo()
    with pytest.raises(FileNotFoundError):
        split.load_split("tune")


def test_interrupted_split_recovery():
    labeled_set(150)
    split.make_split()
    public = store.read_json(split.split_file(), {})
    store.write_json(split.split_file(), {**public, "complete": False})
    assert split.make_split()["locked"] == 70
    assert store.read_json(split.split_file(), {})["complete"]


def test_bench_tasks_and_grading():
    bench = create()
    with pytest.raises(FileNotFoundError):
        bench.load_tasks("tune")
    labeled_set(150)
    split.make_split()
    for name, size in split.SIZES.items():
        tasks = bench.load_tasks(name)
        assert len(tasks) == size
    task = bench.load_tasks("tune")[0]
    assert task.id.startswith("p_") and "Intern" not in task.id
    assert "invented posting" in task.content and "graduating May" in task.instructions
    assert "invented\"" not in task.instructions
    assert bench.estimate_prompt_tokens(task) > len(task.content) // 4
    gold = store.Labels(store.data_root() / "labels.json").all()[task.id]
    with bench.open_attempt(task) as attempt:
        assert attempt.tools is None and attempt.resources == {}
        reply = {k: gold[k] for k in ("eligible", "deadline", "fit", "reason")}
        assert attempt.grade(json.dumps(reply)).passed


def test_fingerprint_follows_gold_and_a_changed_posting_is_refused():
    labeled_set(150)
    split.make_split()
    before = {t.id: t.fingerprint for t in create().load_tasks("tune")}
    pid = next(iter(before))
    labels = store.Labels(store.data_root() / "labels.json")
    changed = labels.all()[pid]
    labels.save(pid, {**changed, "deadline": "2027-03-01"})
    after = {t.id: t.fingerprint for t in create().load_tasks("tune")}
    assert [p for p in before if before[p] != after[p]] == [pid]
    store.posting_path(pid).write_text("edited", encoding="utf-8")
    with pytest.raises(ValueError, match="hash mismatch"):
        create().load_tasks("tune")


def test_split_pattern_has_the_requested_shares_spread_evenly():
    assert split.SIZES == {"tune": 60, "check": 20, "locked": 70}
    block = split.PATTERN
    assert len(block) == 15
    assert {n: block.count(n) for n in split.SIZES} == {"tune": 6, "check": 2, "locked": 7}
    assert max(len(run) for run in "".join(n[0] for n in block * 2).split("t")) <= 3
