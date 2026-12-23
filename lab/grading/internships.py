"""Grading for benchmark A. Pure functions: gold + model output in, GradeResult out.

Cost of a wrong answer (score = 1 - cost; pass means cost 0, all three fields right):

  eligible   gold yes, said no .30 | gold no, said yes .20 | anything with "unclear" .10
  deadline   wrong .10
  fit        gold strong: said maybe .50, said no .60
             gold maybe:  said strong .15, said no .30
             gold no:     said maybe .15, said strong .25
  A missed strong match (gold fit strong, and said fit maybe/no, or said eligible "no"
  when the gold is not "no") costs at least .50 in total. The cost is capped at 1.

So, other fields equal, missing a strong match always costs more than passing along a
weak one (.25 at most). `reason` is never graded.
"""

from __future__ import annotations

import json
import re
from datetime import date
from typing import Any

from lab.core.context import strip_thinking
from lab.core.types import ErrorType, GradeResult
from lab.grading.limits import MAX_ANSWER_CHARS, MAX_BAD_BRACES, MAX_OUTPUT_CHARS, encodable

ELIGIBLE = ("yes", "no", "unclear")
FIT = ("strong", "maybe", "no")
NOT_STATED = "not stated"
KEYS = ("eligible", "deadline", "fit", "reason")

DEADLINE_COST = 0.10
MISSED_STRONG_FLOOR = 0.50
FIT_COST = {
    ("strong", "maybe"): 0.50,
    ("strong", "no"): 0.60,
    ("maybe", "strong"): 0.15,
    ("maybe", "no"): 0.30,
    ("no", "maybe"): 0.15,
    ("no", "strong"): 0.25,
}

_NO_DATE = {
    "not stated", "not_stated", "not-stated", "notstated", "none", "n/a", "na", "unknown",
    "not specified", "not given", "not listed", "not mentioned", "rolling",
    "no deadline", "no deadline stated", "",
}
_MONTHS = {
    name: number
    for number, names in enumerate(
        ("jan january", "feb february", "mar march", "apr april", "may", "jun june", "jul july",
         "aug august", "sep sept september", "oct october", "nov november", "dec december"), 1)
    for name in names.split()
}


_WEEKDAY = re.compile(r"^(?:(?:mon|tues|wednes|thurs|fri|satur|sun)day|mon|tues?|wed|thu(?:rs?)?|fri|sat|sun)\b\.?,? *")
# A time of day after the date: it needs a colon, am/pm, "noon" or "midnight".
_TIME = re.compile(
    r",? *(?:at |@ *|by |- )?(?:\d{1,2}:\d{2}(?::\d{2})?(?: *[ap]\.?m\.?)?|\d{1,2} *[ap]\.?m\.?|noon|midnight)"
    r"(?: *\(?(?:[ecmp][sd]?t|utc|gmt|(?:eastern|central|mountain|pacific)(?: standard| daylight)?(?: time)?)\)?)?$"
)


def _make_date(year: int | None, month: int, day: int) -> str | None:
    if year is None:  # the rubric's rule: September 2026 to August 2027
        year = 2026 if month >= 9 else 2027
    try:
        return date(year, month, day).isoformat()
    except ValueError:
        return None


def normalize_deadline(value: Any) -> str | None:
    """"YYYY-MM-DD", "not stated", or None if it is neither."""
    if value is None:
        return NOT_STATED
    if not isinstance(value, str):
        return None
    text = re.sub(r"\*\*|__|`", "", value.lower())  # markdown emphasis
    text = " ".join(text.split()).strip(" *_\"'").rstrip(".")
    if text in _NO_DATE:
        return NOT_STATED
    text = _WEEKDAY.sub("", text)
    if m := re.fullmatch(r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})(?:[t ]\d{2}:\d{2}.*)?", text):
        return _make_date(int(m[1]), int(m[2]), int(m[3]))
    if m := re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", text):  # US order
        return _make_date(int(m[3]), int(m[1]), int(m[2]))
    text = _TIME.sub("", text)
    text = re.sub(r"(\d)(st|nd|rd|th)\b", r"\1", text).replace(",", " ").replace(".", " ")
    text = " ".join(text.split())
    if m := re.fullmatch(r"([a-z]+) (\d{1,2})(?: (\d{4}))?", text):
        month, day, year = m[1], m[2], m[3]
    elif m := re.fullmatch(r"(\d{1,2}) ([a-z]+)(?: (\d{4}))?", text):
        day, month, year = m[1], m[2], m[3]
    else:
        return None
    if month not in _MONTHS:
        return None
    return _make_date(int(year) if year else None, _MONTHS[month], int(day))


