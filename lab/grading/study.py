"""Pure grading for benchmark B (study questions). No file or database access.

The answer and the citation (document + page) are graded SEPARATELY.
score = 0.5 * answer_correct + 0.5 * citation_correct; a pass needs both.
The rules are described in docs/study.md. When unsure, the answer does not pass and
is flagged for the owner (review_flag).
"""

from __future__ import annotations

import difflib
import hashlib
import json
import math
import re
import unicodedata
from typing import Any, Mapping

from lab.core.context import strip_thinking
from lab.core.types import ErrorType, GradeResult
from lab.grading.limits import MAX_ANSWER_CHARS, MAX_BAD_BRACES, MAX_OUTPUT_CHARS, encodable

ANSWER_TYPES = ("text", "number", "yesno")

_NEGATIONS = frozenset("not no never none neither nor cannot without nobody nothing".split())
_ALTERNATIVES = frozenset("or either neither".split())
# Words that may surround a correct answer without changing its meaning.
_FILLER = frozenset("the a an it is its are was answer called named they".split())
_NUMBER_WORDS = {
    word: str(value)
    for value, word in enumerate(
        "zero one two three four five six seven eight nine ten eleven twelve thirteen "
        "fourteen fifteen sixteen seventeen eighteen nineteen twenty".split()
    )
}
_NUMBER = re.compile(r"(?<![\w.])[-+]?(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\.\d+)")


# "s^2" or "s\u207b\u00b9" after a unit: the exponent is part of the unit, not a second number.
_UNIT_EXPONENT = re.compile(
    r"(?<![A-Za-z])((?:[kcm\u00b5n]?(?:mol|min|sec|Hz|Pa|ft|in|yd|mi|hr|[msghKNJWVA]))|(?:met(?:er|re)|second|foot|feet)s?)"
    r"(?:\s*(?:\^|\*\*)\s*[({]?\s*[-\u2212]?[1-4]\s*[)}]?|\u207b?[\u00b9\u00b2\u00b3\u2074])(?![\d.])"
)


def _without_unit_exponents(given: str) -> str:
    """"9.8 m/s^2" -> "9.8 m/s". Only after a number, so a bare "s^2" is left alone."""
    first = re.search(r"\d", given)
    if not first:
        return given
    return given[:first.end()] + _UNIT_EXPONENT.sub(r"\1", given[first.end():])


def normalize(text: str) -> str:
    """Case, spacing and punctuation folded away. Signs, decimals, + # % < > = stay."""
    text = unicodedata.normalize("NFKC", str(text)).casefold()
    text = text.replace("\u2019", "'").replace("\u2212", "-")
    text = re.sub(r"\bcan't\b", "cannot", text)
    text = re.sub(r"n't\b", " not", text)
    text = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", text)
    text = re.sub(r"(?<!\d)\.|\.(?!\d)", " ", text)
    text = re.sub(r"(?<=\w)-|-(?![\d.])", " ", text)
    text = re.sub(r"[^\w+#%<>=.\-]", " ", text)
    words = text.split()
    while len(words) > 1 and words[0] in ("a", "an", "the"):
        words = words[1:]
    return " ".join(words)


# Characters that change what a short technical answer means, so must not be folded away:
# operators, "!x", a call such as O(n), and a minus between one-letter operands.
_SYMBOLIC = re.compile(r"[\^~|&=<>\\{}\[\]/+*]|!(?=[\w=(])|(?<!\w)\w\(|(?<!\w)\w\s*-\s*\w(?!\w)")
# Marks that reverse or qualify an otherwise matching answer ("!x", "~17", "x^2").
_QUALIFIERS = re.compile(r"[~^]|!(?=[\w=(])")
_LOOKALIKES = str.maketrans({"\u2212": "-", "\u00d7": "*", "\u2019": "'", "\u2192": "->"})
_SPELLED = {"\u2260": "!=", "\u2264": "<=", "\u2265": ">="}
_WRAPPERS = ("**", "__", "`", '"', "'", "*", "$")


