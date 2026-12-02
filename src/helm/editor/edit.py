"""A one-line text buffer: the smallest thing that feels like a real editor.

Pure functions over a frozen `Cursor`. No widget, no keymap, no modes. The
shell maps key presses to these calls; the renderer draws what `window()`
returns. Nothing here touches the filesystem, the clock or a global.

Positions are code points, not bytes and not cells, so emoji and CJK move the
caret one character at a time. Display width is `window()`'s problem, and it
never splits a wide glyph (CJK, emoji) or a combining mark from its base.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass

from rich.cells import cell_len

__all__ = [
    "Cursor",
    "backspace",
    "delete",
    "end",
    "home",
    "insert",
    "kill_line",
    "kill_word",
    "move_left",
    "move_right",
    "split_words",
    "window",
    "word_left",
    "word_right",
]

# Characters that would break the one-line invariant if they slipped in.
_CONTROL = "\r\n\t"


@dataclass(frozen=True)
class Cursor:
    """A buffer and a caret. `pos` is always clamped into `0..len(buffer)`."""

    buffer: str = ""
    pos: int = 0

    def __post_init__(self) -> None:
        length = len(self.buffer)
        if self.pos < 0:
            object.__setattr__(self, "pos", 0)
        elif self.pos > length:
            object.__setattr__(self, "pos", length)


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _clamp(pos: int, length: int) -> int:
    if pos < 0:
        return 0
    if pos > length:
        return length
    return pos


def _width(text: str) -> int:
    return cell_len(text)


def _is_word(ch: str) -> bool:
    return ch.isalnum() or ch == "_"


def _is_mark(ch: str) -> bool:
    """True for a combining mark, which belongs to the character before it."""
    return unicodedata.combining(ch) != 0 or unicodedata.category(ch) in ("Mn", "Me")


def _single_line(text: str) -> str:
    return "".join(ch for ch in text if ch not in _CONTROL)


def _word_left_pos(buffer: str, pos: int) -> int:
    index = pos
    while index > 0 and not _is_word(buffer[index - 1]):
        index -= 1
    while index > 0 and _is_word(buffer[index - 1]):
        index -= 1
    return index


# ---------------------------------------------------------------------------
# writing
# ---------------------------------------------------------------------------


def insert(cursor: Cursor, text: str) -> Cursor:
    """Insert `text` at the caret. Newlines and tabs become nothing."""
    clean = _single_line(text)
    if not clean:
        return cursor
    buffer, pos = cursor.buffer, cursor.pos
    return Cursor(buffer[:pos] + clean + buffer[pos:], pos + len(clean))


def backspace(cursor: Cursor) -> Cursor:
    """Delete the character before the caret. A no-op at the start."""
    if cursor.pos <= 0:
        return cursor
    buffer, pos = cursor.buffer, cursor.pos
    return Cursor(buffer[: pos - 1] + buffer[pos:], pos - 1)


def delete(cursor: Cursor) -> Cursor:
    """Delete the character at the caret. A no-op at the end."""
    if cursor.pos >= len(cursor.buffer):
        return cursor
    buffer, pos = cursor.buffer, cursor.pos
    return Cursor(buffer[:pos] + buffer[pos + 1 :], pos)


def kill_word(cursor: Cursor) -> Cursor:
    """Delete the word before the caret, and any space between (ctrl-w)."""
    start = _word_left_pos(cursor.buffer, cursor.pos)
    if start == cursor.pos:
        return cursor
    return Cursor(cursor.buffer[:start] + cursor.buffer[cursor.pos :], start)


def kill_line(cursor: Cursor) -> Cursor:
    """Delete the whole buffer, not just to the end (ctrl-u)."""
    if not cursor.buffer:
        return cursor
    return Cursor()


# ---------------------------------------------------------------------------
# moving
# ---------------------------------------------------------------------------


def move_left(cursor: Cursor) -> Cursor:
    if cursor.pos <= 0:
        return cursor
    return Cursor(cursor.buffer, cursor.pos - 1)


def move_right(cursor: Cursor) -> Cursor:
    if cursor.pos >= len(cursor.buffer):
        return cursor
    return Cursor(cursor.buffer, cursor.pos + 1)


def word_left(cursor: Cursor) -> Cursor:
    """Jump to the start of the word before the caret."""
    start = _word_left_pos(cursor.buffer, cursor.pos)
    if start == cursor.pos:
        return cursor
    return Cursor(cursor.buffer, start)


def word_right(cursor: Cursor) -> Cursor:
    """Jump past the word after the caret, to the start of the next one."""
    buffer = cursor.buffer
    length = len(buffer)
    index = cursor.pos
    while index < length and _is_word(buffer[index]):
        index += 1
    while index < length and not _is_word(buffer[index]):
        index += 1
    if index == cursor.pos:
        return cursor
    return Cursor(buffer, index)


def home(cursor: Cursor) -> Cursor:
    if cursor.pos == 0:
        return cursor
    return Cursor(cursor.buffer, 0)


def end(cursor: Cursor) -> Cursor:
    if cursor.pos == len(cursor.buffer):
        return cursor
    return Cursor(cursor.buffer, len(cursor.buffer))


# ---------------------------------------------------------------------------
# the window
# ---------------------------------------------------------------------------


def window(buffer: str, pos: int, width: int) -> tuple[str, int]:
    """The slice of `buffer` to draw, and the caret column inside it.

    `width` is in terminal cells. One cell is kept free for the caret, so a
    line that exactly fills the width scrolls one character when the caret
    sits at the end. The slice never exceeds `width` cells, never starts on a
    combining mark, and never half-draws a wide glyph: a CJK character or an
    emoji is either wholly inside the window or wholly outside it.
    """
    if width <= 0 or not buffer:
        return "", 0
    length = len(buffer)
    pos = _clamp(pos, length)

    # Walk backwards a display cell at a time, keeping the caret on screen.
    budget = max(0, width - 1)
    start = pos
    used = 0
    while start > 0:
        head = start - 1
        while head > 0 and _is_mark(buffer[head]):
            head -= 1
        chunk = _width(buffer[head:start])
        if used + chunk > budget:
            break
        used += chunk
        start = head

    # A window may not open with a combining mark that lost its base.
    while start < length and _is_mark(buffer[start]):
        start += 1

    # Then fill the rest of the row with what follows, if it fits.
    ahead = start > pos
    caret = 0 if ahead else used
    stop = start if ahead else pos
    total = 0 if ahead else used
    while stop < length:
        chunk = _width(buffer[stop])
        if total + chunk > width:
            break
        total += chunk
        stop += 1

    return buffer[start:stop], caret


# ---------------------------------------------------------------------------
# filtering
# ---------------------------------------------------------------------------


def split_words(text: str) -> list[str]:
    """Split on anything that is not a letter, a digit or `_`.

    Useful for palette filtering: `"log 25 wrote the parser"` becomes
    `["log", "25", "wrote", "the", "parser"]`.
    """
    words: list[str] = []
    current: list[str] = []
    for ch in text:
        if _is_word(ch):
            current.append(ch)
        elif current:
            words.append("".join(current))
            current = []
    if current:
        words.append("".join(current))
    return words
