"""Split visibility, enforced in one place.

tune   - everything visible.
check  - only the pass rate. No per-task results, details, transcripts or timings.
locked - needs an explicit flag, and every use is logged.
"""

from __future__ import annotations

import getpass
from datetime import datetime, timezone

from lab.core.config import locked_dir
from lab.core.types import SPLITS


class LockedSplitError(PermissionError):
    pass


def require_access(split: str, *, allow_locked: bool, action: str, note: str = "") -> None:
    """Call before reading or running anything in a split."""
    if split not in SPLITS:
        raise ValueError(f"unknown split {split!r}")
    if split != "locked":
        return
    if not allow_locked:
        raise LockedSplitError(f"{action}: the locked split needs --allow-locked")
    log = locked_dir() / "access.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with log.open("a", encoding="utf-8") as f:
        f.write(f"{stamp}\t{getpass.getuser()}\t{action}\t{note}\n")


def shows_task_detail(split: str) -> bool:
    """Per-task results, grading details and transcript paths."""
    return split != "check"