def strict(text: str) -> str:
    """Case and spacing folded away; every operator kept."""
    text = str(text).translate(_LOOKALIKES)
    for sign, spelled in _SPELLED.items():
        text = text.replace(sign, spelled)
    # NFKC would turn a superscript two into a plain 2.
    text = re.sub(r"[\u00b2\u00b3\u00b9\u2070\u2074-\u2079]+",
                  lambda m: "^" + unicodedata.normalize("NFKC", m[0]), text)
    text = unicodedata.normalize("NFKC", text).casefold().strip().rstrip(".").strip()
    for wrapper in _WRAPPERS:  # markdown and quoting around the whole answer
        if len(text) > 2 * len(wrapper) and text.startswith(wrapper) and text.endswith(wrapper):
            text = text[len(wrapper):-len(wrapper)].strip()
    return " ".join(text.split())


def _is_symbolic(candidate: str, answer_type: str) -> bool:
    text = strict(candidate)
    if answer_type == "number":  # "100 km/h" and "+5" are ordinary numbers
        text = re.sub(r"(?<=\d)\s*[a-z]+/[a-z]+(?!\w)|(?<![\w)])\+(?=\d)", " ", text)
    return bool(_SYMBOLIC.search(text))


def normalized_for_ruling(gold: Mapping[str, Any], given: str) -> str:
    """The form an owner ruling is stored under. It keeps operators where they matter."""
    candidates = [gold["answer"], *gold.get("variants", [])]
    if _QUALIFIERS.search(given) or any(_is_symbolic(c, gold["type"]) for c in candidates):
        return strict(given)
    return normalize(given)


def _grade_symbolic(given: str, candidates: list[str]) -> Verdict:
    golds = {"".join(strict(c).split()) for c in candidates} - {""}
    words = strict(given).split()
    while words:
        if "".join(words) in golds:
            return True, False, "exact match"
        if words[0] not in _FILLER:
            break
        words = words[1:]  # "the answer is n^2"
    loose = f" {normalize(given)} "
    near = any(normalize(c) and f" {normalize(c)} " in loose for c in candidates)
    return False, near, "operators differ" if near else "no match"


def numbers_in(text: str) -> list[float]:
    return [float(match.replace(",", "")) for match in _NUMBER.findall(text.replace("\u2212", "-"))]


