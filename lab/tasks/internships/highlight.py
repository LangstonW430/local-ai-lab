"""Which parts of a posting the labeling tool draws attention to.

Only topics are matched, never answers: a line is highlighted the same way whether what
it says helps or hurts the student. Nothing is hidden and nothing here reaches a model.
"""

from __future__ import annotations

import re
import textwrap

_ANY_CASE = (
    # graduation dates and class year
    r"graduat", r"\bclass of\b", r"\bfresh(man|men)\b", r"\bsophomores?\b", r"\brising (junior|senior)",
    r"\b(junior|senior) (year|standing|student|status)", r"\b(juniors|seniors)\b",
    r"\b(first|second|third|fourth|final|penultimate)[- ]year\b",
    # degree level
    r"\bbachelor", r"\bmaster[’']?s\b", r"\bmasters?\b(?= (degree|student|program|or|and|in)\b)",
    r"\bph\.?\s?d\b", r"\bdoctora", r"\bdegree\b", r"\bundergrad", r"\bpostgrad", r"\bmba\b",
    r"\bpursuing\b", r"\benroll?(ed|ment)\b",
    # deadlines
    r"\bdeadline", r"\bapply (by|before)\b", r"\bapplications? (close|clos|due|deadline|open|will|are)",
    r"\bclosing date\b", r"\blast day to apply\b", r"\brolling\b",
    # location and time of work
    r"^location:", r"\blocat(ed|ion|ions)\b", r"\brelocat", r"\bon-?site\b", r"\bhybrid\b", r"\bremote",
    r"\bin[- ]person\b", r"\bin[- ](the[- ])?office\b",
    # work authorization
    r"authori[sz](ed|ation) to (work|be employed)", r"\bwork(ing)? authori[sz]", r"\bsponsor",
    r"\bvisas?\b", r"\bcitizen", r"\bright to work\b", r"\bwork permit\b", r"\bclearance\b",
    r"\bu\.?s\.? persons?\b", r"\bpermanent residen", r"\bexport control", r"\bitar\b",
    # years of experience
    r"\b(\d+|one|two|three|four|five|six|seven|eight|ten)\+?( ?(-|–|to) ?\d+)?\+?[- ]years?\b",
    r"\byears?[’']? (of )?[\w ,/-]{0,30}experience",
)
_PATTERNS = (
    re.compile("|".join(f"(?:{p})" for p in _ANY_CASE), re.I),
    # Degree abbreviations, only in capitals: "ms" and "ba" are words or parts of speech.
    re.compile(r"\b(B\.?S\.?c?|M\.?S\.?c?|B\.A\.|BA/BS|BS/MS)(?![\w.])"),
)


def wrap(text: str, width: int) -> list[tuple[str, bool]]:
    """The whole text as screen lines, each with whether to highlight it. A match that
    runs over a line break marks both screen lines."""
    screen: list[tuple[str, bool]] = []
    for line in text.split("\n"):
        line = line.expandtabs()
        spans = [m.span() for p in _PATTERNS for m in p.finditer(line)]
        at = 0
        for part in textwrap.wrap(line, width) or [""]:
            start = max(line.find(part, at), at)
            at = start + len(part)
            screen.append((part, any(a < at and b > start for a, b in spans)))
    return screen
