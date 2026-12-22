"""Refuse commits that would leak private data. Installed with:

    git config core.hooksPath .githooks

Checks STAGED content (the index, not the working tree). Also: `--all` checks
every tracked file, and `--history` checks every blob in every commit.
"""

from __future__ import annotations

import math
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

FORBIDDEN_PATHS = [
    (r"(^|/)\.env($|\.(?!example$))", ".env file"),
    (r"\.(db|db-wal|db-shm|sqlite|sqlite3)$", "database"),
    (r"^(data|locked|notes|transcripts)/", "private data folder"),
    (r"(^|/)transcripts/", "transcript"),
    (r"(^|/)lab\.toml$", "local settings"),
    (r"(^|/)settings\.local\.json$", "local Claude Code settings"),
    (r"\.(pdf|docx|pptx)$", "document (notes are private)"),
    (r"\.(pem|key|pfx|p12)$", "key file"),
    (r"\.gguf$", "model file"),
]

SECRET_PATTERNS = [
    (rb"-----BEGIN [A-Z ]*PRIVATE KEY-----", "private key"),
    (rb"sk-ant-[A-Za-z0-9_\-]{20,}", "Anthropic API key"),
    (rb"\bsk-(?:proj-)?[A-Za-z0-9]{32,}", "API key"),
    (rb"\bghp_[A-Za-z0-9]{30,}|\bgithub_pat_[A-Za-z0-9_]{40,}", "GitHub token"),
    (rb"\bAKIA[0-9A-Z]{16}\b", "AWS access key"),
]

# Folders whose text must never appear in a commit, with the shortest line that counts.
PRIVATE_TEXT = [("locked", 30), ("data/internships", 80), ("data/study", 80)]
BOILERPLATE_NAMES = {"package.json", "tsconfig.json", "setup.ts"}


def git(*args: str) -> bytes:
    return subprocess.run(["git", "-C", str(ROOT), *args], check=True, capture_output=True).stdout


def _lines(data: bytes, minimum: int) -> set[str]:
    text = data.decode("utf-8", errors="ignore")
    return {line.strip() for line in text.splitlines() if len(line.strip()) >= minimum}


def private_fingerprints() -> list[tuple[str, set[str], int]]:
    """(private file, its long lines, how many matches mean a leak)."""
    lab_root = Path(os.environ.get("LAB_ROOT") or ROOT)
    found = []
    for folder, minimum in PRIVATE_TEXT:
        base = lab_root / folder
        if not base.is_dir():
            continue
        for path in base.rglob("*"):
            if not path.is_file() or path.name in BOILERPLATE_NAMES | {"access.log"}:
                continue
            if path.suffix.lower() in {".db", ".pdf", ".zip"} or "node_modules" in path.parts:
                continue
            lines = _lines(path.read_bytes(), minimum)
            # Code shares idioms with public tasks, so most of a private code file
            # has to match. Prose (reports, questions, postings) needs one line.
            is_code = path.suffix.lower() in {".ts", ".tsx", ".js", ".css"}
            needed = max(5, math.ceil(0.6 * len(lines))) if is_code else 1
            # A code file with only a few long lines is too generic to identify.
            if lines and not (is_code and len(lines) < 5):
                found.append((path.relative_to(lab_root).as_posix(), lines, min(needed, len(lines))))
    return found


def check(path: str, data: bytes, fingerprints: list[tuple[str, set[str], int]]) -> list[str]:
    problems = [f"{path}: {why}" for pattern, why in FORBIDDEN_PATHS if re.search(pattern, path, re.I)]
    problems += [f"{path}: looks like a {why}" for pattern, why in SECRET_PATTERNS if re.search(pattern, data)]
    # samples/ is public by design and gets copied into data/ on import.
    if not path.startswith("samples/"):
        staged = _lines(data, 30)
        for source, lines, needed in fingerprints:
            if len(staged & lines) >= needed:
                # Name the folder only: the file name itself can describe a locked task.
                problems.append(f"{path}: contains text from private folder {source.split('/')[0]}/")
                break
    return problems


def targets(mode: str) -> list[tuple[str, bytes]]:
    if mode == "--history":
        out = []
        for line in git("rev-list", "--all", "--objects").decode().splitlines():
            sha, _, path = line.partition(" ")
            if path and git("cat-file", "-t", sha).strip() == b"blob":
                out.append((path, git("cat-file", "blob", sha)))
        return out
    if mode == "--all":
        names = git("ls-files", "-z")
    else:
        names = git("diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z")
    return [(n, git("cat-file", "blob", f":{n}")) for n in names.decode().split("\0") if n]


def main(argv: list[str]) -> int:
    mode = argv[0] if argv else "--staged"
    fingerprints = private_fingerprints()
    problems: list[str] = []
    checked = targets(mode)
    for path, data in checked:
        problems += check(path, data, fingerprints)
    if problems:
        print("pre-commit check FAILED:", file=sys.stderr)
        for problem in sorted(set(problems)):
            print(f"  {problem}", file=sys.stderr)
        return 1
    if mode != "--staged":
        print(f"checked {len(checked)} files: clean")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
