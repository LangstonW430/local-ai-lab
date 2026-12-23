"""One process at a time may use the model: <LOCALAPPDATA>/local-ai-lab/model.lock.

The model belongs to the machine, not to one checkout, so every LAB_ROOT of a user shares
the lock. LAB_LOCK names another file (tests use it).

The lock is an operating-system file lock, so it disappears when its holder dies, however
it dies. A leftover file is therefore reclaimed automatically and no PID probing is needed
(os.kill(pid, 0) would terminate the process on Windows). The file holds the owner's PID
for the error message.
"""

from __future__ import annotations

import os
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator


# Lock a byte far past the content, so other processes can still read the PID.
_OFFSET = 1 << 30


class LockHeld(ValueError):
    pass


def _try_lock(fd: int) -> bool:
    try:
        if os.name == "nt":
            import msvcrt

            os.lseek(fd, _OFFSET, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


def lock_path() -> Path:
    override = os.environ.get("LAB_LOCK")
    if override:
        return Path(override)
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".cache")
    return Path(base) / "local-ai-lab" / "model.lock"


@contextmanager
def model_lock(path: Path | None = None) -> Iterator[Path]:
    path = path or lock_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        if not _try_lock(fd):
            try:
                os.lseek(fd, 0, os.SEEK_SET)
                holder = os.read(fd, 32).decode("ascii", errors="replace").strip()
            except OSError:
                holder = ""
            raise LockHeld(f"another process (PID {holder or 'unknown'}) is using the model: {path}")
        os.ftruncate(fd, 0)
        os.lseek(fd, 0, os.SEEK_SET)
        os.write(fd, str(os.getpid()).encode())
        try:
            yield path
        finally:
            os.lseek(fd, 0, os.SEEK_SET)
            os.ftruncate(fd, 0)
    finally:
        os.close(fd)  # closing releases the lock