def question_fingerprint(question: str, answer: str, variants: list[str], answer_type: str) -> str:
    """Identifies a question for owner rulings. Independent of the document corpus."""
    blob = json.dumps([question, answer, sorted(variants), answer_type], ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def ruling_key(fingerprint: str, normalized_answer: str) -> str:
    return f"{fingerprint}\t{normalized_answer}"


# ---------------------------------------------------------------- parsing


def _no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    keys = [key for key, _ in pairs]
    if len(keys) != len(set(keys)):
        raise _Duplicate()
    return dict(pairs)


class _Duplicate(Exception):
    pass


def parse_output(output: str | None) -> tuple[dict[str, Any] | None, str]:
    """The single JSON object in the output as {answer, document, page}, or (None, why)."""
    if len(output or "") > MAX_OUTPUT_CHARS:
        return None, "output too long"
    text = strip_thinking(output or "")
    if len(text) > MAX_ANSWER_CHARS:
        return None, "output too long"
    decoder = json.JSONDecoder(object_pairs_hook=_no_duplicates)
    found: list[dict[str, Any]] = []
    position, bad = text.find("{"), 0
    try:
        while position != -1:
            try:
                value, end = decoder.raw_decode(text, position)
            except json.JSONDecodeError:
                end, bad = position + 1, bad + 1
                if bad > MAX_BAD_BRACES:
                    return None, "too many unmatched braces"
            else:
                found.append(value)
            position = text.find("{", end)
    except _Duplicate:
        return None, "duplicate key"
    except RecursionError:
        return None, "nested too deeply"
    except ValueError:  # an integer with more digits than Python will convert
        return None, "number too large"
    if len(found) != 1:
        return None, "no JSON object" if not found else "more than one JSON object"
    data = found[0]
    if not {"answer", "document", "page"} <= data.keys():
        return None, "missing answer, document or page"
    answer, document, page = data["answer"], data["document"], data["page"]
    if not isinstance(answer, (str, int, float, bool)):
        return None, "answer must be a single value"
    if not isinstance(document, str):
        return None, "document must be a string"
    if isinstance(page, str) and re.fullmatch(r"\s*\d{1,6}\s*", page):
        page = int(page)
    if isinstance(page, float) and page.is_integer():
        page = int(page)
    if not isinstance(page, int) or isinstance(page, bool) or abs(page) >= 10**9:
        return None, "page must be one whole number"
    if isinstance(answer, bool):
        answer = "yes" if answer else "no"
    return {"answer": encodable(str(answer)), "document": encodable(document), "page": page}, ""


# ---------------------------------------------------------------- answer grading

Verdict = tuple[bool, bool, str]  # correct, needs review, reason


def _grade_yesno(given: str, candidates: list[str]) -> Verdict:
    words = normalize(given).split()
    truth = {"yes": "yes", "true": "yes", "no": "no", "false": "no"}
    gold = truth[normalize(candidates[0])]
    if len(words) == 1 and words[0] in truth:
        return truth[words[0]] == gold, False, "yes/no"
    if words and words[0] in truth:
        said = {truth[w] for w in words if w in truth}
        if truth[words[0]] == gold and len(said) == 1:
            return False, True, "right yes/no followed by more text"
        return False, False, "wrong or contradictory yes/no"
    return False, bool(words), "not a yes/no answer"


def _grade_number(given: str, candidates: list[str], question: str, tolerance: float) -> Verdict:
    words = normalize(_without_unit_exponents(given)).split()
    text = " ".join(_NUMBER_WORDS.get(w, w) for w in words)
    values = set(numbers_in(text))
    gold = [numbers_in(c)[0] for c in candidates if numbers_in(c)]

    def matches(value: float) -> bool:
        return any(math.isclose(value, g, rel_tol=1e-9, abs_tol=max(tolerance, 1e-9)) for g in gold)

    if len(values) != 1:
        return False, False, "no number" if not values else "more than one number"
    if not matches(values.pop()):
        return False, False, "wrong number"
    # Units are fine when the question or an accepted answer uses the same word.
    known = set(normalize(question).split()) | _FILLER | {"st", "nd", "rd", "th"}
    for candidate in candidates:
        known |= set(normalize(candidate).split())
    known |= {w + "s" for w in known} | {w[:-1] for w in known if w.endswith("s")}
    rest = re.sub(r"[\d.+\-]+", " ", _NUMBER.sub(" ", text)).split()
    if any(w in _NEGATIONS or w in _ALTERNATIVES for w in rest):
        return False, True, "right number with negation or alternative"
    if len(rest) > 4 or any(w not in known for w in rest):
        return False, True, "right number with unexpected words"
    return True, False, "number"


def _grade_text(given: str, candidates: list[str]) -> Verdict:
    answer = normalize(given)
    golds = [normalize(c) for c in candidates if normalize(c)]
    if not answer:
        return False, False, "empty answer"
    if answer in golds:
        return True, False, "exact match"
    words = answer.split()
    near = False
    for gold in golds:
        gold_words = gold.split()
        extra_marks = (set(words) - set(gold_words)) & (_NEGATIONS | _ALTERNATIVES)
        if f" {gold} " in f" {answer} ":
            if extra_marks & _ALTERNATIVES:
                return False, False, "offers alternatives"
            if extra_marks:
                return False, True, "accepted answer with a negation"
            extra = f" {answer} ".replace(f" {gold} ", " ", 1).split()
            if len(extra) <= 4 and all(w in _FILLER for w in extra):
                return True, False, "match with filler words"
            return False, True, "accepted answer plus extra text"
        if extra_marks or set(numbers_in(answer)) != set(numbers_in(gold)):
            continue
        content = set(gold_words) - _FILLER
        if (
            difflib.SequenceMatcher(None, answer, gold).ratio() >= 0.75
            or f" {answer} " in f" {gold} "
            or (content and len(content & set(words)) * 2 >= len(content))
        ):
            near = True
    return False, near, "near miss" if near else "no match"


def grade_answer(gold: Mapping[str, Any], given: str) -> Verdict:
    candidates = [gold["answer"], *gold.get("variants", [])]
    if len(given) > 2000:
        return False, False, "answer too long"
    if gold["type"] == "yesno":
        return _grade_yesno(given, candidates)
    if any(_is_symbolic(c, gold["type"]) for c in candidates):
        return _grade_symbolic(given, candidates)
    correct, review, reason = _grade_plain(gold, candidates, given)
    added = set(_QUALIFIERS.findall(given)) - {m for c in candidates for m in _QUALIFIERS.findall(c)}
    if correct and added:
        return False, True, "accepted answer with an added operator"
    return correct, review, reason


def _grade_plain(gold: Mapping[str, Any], candidates: list[str], given: str) -> Verdict:
    if gold["type"] == "number":
        # A listed variant can also match word for word ("a dozen").
        if normalize(given) in {normalize(c) for c in candidates}:
            return True, False, "exact match"
        return _grade_number(given, candidates, gold.get("question", ""), float(gold.get("tolerance") or 0))
    return _grade_text(given, candidates)


def _document_matches(given: str, expected: str) -> bool:
    def fold(name: str) -> str:
        name = unicodedata.normalize("NFKC", name).strip().casefold()
        return re.sub(r"\.(pdf|md|txt)$", "", name)

    return fold(given) == fold(expected)


def grade(
    gold: Mapping[str, Any], output: str | None, rulings: Mapping[str, bool] | None = None
) -> GradeResult:
    """gold: question, answer, variants, type, tolerance, document, page."""
    parsed, why = parse_output(output)
    if parsed is None:
        return GradeResult(False, 0.0, ErrorType.FORMAT_ERROR, details={"reason": why})
    fingerprint = question_fingerprint(
        gold.get("question", ""), gold["answer"], list(gold.get("variants", [])), gold["type"]
    )
    normalized = normalized_for_ruling(gold, parsed["answer"])
    correct, review, reason = grade_answer(gold, parsed["answer"])
    ruled = (rulings or {}).get(ruling_key(fingerprint, normalized))
    if ruled is not None:
        correct, review, reason = ruled, False, "owner ruling"
    cited = _document_matches(parsed["document"], gold["document"]) and parsed["page"] == gold["page"]
    passed = correct and cited
    return GradeResult(
        passed=passed,
        score=0.5 * correct + 0.5 * cited,
        error_type=None if passed else ErrorType.WRONG_ANSWER,
        review_flag=review,
        details={
            "answer_correct": correct,
            "citation_correct": cited,
            "reason": reason,
            "given_answer": parsed["answer"][:2000],
            "given_document": parsed["document"][:200],
            "given_page": parsed["page"],
            "normalized_answer": normalized[:2000],
            "question_fp": fingerprint,
        },
    )


def apply_ruling(details: Mapping[str, Any], rulings: Mapping[str, bool]) -> tuple[bool, float] | None:
    """Re-grade a stored run after the owner ruled on it. (passed, score), or None."""
    key = ruling_key(details.get("question_fp", ""), details.get("normalized_answer", ""))
    if key not in rulings:
        return None
    correct, cited = rulings[key], bool(details.get("citation_correct"))
    return correct and cited, 0.5 * correct + 0.5 * cited
