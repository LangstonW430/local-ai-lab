"""Paths and local settings. LAB_ROOT redirects everything, which tests use."""

from __future__ import annotations

import os
import tomllib
from pathlib import Path
from typing import Any

_SOURCE_ROOT = Path(__file__).resolve().parents[2]


def repo_root() -> Path:
    """Where the tracked code, harnesses and public tasks live."""
    return _SOURCE_ROOT


def lab_root() -> Path:
    """Where private state lives (data/, locked/, lab.toml)."""
    return Path(os.environ.get("LAB_ROOT") or _SOURCE_ROOT)


def data_dir() -> Path:
    return lab_root() / "data"


def locked_dir() -> Path:
    return lab_root() / "locked"


def db_path() -> Path:
    return data_dir() / "lab.db"


def transcript_path(split: str, batch: str, name: str) -> Path:
    return data_dir() / "transcripts" / split / batch / f"{name}.jsonl"


def work_root() -> Path:
    """Temporary task copies. Always outside the repo."""
    override = os.environ.get("LAB_WORK")
    if override:
        return Path(override)
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".cache")
    return Path(base) / "local-ai-lab" / "work"


DEFAULTS: dict[str, Any] = {
    "lmstudio": {"url": "http://localhost:1234"},
    "llamacpp": {"url": "http://localhost:8080"},
    "anthropic": {"enabled": False},
    "student": {
        "description": "CS undergraduate at an example university, graduating May 2030, in-person classes."
    },
}


def load_settings() -> dict[str, Any]:
    """DEFAULTS overlaid with the gitignored lab.toml, one table deep."""
    settings = {key: dict(value) for key, value in DEFAULTS.items()}
    path = lab_root() / "lab.toml"
    if path.is_file():
        for key, value in tomllib.loads(path.read_text(encoding="utf-8")).items():
            if isinstance(value, dict):
                settings.setdefault(key, {}).update(value)
            else:
                settings[key] = value
    return settings
