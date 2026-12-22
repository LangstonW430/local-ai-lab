"""Reading task folders (format: docs/bugfix-tasks.md)."""

from __future__ import annotations

import hashlib
import json
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

from lab.core.config import locked_dir, repo_root
from lab.core.types import SPLITS
from lab.tools.fsutil import read_tree

DIFFICULTIES = ("easy", "medium", "hard")
ID_PREFIX = {"tune": "t", "check": "c", "locked": "l"}
_SKIP = ("node_modules", "__pycache__", ".DS_Store", "Thumbs.db", "desktop.ini")


class TaskError(ValueError):
    """A task folder is broken. Messages never quote file content."""


@dataclass(frozen=True)
class TaskData:
    id: str
    split: str
    difficulty: str
    category: str  # never shown to a model
    visible_tests: int
    hidden_tests: int
    directory: Path
    report: str
    project: dict[str, bytes]
    hidden: dict[str, bytes]
    reference: dict[str, bytes]  # relative to reference/, i.e. "src/..."
    fingerprint: str


def task_root(split: str) -> Path:
    if split not in SPLITS:
        raise ValueError(f"unknown split {split!r}")
    if split == "locked":
        return locked_dir() / "bugfix"
    return repo_root() / "benchmarks" / "bugfix" / "tasks"


def task_dirs(split: str, root: Path | None = None) -> list[Path]:
    """Folders of one split, by id prefix, without opening any other split's files."""
    root = root or task_root(split)
    if not root.is_dir():
        return []
    pattern = re.compile(rf"{ID_PREFIX[split]}\d\d")
    return sorted(p for p in root.iterdir() if p.is_dir() and pattern.fullmatch(p.name))


def load_task(directory: Path, split: str) -> TaskData:
    name = directory.name
    try:
        files, links = read_tree(directory, skip=_SKIP)
        if links:
            raise TaskError(f"task {name}: links are not allowed")
        meta = tomllib.loads(files["task.toml"].decode("utf-8"))
        report = files["report.md"].decode("utf-8")
        counts = [meta["visible_tests"], meta["hidden_tests"]]
        category, difficulty = meta["category"], meta["difficulty"]
        task_id, declared = meta["id"], meta["split"]
    except KeyError as exc:
        raise TaskError(f"task {name}: missing {exc}") from None
    except (UnicodeDecodeError, tomllib.TOMLDecodeError, OSError):
        raise TaskError(f"task {name}: cannot read task.toml or report.md") from None
    if task_id != name or declared != split:
        raise TaskError(f"task {name}: id or split does not match the folder")
    if difficulty not in DIFFICULTIES:
        raise TaskError(f"task {name}: difficulty must be one of {', '.join(DIFFICULTIES)}")
    if not all(type(n) is int and n > 0 for n in counts):
        raise TaskError(f"task {name}: test counts must be positive integers")

    def under(prefix: str) -> dict[str, bytes]:
        return {k[len(prefix):]: v for k, v in files.items() if k.startswith(prefix)}

    digest = hashlib.sha256()
    for rel in sorted(files):
        digest.update(json.dumps([rel, len(files[rel])]).encode())
        digest.update(files[rel])
    return TaskData(
        id=name, split=split, difficulty=difficulty, category=str(category),
        visible_tests=counts[0], hidden_tests=counts[1], directory=directory, report=report,
        project=under("project/"), hidden=under("hidden/"), reference=under("reference/"),
        fingerprint=digest.hexdigest(),
    )
