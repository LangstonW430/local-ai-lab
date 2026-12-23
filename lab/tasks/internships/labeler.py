"""Keyboard-driven labeling in the terminal. The owner labels; nothing is pre-filled.

The screen and keyboard are injected, so tests drive it with a list of keys.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import sys
from dataclasses import dataclass
from typing import Callable

from lab.grading.internships import NOT_STATED, normalize_deadline
from lab.tasks.internships import highlight, rubric, store

SEED = 20261222
CLEAR = "\x1b[2J\x1b[H"
# One neutral style for every highlight: white on grey, so nothing reads as good or bad.
MARK, UNMARK = "\x1b[48;5;239;97m", "\x1b[0m"
TAB = "\t"
ENTER, ESC, BACKSPACE, CTRL_C = "\r", "\x1b", "\b", "\x03"
_SCAN_CODES = {"H": "UP", "P": "DOWN", "I": "PGUP", "Q": "PGDN", "G": "HOME", "O": "END"}
_ELIGIBLE_KEYS = {"y": "yes", "n": "no", "u": "unclear"}
_FIT_KEYS = {"s": "strong", "m": "maybe", "n": "no"}

KeySource = Callable[[], str]


class _Quit(Exception):
    pass


def windows_key() -> str:
    import msvcrt

    key = msvcrt.getwch()
    if key in ("\x00", "\xe0"):
        return _SCAN_CODES.get(msvcrt.getwch(), "")
    return key


def line_keys(stream=None) -> KeySource:
    """Fallback without msvcrt: type keys and press Enter; a blank line is Enter."""
    pending: list[str] = []

    def next_key() -> str:
        if not pending:
            line = (stream or sys.stdin).readline()
            if not line:
                return CTRL_C
            line = line.rstrip("\r\n")
            pending.extend(line or ENTER)
        return pending.pop(0)

    return next_key


def default_keys() -> KeySource:
    try:
        import msvcrt  # noqa: F401
    except ImportError:
        return line_keys()
    return windows_key if sys.stdin.isatty() else line_keys()


def order(ids: list[str], salt: str = "label") -> list[str]:
    """Shuffled with a fixed seed. Adding postings does not reorder the others."""
    return sorted(ids, key=lambda p: hashlib.sha256(f"{SEED}:{salt}:{p}".encode()).hexdigest())


@dataclass
class Item:
    id: str
    text: str
    labels: store.Labels  # where this posting's answers go


class Labeler:
    def __init__(
        self,
        items: list[Item],
        *,
        keys: KeySource,
        write: Callable[[str], None] | None = None,
        size: Callable[[], tuple[int, int]] | None = None,
        relabel: bool = False,
    ):
        self.items = items  # already in display order
        self.keys = keys
        self.write = write or _console_write
        self.size = size or (lambda: tuple(shutil.get_terminal_size((100, 30))))
        self.relabel = relabel
        self.message = ""
        self.scroll = 0
        self.index = 0
        self.history: list[int] = []
        self.skipped: set[str] = set()

    # -- progress
    def _labeled(self) -> set[str]:
        cache: dict[str, dict] = {}
        done = set()
        for item in self.items:
            entries = cache.setdefault(str(item.labels.path), item.labels.all())
            if item.id in entries:
                done.add(item.id)
        return done

    def _next(self, start: int) -> int | None:
        done = self._labeled()
        for offset in range(len(self.items)):
            i = (start + offset) % len(self.items)
            if self.items[i].id not in done and self.items[i].id not in self.skipped:
                return i
        return None

    # -- screen
    def _draw(self, item: Item, prompt: str) -> None:
        columns, rows = self.size()
        width = max(20, columns - 1)
        # Sanitized first, so the only escape sequences on screen are the highlight's own.
        lines = highlight.wrap(store.sanitize(item.text), width)
        height = max(3, rows - 7)
        self.page = height - 1
        last = max(0, len(lines) - height)
        self.scroll = max(0, min(self.scroll, last))
        # Scroll positions that bring each highlighted block to the top, or into view at the end.
        self.marks = sorted({min(i, last) for i, (_, marked) in enumerate(lines)
                             if marked and (i == 0 or not lines[i - 1][1])})
        shown = [f"{MARK}{text}{UNMARK}" if marked else text
                 for text, marked in lines[self.scroll : self.scroll + height]]
        mode = "RELABEL (earlier answers hidden)  " if self.relabel else ""
        head = (f"{mode}labeled {len(self._labeled())}/{len(self.items)}   skipped {len(self.skipped)}"
                f"   lines {self.scroll + 1}-{self.scroll + len(shown)} of {len(lines)}")
        body = "\n".join(shown + [""] * (height - len(shown)))
        self.write(f"{CLEAR}{head}\n{'-' * width}\n{body}\n{'-' * width}\n{self.message}\n{prompt}")

    def _key(self, item: Item, prompt: str, typing: bool = False) -> str:
        """The next key that is not a scroll key."""
        while True:
            self._draw(item, prompt)
            try:
                key = self.keys()
            except (StopIteration, IndexError, EOFError, KeyboardInterrupt):
                raise _Quit from None
            if key == CTRL_C:
                raise _Quit
            moves = {"UP": -1, "DOWN": 1, "PGUP": -self.page, "PGDN": self.page,
                     "HOME": -10**9, "END": 10**9}
            if not typing:
                moves |= {"k": -1, "j": 1, " ": self.page}
            if key == TAB:  # the next highlight, then round to the first again
                if self.marks:
                    self.scroll = next((m for m in self.marks if m > self.scroll), self.marks[0])
                continue
            if key not in moves:
                return key
            self.scroll += moves[key]

    def _line(self, item: Item, prompt: str) -> str | None:
        """Typed text ended by Enter. None on Esc."""
        typed = ""
        while True:
            key = self._key(item, f"{prompt}{typed}_", typing=True)
            if key == ENTER or key == "\n":
                return typed.strip()
            if key == ESC:
                return None
            if key in (BACKSPACE, "\x7f"):
                typed = typed[:-1]
            elif len(key) == 1 and key.isprintable():
                typed += key

    def _help(self, item: Item) -> None:
        self.write(f"{CLEAR}Student: {rubric.student_profile()}\n\n{rubric.DEFINITIONS}\n\n"
                   "Keys: arrows, PgUp/PgDn, j/k, space scroll. Tab jumps to the next highlighted line.\n"
                   "s skip, b back, z undo the last saved label, q quit (progress is saved). Esc goes\n"
                   "back one question. Highlights mark topics to check, not answers: read it all.\n\n"
                   "Any key returns.")
        try:
            self.keys()
        except (StopIteration, IndexError, EOFError, KeyboardInterrupt):
            raise _Quit from None

    # -- one posting
    def _ask(self, item: Item) -> str:
        """Returns "next", "skip", "back", "undo" or "keep"."""
        saved = item.labels.all().get(item.id)
        step, label = 0, {}
        while step < 4:
            if step == 0:
                extra = ""
                if saved:
                    extra = (f"saved: {saved['eligible']} | {saved['deadline']} | {saved['fit']} | "
                             f"{store.sanitize(saved['reason'])}  (Enter keeps it)\n")
                key = self._key(item, extra + "eligible? [y]es [n]o [u]nclear   "
                                "s skip  b back  z undo  Tab next highlight  ? help  q quit").lower()
                if key in _ELIGIBLE_KEYS:
                    label["eligible"], step, self.message = _ELIGIBLE_KEYS[key], 1, ""
                elif key == "q":
                    raise _Quit
                elif key == "?":
                    self._help(item)
                elif key == "s":
                    return "skip"
                elif key == "b":
                    return "back"
                elif key == "z":
                    return "undo"
                elif key == ENTER and saved:
                    return "keep"
            elif step == 1:
                text = self._line(item, f"eligible={label['eligible']}. deadline "
                                        "(YYYY-MM-DD or 'Jan 15 2027'; Enter = not stated): ")
                if text is None:
                    step = 0
                    continue
                deadline = normalize_deadline(text) if text else NOT_STATED
                if deadline is None:
                    self.message = "not a date I understand; try YYYY-MM-DD"
                else:
                    label["deadline"], step, self.message = deadline, 2, ""
            elif step == 2:
                key = self._key(item, f"deadline={label['deadline']}. fit? [s]trong [m]aybe [n]o"
                                      "   Esc back  q quit").lower()
                if key in _FIT_KEYS:
                    label["fit"], step = _FIT_KEYS[key], 3
                elif key == ESC:
                    step = 1
                elif key == "q":
                    raise _Quit
            else:
                text = self._line(item, f"fit={label['fit']}. one-line reason: ")
                if text is None:
                    step = 2
                elif not text:
                    self.message = "a reason is needed"
                else:
                    label["reason"], step, self.message = store.sanitize(text), 4, ""
        item.labels.save(item.id, label)
        return "next"

    def _undo(self) -> None:
        """Remove the latest label among the postings on screen; others are untouchable."""
        cache: dict[str, dict] = {}
        latest = None
        for position, item in enumerate(self.items):
            entries = cache.setdefault(str(item.labels.path), item.labels.all())
            if value := entries.get(item.id):
                stamp = (value.get("labeled_at", ""), value.get("seq", 0))
                if latest is None or stamp > latest[0]:
                    latest = (stamp, position)
        if latest is None:
            self.message = "nothing to undo"
            return
        self.index, self.scroll = latest[1], 0
        item = self.items[self.index]
        item.labels.remove(item.id)
        self.message = "removed that label; label it again"

    def run(self) -> int:
        """Label until done or quit. Returns how many are labeled."""
        if not self.items:
            self.write("No postings to label.\n")
            return 0
        current = self._next(0)
        if current is None:
            current = len(self.items) - 1
            self.message = "everything is labeled; b and z still work"
        self.index = current
        try:
            while True:
                item = self.items[self.index]
                action = self._ask(item)
                if action == "back":
                    if self.history:
                        self.index, self.scroll = self.history.pop(), 0
                    else:
                        self.message = "nothing to go back to"
                    continue
                if action == "undo":
                    self._undo()
                    continue
                if action == "skip":
                    self.skipped.add(item.id)
                else:
                    self.skipped.discard(item.id)
                self.history.append(self.index)
                following = self._next(self.index + 1)
                if following is None:
                    break
                self.index, self.scroll = following, 0
        except _Quit:
            pass
        done = len(self._labeled())
        note = f", {len(self.skipped)} skipped (they come back next time)" if self.skipped else ""
        self.write(f"{CLEAR}labeled {done}/{len(self.items)}{note}. Progress is saved.\n")
        return done


def _console_write(text: str) -> None:
    sys.stdout.write(text)
    sys.stdout.flush()


def enable_ansi() -> None:
    if os.name == "nt":
        os.system("")  # turns on escape-sequence handling in older consoles
