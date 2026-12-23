import json

import pytest

from lab.core.types import ErrorType
from lab.grading.internships import grade, normalize_deadline

GOLD = {"eligible": "yes", "deadline": "2027-01-15", "fit": "strong"}


def answer(**changes) -> str:
    return json.dumps({"eligible": "yes", "deadline": "2027-01-15", "fit": "strong",
                       "reason": "because", **changes})


@pytest.mark.parametrize("text", [
    answer(),
    "```json\n" + answer() + "\n```",
    "Sure! Here is my judgment: " + answer(extra=1) + " Hope that helps.",
    "<think>{\"fit\": \"no\"} maybe?</think>\n" + answer(),
    "I considered it.</think>" + answer(eligible="Yes", fit=" STRONG "),
    answer(deadline="January 15th, 2027"),
    answer(deadline="1/15/2027"),
    answer(deadline="Jan 15"),
    answer() + "\n" + answer(),
])
def test_right_answers(text):
    result = grade(GOLD, text)
    assert result.passed and result.score == 1.0 and result.error_type is None


@pytest.mark.parametrize("changes", [
    {"eligible": "no"}, {"eligible": "unclear"}, {"fit": "maybe"}, {"fit": "no"},
    {"deadline": "2027-01-16"}, {"deadline": "not stated"},
])
def test_wrong_answers(changes):
    result = grade(GOLD, answer(**changes))
    assert not result.passed and result.error_type == ErrorType.WRONG_ANSWER
    assert 0 <= result.score < 1


@pytest.mark.parametrize("text", [
    None, "", "yes, strong", "{not json}", "[1, 2]",
    '{"eligible": "yes", "fit": "strong", "reason": "x"}',
    answer(eligible="maybe"), answer(eligible=True), answer(fit="great"), answer(fit=None),
    answer(deadline="soon"), answer(deadline="2027-02-30"), answer(deadline=20270115),
    answer(reason=None),
    answer() + answer(fit="no"),
    "{" * 5000,
    '{"eligible": ' + "[" * 100000,
])
def test_malformed_answers(text):
    result = grade(GOLD, text)
    assert result.error_type == ErrorType.FORMAT_ERROR and not result.passed and result.score == 0.0


def test_missing_a_strong_match_costs_more_than_passing_a_weak_one():
    weak_gold = {"eligible": "no", "deadline": "not stated", "fit": "no"}
    missed = [
        grade(GOLD, answer(fit="maybe")),
        grade(GOLD, answer(fit="no")),
        grade(GOLD, answer(eligible="no")),
        grade({**GOLD, "eligible": "unclear"}, answer(eligible="no")),
    ]
    passed_weak = [
        grade(weak_gold, answer(eligible="no", deadline="not stated", fit=fit))
        for fit in ("maybe", "strong")
    ]
    assert max(r.score for r in missed) < min(r.score for r in passed_weak)
    assert {r.details["outcome"] for r in missed} == {"missed_strong"}
    assert {r.details["outcome"] for r in passed_weak} == {"passed_weak"}


def test_review_flag_only_for_missed_ambiguous_items():
    gold = {"eligible": "unclear", "deadline": "not stated", "fit": "maybe"}
    assert grade(gold, answer(eligible="yes", deadline="not stated", fit="maybe")).review_flag
    assert not grade(gold, answer(eligible="unclear", deadline="not stated", fit="maybe")).review_flag


@pytest.mark.parametrize("value, expected", [
    ("Not Stated", "not stated"), (None, "not stated"), ("rolling", "not stated"),
    ("15 March 2027", "2027-03-15"), ("Sept. 3, 2026", "2026-09-03"),
    ("December 1", "2026-12-01"), ("2027-01-15T23:59:00Z", "2027-01-15"),
    ("next week", None), ("13/40/2027", None),
])
def test_deadline_formats(value, expected):
    assert normalize_deadline(value) == expected


@pytest.mark.parametrize("text", [
    "Friday, March 1, 2027", "**2027-03-01**", "March 1st at 11:59pm", "March 1, 2027 at 11:59 p.m. ET.",
    "1 March 2027 23:59 UTC",
])
def test_dressed_up_deadlines_are_read(text):
    assert normalize_deadline(text) == "2027-03-01"


@pytest.mark.parametrize("text", ["March 1 or 2", "March 1 - March 15", "Friday", "at 11:59pm", "March 1 at 5"])
def test_vague_deadlines_are_not_guessed(text):
    assert normalize_deadline(text) is None
