"""Where benchmark A keeps its private files, and how it reads and writes them.

Everything here lives under the gitignored data/ and locked/ folders.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from pathlib import Path
from typing import Any

from lab.core.config import data_dir, locked_dir

ID_PATTERN = re.compile(r"p_[0-9a-f]{12}")

# ANSI/OSC sequences, other control characters, and invisible or direction-changing
# characters that could make a screen show something other than what is stored.
_ESCAPES = re.compile(
    r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)?|\x1b\[[0-?]*[ -/]*[@-~]|\x1b.?"
)
_CONTROLS = re.compile(
    "[\x00-\x08\x0b-\x1f\x7f-\x9f\u00ad\u200b-\u200f\u2028-\u202e\u2060-\u206f\ufeff\ud800-\udfff]"
)


def sanitize(text: str) -> str:
    """Make untrusted text safe to store and to print. Keeps newlines and tabs."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return _CONTROLS.sub("", _ESCAPES.sub("", text))


def data_root() -> Path:
    return data_dir() / "internships"


def locked_root() -> Path:
    return locked_dir() / "internships"


def posting_id(source: str, company: str, job_id: str) -> str:
    """Neutral: a hash, so it says nothing about the posting and is safe in paths."""
    return "p_" + hashlib.sha256(f"{source}\0{company}\0{job_id}".encode()).hexdigest()[:12]


def posting_path(pid: str, root: Path | None = None) -> Path:
    if not ID_PATTERN.fullmatch(pid):
        raise ValueError(f"bad posting id {pid!r}")
    return (root or data_root()) / "postings" / f"{pid}.txt"


def manifest_path() -> Path:
    return data_root() / "manifest.jsonl"


def load_manifest() -> dict[str, dict[str, Any]]:
    path = manifest_path()
    if not path.is_file():
        return {}
    entries: dict[str, dict[str, Any]] = {}
    for line in path.read_text(encoding="utf-8").split("\n"):
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue  # a half-written last line after a crash
        entries.setdefault(entry["id"], entry)
    return entries


def add_posting(entry: dict[str, Any], text: str) -> bool:
    """Store a posting once. Never changes an existing one. True if it was added."""
    pid = entry["id"]
    if pid in load_manifest():
        return False
    body = text.encode("utf-8")
    path = posting_path(pid)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("xb") as f:
            f.write(body)
    except FileExistsError:
        body = path.read_bytes()  # orphan from an interrupted run: keep it as it is
    line = json.dumps({**entry, "sha256": hashlib.sha256(body).hexdigest()}, ensure_ascii=False)
    manifest = manifest_path()
    torn = manifest.is_file() and not manifest.read_bytes().endswith(b"\n") and manifest.stat().st_size > 0
    with manifest.open("ab") as f:
        f.write((("\n" if torn else "") + line + "\n").encode("utf-8"))
    return True


def read_posting(pid: str, root: Path | None = None, manifest: dict | None = None) -> str:
    """The stored text, checked against the manifest hash."""
    body = posting_path(pid, root).read_bytes()
    entry = (load_manifest() if manifest is None else manifest).get(pid)
    if entry is None:
        raise ValueError(f"posting {pid} is not in the manifest")
    if hashlib.sha256(body).hexdigest() != entry["sha256"]:
        raise ValueError(f"posting {pid} changed since it was collected (hash mismatch)")
    return body.decode("utf-8")


def stored_ids(root: Path | None = None) -> list[str]:
    folder = (root or data_root()) / "postings"
    if not folder.is_dir():
        return []
    return sorted(p.stem for p in folder.glob("*.txt") if ID_PATTERN.fullmatch(p.stem))


def read_json(path: Path, default: Any) -> Any:
    if not path.is_file():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value: Any) -> None:
    """Atomic: a crash leaves either the old file or the new one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    with temp.open("w", encoding="utf-8", newline="\n") as f:
        json.dump(value, f, ensure_ascii=False, indent=1)
        f.flush()
        os.fsync(f.fileno())
    for attempt in range(20):
        try:
            os.replace(temp, path)
            return
        except PermissionError:  # antivirus or indexer briefly holding the file
            if attempt == 19:
                raise
            time.sleep(0.05)


class Labels:
    """A labels file: {posting id: {eligible, deadline, fit, reason, seq, labeled_at}}."""

    def __init__(self, path: Path):
        self.path = path

    def all(self) -> dict[str, dict[str, Any]]:
        return read_json(self.path, {})

    def save(self, pid: str, label: dict[str, Any]) -> None:
        labels = self.all()
        seq = 1 + max((v.get("seq", 0) for v in labels.values()), default=0)
        labels[pid] = {**label, "seq": seq, "labeled_at": time.strftime("%Y-%m-%dT%H:%M:%S")}
        write_json(self.path, labels)

    def remove(self, pid: str) -> None:
        labels = self.all()
        if labels.pop(pid, None) is not None:
            write_json(self.path, labels)
