"""The exact v0.4 frame: one note, one rail, no boxes.

``render_frame`` is a pure function of the note, the buffer position, the rail
projection and the clock. It paints one screen and returns it as ``height``
Rich ``Text`` rows, each exactly ``width`` cells, so the app, the CLI preview and
the real-TTY check all agree cell for cell.

Only the visible window is touched. With a :class:`RenderCache` -- built off the
UI thread, beside the rail -- the caret row, the scroll anchor and the sticky
day marker are O(1)/O(log n) lookups, so a 50,000-line note composes the same 18
lines as a five-line one. Without a cache (preview, CLI, first paint, tests) a
lazy scan of the visible window is the fallback and stays correct. Every width
is measured in terminal cells with ``textutil``/``rich.cells``, never in code
points: a CJK line wraps by cells, and a wide glyph or an emoji never spills a
cell or gets truncated away.

Layout, at every size:

* two columns of outer padding;
* ``helm`` bold at the left, the lowercase clock at the right, one faint rule;
* an optional danger line under the rule, an optional search band, then the
  sticky day marker with ``ctrl-t today`` (the date is dropped when the note
  already shows it);
* the note in a two-cell cursor gutter, soft-wrapped to the column; the accent
  ``▌`` sits on the caret's own visual row and nowhere else;
* a 36-column rail panel at >= 108 columns, else a two- or three-row ``NEXT``
  strip above the footer;
* one faint rule above the footer at every size; keys in bold body, labels
  muted. The accent belongs to the cursor gutter and today's timed rail row.

Below 60x18 the layout is abandoned for the padded resize notice. A read-only
frame (an unreadable note) paints the error as the body: no ghost, no caret, no
rail. The renderer never raises and never emits ANSI itself: it builds ``Text``,
the app decides how to paint it.
"""

from __future__ import annotations

import re
from bisect import bisect_right
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from itertools import islice

from rich.cells import cell_len
from rich.text import Text

from .note import ARCHIVE_MARKER, parse_marker
from .notebuf import Pos, row_count, scroll_for, wrap_line
from .noterail import Rail, RailRow
from .textutil import fit, truncate
from .theme import DARK, Palette

try:  # the one sanitiser, owned by the data stream
    from .textutil import sanitize_text as _clean
except ImportError:  # pragma: no cover - only until that module lands

    def _clean(text: str) -> str:
        """Strip C0/C1 controls and expand tabs; no control byte reaches a frame."""
        if not text:
            return text
        expanded = text.replace("\t", "  ")
        return "".join(
            char
            for char in expanded
            if not (ord(char) < 32 or 0x7F <= ord(char) <= 0x9F)
        )


__all__ = ["Frame", "RenderCache", "render_frame"]

MIN_WIDTH = 60
MIN_HEIGHT = 18
PAD = 2
#: The cursor column: one accent cell and one space, inside the outer padding.
GUTTER = 2

PANEL_MIN_WIDTH = 108
PANEL_WIDTH = 36
DIVIDER = 1
#: Air between the last body cell and the ``│``, so no text touches the rule.
GUTTER_BEFORE_DIVIDER = 2
STRIP_MIN_WIDTH = 80
STRIP_ROWS = 3
STRIP_ROWS_SMALL = 2

#: The rail's `when` column: wide enough for `fri 10:00`, `3d late`, `all day`.
WHEN_COLUMN = 10

#: The keys card: a fixed key column, then the label, at every column count.
KEY_COLUMN = 18
#: `ctrl-backspace` (14) plus one cell: the widest key the v0.5 card teaches
#: must not push its own label out of alignment.
KEY_COLUMN_TWO = 15
#: The 60-column two-column card: the same 15-cell key column, leaving 12 cells
#: for the short label in each 27-cell half of the 56-cell card body.
KEY_COLUMN_COMPACT = 15
CARD_TWO_COLUMN_MIN = 72

#: A search shorter than this is silent: no counter, no `no match`.
SEARCH_FLOOR = 3

GHOST = "type here"
# The rail computes its designed empty state during ``build_rail`` and carries
# it on ``Rail.message``. A first frame may hold a bare ``Rail(())``; the
# generic line is the cheap fallback, so the renderer never re-parses the note.
EMPTY_MESSAGE = "no dates yet — add one to a line"
STALE_DAYS = 7

#: ``RenderCache.build`` sentinel: one visual row per logical line.
NO_WRAP = 0

_STRIKE = " strike"


@dataclass(frozen=True)
class FrameRow:
    """One visible note row, and where it sits in the note and on the screen.

    ``start``/``end`` are code points in ``lines[line]``; ``x`` is the screen
    cell the code point at ``start`` is painted in. A click at ``(screen_row,
    x)`` is therefore ``(line, start)`` with no second wrap: the shell walks
    the span's cells from ``x`` to find the column. ``indent`` is the
    hanging-indent padding folded into ``x`` (zero when the row starts flush).
    """

    screen_row: int
    line: int
    start: int
    end: int
    x: int
    indent: int


@dataclass
class Frame:
    """One composed screen: exact rows, the adjusted scroll, the caret cell.

    ``rows`` covers the note's body rows only, top to bottom, one entry per
    visible visual row -- never a header, a rail or a footer row. ``selection``
    is the buffer's selection as ``(start, end)``, normalised and clamped into
    the note, or ``None``. It is reported even while a transient owns the
    keyboard and the slab is not painted, so the shell always knows what a copy
    would take.
    """

    lines: list[Text]
    scroll: int
    caret: tuple[int, int] | None
    rows: tuple[FrameRow, ...] = ()
    selection: tuple[Pos, Pos] | None = None


@dataclass(frozen=True)
class RenderCache:
    """The note's geometry, computed once off the UI thread.

    ``rows_before[i]`` is the number of visual rows above line ``i``; its length
    is ``len(lines) + 1`` and the last entry is the note's total row count.
    ``capture`` is the last blank line of today's block, ``stale`` maps a line to
    its age in days, and ``markers`` is the governing day marker per line.

    Every field is a prefix or a point lookup: typing at line ``L`` changes the
    text but not ``rows_before[L]``, which is exactly what a keystroke needs.
    Whole-buffer moves, a reload or an undo rebuild the cache in the worker.
    """

    rows_before: tuple[int, ...]
    capture: int | None
    stale: Mapping[int, int]
    markers: tuple[date | None, ...]
    #: The wrap width the row counts were measured at, or ``NO_WRAP``.
    width: int = NO_WRAP
    #: Widest line in cells; lets an unwrapped cache serve any wide enough frame.
    longest: int = 0

    @classmethod
    def build(
        cls,
        lines: Sequence[str],
        now: datetime,
        width: int | None = None,
    ) -> RenderCache:
        """One O(n) pass: row prefix, capture line, stale ages and day markers.

        ``width`` is the note's text width in cells. Without it the cache counts
        one row per line and records the longest line, so a frame whose text
        column is at least that wide can still use it -- and anything narrower
        falls back to the lazy scan instead of lying about the caret row.
        """
        measured = NO_WRAP if width is None else max(1, int(width))
        today = now.date()
        rows_before: list[int] = [0]
        markers: list[date | None] = []
        stale: dict[int, int] = {}
        marker: date | None = None
        today_index: int | None = None
        block_end: int | None = None
        archive_seen = False
        longest = 0
        rows = 0

        for index, text in enumerate(lines):
            stripped = text.strip()
            lower = stripped.lower()

            if lower == ARCHIVE_MARKER:
                archive_seen = True
                if today_index is not None and block_end is None:
                    block_end = index
                marker = None
                markers.append(None)
            elif stripped.startswith("#") and not archive_seen:
                day = parse_marker(text, today)
                if day is not None:
                    marker = day
                    if day == today:
                        # A note can span years, so several markers may resolve
                        # to today. Today's block is the last one; the last
                        # marker wins and its block starts the capture search.
                        today_index = index
                        block_end = None
                    elif today_index is not None and block_end is None:
                        block_end = index
                markers.append(marker)
            else:
                markers.append(marker)
                if marker is not None and stripped:
                    age = (today - marker).days
                    if (
                        age > STALE_DAYS
                        and not _BOX_DONE.match(text)
                        and not _has_schedule(text)
                    ):
                        stale[index] = age

            if measured == NO_WRAP:
                count = 1
                # A hanging indent narrows a bulleted line's wrap, so the
                # one-row promise needs room for the marker too; over-rejecting
                # only falls back to the lazy scan, which is always right.
                longest = max(longest, cell_len(text) + _marker_cells(text))
            else:
                count = _rows_of(text, measured)
            rows += count
            rows_before.append(rows)

        capture: int | None = None
        if today_index is not None:
            end = len(lines) if block_end is None else block_end
            last = end - 1
            if last > today_index and not lines[last].strip():
                capture = last
        if capture is None and len(lines) == 1 and not lines[0].strip():
            capture = 0
        return cls(
            rows_before=tuple(rows_before),
            capture=capture,
            stale=stale,
            markers=tuple(markers),
            width=measured,
            longest=longest,
        )

    def fits(self, lines: Sequence[str], text_width: int) -> bool:
        """True when this cache's row counts are valid for ``text_width``."""
        if len(self.rows_before) != len(lines) + 1:
            return False
        if len(self.markers) != len(lines):
            return False
        if self.width == NO_WRAP:
            return self.longest <= text_width
        return self.width == text_width


