"""THE permission check. Every tool call passes through check_call() and nothing
else decides which file may be touched."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from lab.tools import fsutil

MAX_PATH = 200
MAX_CONTENT = 100_000
MAX_QUERY = 200
MAX_SRC_FILES = 60
WRITE_SUFFIXES = (".ts", ".tsx")

_RESERVED = re.compile(r"(con|prn|aux|nul|conin\$|conout\$|clock\$|(com|lpt)[0-9¹²³])", re.I)
_SHORT_NAME = re.compile(r"~\d")

# tool -> {argument: (type, required)}
ARGUMENTS: dict[str, dict[str, tuple[type, bool]]] = {
    "list_files": {"path": (str, False)},
    "search": {"query": (str, True), "path": (str, False)},
    "read_file": {"path": (str, True), "start_line": (int, False), "end_line": (int, False)},
    "edit_file": {"path": (str, True), "old_text": (str, True), "new_text": (str, True)},
    "write_file": {"path": (str, True), "content": (str, True)},
    "run_typecheck": {},
    "run_tests": {},
}
WRITERS = ("edit_file", "write_file")


class Denied(Exception):
    """Outside what the tools are allowed to do."""


class BadCall(Exception):
    """Malformed arguments."""


@dataclass(frozen=True)
class Permit:
    args: dict[str, Any]
    path: Path | None  # resolved, inside the workspace
    relative: str  # "" for the workspace itself


def _check_text(name: str, value: str) -> None:
    limit = MAX_QUERY if name == "query" else MAX_PATH if name == "path" else MAX_CONTENT
    if len(value) > limit:
        raise BadCall(f"{name} is too long (limit {limit} characters)")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise BadCall(f"{name} is not valid Unicode text") from None
    if "\0" in value:
        raise BadCall(f"{name} contains a NUL character")


def _check_path(workspace: Path, text: str, writing: bool) -> tuple[Path, str]:
    if any(ord(c) < 32 for c in text) or any(c in text for c in '<>:"|?*'):
        # ':' covers drive letters, alternate data streams and device paths.
        raise Denied("path contains a forbidden character")
    if text.startswith(("/", "\\")):
        raise Denied("absolute and network paths are not allowed; use a path like src/app.ts")
    parts = [p for p in re.split(r"[\\/]+", text) if p not in ("", ".")]
    for part in parts:
        if part == "..":
            raise Denied("'..' is not allowed")
        if part != part.rstrip(". "):
            raise Denied("names may not end with a dot or space")
        if _RESERVED.fullmatch(part.split(".")[0].rstrip(" ")):
            raise Denied("reserved Windows device name")
        if _SHORT_NAME.search(part):
            raise Denied("short (8.3) file names are not allowed")
        if part.lower() == "node_modules":
            raise Denied("node_modules is off limits")

    root = os.path.realpath(workspace)
    current = root
    for index, part in enumerate(parts):
        # The on-disk spelling must match exactly, so case tricks cannot dodge rules.
        names = os.listdir(current) if os.path.isdir(current) else []
        if part not in names and any(n.casefold() == part.casefold() for n in names):
            raise Denied("path differs from an existing name only by letter case")
        current = os.path.join(current, part)
        if fsutil.is_link(current):
            raise Denied("links are not allowed")
        if index < len(parts) - 1 and os.path.isfile(current):
            raise BadCall("a file is used as a folder")
    real = os.path.realpath(current)
    if os.path.normcase(real) != os.path.normcase(current):
        raise Denied("path does not stay inside the project")
    if os.path.commonpath([root, real]) != root:
        raise Denied("path does not stay inside the project")

    relative = "/".join(parts)
    if writing:
        if len(parts) < 2 or parts[0] != "src":
            raise Denied("you may only change files under src/")
        if not parts[-1].endswith(WRITE_SUFFIXES):
            raise Denied("only .ts and .tsx files may be written")
        if os.path.isfile(real) and os.stat(real).st_nlink > 1:
            raise Denied("hard-linked files may not be written")
        if not os.path.exists(real):
            count = sum(len(files) for _, _, files in os.walk(os.path.join(root, "src")))
            if count >= MAX_SRC_FILES:
                raise Denied("too many files under src/")
    return Path(real), relative


def check_call(workspace: Path, name: str, arguments: Any) -> Permit:
    """Validate one tool call. Raises Denied or BadCall."""
    if name not in ARGUMENTS:
        raise Denied("unknown tool")
    if not isinstance(arguments, dict):
        raise BadCall("arguments must be a JSON object")
    spec = ARGUMENTS[name]
    unknown = [str(k)[:40] for k in arguments if k not in spec]
    if unknown:
        raise BadCall(f"unknown argument(s): {', '.join(unknown)}")
    clean: dict[str, Any] = {}
    for key, (kind, required) in spec.items():
        value = arguments.get(key)
        if value is None:
            if required:
                raise BadCall(f"missing argument: {key}")
            continue
        if type(value) is not kind:
            raise BadCall(f"{key} must be {'an integer' if kind is int else 'a string'}")
        if kind is str:
            _check_text(key, value)
        clean[key] = value
    path, relative = None, ""
    if "path" in spec:
        path, relative = _check_path(workspace, clean.get("path", ""), name in WRITERS)
    return Permit(clean, path, relative)
