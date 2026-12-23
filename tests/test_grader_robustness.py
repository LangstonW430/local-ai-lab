"""Graders take whatever a model printed: they never raise and never hang."""

import json
import time

import pytest

from lab.core.context import strip_thinking
from lab.core.types import ErrorType
from lab.grading import internships, study

STUDY = {"question": "Which bird leads?", "answer": "Amber Heron", "variants": [], "type": "text",
         "document": "handbook.md", "page": 3}
JUDGE = {"eligible": "yes", "deadline": "2027-01-15", "fit": "strong"}
BIG = "9" * 5000
HOSTILE = [
    '{"answer": %s, "document": "handbook.md", "page": 3}' % BIG,
    '{"answer": "x", "document": "handbook.md", "page": %s}' % BIG,
    '{"eligible": "yes", "deadline": %s, "fit": "strong", "reason": "r"}' % BIG,
    '{"eligible": "yes", "deadline": "not stated", "fit": "strong", "reason": %s}' % BIG,
    "{" * 200_000,
    '{"a":' * 40_000,
    "[" * 200_000,
    '{"a": ' + "[" * 90_000,
    "<think>" * 30_000,
    "x" * 5_000_000,
    "1" * 200_000,
]


@pytest.mark.parametrize("output", HOSTILE, ids=range(len(HOSTILE)))
@pytest.mark.parametrize("grade,gold", [(study.grade, STUDY), (internships.grade, JUDGE)], ids=["study", "internships"])
def test_hostile_output_is_a_quick_format_error(grade, gold, output):
    started = time.monotonic()
    result = grade(gold, output)
    assert time.monotonic() - started < 3
    assert not result.passed and result.error_type == ErrorType.FORMAT_ERROR
    json.dumps(result.details).encode("utf-8")


@pytest.mark.parametrize("grade,gold,output", [
    (study.grade, STUDY, '{"answer": "\\ud800", "document": "\\udfff", "page": 3}'),
    (internships.grade, JUDGE, '{"eligible": "yes", "deadline": "not stated", "fit": "no", "reason": "\\ud800"}'),
])
def test_unpaired_surrogates_can_be_stored(grade, gold, output):
    json.dumps(grade(gold, output).details, ensure_ascii=False).encode("utf-8")


def test_long_thinking_before_a_good_answer_is_fine():
    good = json.dumps({"answer": "Amber Heron", "document": "handbook.md", "page": 3})
    assert study.grade(STUDY, "<think>" + "hmm { " * 50_000 + "</think>\n" + good).passed


@pytest.mark.parametrize("text,kept", [
    ("a<think>b</think>c<think>d</think>e", "ace"), ("x</think>y", "y"), ("<think>open", "<think>open"),
    ("<think>a<think>b</think>c", "c"), ("</think><think>a</think>z", "z"),
])
def test_strip_thinking(text, kept):
    assert strip_thinking(text) == kept