# ---------------------------------------------------------------------------
# small text helpers
# ---------------------------------------------------------------------------


def _pad_text(out: Text, width: int) -> Text:
    """Truncate or pad ``out`` in place to exactly ``width`` cells."""
    if width <= 0:
        out.truncate(0)
        return out
    cells = cell_len(out.plain)
    if cells > width:
        out.truncate(width)
        cells = cell_len(out.plain)
    if cells < width:
        out.append(" " * (width - cells))
    return out


def _clock(now: datetime) -> str:
    """``thu 3 dec · 09:41`` — lowercase, no locale surprises, no zero pad.

    The note's own ``## thu 03 dec`` is the user's text and is never rewritten;
    the chrome around it uses an unpadded day so the two cannot be mistaken for
    the same object.
    """
    return f"{now:%a} {now.day} {now:%b}".lower() + f" · {now:%H:%M}"


def _day_label(day: date) -> str:
    """``thu 3 dec`` for chrome; the note's own ``## thu 03 dec`` is not rewritten."""
    return f"{day:%a} {day.day} {day:%b}".lower()


def _wrap_words(text: str, width: int) -> list[str]:
    """Greedy word wrap to ``width`` cells; never raises, never overflows."""
    if width <= 0:
        return []
    words = text.split()
    if not words:
        return [""]
    rows: list[str] = []
    current = ""
    for word in words:
        candidate = word if not current else f"{current} {word}"
        if cell_len(candidate) <= width:
            current = candidate
            continue
        if current:
            rows.append(current)
        current = truncate(word, width)
    if current:
        rows.append(current)
    return rows


# ---------------------------------------------------------------------------
# styling the note line
# ---------------------------------------------------------------------------

# Date, time, repeat, tag and checkbox spans. This is presentation only: the
# parser in ``note.py`` decides what a line means; the renderer only needs to
# know which cells were lifted out so they can be quiet.
_TOKEN_RE = re.compile(
    r"(?i)"
    r"(?P<box>^- \[[ xX]\] ?)"
    r"|(?P<done>@done\s+\d{4}-\d{2}-\d{2})"
    r"|(?P<tag>#[\w-]+)"
    r"|(?P<repeat>\b(?:every\s+[a-z]+(?:[\s,]+[a-z]+)*|daily|weekly|monthly)\b)"
    r"|(?P<date>\b\d{4}-\d{2}-\d{2}\b)"
    r"|(?P<time>\b\d{1,2}:[0-5]\d\b)"
    r"|(?P<ampm>\b\d{1,2}\s?(?:am|pm)\b)"
    r"|(?P<monthday>\b(?:\d{1,2}\s+(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?"
    r"|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?"
    r"|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)|(?:jan(?:uary)?|feb(?:ruary)?"
    r"|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?"
    r"|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\s+\d{1,2})\b)"
    r"|(?P<word>\b(?:today|tomorrow|mon(?:day)?|tue(?:s(?:day)?)?"
    r"|wed(?:nesday)?|thu(?:rs(?:day)?)?|fri(?:day)?|sat(?:urday)?"
    r"|sun(?:day)?)\b)"
)

_WHISPER_GROUPS = ("box", "done", "tag")
_QUIET_GROUPS = ("repeat", "date", "time", "ampm", "monthday", "word")
_SCHEDULE_GROUPS = frozenset(("repeat", "date", "time", "ampm", "monthday", "word"))

# `- [x] ` is the only thing that makes a line "done" for styling; the parser
# stays the authority on behaviour, the renderer only needs the box.
_BOX_DONE = re.compile(r"^- \[[xX]\]")

#: The bullet a wrapped line hangs under: `- [ ] `, `- [x] ` or `- ` at the
#: line's first cell. The marker itself stays on the first row, at the gutter.
_HANGING_RE = re.compile(r"^- \[[ xX]\] |^- ")


def _marker_cells(text: str) -> int:
    """Width of the bullet a line starts with, in cells; zero when none."""
    # Every bullet starts with "- ": one C-level check keeps a plain line out
    # of the regex, which is the whole cost of the row count at 50k lines.
    if not text.startswith("- "):
        return 0
    match = _HANGING_RE.match(text)
    return cell_len(match.group(0)) if match is not None else 0


