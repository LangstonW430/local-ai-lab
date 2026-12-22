"""Link-aware filesystem helpers. Nothing here ever follows a symlink or junction."""

from __future__ import annotations

import os
import stat
import subprocess
from pathlib import Path

_REPARSE = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)


def is_link(path: str | os.PathLike[str]) -> bool:
    """True for symlinks, junctions and any other reparse point. False if absent."""
    try:
        info = os.lstat(path)
    except OSError:
        return False
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & _REPARSE)


def _remove_link(path: str) -> None:
    try:
        os.rmdir(path)  # removes a junction or directory link, never its target
    except OSError:
        os.unlink(path)


def safe_rmtree(path: str | os.PathLike[str]) -> None:
    """Delete a tree. Links are removed as links; their targets are never touched."""
    path = os.fspath(path)
    if is_link(path):
        _remove_link(path)
        return
    try:
        entries = list(os.scandir(path))
    except FileNotFoundError:
        return
    for entry in entries:
        if is_link(entry.path):
            _remove_link(entry.path)
        elif entry.is_dir(follow_symlinks=False):
            safe_rmtree(entry.path)
        else:
            try:
                os.unlink(entry.path)
            except PermissionError:
                os.chmod(entry.path, stat.S_IWRITE)
                os.unlink(entry.path)
    os.rmdir(path)


def make_junction(link: Path, target: Path) -> None:
    """A directory junction on Windows (no admin rights needed), a symlink elsewhere."""
    if os.name != "nt":
        os.symlink(target, link, target_is_directory=True)
        return
    # Both paths are built by the lab, never from model or task text.
    done = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True, text=True, errors="replace"
    )
    if done.returncode != 0 and not link.exists():
        raise OSError(f"could not create junction {link}: {done.stderr.strip()}")


def read_tree(root: Path, skip: tuple[str, ...] = ()) -> tuple[dict[str, bytes], list[str]]:
    """(relative posix path -> content with LF endings, links found). Links are not read."""
    files: dict[str, bytes] = {}
    links: list[str] = []

    def walk(directory: str, prefix: str) -> None:
        for entry in sorted(os.scandir(directory), key=lambda e: e.name):
            if entry.name in skip:
                continue
            rel = prefix + entry.name
            if is_link(entry.path):
                links.append(rel)
            elif entry.is_dir(follow_symlinks=False):
                walk(entry.path, rel + "/")
            else:
                files[rel] = Path(entry.path).read_bytes().replace(b"\r\n", b"\n")

    walk(os.fspath(root), "")
    return files, links


def write_tree(root: Path, files: dict[str, bytes]) -> None:
    for rel, data in files.items():
        path = root.joinpath(*rel.split("/"))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
