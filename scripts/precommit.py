"""Refuse commits and pushes that would leak private data. Installed with:

    git config core.hooksPath .githooks

With no argument it checks STAGED content (the index, not the working tree). Also:
`--all` checks every tracked file, `--history` every commit (each path of each blob,
and the messages), `commit-msg FILE` a new message, and `pre-push REMOTE` (stdin from
git) everything in the pushed range.

The private-text check compares runs of words, so rewrapping, quoting, JSON escaping
and UTF-16 do not hide a copy. It is a guard against accidents: paraphrase,
translation, base64 or other encodings, text inside images, fewer than a handful of
words in a row, and anything placed under samples/ all get through.
"""

from __future__ import annotations

import html
import json
import math
import os
import re
import subprocess
import sys
import tomllib
import unicodedata
from pathlib import Path
from typing import Any, Iterator

ROOT = Path(__file__).resolve().parents[1]

FORBIDDEN_PATHS = [
    (r"(^|/)\.env($|\.(?!example$))", ".env file"),
    (r"\.(db|sqlite|sqlite3)(-wal|-shm|-journal)?$|\.db\.bak$", "database"),
    (r"^(data|locked|notes|transcripts)/", "private data folder"),
    (r"(^|/)locked/", "locked folder"),
    (r"(^|/)transcripts/", "transcript"),
    (r"(^|/)lab\.toml($|\.)", "local settings"),
    (r"(^|/)settings\.local\.json$", "local Claude Code settings"),
    (r"\.jsonl$", "data file (may hold posting text or transcripts)"),
    (r"\.log$", "log file"),
    (r"\.zip$", "archive"),
    (r"\.(pdf|docx|pptx)$", "document (notes are private)"),
    (r"\.(pem|key|pfx|p12)$", "key file"),
    (r"\.gguf$", "model file"),
]

SECRET_PATTERNS = [
    (rb"-----BEGIN [A-Z ]*PRIVATE KEY-----", "private key"),
    (rb"sk-ant-[A-Za-z0-9_\-]{20,}", "Anthropic API key"),
    (rb"\bsk-(?:proj|svcacct|admin)-[A-Za-z0-9_\-]{20,}|\bsk-[A-Za-z0-9]{32,}", "API key"),
    (rb"\bghp_[A-Za-z0-9]{30,}|\bgithub_pat_[A-Za-z0-9_]{40,}", "GitHub token"),
    (rb"\bAKIA[0-9A-Z]{16}\b", "AWS access key"),
]

ARCHIVE_MAGIC = re.compile(
    rb"PK\x03\x04|PK\x05\x06|\x1f\x8b|7z\xbc\xaf\x27\x1c|Rar!\x1a\x07|BZh[1-9]1AY&SY|\xfd7zXZ\x00"
    rb"|\x28\xb5\x2f\xfd|SQLite format 3\x00|%PDF-"
)
IMAGE_MAGIC = {
    ".png": rb"\x89PNG\r\n\x1a\n", ".jpg": rb"\xff\xd8\xff", ".jpeg": rb"\xff\xd8\xff",
    ".gif": rb"GIF8[79]a", ".webp": rb"RIFF....WEBP", ".ico": rb"\x00\x00\x01\x00",
}