def _hanging_indent(text: str, width: int) -> int:
    """Cells a wrapped continuation row is indented, under the marker's text.

    Zero for a line with no bullet, and clamped to half the text column so a
    hanging indent can never eat the row it is hanging (and the effective wrap
    width stays at least half the column).
    """
    if width <= 0 or not text.startswith("- "):
        return 0
    return min(_marker_cells(text), width // 2)


def _line_width(text: str, width: int) -> int:
    """The wrap width for one line: the column less its hanging indent.

    A bulleted line wraps ``indent`` cells early, so a continuation row painted
    ``indent`` spaces in still fits the column exactly. One rule for every
    caller: the caret, the cache, the visible window and the mouse all count
    the same rows.
    """
    width = max(1, width)
    indent = _hanging_indent(text, width)
    return width - indent if indent else width


def _rows_of(text: str, width: int) -> int:
    """Visual rows a line occupies, hanging indent included.

    A line that is not a bullet cannot hang, so it goes straight to the row
    count: the caret's uncached scan wraps 50,000 lines, and a plain line must
    not pay for an indent it cannot have.
    """
    if text.startswith("- "):
        return row_count(text, _line_width(text, width))
    return row_count(text, width)


def _has_schedule(text: str) -> bool:
    """True when the line carries a date, a time or a repeat (cheaply).

    ``note.stale_age`` excludes any line whose parsed ``due`` or ``repeat`` is
    set; every token that can produce one is in ``_TOKEN_RE``, so a match here
    is the same exclusion without paying for a full parse on every visible row.
    """
    for match in _TOKEN_RE.finditer(text):
        if match.lastgroup in _SCHEDULE_GROUPS:
            return True
    return False


def _kind_of(text: str, today: date) -> str:
    """The only line kinds the renderer styles differently from body text."""
    stripped = text.strip()
    if stripped.lower() == ARCHIVE_MARKER:
        return "marker"
    if stripped.startswith("#") and parse_marker(text, today) is not None:
        return "marker"
    if _BOX_DONE.match(text):
        return "task-done"
    return "prose"


def _token_spans(text: str, palette: Palette) -> list[tuple[int, int, str]]:
    spans: list[tuple[int, int, str]] = []
    for match in _TOKEN_RE.finditer(text):
        group = match.lastgroup
        if group in _WHISPER_GROUPS:
            spans.append((match.start(), match.end(), palette.whisper))
        elif group in _QUIET_GROUPS:
            spans.append((match.start(), match.end(), palette.quiet))
    return spans


def _base_style(kind: str, stale: int | None, palette: Palette) -> str:
    if kind == "task-done":
        return palette.done + _STRIKE
    if kind == "marker":
        return palette.quiet
    if stale is not None:
        return palette.stale
    return palette.body


def _styled_slice(
    text: str,
    start: int,
    end: int,
    base: str,
    spans: Sequence[tuple[int, int, str]],
) -> Text:
    """One visual row of a line, with the token spans that fall inside it."""
    if not spans:
        return Text(_clean(text[start:end]), style=base)
    out = Text()
    index = start
    for span_start, span_end, style in spans:
        if span_end <= start:
            continue
        if span_start >= end:
            break
        cut_start = max(span_start, start)
        cut_end = min(span_end, end)
        if cut_start > index:
            out.append(_clean(text[index:cut_start]), style=base)
        out.append(_clean(text[cut_start:cut_end]), style=style)
        index = cut_end
    if index < end:
        out.append(_clean(text[index:end]), style=base)
    return out


# ---------------------------------------------------------------------------
# the selection
# ---------------------------------------------------------------------------


def _clamp_pos(pos: Pos, lines: Sequence[str]) -> Pos:
    """``pos`` inside the document, never raising."""
    if not lines:
        return Pos(0, 0)
    line = max(0, min(pos.line, len(lines) - 1))
    return Pos(line, max(0, min(pos.col, len(lines[line]))))


def _normalise_selection(
    anchor: Pos | None,
    cursor: Pos,
    lines: Sequence[str],
) -> tuple[Pos, Pos] | None:
    """The ordered, clamped selection, or ``None`` when nothing is selected."""
    if anchor is None or not lines:
        return None
    start = _clamp_pos(anchor, lines)
    end = _clamp_pos(cursor, lines)
    if start == end:
        return None
    return (start, end) if start < end else (end, start)


def _selection_span(
    selection: tuple[Pos, Pos] | None,
    line: int,
    start: int,
    end: int,
    length: int,
) -> tuple[int, int] | None:
    """The selected code points inside one visual row's ``(start, end)`` span.

    The same maths for a whole line, one wrapped row, a CJK row or a row that
    starts mid-line: intersect the selection with the row and paint nothing if
    the intersection is empty. A selected empty line paints nothing, and a
    selection that reaches the end of a line never paints its newline.
    """
    if selection is None:
        return None
    first, last = selection
    if line < first.line or line > last.line:
        return None
    left = first.col if line == first.line else 0
    right = last.col if line == last.line else length
    low = max(start, left)
    high = min(end, right)
    if high <= low:
        return None
    return low, high


def _selected_style(style: str, palette: Palette) -> str:
    """A token's style on the selection slab: foreground kept, faint lifted.

    ``faint`` is 1.88:1 on the slab, so a selected bracket or tag is painted
    ``muted`` (4.89:1) instead: selected text is read, not merely marked. In
    mono there is no slab and no lift beyond the styles that exist.
    """
    foreground = palette.quiet if style == palette.whisper else style
    return f"{foreground} {palette.selection}".strip()


def _selected_slice(
    text: str,
    start: int,
    end: int,
    base: str,
    spans: Sequence[tuple[int, int, str]],
    selected: tuple[int, int],
    palette: Palette,
) -> Text:
    """One visual row with the selected cells carrying the slab.

    Built the same way as :func:`_styled_slice` — same order, same runs — so a
    row with a selection differs from a row without one only in the styles of
    the cells inside the selection.
    """
    sel_start, sel_end = selected
    out = Text()

    def paint(piece_start: int, piece_end: int, style: str) -> None:
        if piece_end <= piece_start:
            return
        low = max(piece_start, sel_start)
        high = min(piece_end, sel_end)
        if high <= low:
            out.append(_clean(text[piece_start:piece_end]), style=style)
            return
        if low > piece_start:
            out.append(_clean(text[piece_start:low]), style=style)
        out.append(_clean(text[low:high]), style=_selected_style(style, palette))
        if high < piece_end:
            out.append(_clean(text[high:piece_end]), style=style)

    index = start
    for span_start, span_end, style in spans:
        if span_end <= start:
            continue
        if span_start >= end:
            break
        cut_start = max(span_start, start)
        cut_end = min(span_end, end)
        if cut_start > index:
            paint(index, cut_start, base)
        paint(cut_start, cut_end, style)
        index = cut_end
    if index < end:
        paint(index, end, base)
    return out


# ---------------------------------------------------------------------------
# scroll and the visible window
# ---------------------------------------------------------------------------


def _wrap_rows(text: str, width: int) -> list[tuple[int, int]]:
    """Span list for one line; a line that fits never pays for a wrap scan.

    The guard is in cells, not code points: a 40-character CJK line is 80
    cells, and at a 54-cell column it must wrap instead of being cut. The spans
    themselves are ``notebuf.wrap_line``'s -- the one wrap rule -- at the line's
    own wrap width, which is the column less any hanging indent.
    """
    wrap = _line_width(text, width)
    if cell_len(text) <= wrap:
        return [(0, len(text))]
    return wrap_line(text, wrap)


def _row_in_line(text: str, width: int, col: int) -> tuple[int, int]:
    """Visual row index inside a line, and the caret's display column."""
    wrap = _line_width(text, width)
    if cell_len(text) <= wrap:
        return 0, cell_len(text[:col])
    rows = wrap_line(text, wrap)
    for index, (start, end) in enumerate(rows):
        if start <= col < end:
            return index, cell_len(text[start:col])
    if not rows:
        return 0, 0
    start, _ = rows[-1]
    return len(rows) - 1, cell_len(text[start:col])


def _caret_cell(text: str, start: int, end: int, col: int, limit: int) -> int:
    """Display cell of the caret inside its row, never inside a wide glyph.

    ``limit`` is the last cell the caret may occupy in the row. When the
    caret's own cell is past it -- the end of a row whose last glyph is wide --
    the cell steps back to the last glyph boundary at or before the limit, so
    the hardware caret never parks on the second half of a character.
    """
    cells = cell_len(text[start:col])
    if cells <= limit:
        return cells
    cells = 0
    index = start
    while index < end:
        size = cell_len(text[index])
        if cells + size > limit:
            break
        cells += size
        index += 1
    return cells


def _cursor_visual(lines: Sequence[str], width: int, cursor: Pos) -> tuple[int, int]:
    """Absolute visual row of the caret, and its row inside its own line."""
    row = 0
    for index in range(min(cursor.line, len(lines))):
        row += _rows_of(lines[index], width)
    in_line, _ = _row_in_line(lines[cursor.line], width, cursor.col)
    return row + in_line, in_line


def _anchor_back(
    lines: Sequence[str],
    width: int,
    cursor_line: int,
    in_line: int,
    rows_back: int,
) -> tuple[int, int]:
    """``(line, row_offset)`` for ``scroll``, walking up from the caret.

    ``rows_back`` is ``cursor_row - scroll``. ``scroll_for`` keeps it inside a
    body height, so this walks at most a viewport's worth of rows and never
    scans from the top of the note; the pair is exactly what ``_anchor``
    returns. A caller whose scroll is further away than that should use
    ``_anchor`` instead (the frame checks before calling).
    """
    if not lines:
        return 0, 0
    line = max(0, min(cursor_line, len(lines) - 1))
    offset = max(0, in_line)
    remaining = max(0, rows_back)
    while remaining > 0:
        if offset > 0:
            offset -= 1
            remaining -= 1
        elif line > 0:
            line -= 1
            offset = max(0, _rows_of(lines[line], width) - 1)
            remaining -= 1
        else:
            return 0, 0
    return line, offset


def _anchor(lines: Sequence[str], width: int, scroll: int) -> tuple[int, int]:
    """``(line, row_offset)`` for absolute visual row ``scroll`` (lazy scan)."""
    if scroll <= 0:
        return 0, 0
    seen = 0
    for index, text in enumerate(lines):
        count = _rows_of(text, width)
        if seen + count > scroll:
            return index, scroll - seen
        seen += count
    return max(0, len(lines) - 1), 0


def _rows_after(
    lines: Sequence[str],
    width: int,
    cursor_line: int,
    in_line: int,
    limit: int,
) -> int:
    """Visual rows below the caret's row, capped at ``limit``.

    This is all the scroll clamp needs to know: when ``limit`` rows remain the
    margin fits and the clamp cannot bite; when fewer remain, the document's
    last row is the one that has to sit on the bottom row. Only the rest of the
    caret's own line and at most ``limit`` following lines are wrapped, so an
    uncached frame never scans the document to find its end.
    """
    if limit <= 0 or cursor_line < 0 or cursor_line >= len(lines):
        return 0
    rows = _rows_of(lines[cursor_line], width) - (in_line + 1)
    index = cursor_line + 1
    while rows < limit and index < len(lines):
        rows += _rows_of(lines[index], width)
        index += 1
    return min(rows, limit)


def _anchor_from_rows(rows_before: Sequence[int], scroll: int) -> tuple[int, int]:
    """``(line, row_offset)`` for ``scroll``, by binary search in the prefix."""
    if scroll <= 0:
        return 0, 0
    line = bisect_right(rows_before, scroll) - 1
    line = max(0, min(line, len(rows_before) - 2))
    return line, max(0, scroll - rows_before[line])


def _visible_rows(
    lines: Sequence[str],
    width: int,
    anchor_line: int,
    anchor_offset: int,
    count: int,
) -> list[tuple[int, int, int]]:
    """The visual rows on screen: ``(line, start, end)``, at most ``count``."""
    rows: list[tuple[int, int, int]] = []
    if count <= 0:
        return rows
    for index in range(anchor_line, len(lines)):
        for offset, (start, end) in enumerate(_wrap_rows(lines[index], width)):
            if index == anchor_line and offset < anchor_offset:
                continue
            rows.append((index, start, end))
            if len(rows) >= count:
                return rows
    return rows


def _marker_for(lines: Sequence[str], index: int, today: date) -> date | None:
    """The nearest day marker at or above a line, resolving years against today."""
    if not lines:
        return None
    for position in range(min(index, len(lines) - 1), -1, -1):
        text = lines[position]
        if text.strip().lower() == ARCHIVE_MARKER:
            return None
        if not text.lstrip().startswith("#"):
            continue
        day = parse_marker(text, today)
        if day is not None:
            return day
    return None


def _capture_line(lines: Sequence[str], today: date, order: Sequence[int]) -> int | None:
    """The capture line among the visible ``order``, or None.

    The note is chronological: the capture line is the last line of today's
    block, so a visible blank line is the capture line only when the next line
    is a day marker, ``## archive`` or the end of the note, and today's marker
    governs it. Restricting the search to the visible window keeps an uncached
    frame O(visible), exactly as the cached one is.
    """
    if not order:
        return None
    marker = _marker_for(lines, order[0], today)
    for index in order:
        text = lines[index]
        if text.strip().lower() == ARCHIVE_MARKER:
            # Everything below the archive is archived, not a day block.
            break
        day = parse_marker(text, today)
        if day is not None:
            marker = day
        if marker != today or text.strip():
            continue
        following = index + 1
        if following >= len(lines):
            return index
        next_text = lines[following]
        if next_text.strip().lower() == ARCHIVE_MARKER:
            return index
        next_day = parse_marker(next_text, today)
        # Several markers may resolve to today (a note crossing years); only a
        # different day after the blank proves this is the end of today's block.
        if next_day is not None and next_day != today:
            return index
    return None


def _stale_map(
    lines: Sequence[str],
    order: Sequence[int],
    now: datetime,
) -> dict[int, int]:
    """Days old for the visible stale lines, found with one upward marker scan.

    Mirrors ``note.stale_age`` (undated, open, not a marker, under a marker
    older than seven days) but only for the window, so a deep scroll never
    rescans the document for every visible row.
    """
    if not order:
        return {}
    today = now.date()
    marker = _marker_for(lines, order[0], today)
    found: dict[int, int] = {}
    for index in order:
        if index < 0 or index >= len(lines):
            continue
        text = lines[index]
        stripped = text.strip()
        if stripped.lower() == ARCHIVE_MARKER:
            marker = None
            continue
        if stripped.startswith("#"):
            day = parse_marker(text, today)
            if day is not None:
                marker = day
                continue
        if marker is None or not stripped:
            continue
        age = (today - marker).days
        if age <= STALE_DAYS:
            continue
        if _BOX_DONE.match(text) or _has_schedule(text):
            continue
        found[index] = age
    return found


# ---------------------------------------------------------------------------
# header, marker, search, error
# ---------------------------------------------------------------------------


def _header(now: datetime, width: int, palette: Palette) -> Text:
    out = Text(" " * PAD)
    out.append("helm", style=palette.strong)
    clock = _clock(now)
    gap = width - PAD - cell_len("helm") - cell_len(clock) - PAD
    out.append(" " * max(1, gap))
    out.append(clock, style=palette.quiet)
    return out


def _rule(width: int, palette: Palette) -> Text:
    cells = max(0, width - 2 * PAD)
    return Text(" " * PAD + "─" * cells, style=palette.whisper)


def _marker_row(
    day: date | None,
    width: int,
    palette: Palette,
    *,
    redundant: bool = False,
    hint: bool = True,
) -> Text:
    """The sticky marker: the day you are in, and how to get back to today.

    ``redundant`` drops the date when the note's first visible row already shows
    it, so the screen never says the same day twice in a row.
    """
    out = Text(" " * PAD)
    label = "" if redundant else (_day_label(day) if day is not None else "top")
    if label:
        out.append(label, style=palette.quiet)
    if hint:
        text = "ctrl-t today"
        gap = width - PAD - cell_len(label) - cell_len(text) - PAD
        out.append(" " * max(1, gap))
        out.append(text, style=palette.quiet)
    return out


def _error_row(message: str, width: int, palette: Palette) -> Text:
    out = Text(" " * PAD)
    out.append(truncate(_clean(message), max(0, width - 2 * PAD)), style=palette.bad)
    return out


def _search_row(
    query: str,
    hits: Sequence[int],
    hit_index: int,
    width: int,
    palette: Palette,
) -> Text:
    query = _clean(query)
    left = Text()
    left.append("find ", style=palette.quiet)
    left.append(query, style=palette.body)
    left.append("█", style=palette.strong)

    if hits:
        current = hit_index + 1 if 0 <= hit_index < len(hits) else 1
        right = Text(f"{current}/{len(hits)}", style=palette.quiet)
        if len(hits) >= 2:
            # The counter alone stopped the newcomer at hit 1. The band teaches
            # its own two keys once there is somewhere to go.
            right.append("  enter next · shift-enter prev", style=palette.quiet)
    elif len(query.strip()) >= SEARCH_FLOOR:
        right = Text("no match · esc", style=palette.quiet)
    else:
        # A query under three characters matches nothing on purpose: say
        # nothing rather than scold a half-typed word.
        right = Text()

    inner = max(0, width - 2 * PAD)
    right_width = cell_len(right.plain)
    if right_width > inner:
        right = Text(truncate(right.plain, inner), style=palette.quiet)
        right_width = cell_len(right.plain)
    left_width = cell_len(left.plain)
    room = max(0, inner - right_width - 2)
    if left_width > room:
        left = Text(truncate(left.plain, room), style=palette.quiet)
        left_width = cell_len(left.plain)

    out = Text(" " * PAD)
    out.append_text(left)
    out.append(" " * max(0, inner - left_width - right_width))
    out.append_text(right)
    return out


# ---------------------------------------------------------------------------
# footer
# ---------------------------------------------------------------------------

_FOOT_FULL: tuple[tuple[str, str], ...] = (
    ("ctrl-d", "done"),
    ("ctrl-f", "find"),
    ("ctrl-r", "rescue"),
    ("ctrl-g", "archive"),
    ("ctrl-n", "next"),
    ("ctrl-z", "undo"),
    ("ctrl-/", "keys"),
    ("ctrl-q", "quit"),
)
_FOOT_MID: tuple[tuple[str, str], ...] = (
    ("ctrl-d", "done"),
    ("ctrl-f", "find"),
    ("ctrl-r", "rescue"),
    ("ctrl-n", "next"),
    ("ctrl-/", "keys"),
    ("ctrl-q", "quit"),
)
_FOOT_SMALL: tuple[tuple[tuple[str, str], ...], ...] = (
    (("ctrl-d", "done"), ("ctrl-f", "find"), ("ctrl-r", "rescue")),
    (("ctrl-n", "next"), ("ctrl-/", "keys"), ("ctrl-q", "quit")),
)


def _keys(
    pairs: Sequence[tuple[str, str]],
    palette: Palette,
    *,
    sep: str = "  ",
) -> Text:
    """Keys in bold body, labels muted: the accent is not chrome."""
    out = Text()
    for index, (key, label) in enumerate(pairs):
        if index:
            out.append(sep)
        out.append(key, style=palette.strong)
        out.append(" ")
        out.append(label, style=palette.quiet)
    return out


_FOOT_READ_ONLY: tuple[tuple[str, str], ...] = (
    ("ctrl-l", "retry"),
    ("ctrl-q", "quit"),
)


def _message_rows(message: str, width: int, count: int, palette: Palette) -> list[Text]:
    """One footer message in the footer's own rows: no stacking, no pane.

    A message longer than the footer wraps by words; the app supplies strings
    short enough for the column they are painted in, so nothing is truncated.
    """
    inner = max(1, width - 2 * PAD)
    pieces: list[str] = []
    for line in _clean(message).splitlines():
        pieces.extend(_wrap_words(line, inner))
    rows = [Text(" " * PAD + piece, style=palette.body) for piece in pieces[:count]]
    while len(rows) < count:
        rows.append(Text())
    return rows


def _footer_rows(
    width: int,
    palette: Palette,
    *,
    read_only: bool = False,
    message: str | None = None,
) -> list[Text]:
    count = 1 if width >= STRIP_MIN_WIDTH else 2
    if message:
        # The footer answers an action with one line; the keys return when it
        # goes away. Nothing stacks and nothing becomes a pane.
        return _message_rows(message, width, count, palette)
    if read_only:
        # Only these two keys do anything: saying `ctrl-d done` here would be a
        # false instruction above a file helm cannot write.
        out = Text(" " * PAD)
        out.append_text(_keys(_FOOT_READ_ONLY, palette))
        return [out]
    if width >= STRIP_MIN_WIDTH:
        pairs = _FOOT_FULL if width >= PANEL_MIN_WIDTH else _FOOT_MID
        one = _keys(pairs, palette)
        if cell_len(one.plain) + PAD > width - PAD:
            # Six pairs with two-cell gaps are 78 cells; at 80 the rule is 76.
            one = _keys(pairs, palette, sep=" ")
        out = Text(" " * PAD)
        out.append_text(one)
        return [out]
    rows: list[Text] = []
    for pairs in _FOOT_SMALL:
        out = Text(" " * PAD)
        out.append_text(_keys(pairs, palette))
        rows.append(out)
    return rows


# ---------------------------------------------------------------------------
# the rail panel and the NEXT strip
# ---------------------------------------------------------------------------


def _rail_row_text(row: RailRow, width: int, palette: Palette) -> Text:
    out = Text("  ")
    timed_today = row.section == "today" and not row.all_day
    when_style = palette.warm if timed_today else palette.quiet
    out.append(fit(_clean(row.when), WHEN_COLUMN), style=when_style)
    out.append("  ")
    title_width = max(0, width - 2 - WHEN_COLUMN - 2)
    out.append(truncate(_clean(row.title), title_width), style=palette.quiet)
    return out


def _empty_message(rail: Rail) -> str:
    """The rail's cached empty state, or the generic line for a bare rail.

    Never scans the note: a 50k-line prose note composes in the same time as a
    five-line one.
    """
    return getattr(rail, "message", "") or EMPTY_MESSAGE


def _iter_rows(rail: Rail) -> Iterable[RailRow]:
    """Every row in section order, without materialising the whole rail."""
    for section in rail.sections:
        yield from section.rows


def _rail_panel_rows(
    rail: Rail,
    width: int,
    height: int,
    palette: Palette,
    hits: set[int] | None = None,
) -> list[Text]:
    rows: list[Text] = []
    if hits is None and rail.is_empty():
        # The message shares the section/row gutter: two cells, never flush
        # against the divider.
        for piece in _wrap_words(_clean(_empty_message(rail)), max(1, width - 2)):
            rows.append(Text("  " + piece, style=palette.quiet))
        return rows[:height]
    first = True
    for section in rail.sections:
        if hits is not None and not any(row.line in hits for row in section.rows):
            continue
        if not first:
            rows.append(Text())
        first = False
        rows.append(Text(f"  {section.label}", style=palette.rail_heading))
        for row in section.rows:
            if hits is not None and row.line not in hits:
                continue
            rows.append(_rail_row_text(row, width, palette))
            if len(rows) >= height:
                return rows[:height]
    return rows[:height]


def _strip_title_width(width: int, *, label: bool) -> int:
    """Cells left for a strip title; the first row reserves room for `NEXT`."""
    reserve = cell_len("NEXT") + GUTTER if label else 0
    return max(1, width - PAD - GUTTER - WHEN_COLUMN - 2 - reserve - PAD)


def _strip_rows(
    rail: Rail,
    width: int,
    count: int,
    palette: Palette,
    hits: set[int] | None = None,
    cursor_line: int | None = None,
) -> list[Text]:
    """`NEXT` strip: `when` at PAD+2, title at PAD+2+WHEN+2, label right-aligned.

    The strip is a window, not the head of the rail: the row holding the caret
    is always one of the visible rows, so ``ctrl-n`` can reach a stale line the
    first three rows would never show. With the caret off the rail the window
    is the head, exactly as before.
    """
    if count <= 0:
        return []
    lead = PAD + GUTTER
    if hits is not None:
        selected = list(islice((row for row in _iter_rows(rail) if row.line in hits), count))
        if not selected:
            return [Text() for _ in range(count)]
    elif rail.is_empty():
        # Wrap whole words into the strip's own rows: a hanging indent at the
        # note's column, never an orphan word on a line of its own.
        pieces = _wrap_words(_clean(_empty_message(rail)), max(1, width - lead - PAD))
        rows = [Text(" " * lead + piece, style=palette.quiet) for piece in pieces[:count]]
        while len(rows) < count:
            rows.append(Text())
        return rows
    else:
        selected = _strip_window(rail, count, cursor_line)

    rows: list[Text] = []
    for index, row in enumerate(selected):
        label = "NEXT" if index == 0 else ""
        timed_today = row.section == "today" and not row.all_day
        when_style = palette.warm if timed_today else palette.quiet
        title_style = palette.strong if row.line == cursor_line else palette.quiet
        out = Text(" " * lead)
        out.append(fit(_clean(row.when), WHEN_COLUMN), style=when_style)
        out.append("  ")
        out.append(
            truncate(_clean(row.title), _strip_title_width(width, label=bool(label))),
            style=title_style,
        )
        if label:
            gap = max(1, width - PAD - cell_len(out.plain) - cell_len(label))
            out.append(" " * gap)
            out.append(label, style=palette.heading)
        rows.append(out)
    while len(rows) < count:
        rows.append(Text())
    return rows


def _strip_window(rail: Rail, count: int, cursor_line: int | None) -> list[RailRow]:
    """The strip's rows, slid so the caret's rail row is visible.

    ``Rail.positions`` makes the caret lookup O(1) and the slice at most
    ``count`` rows; a hand-built rail without positions falls back to a scan,
    and a caret off the rail gets the unchanged head window.
    """
    head = list(islice(_iter_rows(rail), count))
    if cursor_line is None:
        return head
    index = rail.positions.get(cursor_line)
    if index is not None:
        start = max(0, index - count + 1)
        return list(islice(_iter_rows(rail), start, start + count))
    if rail.positions:
        return head
    # A rail constructed by hand (tests, a synthetic frame): one scan.
    window: list[RailRow] = []
    for row in _iter_rows(rail):
        window.append(row)
        if len(window) > count:
            window.pop(0)
        if row.line == cursor_line:
            return list(window)
    return head


# ---------------------------------------------------------------------------
# the keys card
# ---------------------------------------------------------------------------

#: Ordered by what a note needs first. Each entry is
#: ``(key, label, compact label)``. v0.5 combines the fallback spellings into the
#: row of the chord that owns the action -- one row for archive (``alt-r`` in its
#: label), one for undo/redo (``ctrl-y`` in the key, ``alt-z`` in the label), one
#: for copy/cut, one for select all/line -- so the two-column 60-cell card can
#: show every key in twelve rows. A shifted ``ctrl`` chord (``ctrl-shift-r``,
#: ``ctrl-shift-z``) is the same action as its unshifted twin and is not given a
#: row: only Kitty-class terminals encode it, and the ``alt`` spelling is named.
_KEYS_CARD: tuple[tuple[str, str, str], ...] = (
    ("ctrl-d", "done · again reopens", "done / undo"),
    ("ctrl-r", "move to today", "move today"),
    ("ctrl-g", "archive · or alt-r", "archive"),
    ("ctrl-z ctrl-y", "undo · alt-z redo", "undo / redo"),
    ("ctrl-f", "find in the note", "find"),
    ("ctrl-t", "today's capture line", "to today"),
    ("ctrl-n", "next rail row", "next row"),
    ("ctrl-a alt-a", "select all / line", "all / line"),
    ("ctrl-c ctrl-x", "copy · cut", "copy / cut"),
    ("ctrl-v", "paste", "paste"),
    ("ctrl-←/→", "word, left and right", "by word"),
    ("ctrl-backspace", "delete the word left", "word left"),
    ("ctrl-delete", "delete the word right", "word right"),
    ("ctrl-↑/↓", "paragraph, up and down", "paragraph"),
    ("↑ ↓ ← →", "move, line by line", "move"),
    ("shift-arrow", "extend selection", "extend"),
    ("home/end", "line start, end", "line ends"),
    ("pgup/pgdn", "one screen", "a screen"),
    ("alt-↑/↓", "six lines at once", "six lines"),
    ("enter tab", "new line · tab indents", "new line"),
    ("ctrl-s ctrl-l", "save · reload", "save, reload"),
    ("ctrl-o", "overwrite the file", "overwrite"),
    ("ctrl-/ esc", "close", "close"),
    ("ctrl-q", "quit", "quit"),
)


def _card_entry(
    key: str,
    label: str,
    width: int,
    palette: Palette,
    key_column: int,
) -> Text:
    """One card row: the key in a fixed column, the label at the same cell."""
    out = Text()
    out.append(key, style=palette.strong)
    pad = max(1, key_column - cell_len(key))
    out.append(" " * pad)
    out.append(truncate(label, max(0, width - cell_len(key) - pad)), style=palette.quiet)
    return _pad_text(out, width)


def _card_rows(
    width: int,
    height: int,
    palette: Palette,
    *,
    compact: bool = False,
) -> list[Text]:
    """The static keys card: a table, two columns when narrow or wide.

    At 60 columns the card is two deliberate columns with a narrower key
    column and one short label per key; every key is shown, and ``any key
    closes`` moves to the footer, which has the room the body does not. No key
    is ever dropped without saying so.
    """
    rows: list[Text] = []
    if compact:
        # The way out shares the title row, so the card can show every key in
        # the body and the frame's bottom row is never blank.
        title = Text("KEYS", style=palette.heading)
        closing = "any key closes"
        gap = max(1, width - cell_len(title.plain) - cell_len(closing))
        title.append(" " * gap)
        title.append(closing, style=palette.quiet)
        rows.append(title)
    else:
        rows.append(Text("KEYS", style=palette.heading))
    if height <= 1:
        return rows[: max(0, height)]

    if compact:
        column = (width - GUTTER) // 2
        per_column = (len(_KEYS_CARD) + 1) // 2
        rooms = height - 1  # the title is the only reserved row
        for index in range(min(per_column, max(0, rooms))):
            out = Text()
            key, _, short = _KEYS_CARD[index]
            out.append_text(_card_entry(key, short, column, palette, KEY_COLUMN_COMPACT))
            other = index + per_column
            if other < len(_KEYS_CARD):
                key, _, short = _KEYS_CARD[other]
                out.append(" " * GUTTER)
                out.append_text(
                    _card_entry(
                        key,
                        short,
                        width - column - GUTTER,
                        palette,
                        KEY_COLUMN_COMPACT,
                    )
                )
            rows.append(out)
        return rows[:height]

    rooms = height - 2
    if width >= CARD_TWO_COLUMN_MIN:
        column = (width - GUTTER) // 2
        per_column = (len(_KEYS_CARD) + 1) // 2
        for index in range(min(per_column, max(0, rooms))):
            out = Text()
            key, label, _ = _KEYS_CARD[index]
            out.append_text(_card_entry(key, label, column, palette, KEY_COLUMN_TWO))
            other = index + per_column
            if other < len(_KEYS_CARD):
                key, label, _ = _KEYS_CARD[other]
                out.append(" " * GUTTER)
                out.append_text(
                    _card_entry(
                        key,
                        label,
                        width - column - GUTTER,
                        palette,
                        KEY_COLUMN_TWO,
                    )
                )
            rows.append(out)
    else:
        for key, label, _ in _KEYS_CARD[: max(0, rooms)]:
            rows.append(_card_entry(key, label, width, palette, KEY_COLUMN))

    rows.append(Text("any key closes", style=palette.quiet))
    return rows[:height]


# ---------------------------------------------------------------------------
# the note body
# ---------------------------------------------------------------------------


def _note_cell(
    marked: bool,
    piece: Text,
    note_width: int,
    palette: Palette,
    *,
    indent: int = 0,
) -> Text:
    """The two-cell gutter, the hanging indent, then the row's text.

    ``indent`` is the hanging indent of a wrapped continuation row: blank
    cells, never part of the line, so no selection or token span can reach
    them. The accent is one cell and the gutter is never indented.
    """

    cell = Text()
    if marked:
        cell.append("▌", style=palette.warm)
        cell.append(" ")
    else:
        cell.append(" " * GUTTER)
    if indent > 0:
        cell.append(" " * indent)
    cell.append_text(piece)
    return _pad_text(cell, note_width)


def _error_body(error: str | None, note_width: int, palette: Palette) -> list[Text]:
    """The unreadable-note body: the message, then the path, in the note column.

    The path is the body, not a whisper: it is the one fact the reader needs to
    fix the note, so it is ``quiet`` (7.45:1), never ``faint`` (2.86:1).
    """
    text_width = max(1, note_width - GUTTER)
    pieces = (error or "").splitlines() or [""]
    rows: list[Text] = []
    for index, message in enumerate(pieces):
        style = palette.bad if index == 0 else palette.quiet
        piece = Text(truncate(_clean(message.strip()), text_width), style=style)
        rows.append(_note_cell(False, piece, note_width, palette))
    return rows


def _resize_notice(width: int, height: int) -> Frame:
    safe_width = max(0, width)
    rows: list[Text] = [
        Text(fit("  helm", safe_width)),
        Text(fit(f"  needs 60x18 · this is {width}x{height}", safe_width), style=DARK.quiet),
        Text(fit("  resize the window or press ctrl-q", safe_width), style=DARK.quiet),
    ]
    notice = [row for row in rows[: max(0, height)]]
    while len(notice) < height:
        notice.append(Text(" " * safe_width))
    return Frame(lines=[_pad_text(row, safe_width) for row in notice], scroll=0, caret=None)


# ---------------------------------------------------------------------------
# the frame
# ---------------------------------------------------------------------------


def render_frame(
    lines: Sequence[str],
    cursor: Pos,
    anchor: Pos | None,
    rail: Rail,
    now: datetime,
    width: int,
    height: int,
    *,
    scroll: int = 0,
    show_caret: bool = False,
    query: str = "",
    hits: Sequence[int] = (),
    hit_index: int = -1,
    card: bool = False,
    error: str | None = None,
    demo: bool = False,
    search_open: bool = False,
    cache: RenderCache | None = None,
    read_only: bool = False,
    message: str | None = None,
    rail_ready: bool = True,
    margin: int = 0,
) -> Frame:
    """Compose one screen. Exact ``height`` rows, exact ``width`` cells each.

    ``anchor`` is the other end of the selection: ``(anchor, cursor)`` is
    normalised, clamped and painted with a graphite slab while the search band
    is closed. With no selection the frame is byte-identical to one composed
    before the slab existed. ``margin`` is the rows of context kept between the
    caret and the window edge while there is paper beyond it (default 0, the
    v0.4 edge rule); the scroll is clamped to the last full window, so the
    margin collapses at the first and last line instead of showing blank paper.
    ``demo`` still changes nothing: sample data is the CLI's job, and the
    parameter stays because the contract freezes it. ``rail_ready=False`` leaves
    the rail blank: the first frame must not claim "no dates yet" about a note
    whose projection has not been read.
    """
    if width < MIN_WIDTH or height < MIN_HEIGHT:
        return _resize_notice(width, height)

    palette = DARK
    # Read-only: the renderer never mutates the note, and copying 50k lines on
    # every frame would be a scan disguised as hygiene.
    body_lines = lines if lines else [""]
    line_count = len(body_lines)
    today = now.date()

    # -- the caret, clamped into the document ---------------------------------
    cursor_line = min(max(cursor.line, 0), line_count - 1)
    cursor_col = min(max(cursor.col, 0), len(body_lines[cursor_line]))
    caret_pos = Pos(cursor_line, cursor_col)
    selection = _normalise_selection(anchor, caret_pos, body_lines)

    # -- layout budget --------------------------------------------------------
    show_card = bool(card) and not read_only
    if read_only or show_card:
        # No note is on screen: there is nothing a selection could take.
        selection = None
    # At 60 the card needs the sticky-marker row too: 23 keys in two columns
    # plus the title is 13 rows, and hiding a key is worse than hiding a hint
    # that the card itself replaces.
    compact_card = show_card and width < CARD_TWO_COLUMN_MIN
    with_search = (search_open or bool(query)) and not read_only
    searching = with_search and len(query.strip()) >= SEARCH_FLOOR
    panel = width >= PANEL_MIN_WIDTH and not read_only
    strip_rows = 0
    spacer = 0
    if not panel and not show_card and not read_only:
        strip_rows = STRIP_ROWS if width >= STRIP_MIN_WIDTH else STRIP_ROWS_SMALL
        spacer = 0 if width < STRIP_MIN_WIDTH else 1
    footer_rows = 1 if width >= STRIP_MIN_WIDTH else 2
    footer_rule = 1  # one bottom at every size

    fixed = 2  # header + rule
    fixed += 1 if error and not read_only else 0
    fixed += 1 if with_search else 0
    fixed += 0 if compact_card else 1  # sticky marker (the compact card uses it)
    fixed += strip_rows + spacer
    fixed += footer_rule + footer_rows
    body_height = max(1, height - fixed)

    # -- widths ---------------------------------------------------------------
    content_width = max(4, width - 2 * PAD)
    if panel:
        note_width = content_width - (PANEL_WIDTH + DIVIDER + GUTTER_BEFORE_DIVIDER)
    else:
        note_width = content_width
    note_width = max(8, note_width)
    text_width = max(1, note_width - GUTTER)

    # -- body ----------------------------------------------------------------
    body: list[Text] = []
    body_spans: list[tuple[int, int, int, int]] = []
    caret_col: int | None = None
    caret_row_in_body: int | None = None
    marker_day: date | None = None
    marker_redundant = False
    new_scroll = max(0, scroll)

    if read_only:
        body = _error_body(error, note_width, palette)
    elif show_card:
        card_width = note_width if panel else content_width
        body = _card_rows(card_width, body_height, palette, compact=compact_card)
        marker_day = _marker_for(body_lines, 0, today)
    else:
        # The note is never narrowed: a search dims non-matches in place and
        # only the rail narrows to the hits. Nothing under three characters has
        # been searched yet, so nothing dims either.
        cached = cache is not None and cache.fits(body_lines, text_width)
        if cached:
            in_line, _ = _row_in_line(body_lines[caret_pos.line], text_width, caret_pos.col)
            cursor_row = cache.rows_before[caret_pos.line] + in_line
        else:
            cursor_row, in_line = _cursor_visual(body_lines, text_width, caret_pos)
        new_scroll = scroll_for(cursor_row, scroll, body_height, margin)
        # The margin collapses at the end of the note rather than scrolling
        # past the paper: the clamp only needs the rows below the caret's own
        # row, so it is O(visible) and never a second pass over the document.
        # The cap is the body height, not the margin: with margin=0 a caret
        # that jumped up the note can legitimately sit on the top edge (the
        # scroll is at most the caret's row), and clamping that to "one row
        # below the caret" would jump the viewport. Counting up to a body's
        # worth of rows is exact for every margin: when the rows below the
        # caret fill the body the clamp cannot bite, and when they do not, the
        # last row of the note sits on the bottom row.
        after = _rows_after(body_lines, text_width, caret_pos.line, in_line, body_height - 1)
        new_scroll = min(new_scroll, max(0, cursor_row + 1 + after - body_height))
        if cached:
            anchor_line, anchor_offset = _anchor_from_rows(cache.rows_before, new_scroll)
        else:
            # Walk up from the caret instead of down from the top of the note:
            # `scroll_for` keeps the scroll within a body height of the caret,
            # so the anchor is O(visible). A scroll further away (never from
            # `scroll_for`, but a caller may pass one) falls back to the scan.
            rows_back = cursor_row - new_scroll
            if 0 <= rows_back <= 2 * body_height:
                anchor_line, anchor_offset = _anchor_back(
                    body_lines,
                    text_width,
                    caret_pos.line,
                    in_line,
                    rows_back,
                )
            else:
                anchor_line, anchor_offset = _anchor(body_lines, text_width, new_scroll)
        visible = _visible_rows(body_lines, text_width, anchor_line, anchor_offset, body_height)
        capture = (
            cache.capture
            if cached
            else _capture_line(body_lines, today, [row[0] for row in visible])
        )
        if capture is None and line_count == 1 and not body_lines[0].strip():
            capture = 0

        first_line = visible[0][0] if visible else 0
        if cached and 0 <= first_line < len(cache.markers):
            marker_day = cache.markers[first_line]
        else:
            marker_day = _marker_for(body_lines, first_line, today)
        shown = list(dict.fromkeys(row[0] for row in visible))
        if cached:
            window_stale = {index: cache.stale[index] for index in shown if index in cache.stale}
        else:
            window_stale = _stale_map(body_lines, shown, now)
        ghost_line = (
            capture
            if (
                capture is not None
                and capture == caret_pos.line
                and not body_lines[capture].strip()
            )
            else None
        )
        marker_redundant = (
            new_scroll == 0
            and bool(visible)
            and _kind_of(body_lines[visible[0][0]], today) == "marker"
        )

        hit_lines = set(hits)
        current_hit = hits[hit_index] if 0 <= hit_index < len(hits) else None
        # The search band owns the keyboard while it is open, so the slab is
        # not painted then; the selection itself survives and returns on esc.
        painted = None if with_search else selection
        kind_cache: dict[int, str] = {}
        span_cache: dict[int, list[tuple[int, int, str]]] = {}
        for body_index, (line_index, start, end) in enumerate(visible):
            text = body_lines[line_index]
            # The first row keeps the marker at the gutter; every wrapped
            # continuation row hangs under the text after it.
            indent = _hanging_indent(text, text_width) if start > 0 else 0
            kind = kind_cache.get(line_index)
            if kind is None:
                kind = _kind_of(text, today)
                kind_cache[line_index] = kind
            age = window_stale.get(line_index)
            base = _base_style(kind, age, palette)
            spans: Sequence[tuple[int, int, str]] = ()
            if searching:
                # Dimmed in place: a non-match fades, a hit — including the
                # current one — keeps body weight. The caret ``▌`` is the only
                # accent on the line; a gold slab over the words would make the
                # search look like a selection and take the accent from the
                # cursor. The rail may still accent today's time on its own row.
                if line_index == current_hit or line_index in hit_lines:
                    base = palette.body
                else:
                    # Muted, not faint: a dimmed line is still the note, and
                    # #555B66 is 2.86:1 against the paper. The difference from
                    # body text is enough to see; it must stay readable.
                    base = palette.quiet
            elif kind not in {"task-done", "marker"} and age is None:
                cached_spans = span_cache.get(line_index)
                if cached_spans is None:
                    cached_spans = _token_spans(text, palette)
                    span_cache[line_index] = cached_spans
                spans = cached_spans

            if line_index == ghost_line:
                piece = Text(_clean(GHOST), style=palette.quiet)
            else:
                row_selection = _selection_span(
                    painted, line_index, start, end, len(text)
                )
                if row_selection is None:
                    piece = _styled_slice(text, start, end, base, spans)
                else:
                    piece = _selected_slice(
                        text, start, end, base, spans, row_selection, palette
                    )
                if age is not None and end == len(text):
                    # The age is metadata: it is painted whole or not at all.
                    # A row that fills the column keeps its text and drops the
                    # age rather than showing a partial `· 9`; the rail still
                    # carries the age on the stale row.
                    suffix = f" · {age}d"
                    if cell_len(text[start:end]) + cell_len(suffix) <= text_width - indent:
                        piece.append(suffix, style=palette.quiet)

            on_caret_row = new_scroll + body_index == cursor_row
            if show_caret and line_index == caret_pos.line and on_caret_row:
                caret_col = PAD + GUTTER + indent + _caret_cell(
                    text,
                    start,
                    end,
                    caret_pos.col,
                    max(0, text_width - indent - 1),
                )
                caret_row_in_body = body_index

            marked = line_index == caret_pos.line and on_caret_row
            body.append(_note_cell(marked, piece, note_width, palette, indent=indent))
            body_spans.append((line_index, start, end, indent))

    # -- rail / strip ---------------------------------------------------------
    # Nothing has been searched under three characters, so nothing narrows.
    hits_filter: set[int] | None = set(hits) if searching else None
    strip: list[Text] = []
    rail_rows: list[Text] = []
    if panel:
        rail_rows = (
            _rail_panel_rows(rail, PANEL_WIDTH, body_height, palette, hits_filter)
            if rail_ready
            else []
        )

    # -- assemble -------------------------------------------------------------
    rows: list[Text] = [
        _header(now, width, palette),
        _rule(width, palette),
    ]
    if error and not read_only:
        rows.append(_error_row(error.splitlines()[0], width, palette))
    if with_search:
        rows.append(_search_row(query, hits, hit_index, width, palette))
    if not compact_card:
        rows.append(
            _marker_row(
                marker_day,
                width,
                palette,
                redundant=marker_redundant or read_only,
                hint=not read_only,
            )
        )
    body_start = len(rows)

    for index in range(body_height):
        row = Text(" " * PAD)
        piece = body[index] if index < len(body) else None
        if panel:
            if piece is None:
                row.append(" " * note_width)
            else:
                row.append_text(_pad_text(piece, note_width))
            row.append(" " * GUTTER_BEFORE_DIVIDER)
            row.append("│", style=palette.whisper)
            if index < len(rail_rows):
                row.append_text(rail_rows[index])
        elif piece is not None:
            row.append_text(piece)
        rows.append(row)

    # The mouse map: one entry per visible note row, in screen order. ``x`` is
    # exactly the cell its first code point is painted in, so a click needs no
    # second wrap -- it walks the span's cells from there.
    frame_rows = tuple(
        FrameRow(
            screen_row=body_start + index,
            line=line_index,
            start=start,
            end=end,
            x=PAD + GUTTER + indent,
            indent=indent,
        )
        for index, (line_index, start, end, indent) in enumerate(body_spans)
        if index < body_height
    )

    if strip_rows:
        strip = (
            _strip_rows(rail, width, strip_rows, palette, hits_filter, cursor_line=caret_pos.line)
            if rail_ready
            else [Text() for _ in range(strip_rows)]
        )
        if spacer:
            rows.append(Text(" " * PAD))
        rows.extend(strip)

    rows.append(_rule(width, palette))
    rows.extend(_footer_rows(width, palette, read_only=read_only, message=message))

    if len(rows) < height:
        rows.extend(Text(" " * width) for _ in range(height - len(rows)))
    rows = rows[:height]
    rows = [_pad_text(row, width) for row in rows]

    caret: tuple[int, int] | None = None
    if (
        show_caret
        and not read_only
        and caret_row_in_body is not None
        and caret_col is not None
        and caret_row_in_body < body_height
    ):
        caret = (body_start + caret_row_in_body, caret_col)

    return Frame(
        lines=rows,
        scroll=new_scroll,
        caret=caret,
        rows=frame_rows,
        selection=selection,
    )
