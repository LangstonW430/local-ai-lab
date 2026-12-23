"""Bounds on model output, shared by the graders that look for JSON in it.

A grader must never raise or hang, whatever a model prints. An answer that breaks a
bound is graded as a format error.
"""

MAX_OUTPUT_CHARS = 2_000_000  # everything the model printed, thinking included
MAX_ANSWER_CHARS = 100_000  # what is left once thinking is removed
MAX_BAD_BRACES = 1_000  # "{" that do not start a JSON value


def encodable(text: str) -> str:
    """Model text made safe to store: an unpaired surrogate cannot be written as UTF-8."""
    return text.encode("utf-8", errors="replace").decode("utf-8")