def _json_objects(text: str) -> list[dict]:
    """Top-level JSON objects found anywhere in the text; none if it is mostly stray braces."""
    decoder, found, position, bad = json.JSONDecoder(), [], 0, 0
    while (start := text.find("{", position)) >= 0:
        try:
            value, end = decoder.raw_decode(text, start)
        except (ValueError, RecursionError):
            position, bad = start + 1, bad + 1
            if bad > MAX_BAD_BRACES:
                return []
            continue
        if isinstance(value, dict):
            found.append(value)
        position = end
    return found


def parse_answer(answer: str | None) -> tuple[dict[str, str] | None, str]:
    """(normalized answer, "") or (None, what is wrong with it)."""
    if not answer or not answer.strip():
        return None, "empty answer"
    if len(answer) > MAX_OUTPUT_CHARS or len(text := strip_thinking(answer)) > MAX_ANSWER_CHARS:
        return None, "output too long"
    complete = [o for o in _json_objects(text) if all(k in o for k in KEYS)]
    if not complete:
        return None, "no JSON object with all of: " + ", ".join(KEYS)
    parsed = []
    for obj in complete:
        eligible, fit, reason = obj["eligible"], obj["fit"], obj["reason"]
        if not isinstance(eligible, str) or eligible.strip().lower() not in ELIGIBLE:
            return None, "invalid value for eligible"
        if not isinstance(fit, str) or fit.strip().lower() not in FIT:
            return None, "invalid value for fit"
        deadline = normalize_deadline(obj["deadline"])
        if deadline is None:
            return None, "invalid value for deadline"
        if not isinstance(reason, str):
            return None, "reason must be a string"
        parsed.append({"eligible": eligible.strip().lower(), "deadline": deadline,
                       "fit": fit.strip().lower(), "reason": encodable(reason)})
    if len({(p["eligible"], p["deadline"], p["fit"]) for p in parsed}) > 1:
        return None, "several different answers"
    return parsed[-1], ""


def compare(gold: dict[str, Any], said: dict[str, str]) -> dict[str, Any]:
    gold_deadline = normalize_deadline(gold["deadline"])
    correct = {
        "eligible": said["eligible"] == gold["eligible"],
        "deadline": said["deadline"] == gold_deadline,
        "fit": said["fit"] == gold["fit"],
    }
    cost = 0.0
    if not correct["eligible"]:
        pair = (gold["eligible"], said["eligible"])
        cost += {("yes", "no"): 0.30, ("no", "yes"): 0.20}.get(pair, 0.10)
    if not correct["deadline"]:
        cost += DEADLINE_COST
    cost += FIT_COST.get((gold["fit"], said["fit"]), 0.0)
    missed_strong = gold["fit"] == "strong" and (
        said["fit"] != "strong" or (said["eligible"] == "no" and gold["eligible"] != "no")
    )
    if missed_strong:
        cost = max(cost, MISSED_STRONG_FLOOR)
    cost = round(min(cost, 1.0), 4)
    if missed_strong:
        outcome = "missed_strong"
    elif gold["fit"] == "no" and said["fit"] != "no":
        outcome = "passed_weak"
    else:
        outcome = "correct" if cost == 0 else "other_error"
    return {"cost": cost, "outcome": outcome, "correct": correct,
            "gold": {"eligible": gold["eligible"], "deadline": gold_deadline, "fit": gold["fit"]}}


def grade(gold: dict[str, Any], answer: str | None) -> GradeResult:
    said, problem = parse_answer(answer)
    if said is None:
        return GradeResult(False, 0.0, ErrorType.FORMAT_ERROR, details={"problem": problem})
    result = compare(gold, said)
    passed = result["cost"] == 0
    return GradeResult(
        passed=passed,
        score=round(1.0 - result["cost"], 4),
        error_type=None if passed else ErrorType.WRONG_ANSWER,
        review_flag=not passed and gold["eligible"] == "unclear",
        details={**result, "said": {k: said[k] for k in ("eligible", "deadline", "fit")},
                 "reason": said["reason"][:500]},
    )
