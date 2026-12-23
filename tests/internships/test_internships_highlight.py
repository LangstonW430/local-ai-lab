import pytest

from lab.tasks.internships import highlight, split, store
from lab.tasks.internships.labeler import MARK, TAB, UNMARK, Item, Labeler

from internships_helpers import add, label


@pytest.mark.parametrize("line", [
    "Zorbs graduate in 2029.", "Zorbs: class of 2028.", "Rising juniors, zorbs.", "A Bachelor's in zorbs.",
    "BS/MS zorbing", "Zorb PhD only", "Zorb deadline: Jan 15.", "Apply by zorbday.", "Zorbs: rolling.",
    "Location: Zorbton", "Zorbing is hybrid.", "Zorbs authorized to work.", "No zorb visas.",
    "Zorb citizenship needed.", "3+ years zorbing", "two years of zorbs",
])
def test_requirement_topics_are_highlighted(line):
    assert highlight.wrap(line, 120) == [(line, True)]


@pytest.mark.parametrize("line", [
    "We build tools for chefs.", "Senior engineers will mentor you.", "Latency under 5 ms matters.",
    "You will author documentation.", "Founded in 2019.", "",
])
def test_other_lines_are_left_alone(line):
    assert highlight.wrap(line, 120) == [(line, False)]


def test_only_the_screen_lines_with_the_match_are_marked():
    text = "word " * 30 + "you need five years of experience " + "word " * 30
    marked = [part for part, hit in highlight.wrap(text, 40) if hit]
    assert 1 <= len(marked) <= 2 and "five" in " ".join(marked)
    split_match = highlight.wrap("x" * 30 + " work authorization", 36)
    assert [hit for _, hit in split_match] == [True, True] or split_match[-1][1]


def test_wrapping_loses_no_text():
    text = "Intro\n\n" + "alpha beta graduate " * 40 + "\n\tindented degree"
    assert " ".join(p for p, _ in highlight.wrap(text, 30)).split() == text.split()


def screens_for(text, keys, rows=12):
    item = Item(add(1), text, store.Labels(store.data_root() / "labels.json"))
    feed, screens = iter(keys), []
    Labeler([item], keys=lambda: next(feed), write=screens.append, size=lambda: (80, rows)).run()
    return screens


def body(screen):
    parts = screen.split("-" * 79 + "\n")
    return parts[1].rstrip("\n").split("\n")


def filler(n, tag):
    return "\n".join(f"{tag} line {i}" for i in range(n))


def test_tab_jumps_to_each_highlight_and_wraps_round():
    text = "\n".join([filler(20, "a"), "Needs a degree.", filler(20, "b"), "Apply by May.",
                      filler(20, "c"), "No visa sponsorship.", "the end"])
    screens = screens_for(text, [TAB, TAB, TAB, TAB, "q"])
    tops = [body(s)[0] for s in screens[:5]]
    assert "degree" in tops[1] and "Apply by" in tops[2]
    assert any("visa" in line for line in body(screens[3]))  # at the end of the posting
    assert "degree" in tops[4]
    assert f"{MARK}Needs a degree.{UNMARK}" in screens[1]


def test_the_whole_posting_stays_reachable_and_uses_one_style():
    text = "\n".join([filler(5, "a"), "Needs a degree.", "Remote.", filler(30, "b")])
    screens = screens_for(text, [TAB] + ["j"] * 60 + ["q"])
    seen = {line.replace(MARK, "").replace(UNMARK, "") for s in screens[:-1] for line in body(s)}
    assert set(text.split("\n")) <= seen
    styles = {part.split("m")[0] for s in screens for part in s.split("\x1b[")[1:] if part.startswith("48;")}
    assert styles == {"48;5;239;97"}


def test_tab_without_highlights_does_nothing_and_is_not_typed():
    screens = screens_for(filler(30, "a"), [TAB, "y", TAB, "\r", "s", "o", TAB, "k", "\r", "q"])
    assert body(screens[0])[0] == body(screens[1])[0]
    saved = next(iter(store.Labels(store.data_root() / "labels.json").all().values()))
    assert saved["reason"] == "ok"


def test_split_works_with_150_labels_while_others_are_unlabeled():
    ids = [add(n) for n in range(200)]
    labels = store.Labels(store.data_root() / "labels.json")
    for n, pid in enumerate(ids[:150]):
        labels.save(pid, label(("strong", "maybe", "no")[n % 3], "no" if n % 3 == 2 else "yes"))
    counts = split.make_split()
    assert counts == {"tune": 60, "check": 20, "locked": 70, "unused": 0}
    assert len(labels.all()) == 80  # locked labels moved out; the other 50 stay unlabeled
    assert set(ids[150:]) <= set(store.stored_ids())
