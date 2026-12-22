"""Where study data lives, and safe reading, writing and display of it.

data/study/           documents/<sha>.json, library.json, questions.json, rulings.json
locked/study/         questions.json, rulings.json (only after `study split`)
"""

from __future__ import annotations

import json
import os
import re
import unicodedata
from pathlib import Path
from typing import Any

from lab.core.config import data_dir, locked_dir, repo_root


def study_dir() -> Path:
    return data_dir() / "study"


def locked_study_dir() -> Path:
    return locked_dir() / "study"


def sample_dir() -> Path:
    return repo_root() / "samples" / "study"


def read_json(path: Path, default: Any) -> Any:
    if not path.is_file():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value: Any) -> None:
    """Atomic, so an interrupted save never leaves half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(temporary, path)


def questions_path(locked: bool = False) -> Path:
    return (locked_study_dir() if locked else study_dir()) / "questions.json"


def load_questions(locked: bool = False) -> list[dict[str, Any]]:
    """locked=True callers must have passed require_access first."""
    return read_json(questions_path(locked), [])


def save_questions(questions: list[dict[str, Any]], locked: bool = False) -> None:
    write_json(questions_path(locked), questions)


def rulings_path(locked: bool = False) -> Path:
    return (locked_study_dir() if locked else study_dir()) / "rulings.json"


def load_rulings(locked: bool = False) -> dict[str, bool]:
    return read_json(rulings_path(locked), {})


def split_marker() -> Path:
    return study_dir() / "split.json"


def is_split() -> bool:
    return split_marker().is_file()


_ESCAPES = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)?|.)")


def clean(text: Any) -> str:
    """Untrusted text made safe to print: no escape sequences, controls or bidi marks."""
    text = _ESCAPES.sub("", str(text)).replace("\r\n", "\n")
    return "".join(c for c in text if c in "\n\t" or unicodedata.category(c) not in ("Cc", "Cf", "Cs"))


def one_line(text: Any) -> str:
    return " ".join(clean(text).split())
