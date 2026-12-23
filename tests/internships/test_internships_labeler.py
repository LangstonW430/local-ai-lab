import pytest

from lab.tasks.internships import review, split, store
from lab.tasks.internships.labeler import MARK, UNMARK, Labeler

from internships_helpers import add, label, labeled_set


def drive(items, keys, **options):
    screens: list[str] = []
    source = iter(keys)
    done = Labeler(items, keys=lambda: next(source), write=screens.append,
                   size=lambda: (80, 20), **options).run()
    return done, screens


def one(eligible="y", fit="s", reason="ok", deadline=""):
    return [eligible, *deadline, "\r", fit, *reason, "\r"]


def data_labels():
    return store.Labels(store.data_root() / "labels.json").all()


def test_labels_save_after_each_posting_and_resume():
    for n in range(3):
        add(n)
    items = review.label_items()
    done, _ = drive(items, one("n", "n", "too senior", "Jan 15 2027") + ["y"])  # then keys end
    assert done == 1
    saved = data_labels()[items[0].id]
    assert (saved["eligible"], saved["deadline"], saved["fit"], saved["reason"]) == (
        "no", "2027-01-15", "no", "too senior")
    done, screens = drive(review.label_items(), one("u", "m") + ["q"])
    assert done == 2 and "labeled 1/3" in screens[0]
    assert data_labels()[items[1].id]["deadline"] == "not stated"


def test_skip_back_undo_and_escape():
    for n in range(3):
        add(n)
    items = review.label_items()
    first, second, third = (i.id for i in items)
    drive(items, ["s", *one("y"), "q"])
    assert set(data_labels()) == {second}

    # back re-labels the previous posting
    drive(review.label_items(), [*one("y"), "b", *one("n", "n", "changed"), "q"])
    assert data_labels()[first]["reason"] == "changed"
    assert third not in data_labels()

    before = set(data_labels())
    drive(review.label_items(), ["z", "q"])
    assert len(data_labels()) == len(before) - 1

    # Esc steps back one question; a bad date is refused
    drive(review.label_items(), ["y", "\x1b", "n", *"someday", "\r", *["\b"] * 7, "\r",
                                 "n", *"r", "\r", "q"])
    assert "no" in {v["eligible"] for v in data_labels().values()}


def test_scrolling_and_untrusted_text_on_screen():
    add(1, "\n".join(f"line {n}" for n in range(100)) + "\n\x1b]0;evil\x07\x1b[2Jdone")
    _, screens = drive(review.label_items(), ["PGDN", "END", "HOME", "?", "x", "q"])
    assert "lines 1-" in screens[0] and "lines 1-" not in screens[1]
    assert "done" in screens[2]
    assert "evil" not in "".join(screens)
    plain = [s.replace(MARK, "").replace(UNMARK, "") for s in screens]
    assert all(s.count("\x1b") == 2 for s in plain)  # only our own clear-screen and highlight codes
    assert any("Missing" not in s and "graduating May" in s for s in screens)


def test_split_postings_are_frozen_in_the_labeler():
    labeled_set(152)
    split.make_split()
    items = review.label_items()
    assert len(items) == 2  # the unused extras only
    frozen = data_labels()
    drive(items, ["z", "q"])
    public = store.read_json(split.split_file(), {})
    assert all(data_labels()[p] == frozen[p] for p in public["tune"] + public["check"])


def test_relabel_is_blind_separate_and_measured():
    ids = labeled_set(10)
    first = data_labels()
    items = review.relabel_items(4, allow_locked=False)
    assert len(items) == 4 and {i.id for i in items} <= set(ids)
    keys = [k for item in items for k in one(first[item.id]["eligible"][0], "s")]
    _, screens = drive(items, keys, relabel=True)
    assert "invented" not in "".join(s for s in screens if "saved:" in s)
    assert "saved:" not in screens[0]
    assert data_labels() == first
    result = review.agreement()
    assert result["compared"] == 4
    assert result["fields"]["eligible"]["agree"] == 1.0
    expected = sum(first[i.id]["fit"] == "strong" for i in items) / 4
    assert result["fields"]["fit"]["agree"] == expected


def test_relabel_hides_locked_items_without_the_flag():
    labeled_set(150)
    split.make_split()
    locked = set(split.locked_ids())
    assert not locked & {i.id for i in review.relabel_items(150, allow_locked=False)}
    items = review.relabel_items(150, allow_locked=True)
    assert locked <= {i.id for i in items}
    drive([i for i in items if i.id in locked][:1], one(), relabel=True)
    assert store.Labels(store.locked_root() / "relabels.json").all()
    assert not locked & set(store.Labels(store.data_root() / "relabels.json").all())
    assert review.agreement()["compared"] == 0
    assert review.agreement(allow_locked=True)["compared"] == 1
