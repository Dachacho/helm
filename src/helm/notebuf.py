"""The modeless note buffer: lines, one caret, one selection, and undo.

The note is plain text. A buffer is a list of lines plus a caret, and every
printable key inserts at that caret — there is no mode to enter and none to
leave. Positions are code points (``Pos``), never bytes and never cells, so
emoji and CJK move the caret one character at a time. Display width is the
wrapping helpers' problem: they measure with ``rich.cells.cell_len``, count a
wide glyph as two cells, never split a grapheme cluster, and break prose at a
space rather than inside a word.

Everything here is pure with respect to the filesystem, the clock and the
screen. The only writer of a real note file is ``note.Note``; this module just
edits the list in memory and snapshots it for undo.

Layout vocabulary:

* a **line** is an entry in ``Buffer.lines``;
* a **visual row** is one screen row of a line after wrapping (a long line
  produces several, an empty line produces one);
* a **caret column** is a code-point index in a line, a **display column** is
  a cell offset inside one visual row.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass, field

from rich.cells import cell_len

from .textutil import sanitize_text

__all__ = [
    "Buffer",
    "Pos",
    "pos_to_visual",
    "row_count",
    "scroll_for",
    "visual_rows",
    "visual_to_pos",
    "wrap_line",
]

# Undo history is bounded by memory, not by a fixed count: a snapshot stores
# one pointer per line (strings are shared), so a small note can keep a thousand
# levels while a 50k-line note keeps a few dozen inside the same pointer budget.
_MAX_UNDO = 1000
_UNDO_POINTER_BUDGET = 2_000_000
_MIN_UNDO = 20

_ZWJ = "\u200d"


# ---------------------------------------------------------------------------
# grapheme-ish clusters, so wrapping never splits a glyph
# ---------------------------------------------------------------------------


def _is_mark(ch: str) -> bool:
    """True for a combining mark, which belongs to the character before it."""
    return unicodedata.combining(ch) != 0 or unicodedata.category(ch) in ("Mn", "Me")


def _is_variation_selector(ch: str) -> bool:
    """True for the emoji/text variation selectors, which ride on a base."""
    point = ord(ch)
    return 0xFE00 <= point <= 0xFE0F or 0xE0100 <= point <= 0xE01EF


def _is_skin_tone(ch: str) -> bool:
    """True for an emoji skin-tone modifier (U+1F3FB..U+1F3FF)."""
    return 0x1F3FB <= ord(ch) <= 0x1F3FF


def _is_regional_indicator(ch: str) -> bool:
    """True for the flag letters U+1F1E6..U+1F1FF (a pair renders one flag)."""
    return 0x1F1E6 <= ord(ch) <= 0x1F1FF


def _is_extender(ch: str) -> bool:
    return _is_mark(ch) or _is_variation_selector(ch) or _is_skin_tone(ch)


def _is_word_char(ch: str) -> bool:
    """True for the characters a typing run and a word are made of.

    ASCII letters, digits and the underscore: the seam rule uses it, and word
    motion uses the same definition so undo and motion cannot disagree about
    where a word ends.
    """
    return ch.isascii() and (ch.isalnum() or ch == "_")


def _is_own_word(ch: str) -> bool:
    """True for a non-ASCII letter or digit, which is a word on its own.

    CJK, accented letters and other scripts are not ASCII word characters, so
    they neither join a typed run nor form a multi-character word; each one is
    one word for motion.
    """
    return not ch.isascii() and unicodedata.category(ch)[0] in ("L", "N")


def _is_word_start(ch: str) -> bool:
    """True for a character motion stops on: a word char or an own-word char."""
    return _is_word_char(ch) or _is_own_word(ch)


def _cluster_end(text: str, start: int) -> int:
    """End of the grapheme-ish cluster that begins at ``start``.

    This is deliberately approximate: combining marks, variation selectors and
    skin tones extend the base, a regional-indicator pair is one flag, and a
    zero-width joiner pulls in the next base and its extenders. It is enough to
    keep a wrapped row from starting or ending inside something that renders as
    one glyph.
    """
    length = len(text)
    index = start + 1
    if (
        _is_regional_indicator(text[start])
        and index < length
        and _is_regional_indicator(text[index])
    ):
        index += 1
    while index < length:
        ch = text[index]
        if _is_extender(ch):
            index += 1
            continue
        if ch == _ZWJ:
            index += 1
            if index < length:
                index += 1
                while index < length and _is_extender(text[index]):
                    index += 1
            continue
        break
    return index


# ---------------------------------------------------------------------------
# positions
# ---------------------------------------------------------------------------


@dataclass(frozen=True, order=True)
class Pos:
    """A caret position: a line index and a code-point index inside that line."""

    line: int
    col: int


def _clamp_pos(lines: Sequence[str], pos: Pos) -> Pos:
    """Clamp ``pos`` into the document; never raises."""
    if not lines:
        return Pos(0, 0)
    line = max(0, min(pos.line, len(lines) - 1))
    col = max(0, min(pos.col, len(lines[line])))
    return Pos(line, col)


# ---------------------------------------------------------------------------
# word and paragraph boundaries
# ---------------------------------------------------------------------------


def _word_right_pos(lines: Sequence[str], pos: Pos) -> Pos:
    """The caret after the next word, walking across line ends.

    From inside a word this is that word's end; from a gap it is the end of the
    next word; at the very end of the note it stays. A word is a maximal run of
    ASCII letters/digits/underscore, or one non-ASCII letter (each CJK character
    is its own word); punctuation, whitespace and newlines are gaps.
    """
    line = max(0, min(pos.line, len(lines) - 1))
    col = max(0, min(pos.col, len(lines[line])))
    last = len(lines) - 1
    while True:
        text = lines[line]
        while col < len(text) and not _is_word_start(text[col]):
            col += 1
        if col < len(text):
            break
        if line == last:
            return Pos(line, len(text))
        line += 1
        col = 0
    text = lines[line]
    if _is_word_char(text[col]):
        while col < len(text) and _is_word_char(text[col]):
            col += 1
    else:
        col = _cluster_end(text, col)
    return Pos(line, col)


def _word_left_pos(lines: Sequence[str], pos: Pos) -> Pos:
    """The caret on the first character of the previous word, across lines.

    The mirror of :func:`_word_right_pos`: from inside a word it is that word's
    start, from a gap it is the start of the word before the gap, and at the
    start of the note it stays.
    """
    line = max(0, min(pos.line, len(lines) - 1))
    col = max(0, min(pos.col, len(lines[line])))
    while True:
        text = lines[line]
        while col > 0 and not _is_word_start(text[col - 1]):
            col -= 1
        if col > 0:
            break
        if line == 0:
            return Pos(0, 0)
        line -= 1
        col = len(lines[line])
    text = lines[line]
    if _is_word_char(text[col - 1]):
        while col > 0 and _is_word_char(text[col - 1]):
            col -= 1
    else:
        col -= 1  # an own-word character is one code point
    return Pos(line, col)


def _word_span_at(text: str, index: int) -> tuple[int, int]:
    """The word containing code point ``index``, as ``(start, end)``.

    The word is the one word motion steps over: a maximal run of ASCII
    letters/digits/underscore, or one non-ASCII letter (each CJK character is
    its own word). ``end`` is pushed out over the cluster that rides on the last
    character — a combining mark, variation selector, skin tone or ZWJ chain —
    so a selection never ends inside a glyph.
    """
    if _is_word_char(text[index]):
        start = index
        while start > 0 and _is_word_char(text[start - 1]):
            start -= 1
        end = index + 1
        while end < len(text) and _is_word_char(text[end]):
            end += 1
        return start, _cluster_end(text, end - 1)
    return index, _cluster_end(text, index)


def _word_span_before(text: str, col: int) -> tuple[int, int] | None:
    """The word that ends at ``col``, or ``None`` when no word does.

    A caret at the end of a word belongs to that word, not to the next one: the
    character just before the caret decides. A cluster tail there (a mark, a
    selector, a skin tone, a joiner) is stepped over to its base first.
    """
    if col <= 0:
        return None
    index = col - 1
    while index > 0 and (text[index] == _ZWJ or _is_extender(text[index])):
        index -= 1
    if not _is_word_start(text[index]):
        return None
    return _word_span_at(text, index)


def _is_paragraph_break(text: str) -> bool:
    """True for the lines paragraph motion stops on: blank or a day marker."""
    return not text.strip() or text.startswith("## ")


# ---------------------------------------------------------------------------
# wrapping
# ---------------------------------------------------------------------------


def wrap_line(text: str, width: int) -> list[tuple[int, int]]:
    """Split ``text`` into ``(start, end)`` code-point spans, one per row.

    Prose breaks at a space, not inside a word: a row fills greedily up to
    ``width`` cells and then ends at the last space in it, so that space is the
    row's final character (it paints as one blank cell at the edge) and the next
    row starts on the next word. The only word ever split is one wider than the
    whole column, which is hard-split at the width. A run of spaces that lands
    at a row edge keeps its own row: the spans tile the line, so no whitespace
    is dropped and no row is a cell wider than the column.

    ``width`` is in terminal cells; a CJK character or an emoji counts as two.
    A cluster wider than ``width`` still gets a row of its own rather than an
    infinite loop, and a non-positive width behaves like one cell. The spans
    always tile the line: the first starts at 0, every end is the next start,
    and the last ends at ``len(text)``. An empty line is one empty span.

    ASCII is one cell per character and one character per cluster, so it takes
    a bounded backward search per row instead of a grapheme walk: the common
    case must not pay for a cluster scan on every visible row of a 50,000-line
    note. Both paths return the same spans.
    """
    if not text:
        return [(0, 0)]
    width = max(1, width)
    if text.isascii():
        return _wrap_ascii(text, width)
    return _wrap_clusters(text, width)


def row_count(text: str, width: int) -> int:
    """How many visual rows ``text`` occupies at ``width`` cells.

    Exactly ``len(wrap_line(text, width))`` — the same break rule, walked once
    with no span list and no tuple per row. The ASCII loop below is
    ``_wrap_ascii`` with the ``spans.append(...)`` replaced by a counter, and
    ``_count_clusters`` is ``_wrap_clusters`` the same way; the equality is
    asserted over the whole boundary table, a width sweep and a random sweep in
    ``tests/test_wrap_v05.py``. The renderer asks this for every line before the
    caret, so a 50,000-line frame must not build 50,000 span lists to throw them
    away. An empty line is one row.
    """
    length = len(text)
    if not length:
        return 1
    width = max(width, 1)
    if text.isascii():
        # The common case, inline: one bounded search per row, `rows` counting
        # the first row up front, so a line that fits never enters the loop.
        rows = 1
        start = 0
        while True:
            limit = start + width
            if limit >= length:
                return rows
            space = text.rfind(" ", start, limit)
            start = space + 1 if space >= start else limit
            rows += 1
    return _count_clusters(text, width)


def _wrap_ascii(text: str, width: int) -> list[tuple[int, int]]:
    """Word wrap for text where one character is one cell and one cluster.

    Each row is one bounded search backwards for a space and one slice, so the
    pass is linear in the line and never rescans what it already crossed.
    """
    spans: list[tuple[int, int]] = []
    length = len(text)
    start = 0
    while start < length:
        limit = start + width
        if limit >= length:
            spans.append((start, length))
            break
        space = text.rfind(" ", start, limit)
        if space >= start:
            # The space ends this row; the next row starts on the next word.
            spans.append((start, space + 1))
            start = space + 1
        else:
            # No space to break on: a word wider than the column is split.
            spans.append((start, limit))
            start = limit
    return spans


def _wrap_clusters(text: str, width: int) -> list[tuple[int, int]]:
    """Word wrap for text that may contain wide glyphs or clusters.

    Every cluster is measured once, so the pass is linear in the line: the
    backward search for the last space is the walk just made, remembered as
    ``last_space``, not a second scan.
    """
    spans: list[tuple[int, int]] = []
    length = len(text)
    start = 0
    while start < length:
        index = start
        cells = 0
        last_space = -1
        while index < length:
            end = _cluster_end(text, index)
            size = cell_len(text[index:end])
            if cells + size > width and index > start:
                break
            cells += size
            if text[index] == " ":
                last_space = end
            index = end
        if index >= length:
            spans.append((start, length))
            break
        if last_space > start:
            spans.append((start, last_space))
            start = last_space
        elif index > start:
            spans.append((start, index))
            start = index
        else:
            # One cluster wider than the whole column: give it its own row.
            end = _cluster_end(text, start)
            spans.append((start, end))
            start = end
    return spans


def _count_clusters(text: str, width: int) -> int:
    """The row count of ``_wrap_clusters``, with no span list and no tuples.

    The same walk — every cluster measured once, the last space remembered —
    with the three break cases returning a new ``start`` instead of appending a
    span. The equality with ``wrap_line`` is asserted in
    ``tests/test_wrap_v05.py`` over the boundary table, a width sweep and a
    random sweep.
    """
    rows = 0
    length = len(text)
    start = 0
    while start < length:
        index = start
        cells = 0
        last_space = -1
        while index < length:
            end = _cluster_end(text, index)
            size = cell_len(text[index:end])
            if cells + size > width and index > start:
                break
            cells += size
            if text[index] == " ":
                last_space = end
            index = end
        if index >= length:
            return rows + 1
        if last_space > start:
            start = last_space
        elif index > start:
            start = index
        else:
            # One cluster wider than the whole column: its own row.
            start = _cluster_end(text, start)
        rows += 1
    return rows


def visual_rows(lines: Sequence[str], width: int) -> list[tuple[int, int, int]]:
    """Every visual row of the document as ``(line, start, end)``.

    In document order. A row is a code-point span, not a string, so callers can
    slice, measure and position the caret without copying text.
    """
    rows: list[tuple[int, int, int]] = []
    for line_number, text in enumerate(lines):
        for start, end in wrap_line(text, width):
            rows.append((line_number, start, end))
    return rows


def _row_index(rows: Sequence[tuple[int, int, int]], pos: Pos) -> int:
    """Index of the visual row that holds ``pos``.

    A caret on a wrap boundary (the end of one row and the start of the next)
    belongs to the following row, so it is drawn at column zero instead of one
    cell past the right edge.
    """
    if not rows:
        return 0
    best = 0
    for index, (line, start, end) in enumerate(rows):
        if line > pos.line:
            break
        if line == pos.line:
            best = index
            if start <= pos.col < end:
                return index
    return best


def _pos_in_span(text: str, line: int, start: int, end: int, goal: int) -> Pos:
    """The caret inside ``start..end`` closest to the display column ``goal``.

    The caret only ever stops on a grapheme-cluster boundary: the walk measures
    whole clusters with ``_cluster_end`` and adds their width, so a flag, an
    emoji ZWJ family, a skin-tone sequence or a combining mark is never entered
    half way. When ``goal`` lands inside a cluster's cells — the second cell of
    a CJK character, the first regional indicator of a flag — the caret stops
    **before** that cluster, the same rule v0.4.2 documented; the caret is one
    cell per character in the model, so a position inside a glyph would draw,
    type and wrap in the middle of it. A cluster wider than the row (one glyph
    at width 1) still resolves to its own boundary, never to a loop.
    """
    cells = 0
    index = start
    while index < end:
        following = min(_cluster_end(text, index), end)
        size = cell_len(text[index:following])
        if cells + size > goal:
            break
        cells += size
        index = following
    return Pos(line, index)


def pos_to_visual(lines: Sequence[str], width: int, pos: Pos) -> tuple[int, int]:
    """Map a caret to ``(visual_row, display_col)`` in terminal cells."""
    if not lines:
        return 0, 0
    pos = _clamp_pos(lines, pos)
    rows = visual_rows(lines, width)
    row = _row_index(rows, pos)
    line, start, _ = rows[row]
    return row, cell_len(lines[line][start : pos.col])


def visual_to_pos(lines: Sequence[str], width: int, row: int, col: int) -> Pos:
    """Map a visual ``(row, display_col)`` back to a caret, clamped in range."""
    if not lines:
        return Pos(0, 0)
    rows = visual_rows(lines, width)
    row = max(0, min(row, len(rows) - 1))
    line, start, end = rows[row]
    return _pos_in_span(lines[line], line, start, end, max(0, col))


def scroll_for(cursor_row: int, scroll: int, height: int, margin: int = 0) -> int:
    """The smallest change to ``scroll`` that keeps ``cursor_row`` visible.

    ``scroll`` is the first visible row, ``height`` the viewport in rows, and
    ``margin`` the rows of context kept between the caret and the window edge
    when it would otherwise sit on it. A caret already inside the margin band
    leaves the scroll untouched; one above it puts the caret ``margin`` rows
    below the top edge, one below puts it ``margin`` rows above the bottom edge.
    Never negative, never a centre jump, and ``margin=0`` is the v0.4 edge rule.

    The margin cannot exceed half the window — two margins and the caret have to
    fit — so a tiny viewport degrades to a smaller margin instead of demanding
    the impossible. This function cannot know where the note ends; the caller
    clamps the result to ``0 <= scroll <= rows - height``, which is how the
    margin collapses at the last line rather than scrolling past the paper.
    """
    scroll = max(0, scroll)
    cursor_row = max(cursor_row, 0)
    if height <= 0:
        return cursor_row
    margin = max(0, min(margin, (height - 1) // 2))
    # The smallest scroll that keeps the caret `margin` rows above the bottom
    # edge, and the largest that keeps it `margin` rows below the top edge.
    lowest = cursor_row - height + 1 + margin
    highest = cursor_row - margin
    if scroll < lowest:
        return max(0, lowest)
    if scroll > highest:
        return max(0, highest)
    return scroll


# ---------------------------------------------------------------------------
# undo snapshots
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Snapshot:
    """Frozen state of the buffer, taken immediately before a text mutation."""

    lines: tuple[str, ...]
    cursor: Pos
    anchor: Pos | None


# ---------------------------------------------------------------------------
# the buffer
# ---------------------------------------------------------------------------


@dataclass
class Buffer:
    """Lines, a caret and an optional selection anchor.

    The model is modeless: ``insert`` replaces the selection, ``backspace`` and
    ``delete`` delete it, and every other method is a movement. Text mutations
    push an undo snapshot first; movements do not.

    Undo is by action, not by character: ``insert``/``backspace``/``delete``
    take ``run=True`` when the key is a typed character, and consecutive
    word-character keys on an unmoved caret collapse into one snapshot. The run
    state lives here, so the shell needs no clock and no app-side bookkeeping.
    """

    lines: list[str]
    cursor: Pos
    anchor: Pos | None = None
    _undo: list[_Snapshot] = field(default_factory=list, repr=False, compare=False)
    _redo: list[_Snapshot] = field(default_factory=list, repr=False, compare=False)
    _run: str | None = field(default=None, repr=False, compare=False)
    _run_char: str = field(default="", repr=False, compare=False)
    _run_pos: Pos | None = field(default=None, repr=False, compare=False)
    _home_at: Pos | None = field(default=None, repr=False, compare=False)

    def __post_init__(self) -> None:
        if not self.lines:
            self.lines = [""]
        self.cursor = _clamp_pos(self.lines, self.cursor)
        if self.anchor is not None:
            self.anchor = _clamp_pos(self.lines, self.anchor)

    # -- construction -------------------------------------------------------

    @classmethod
    def from_lines(cls, lines: Sequence[str], cursor: Pos | None = None) -> Buffer:
        """Build a buffer over a copy of ``lines``; an empty note is one line."""
        data = list(lines) if lines else [""]
        return cls(lines=data, cursor=cursor if cursor is not None else Pos(0, 0))

    # -- reading ------------------------------------------------------------

    def text(self) -> str:
        """The whole buffer as one string, lines joined with ``\\n``."""
        return "\n".join(self.lines)

    def selection(self) -> tuple[Pos, Pos] | None:
        """The ordered selection, or ``None`` when the anchor is absent/equal."""
        if self.anchor is None or self.anchor == self.cursor:
            return None
        if self.anchor < self.cursor:
            return self.anchor, self.cursor
        return self.cursor, self.anchor

    def selected_text(self) -> str:
        """The selected text, with ``\\n`` between lines; ``""`` if none."""
        selected = self.selection()
        if selected is None:
            return ""
        start, end = selected
        if start.line == end.line:
            return self.lines[start.line][start.col : end.col]
        chunks = [self.lines[start.line][start.col :]]
        chunks.extend(self.lines[start.line + 1 : end.line])
        chunks.append(self.lines[end.line][: end.col])
        return "\n".join(chunks)

    # -- undo plumbing ------------------------------------------------------

    def _snapshot(self) -> _Snapshot:
        return _Snapshot(tuple(self.lines), self.cursor, self.anchor)

    def _undo_limit(self) -> int:
        """How many snapshots fit in the pointer budget for this note."""
        lines = len(self.lines)
        if lines <= 0:
            return _MAX_UNDO
        return max(_MIN_UNDO, min(_MAX_UNDO, _UNDO_POINTER_BUDGET // lines))

    def _trim_undo(self) -> None:
        limit = self._undo_limit()
        while len(self._undo) > limit:
            del self._undo[0]

    def _push_undo(self) -> None:
        self._undo.append(self._snapshot())
        self._trim_undo()
        self._redo.clear()

    def _restore(self, snapshot: _Snapshot) -> None:
        self.lines[:] = snapshot.lines
        self.cursor = snapshot.cursor
        self.anchor = snapshot.anchor

    # -- typing runs --------------------------------------------------------

    def _close_run(self) -> None:
        """End the open typing run: the next ``run=True`` edit starts a step."""
        self._run = None
        self._run_char = ""
        self._run_pos = None

    def _run_continues(self, kind: str, other: str) -> bool:
        """True when a ``kind`` edit of ``other`` continues the open run.

        Nothing but the seam decides: the last edit of this kind must have left
        the caret exactly here, nothing may be selected, and the characters on
        both sides of the seam must be ASCII word characters. A combining mark,
        variation selector, skin tone or ZWJ rides on the character before it and
        extends the step without asking; a ZWJ still waiting for its base lets
        the base join too. No clock, no timer.
        """
        if self._run != kind or self._run_pos != self.cursor or self.anchor is not None:
            return False
        if not self._run_char or not other:
            return False
        if other == _ZWJ or _is_extender(other) or self._run_char == _ZWJ:
            return True
        return _is_word_char(self._run_char) and _is_word_char(other)

    def _open_run(self, kind: str, char: str) -> None:
        """Remember the seam this edit leaves open."""
        self._run = kind
        self._run_char = char
        self._run_pos = self.cursor

    def undo(self) -> None:
        """Restore the state before the last text mutation; no-op when empty.

        Even a no-op closes the typing run: an undo key is a boundary, so the
        next typed character starts its own step (contract §1).
        """
        self._close_run()
        if not self._undo:
            return
        self._redo.append(self._snapshot())
        self._restore(self._undo.pop())

    def redo(self) -> None:
        """Re-apply the last undone mutation; no-op when nothing was undone.

        A redo with an empty stack still closes the typing run.
        """
        self._close_run()
        if not self._redo:
            return
        self._undo.append(self._snapshot())
        self._trim_undo()
        self._restore(self._redo.pop())

    # -- selection deletion -------------------------------------------------

    def _delete_selection(self) -> bool:
        """Delete the selected range in place; ``True`` if something went."""
        selected = self.selection()
        if selected is None:
            return False
        start, end = selected
        head = self.lines[start.line][: start.col]
        tail = self.lines[end.line][end.col :]
        self.lines[start.line] = head + tail
        del self.lines[start.line + 1 : end.line + 1]
        self.cursor = start
        self.anchor = None
        return True

    # -- writing ------------------------------------------------------------

    def insert(self, text: str, *, run: bool = False) -> None:
        """Insert ``text`` at the caret, replacing the selection.

        Newlines in ``text`` split lines, so a pasted block keeps its shape.
        The text is sanitised first: no control byte (ESC, BEL, a stray CR) can
        reach the buffer, and a tab becomes the two spaces the ``tab`` key
        types. Joiners (U+200C/U+200D) and U+2028 are text, not controls, and
        survive untouched. A CRLF or a lone CR is a line break, as it is in any
        paste from another app.

        ``run=True`` is one typed character joining a typing run: it takes no
        snapshot while the seam is a word character (see ``_run_continues``).
        The default, ``run=False``, is one snapshot per call — a paste, a tab, a
        structural insert.
        """
        clean = sanitize_text(text.replace("\r\n", "\n").replace("\r", "\n"), keep_newlines=True)
        if not clean:
            return
        if not (run and self._run_continues("insert", clean[0])):
            self._push_undo()
        self._insert_clean(clean)
        if run:
            # The character now left of the caret is the run's seam.
            self._open_run("insert", "" if clean.endswith("\n") else clean[-1])
        else:
            self._close_run()

    def insert_block(self, text: str) -> None:
        """Insert a multi-line block and leave a blank line above it, as one step.

        This is the capture-line paste: the block is committed under a fresh
        blank capture line, so the next typed line still goes on top. Paste and
        the new line are a single undo step — one action, one undo.
        """
        clean = sanitize_text(text.replace("\r\n", "\n").replace("\r", "\n"), keep_newlines=True)
        self._close_run()
        if not clean:
            return
        first = self.cursor.line
        self._push_undo()
        self._insert_clean(clean)
        self.cursor = Pos(first, 0)
        self._insert_clean("\n")
        self.cursor = Pos(first, 0)
        self.anchor = None
        self._close_run()

    def _insert_clean(self, clean: str) -> None:
        """Insert already-sanitised text; the caller owns the undo snapshot."""
        self._delete_selection()
        parts = clean.split("\n")
        line_number = self.cursor.line
        col = self.cursor.col
        line = self.lines[line_number]
        head, tail = line[:col], line[col:]
        if len(parts) == 1:
            self.lines[line_number] = head + parts[0] + tail
            self.cursor = Pos(line_number, col + len(parts[0]))
        else:
            self.lines[line_number] = head + parts[0]
            at = line_number + 1
            for part in parts[1:-1]:
                self.lines.insert(at, part)
                at += 1
            self.lines.insert(at, parts[-1] + tail)
            self.cursor = Pos(at, len(parts[-1]))
        self.anchor = None

    def replace_line(self, index: int, text: str, caret: int | None = None) -> None:
        """Replace one whole line atomically, keeping the caret column.

        One undo snapshot, no select-all dance: ``ctrl-d`` completing a task and
        ``ctrl-g`` archiving a line both rewrite a line through here, so a
        rewrite can never interleave with a selection or feed on its own output.

        An unchanged line is a no-op — no snapshot, no caret move, no cleared
        selection. The text is sanitised like ``insert`` but a newline is
        dropped, because this edits one line. The caret is clamped to the new
        text; ``None`` keeps the current column. The caret only moves when it is
        on the replaced line, and the selection is always cleared after a real
        change. An index outside the document is a no-op, never an exception.
        """
        self._close_run()
        if not (0 <= index < len(self.lines)):
            return
        clean = sanitize_text(text, keep_newlines=False)
        if clean == self.lines[index]:
            return
        self._push_undo()
        self.lines[index] = clean
        if self.cursor.line == index:
            column = self.cursor.col if caret is None else caret
            self.cursor = Pos(index, max(0, min(column, len(clean))))
        self.anchor = None
        self._close_run()

    def replace_all(self, lines: Sequence[str], cursor: Pos | None = None) -> None:
        """Replace the whole buffer atomically, in one undo step.

        A move — archive, unarchive, today's capture line, a reload — must undo
        as one thing that also restores the caret it started from. The old
        select-all-then-insert dance took its snapshot after the selection had
        already jumped the caret to the end of the note, which is why undo
        landed at the bottom.
        """
        data = [sanitize_text(line, keep_newlines=False) for line in lines] or [""]
        self._close_run()
        if data == self.lines:
            return
        self._push_undo()
        self.lines[:] = data
        self.cursor = _clamp_pos(self.lines, cursor if cursor is not None else self.cursor)
        self.anchor = None
        self._close_run()

    def newline(self, indent: bool = False) -> None:
        """Split the current line at the caret; the caret starts the new line.

        ``indent=True`` copies the split line's leading spaces onto the new
        line, so ``enter`` continues an indent; the caret lands after those
        spaces. Spaces only — a tab is never copied (it is two spaces already
        by the time the buffer sees it) and nothing else is added. The split and
        the indent are one undo step. A blank line and a line with no leading
        spaces copy nothing, so the capture line stays in column 0.
        """
        self._close_run()
        self._push_undo()
        self._delete_selection()
        line_number = self.cursor.line
        col = self.cursor.col
        line = self.lines[line_number]
        prefix = ""
        if indent:
            prefix = line[: len(line) - len(line.lstrip(" "))]
        self.lines[line_number] = line[:col]
        self.lines.insert(line_number + 1, prefix + line[col:])
        self.cursor = Pos(line_number + 1, len(prefix))
        self.anchor = None
        self._close_run()

    def backspace(self, *, run: bool = False) -> None:
        """Delete the selection, else the character before the caret.

        At the start of a line this joins it onto the previous one, which is a
        structural edit and always its own undo step. ``run=True`` deletes one
        typed character and joins a backspace run while the seam stays word
        characters; ``run=False`` takes a snapshot per call.
        """
        if self.selection() is not None:
            self._push_undo()
            self._delete_selection()
            self._close_run()
            return
        line_number = self.cursor.line
        col = self.cursor.col
        if col > 0:
            line = self.lines[line_number]
            deleted = line[col - 1]
            if not (run and self._run_continues("backspace", deleted)):
                self._push_undo()
            self.lines[line_number] = line[: col - 1] + line[col:]
            self.cursor = Pos(line_number, col - 1)
            self.anchor = None
            if run:
                self._open_run("backspace", deleted)
            else:
                self._close_run()
        elif line_number > 0:
            self._push_undo()
            previous = self.lines[line_number - 1]
            self.lines[line_number - 1] = previous + self.lines[line_number]
            del self.lines[line_number]
            self.cursor = Pos(line_number - 1, len(previous))
            self.anchor = None
            self._close_run()
        else:
            self._close_run()

    def delete(self, *, run: bool = False) -> None:
        """Delete the selection, else the character after the caret.

        At the end of a line this joins the next line onto this one, which is a
        structural edit and always its own undo step. ``run=True`` deletes one
        typed character and joins a forward-delete run while the seam stays word
        characters; ``run=False`` takes a snapshot per call.
        """
        if self.selection() is not None:
            self._push_undo()
            self._delete_selection()
            self._close_run()
            return
        line_number = self.cursor.line
        col = self.cursor.col
        line = self.lines[line_number]
        if col < len(line):
            deleted = line[col]
            if not (run and self._run_continues("delete", deleted)):
                self._push_undo()
            self.lines[line_number] = line[:col] + line[col + 1 :]
            self.anchor = None
            if run:
                self._open_run("delete", deleted)
            else:
                self._close_run()
        elif line_number < len(self.lines) - 1:
            self._push_undo()
            self.lines[line_number] = line + self.lines[line_number + 1]
            del self.lines[line_number + 1]
            self.anchor = None
            self._close_run()
        else:
            self._close_run()

    def delete_line(self) -> None:
        """Remove the caret's whole logical line, its newline included.

        This is what ``ctrl-x`` does with nothing selected: the row leaves the
        note instead of being left behind as a blank line, so deleting a line
        twice never leaves a growing field of empty rows. One undo step. The
        caret lands at the start of the line that took its place; when the last
        line goes, it lands at the end of the new last line. A one-line note is
        emptied, never removed: the buffer always has a line to put a caret on.
        """
        self._close_run()
        line_number = self.cursor.line
        if len(self.lines) == 1:
            if not self.lines[0]:
                return
            self._push_undo()
            self.lines[0] = ""
            self.cursor = Pos(0, 0)
            self.anchor = None
            self._close_run()
            return
        self._push_undo()
        del self.lines[line_number]
        if line_number < len(self.lines):
            self.cursor = Pos(line_number, 0)
        else:
            last = len(self.lines) - 1
            self.cursor = Pos(last, len(self.lines[last]))
        self.anchor = None
        self._close_run()

    # -- movement -----------------------------------------------------------

    def _begin_move(self, extend: bool) -> None:
        """Start a movement: keep the anchor when extending, drop it otherwise."""
        self._close_run()
        if extend:
            if self.anchor is None:
                self.anchor = self.cursor
        else:
            self.anchor = None

    def _line_view(self, width: int) -> tuple[str, list[tuple[int, int]], int, int]:
        """``(text, spans, span_index, display_col)`` for the caret's line."""
        text = self.lines[self.cursor.line]
        spans = wrap_line(text, width)
        index = _span_index(spans, self.cursor.col)
        goal = cell_len(text[spans[index][0] : self.cursor.col])
        return text, spans, index, goal

    def left(self) -> None:
        """Move one code point left; a selection collapses to its start."""
        self._close_run()
        selected = self.selection()
        self.anchor = None
        if selected is not None:
            self.cursor = selected[0]
            return
        line_number = self.cursor.line
        col = self.cursor.col
        if col > 0:
            self.cursor = Pos(line_number, col - 1)
        elif line_number > 0:
            self.cursor = Pos(line_number - 1, len(self.lines[line_number - 1]))

    def right(self) -> None:
        """Move one code point right; a selection collapses to its end."""
        self._close_run()
        selected = self.selection()
        self.anchor = None
        if selected is not None:
            self.cursor = selected[1]
            return
        line_number = self.cursor.line
        col = self.cursor.col
        if col < len(self.lines[line_number]):
            self.cursor = Pos(line_number, col + 1)
        elif line_number < len(self.lines) - 1:
            self.cursor = Pos(line_number + 1, 0)

    def word_right(self, extend: bool = False) -> None:
        """Move to the end of the next word, across line ends.

        A word is a maximal run of ASCII letters/digits/underscore; punctuation
        and whitespace separate words; each CJK character, and any other
        non-ASCII letter, is a word on its own. From inside a word this goes to
        that word's end; from a gap it skips the gap first. A selection is
        dropped and motion starts from the caret, as it does for ``up``/``down``.
        """
        self._begin_move(extend)
        self.cursor = _word_right_pos(self.lines, self.cursor)

    def word_left(self, extend: bool = False) -> None:
        """Move to the start of the previous word, across line ends."""
        self._begin_move(extend)
        self.cursor = _word_left_pos(self.lines, self.cursor)

    def _delete_range(self, start: Pos, end: Pos) -> None:
        """Delete ``start..end`` in order, joining lines; the caller snapshots."""
        if start.line == end.line:
            line = self.lines[start.line]
            self.lines[start.line] = line[: start.col] + line[end.col :]
            return
        head = self.lines[start.line][: start.col]
        tail = self.lines[end.line][end.col :]
        self.lines[start.line] = head + tail
        del self.lines[start.line + 1 : end.line + 1]

    def delete_word_left(self) -> None:
        """Delete back to the start of the previous word, in one undo step.

        The same word rule as ``word_left``: one word, one punctuation gap, and
        a line join if the word starts on the line above. A selection is deleted
        instead, as one step. At the start of the note there is nothing to
        delete: no snapshot, no undo entry.
        """
        self._close_run()
        if self.selection() is not None:
            self._push_undo()
            self._delete_selection()
            return
        target = _word_left_pos(self.lines, self.cursor)
        if target == self.cursor:
            return
        self._push_undo()
        self._delete_range(target, self.cursor)
        self.cursor = target
        self.anchor = None

    def delete_word_right(self) -> None:
        """Delete to the end of the next word, in one undo step.

        The mirror of ``delete_word_left``: the word under or after the caret,
        the gap before it, and a line join if the word ends on the line below.
        """
        self._close_run()
        if self.selection() is not None:
            self._push_undo()
            self._delete_selection()
            return
        target = _word_right_pos(self.lines, self.cursor)
        if target == self.cursor:
            return
        self._push_undo()
        self._delete_range(self.cursor, target)
        self.anchor = None

    def paragraph_up(self, extend: bool = False) -> None:
        """Move to the previous blank line or day marker, clamped at the top.

        The caret lands in column 0 of the boundary line. When there is no
        boundary above, it goes to the start of the note; on the first line it
        stays.
        """
        self._begin_move(extend)
        for index in range(self.cursor.line - 1, -1, -1):
            if _is_paragraph_break(self.lines[index]):
                self.cursor = Pos(index, 0)
                return
        if self.cursor.line > 0:
            self.cursor = Pos(0, 0)

    def paragraph_down(self, extend: bool = False) -> None:
        """Move to the next blank line or day marker, clamped at the bottom.

        The mirror of ``paragraph_up``: column 0 of the boundary line, the last
        line when there is no boundary below, and no move on the last line.
        """
        self._begin_move(extend)
        for index in range(self.cursor.line + 1, len(self.lines)):
            if _is_paragraph_break(self.lines[index]):
                self.cursor = Pos(index, 0)
                return
        last = len(self.lines) - 1
        if self.cursor.line < last:
            self.cursor = Pos(last, 0)

    def up(self, width: int, extend: bool = False) -> None:
        """Move one visual row up, keeping the display column when possible."""
        self._begin_move(extend)
        line_number = self.cursor.line
        text, spans, index, goal = self._line_view(width)
        if index > 0:
            start, end = spans[index - 1]
            self.cursor = _pos_in_span(text, line_number, start, end, goal)
        elif line_number > 0:
            previous = line_number - 1
            previous_text = self.lines[previous]
            spans = wrap_line(previous_text, width)
            start, end = spans[-1]
            self.cursor = _pos_in_span(previous_text, previous, start, end, goal)

    def down(self, width: int, extend: bool = False) -> None:
        """Move one visual row down, keeping the display column when possible."""
        self._begin_move(extend)
        line_number = self.cursor.line
        text, spans, index, goal = self._line_view(width)
        if index < len(spans) - 1:
            start, end = spans[index + 1]
            self.cursor = _pos_in_span(text, line_number, start, end, goal)
        elif line_number < len(self.lines) - 1:
            following = line_number + 1
            following_text = self.lines[following]
            spans = wrap_line(following_text, width)
            start, end = spans[0]
            self.cursor = _pos_in_span(following_text, following, start, end, goal)

    def home(self, extend: bool = False, *, width: int | None = None) -> None:
        """Move to the start of the line, or of the current visual row.

        The contract's signature takes no width, so without one this is the
        start of the logical line. Pass ``width`` and it becomes the start of
        the wrapped row the caret is on, which is what ``home`` means on screen.
        """
        self._begin_move(extend)
        line_number = self.cursor.line
        col = 0
        if width is not None:
            _, spans, index, _ = self._line_view(width)
            col = spans[index][0]
        self.cursor = Pos(line_number, col)

    def end(self, extend: bool = False, *, width: int | None = None) -> None:
        """Move to the end of the line, or of the current visual row.

        See ``home``: ``width`` turns the logical line end into the wrapped row
        end without changing the frozen three-argument call shape.
        """
        self._begin_move(extend)
        line_number = self.cursor.line
        text = self.lines[line_number]
        col = len(text)
        if width is not None:
            _, spans, index, _ = self._line_view(width)
            col = spans[index][1]
        self.cursor = Pos(line_number, col)

    def line_home(self, extend: bool = False) -> None:
        """Move to the first non-blank cell of the logical line.

        "Non-blank" is the first character that is not a space. Pressing it
        again while the caret is still there goes to column 0, and a third press
        toggles back: the buffer remembers where the last press landed, so the
        shell needs no state and no timer. A line with no leading spaces, or a
        blank line, is already at column 0 on the first press. The logical line
        is used, wrapped or not.
        """
        self._begin_move(extend)
        line = self.cursor.line
        text = self.lines[line]
        first = len(text) - len(text.lstrip(" "))
        target = Pos(line, first)
        if first > 0 and self._home_at == target and self.cursor == target:
            self._home_at = None
            self.cursor = Pos(line, 0)
            return
        self._home_at = target if first > 0 else None
        self.cursor = target

    def line_end(self, extend: bool = False) -> None:
        """Move to the end of the logical line, wrapped or not.

        The counterpart of ``line_home``: it always goes to the last character
        of the line, never to the end of the wrapped row the caret is on. The
        row-wise ``end(width=...)`` stays for callers that want that.
        """
        self._begin_move(extend)
        line = self.cursor.line
        self.cursor = Pos(line, len(self.lines[line]))

    def note_home(self, extend: bool = False) -> None:
        """Move to the very top of the note."""
        self._begin_move(extend)
        self.cursor = Pos(0, 0)

    def note_end(self, extend: bool = False) -> None:
        """Move to the very end of the last line."""
        self._begin_move(extend)
        line_number = len(self.lines) - 1
        self.cursor = Pos(line_number, len(self.lines[line_number]))

    def page(self, delta: int, width: int, viewport: int, extend: bool = False) -> None:
        """Move ``delta`` pages of ``viewport - 3`` visual rows, saving column."""
        self._close_run()
        if delta == 0:
            return
        rows = visual_rows(self.lines, width)
        row = _row_index(rows, self.cursor)
        line_number, start, _ = rows[row]
        column = cell_len(self.lines[line_number][start : self.cursor.col])
        step = max(1, viewport - 3)
        target = max(0, min(len(rows) - 1, row + delta * step))
        self._begin_move(extend)
        line_number, start, end = rows[target]
        self.cursor = _pos_in_span(self.lines[line_number], line_number, start, end, column)

    def goto(self, pos: Pos, extend: bool = False) -> None:
        """Put the caret at ``pos``, clamped into the document."""
        self._begin_move(extend)
        self.cursor = _clamp_pos(self.lines, pos)

    # -- selection ----------------------------------------------------------

    def select_all(self) -> None:
        """Select the whole note, caret at the end."""
        self._close_run()
        self.anchor = Pos(0, 0)
        line_number = len(self.lines) - 1
        self.cursor = Pos(line_number, len(self.lines[line_number]))

    def select_line(self) -> None:
        """Select the current line's text, caret at its end."""
        self._close_run()
        self.anchor = Pos(self.cursor.line, 0)
        self.cursor = Pos(self.cursor.line, len(self.lines[self.cursor.line]))

    def select_word(self, pos: Pos | None = None) -> None:
        """Select the word under ``pos`` (default: the caret), caret at its end.

        The word is the one ``word_left``/``word_right`` move over: a maximal
        run of ASCII letters/digits/underscore, or one non-ASCII letter (each CJK
        character is its own word); punctuation, whitespace and symbols are not
        words. A caret at the end of a word selects that word and not the next;
        a caret inside a word selects the whole word. The anchor goes to the
        word's first character and the caret to its end — the editor convention a
        double-click expects.

        Nothing under the caret (an empty line, whitespace, a symbol, an emoji or
        a line end past the text) clears the selection instead of leaving an
        empty range, so a double-click on blank paper never leaves a zero-width
        selection behind; the caret does not move in that case.
        """
        self._close_run()
        target = _clamp_pos(self.lines, self.cursor if pos is None else pos)
        text = self.lines[target.line]
        span = _word_span_before(text, target.col)
        if span is None and target.col < len(text) and _is_word_start(text[target.col]):
            span = _word_span_at(text, target.col)
        if span is None:
            self.clear_selection()
            return
        start, end = span
        self.anchor = Pos(target.line, start)
        self.cursor = Pos(target.line, end)

    def clear_selection(self) -> None:
        """Drop the selection without moving the caret or touching text."""
        self._close_run()
        self.anchor = None


# ---------------------------------------------------------------------------
# span helpers
# ---------------------------------------------------------------------------


def _span_index(spans: Sequence[tuple[int, int]], col: int) -> int:
    """Index of the span that holds ``col``; a boundary belongs to the next."""
    for index, (start, end) in enumerate(spans):
        if start <= col < end:
            return index
    return max(0, len(spans) - 1)
