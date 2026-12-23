"""Keeps AI assistants out of this repository's contributor list.

`commit-msg FILE` strips their attribution lines from a new message.
`pre-push` (stdin from git) refuses to push a commit that names one as author,
committer or co-author.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ATTRIBUTION = re.compile(
    r"^(\s*co-authored-by:.*(@anthropic\.com|\bclaude\s*<|\bclaude (code|sonnet|opus|haiku|fable)\b)"
    r"|\W*generated with \[?claude code|\s*claude-session:).*$",
    re.IGNORECASE,
)
IDENTITY = re.compile(r"@anthropic\.com|^claude($| (code|sonnet|opus|haiku|fable)\b)", re.IGNORECASE)
NO_COMMIT = "0" * 40


def strip(message: str) -> str:
    kept = [line for line in message.splitlines() if not ATTRIBUTION.match(line)]
    return "\n".join(kept).rstrip() + "\n"


def offending(revisions: list[str]) -> list[str]:
    """Commits in a `git log` revision range that would credit an assistant."""
    log = subprocess.run(
        ["git", "log", "-z", "--format=%h%x01%an%x01%ae%x01%cn%x01%ce%x01%B", *revisions],
        check=True, capture_output=True,
    ).stdout.decode("utf-8", errors="replace")
    bad = []
    for record in filter(None, log.split("\0")):
        sha, *identity, body = record.split("\x01", 5)
        if any(IDENTITY.search(v) for v in identity) or any(ATTRIBUTION.match(x) for x in body.splitlines()):
            bad.append(sha)
    return bad


def pre_push(remote: str, lines: list[str]) -> int:
    bad: list[str] = []
    for line in lines:
        parts = line.split()
        if len(parts) != 4 or parts[1] == NO_COMMIT:
            continue  # nothing to push, or deleting a branch
        local, remote_sha = parts[1], parts[3]
        known = remote_sha != NO_COMMIT and subprocess.run(
            ["git", "cat-file", "-e", remote_sha], capture_output=True
        ).returncode == 0
        bad += offending([f"{remote_sha}..{local}"] if known else [local, "--not", f"--remotes={remote}"])
    if bad:
        print(f"pre-push check FAILED: AI attribution in {', '.join(sorted(set(bad)))}", file=sys.stderr)
        return 1
    return 0


def main(argv: list[str]) -> int:
    if argv[0] == "commit-msg":
        path = Path(argv[1])
        path.write_bytes(strip(path.read_text(encoding="utf-8", errors="replace")).encode("utf-8"))
        return 0
    return pre_push(argv[1] if len(argv) > 1 else "origin", sys.stdin.read().splitlines())


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
