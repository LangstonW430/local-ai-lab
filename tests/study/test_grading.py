import json

import pytest

from lab.core.types import ErrorType
from lab.grading import study as g

TEXT = {"question": "Which bird leads the party?", "answer": "Amber Heron", "variants": ["gold heron"],
        "type": "text", "document": "handbook.md", "page": 3}
NUMBER = {"question": "How many walks are needed?", "answer": "17", "variants": [], "type": "number",
          "document": "handbook.md", "page": 3}
YESNO = {"question": "May a Keeper serve twice in a row?", "answer": "no", "variants": [], "type": "yesno",
         "document": "handbook.md", "page": 3}


def out(answer, document="handbook.md", page=3):
    return json.dumps({"answer": answer, "document": document, "page": page})


@pytest.mark.parametrize("gold,answer", [
    (TEXT, "Amber Heron"), (TEXT, "the amber heron."), (TEXT, "It is called the Amber Heron"),
    (TEXT, "Gold-Heron"), (NUMBER, "17"), (NUMBER, 17), (NUMBER, "17.0"), (NUMBER, "seventeen"),
    (NUMBER, "17 walks"), (YESNO, "No."), (YESNO, False),
])
def test_right_answers(gold, answer):
    result = g.grade(gold, out(answer))
    assert result.passed and result.score == 1.0 and not result.review_flag


@pytest.mark.parametrize("gold,answer", [
    (TEXT, "Blue Crane"), (TEXT, ""), (TEXT, "Amber Heron or Blue Crane"),
    (TEXT, "Amber Heron, Blue Crane, Red Kite"), (TEXT, "not the Amber Heron"),
    (TEXT, "It isn't the Amber Heron"), (TEXT, "the Heron"), (TEXT, "Amber Herron"),
    (NUMBER, "18"), (NUMBER, "-17"), (NUMBER, "1.7"), (NUMBER, "16 or 17"), (NUMBER, "15, 16, 17"),
    (NUMBER, "not 17"), (NUMBER, "10-17"), (NUMBER, "17 thousand"), (NUMBER, "many"),
    (YESNO, "yes"), (YESNO, "yes and no"), (YESNO, "no, yes"), (YESNO, "maybe"),
])
def test_wrong_stuffed_and_negated_answers_do_not_pass(gold, answer):
    result = g.grade(gold, out(answer))
    assert not result.passed and result.error_type == ErrorType.WRONG_ANSWER
    assert result.details["citation_correct"] and result.score == 0.5


def test_ambiguous_answers_are_flagged_and_clear_misses_are_not():
    for answer in ("Amber Heron of the eastern reeds", "Amber Herron", "Heron"):
        assert g.grade(TEXT, out(answer)).review_flag, answer
    for answer in ("Blue Crane", "Amber Heron or Blue Crane"):
        assert not g.grade(TEXT, out(answer)).review_flag, answer


def test_symbols_and_tolerance():
    gold = {**TEXT, "answer": "C++", "variants": []}
    assert not g.grade(gold, out("C")).passed and not g.grade(gold, out("C#")).passed
    close = {**NUMBER, "answer": "3.14", "tolerance": 0.01}
    assert g.grade(close, out("3.149")).passed and not g.grade(close, out("3.2")).passed


@pytest.mark.parametrize("answer,given", [
    ("!=", "=="), ("!=", "="), ("a/b", "a b"), ("a/b", "a*b"), ("a/b", "b/a"), ("n^2", "n 2"), ("n^2", "n*2"),
    ("n^2", "n2"), ("~0", "0"), ("~0", "-0"), ("a-b", "a b"), ("x && y", "x || y"), ("!x", "x"), ("x", "!x"),
    ("i++", "i"), ("O(n)", "O n"), ("a < b", "a > b"), ("->", "."),
])
@pytest.mark.parametrize("kind", ["text", "number"])
def test_operators_are_not_stripped(kind, answer, given):
    gold = {**TEXT, "answer": answer, "variants": [], "type": kind}
    assert not g.grade(gold, out(given)).details["answer_correct"]


@pytest.mark.parametrize("answer,given", [
    ("!=", "!="), ("!=", "`!=`"), ("!=", "\u2260"), ("a/b", "A / B"), ("n^2", "n ^ 2"), ("n^2", "n\u00b2"),
    ("n^2", "The answer is n^2."), ("~0", "~0"), ("a-b", "a - b"), ("O(n)", "**O(n)**"), ("C++", "it is C++"),
])
def test_symbolic_answers_still_pass(answer, given):
    assert g.grade({**TEXT, "answer": answer, "variants": []}, out(given)).passed


def test_a_ruling_on_one_operator_does_not_cover_another():
    gold = {**TEXT, "answer": "!=", "variants": []}
    first = g.grade(gold, out("=="))
    rulings = {g.ruling_key(first.details["question_fp"], first.details["normalized_answer"]): True}
    assert not g.grade(gold, out("=")).passed


def test_citation_is_graded_separately():
    for output in (out("Amber Heron", page=4), out("Amber Heron", document="other.md")):
        result = g.grade(TEXT, output)
        assert result.details["answer_correct"] and not result.details["citation_correct"]
        assert not result.passed and result.score == 0.5
    assert g.grade(TEXT, out("Amber Heron", document="Handbook", page="3")).passed


@pytest.mark.parametrize("wrapped", [
    "```json\n{}\n```", "Here you go:\n{}\nHope that helps.", "<think>maybe {{\"a\":1}}</think>{}", "hmm</think>\n{}",
])
def test_wrapping_is_tolerated(wrapped):
    assert g.grade(TEXT, wrapped.replace("{}", out("Amber Heron"))).passed


@pytest.mark.parametrize("output", [
    None, "", "Amber Heron, page 3", "{bad json", "[1]", '{"answer":"x","document":"d"}',
    out(["a", "b"]), out("x", page=[3, 4]), out("x", page="three"), out("x", page=True),
    out("x") + out("Amber Heron"),
    '{"answer":"x","answer":"Amber Heron","document":"handbook.md","page":3}',
    "{" * 5000,
])
def test_malformed_output_is_format_error(output):
    result = g.grade(TEXT, output)
    assert result.error_type == ErrorType.FORMAT_ERROR and not result.passed


def test_owner_ruling_overrides():
    first = g.grade(TEXT, out("Amber Herron"))
    key = g.ruling_key(first.details["question_fp"], first.details["normalized_answer"])
    second = g.grade(TEXT, out("amber herron!"), {key: True})
    assert second.passed and not second.review_flag
    assert g.apply_ruling(first.details, {key: True}) == (True, 1.0)
    assert g.apply_ruling(first.details, {}) is None


@pytest.mark.parametrize("given", ["9.8 m/s^2", "9.8 m s^-2", "9.8 m/s^{2}", "9.8 m/s\u00b2"])
def test_a_unit_exponent_is_not_a_second_number(given):
    gold = {"type": "number", "answer": "9.8", "question": "How fast does it speed up?"}
    assert g.grade_answer(gold, given)[:2] == (False, True)


@pytest.mark.parametrize("given", ["9.8^2", "s^2", "3 m/s^2"])
def test_other_exponents_do_not_make_a_number_answer_right(given):
    gold = {"type": "number", "answer": "9.8", "question": "How fast does it speed up?"}
    assert not g.grade_answer(gold, given)[0]