# Folders whose text must never appear in a commit, with the shortest code line that counts.
PRIVATE_TEXT = [("locked", 30), ("data/internships", 80), ("data/study", 80)]
BOILERPLATE_NAMES = {"package.json", "tsconfig.json", "setup.ts"}
CODE_SUFFIXES = {".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".css", ".html", ".py"}

# Prose is matched as runs of this many words.
RUN = 8
# A whole value shorter than RUN counts only if it is long enough to be distinctive:
# (words, words containing a letter, characters). Dates and one-word answers never are.
VALUE = (4, 3, 20)
NAMED = (3, 3, 12)  # category and title in a task.toml; job titles are too common for this
LINE = (5, 4, 25)
# JSON keys whose values are identifiers, stamps or common place names.
SKIP_KEYS = {"id", "sha256", "location", "collected_at", "labeled_at"}


def git(*args: str, stdin: bytes | None = None) -> bytes:
    return subprocess.run(
        ["git", "-C", str(ROOT), *args], check=True, capture_output=True, input=stdin
    ).stdout


# ---------------------------------------------------------------- text


def decode(data: bytes) -> str | None:
    """The text of a file, or None if it is not text."""
    if data.startswith((b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff")):
        encoding = "utf-32"
    elif data.startswith((b"\xff\xfe", b"\xfe\xff")):
        encoding = "utf-16"
    elif b"\0" in data:  # UTF-16 without a byte order mark: every other byte is zero
        half = len(data) // 2
        if data[1::2].count(0) > 0.6 * half:
            encoding = "utf-16-le"
        elif data[::2].count(0) > 0.6 * half:
            encoding = "utf-16-be"
        else:
            return None
    else:
        encoding = "utf-8-sig"
    text = data.decode(encoding, errors="replace")
    controls = sum(c < " " and c not in "\t\n\r\f\x1b" for c in text)
    return None if "\0" in text or controls > 0.1 * len(text) else text


def words(text: str) -> list[str]:
    """What is compared: no case, punctuation, quoting, wrapping or escaping."""
    text = re.sub(r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m[1], 16)), text)
    text = html.unescape(re.sub(r"\\[nrt]", " ", text))
    text = "".join(c for c in unicodedata.normalize("NFKC", text) if unicodedata.category(c) != "Cf")
    return re.findall(r"[^\W_]+", text.casefold())


def grams(tokens: list[str], length: int) -> Iterator[str]:
    for start in range(len(tokens) - length + 1):
        yield " ".join(tokens[start:start + length])


def code_lines(text: str, minimum: int) -> set[str]:
    lines = (" ".join(re.sub(r"^[ \t]*(?:>[ \t]*)+", "", line).split()) for line in text.splitlines())
    return {line for line in lines if len(line) >= minimum}


def strings(value: Any, key: str = "") -> Iterator[tuple[str, str]]:
    """(key, string) for every string value in parsed JSON or TOML."""
    if isinstance(value, str):
        yield key, value
    elif isinstance(value, dict):
        for name, item in value.items():
            yield from strings(item, str(name))
    elif isinstance(value, list):
        for item in value:
            yield from strings(item, key)


def parse(suffix: str, text: str) -> list[tuple[str, str]] | None:
    """String values of a structured file, or None to treat it as prose."""
    try:
        if suffix == ".json":
            return list(strings(json.loads(text)))
        if suffix == ".toml":
            return list(strings(tomllib.loads(text)))
    except (ValueError, RecursionError):
        return None
    if suffix != ".jsonl":
        return None
    found = []
    for line in text.splitlines():
        try:
            found += strings(json.loads(line))
        except (ValueError, RecursionError):
            found.append(("", line))  # a half-written line still holds text
    return found


class Prints:
    """What private files look like. Each entry remembers only its top folder."""

    def __init__(self) -> None:
        self.runs: dict[str, str] = {}
        self.code: list[tuple[str, set[str], int]] = []
        self.files = 0
        self.folders_found = 0
        self._lengths: tuple[int, set[int]] = (-1, set())

    def lengths(self) -> set[int]:
        # Cached: this runs for every file checked, over tens of thousands of keys.
        if self._lengths[0] != len(self.runs):
            self._lengths = (len(self.runs), {key.count(" ") + 1 for key in self.runs})
        return self._lengths[1]

    def add(self, text: str, source: str, floor: tuple[int, int, int]) -> None:
        tokens = words(text)
        if len(tokens) >= RUN:
            for run in grams(tokens, RUN):
                self.runs[run] = source
            return
        minimum, lettered, characters = floor
        joined = " ".join(tokens)
        if (len(tokens) >= minimum and len(joined) >= characters
                and sum(any(c.isalpha() for c in t) for t in tokens) >= lettered):
            self.runs[joined] = source

    def add_file(self, path: Path, text: str, folder: str, minimum: int) -> None:
        source = folder.split("/")[0]
        suffix = path.suffix.lower()
        self.files += 1
        if suffix in CODE_SUFFIXES:
            # Code shares idioms with public tasks, so most of a private code file has
            # to match, and a file with few long lines is too generic to identify.
            lines = code_lines(text, minimum)
            if len(lines) >= 5:
                self.code.append((source, lines, max(5, math.ceil(0.6 * len(lines)))))
            return
        values = parse(suffix, text)
        if values is None:
            self.add(text, source, (RUN, 0, 0))  # runs that cross line breaks
            for line in text.splitlines():
                self.add(line, source, LINE)
            return
        for key, value in values:
            if key not in SKIP_KEYS:
                named = suffix == ".toml" and key in ("category", "title")
                self.add(value, source, NAMED if named else VALUE)

    def drop_public(self, text: str) -> None:
        for value in [text, *(v for _, v in parse(".json", text) or [])]:
            tokens = words(value)
            for length in self.lengths():
                for run in grams(tokens, length):
                    self.runs.pop(run, None)

    def find(self, text: str) -> str | None:
        """The private folder this text was copied from, if any."""
        tokens = words(text)
        for length in self.lengths():
            for run in grams(tokens, length):
                if run in self.runs:
                    return self.runs[run]
        if self.code:
            staged = code_lines(text, 30)
            for source, lines, needed in self.code:
                if len(staged & lines) >= needed:
                    return source
        return None


def private_roots() -> list[Path]:
    """This checkout, the main checkout (a worktree has no private folders) and LAB_ROOT."""
    roots = [ROOT]
    try:
        common = Path(git("rev-parse", "--git-common-dir").decode().strip())
        common = (ROOT / common).resolve()
        if common.name == ".git":
            roots.append(common.parent)
    except (OSError, subprocess.CalledProcessError):
        pass  # not a git checkout: the other roots still count
    if os.environ.get("LAB_ROOT"):
        roots.append(Path(os.environ["LAB_ROOT"]))
    return list(dict.fromkeys(r.resolve() for r in roots))


def private_fingerprints() -> Prints:
    prints = Prints()
    for root in private_roots():
        for folder, minimum in PRIVATE_TEXT:
            base = root / folder
            if not base.is_dir():
                continue
            prints.folders_found += 1
            for path in base.rglob("*"):
                if not path.is_file() or path.name in BOILERPLATE_NAMES | {"access.log"}:
                    continue
                if "node_modules" in path.parts:
                    continue
                data = path.read_bytes()
                text = None if ARCHIVE_MAGIC.match(data) else decode(data)
                if text is not None:
                    prints.add_file(path, text, folder, minimum)
    # samples/ is public by design and gets copied into data/ on import.
    for path in (ROOT / "samples").rglob("*"):
        text = decode(path.read_bytes()) if path.is_file() else None
        if text is not None:
            prints.drop_public(text)
    return prints


# ---------------------------------------------------------------- checks


def check_content(label: str, data: bytes, prints: Prints, *, private: bool = True) -> list[str]:
    text = decode(data)
    haystack = data if text is None else data + b"\n" + text.encode("utf-8", errors="replace")
    problems = [f"{label}: looks like a {why}" for p, why in SECRET_PATTERNS if re.search(p, haystack)]
    source = prints.find(text) if private and text is not None else None
    if source:
        # Name the folder only: the file name itself can describe a locked task.
        problems.append(f"{label}: contains text from private folder {source}/")
    return problems


def check(path: str, data: bytes, prints: Prints) -> list[str]:
    problems = [f"{path}: {why}" for pattern, why in FORBIDDEN_PATHS if re.search(pattern, path, re.I)]
    public = path.startswith("samples/")
    image = IMAGE_MAGIC.get(Path(path).suffix.lower())
    if ARCHIVE_MAGIC.match(data) or data[257:262] == b"ustar":
        problems.append(f"{path}: archive or packed document, whose contents cannot be checked")
    elif image and re.match(image, data, re.DOTALL):
        return problems + check_content(path, data, prints, private=False)
    elif decode(data) is None:
        problems.append(f"{path}: unknown binary file, whose contents cannot be checked")
    if not public and prints.find(path):
        problems.append(f"{path}: file name contains text from a private folder")
    return problems + check_content(path, data, prints, private=not public)


# ---------------------------------------------------------------- what to check


def blobs(entries: list[tuple[str, str]]) -> Iterator[tuple[str, bytes]]:
    """(path, content) for (path, blob id), through one git process."""
    if not entries:
        return
    out = git("cat-file", "--batch", stdin="".join(f"{sha}\n" for _, sha in entries).encode())
    offset = 0
    for path, _ in entries:
        end = out.index(b"\n", offset)
        size = int(out[offset:end].split()[2])
        yield path, out[end + 1:end + 1 + size]
        offset = end + size + 2


def introduced(revisions: list[str]) -> list[tuple[str, str]]:
    """Every (path, blob id) that any commit in the range adds or changes."""
    tokens = git("log", "--root", "-m", "--raw", "--no-abbrev", "--no-renames", "-z", "--format=",
                 *revisions, "--").split(b"\0")
    found: dict[tuple[str, str], None] = {}
    for index, token in enumerate(tokens):
        token = token.lstrip(b"\n")
        if token.startswith(b":"):
            _, mode, _, sha, _ = token.split()
            if sha.strip(b"0") and mode != b"160000":
                found[tokens[index + 1].decode("utf-8", errors="replace"), sha.decode()] = None
    return list(found)


def messages(revisions: list[str]) -> list[tuple[str, bytes]]:
    records = git("log", "-z", "--format=%h%x01%B", *revisions, "--").split(b"\0")
    return [(f"message of commit {sha.decode()}", body)
            for sha, _, body in (r.partition(b"\x01") for r in records if r)]


def staged() -> list[tuple[str, str]]:
    changed = set(git("diff", "--cached", "--name-only", "--diff-filter=ACMRT", "--no-renames", "-z")
                  .decode("utf-8", errors="replace").split("\0"))
    return [entry for entry in tracked() if entry[0] in changed]


def tracked() -> list[tuple[str, str]]:
    found = []
    for record in git("ls-files", "-s", "-z").decode("utf-8", errors="replace").split("\0"):
        if record:
            meta, path = record.split("\t", 1)
            mode, sha, _ = meta.split()
            if mode != "160000":
                found.append((path, sha))
    return found


def pushed(remote: str, lines: list[str]) -> tuple[list[tuple[str, str]], list[tuple[str, bytes]]]:
    files: dict[tuple[str, str], None] = {}
    texts: list[tuple[str, bytes]] = []
    for line in lines:
        parts = line.split()
        if len(parts) != 4 or not parts[1].strip("0"):
            continue  # nothing to push, or deleting a branch
        local, remote_sha = parts[1], parts[3]
        kind = git("cat-file", "-t", local).strip()
        while kind == b"tag":
            tag = git("cat-file", "tag", local)
            texts.append(("tag message", tag.partition(b"\n\n")[2]))
            local = tag.split()[1].decode()
            kind = git("cat-file", "-t", local).strip()
        if kind == b"blob":
            files[parts[2], local] = None
            continue
        if kind == b"tree":
            for record in git("ls-tree", "-r", "-z", local).decode("utf-8", errors="replace").split("\0"):
                if record:
                    meta, path = record.split("\t", 1)
                    files[path, meta.split()[2]] = None
            continue
        known = remote_sha.strip("0") and subprocess.run(
            ["git", "-C", str(ROOT), "cat-file", "-e", remote_sha], capture_output=True
        ).returncode == 0
        revisions = [f"{remote_sha}..{local}"] if known else [local, "--not", f"--remotes={remote}"]
        files.update(dict.fromkeys(introduced(revisions)))
        texts += messages(revisions)
    return list(files), texts


def main(argv: list[str]) -> int:
    mode = argv[0] if argv else "--staged"
    if mode not in ("--staged", "--all", "--history", "commit-msg", "pre-push"):
        print(f"unknown mode {mode!r}", file=sys.stderr)
        return 2
    prints = private_fingerprints()
    if not prints.folders_found:
        print("note: no private folders found, so private text was NOT compared "
              f"(looked in {', '.join(str(r) for r in private_roots())})", file=sys.stderr)
    entries: list[tuple[str, str]] = []
    texts: list[tuple[str, bytes]] = []
    if mode == "--staged":
        entries = staged()
    elif mode == "--all":
        entries = tracked()
    elif mode == "--history":
        entries = introduced(["--all"])
        texts = messages(["--all"])
        tags = git("for-each-ref", "--format=%(contents)%00", "refs/tags").split(b"\0")
        texts += [("tag message", t) for t in tags if t.strip()]
    elif mode == "commit-msg":
        message = Path(argv[1]).read_bytes()
        # Everything below git's scissors line is the diff, which is not committed.
        texts = [("commit message", re.split(rb"(?m)^. -{24} >8 -{24}", message)[0])]
    else:
        entries, texts = pushed(argv[1] if len(argv) > 1 else "origin", sys.stdin.read().splitlines())
    problems: list[str] = []
    for path, data in blobs(entries):
        problems += check(path, data, prints)
    for label, data in texts:
        problems += check_content(label, data, prints)
    if problems:
        print("private data check FAILED:", file=sys.stderr)
        for problem in sorted(set(problems)):
            print(f"  {problem}", file=sys.stderr)
        return 1
    if mode.startswith("--") and mode != "--staged":
        print(f"checked {len(entries)} files and {len(texts)} messages against "
              f"{prints.files} private files: clean")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
