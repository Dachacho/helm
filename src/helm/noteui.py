"""The exact v0.4 frame: one note, one rail, no boxes.

``render_frame`` is a pure function of the note, the buffer position, the rail
projection and the clock. It paints one screen and returns it as ``height``
Rich ``Text`` rows, each exactly ``width`` cells, so the app, the CLI preview and
the real-TTY check all agree cell for cell.

Only the visible window is touched. The scroll anchor and the caret are located
by counting wrap rows lazily — a 50,000-line note composes the same 18 lines as
a five-line one — and every string is cut with ``textutil`` so a wide CJK glyph
or an emoji never spills a cell.

Layout, at every size:

* two columns of outer padding;
* ``helm`` bold at the left, the lowercase clock at the right, one faint rule;
* an optional danger line under the rule, an optional search band, then the
  sticky day marker with ``ctrl-t today``;
* the note in a two-cell cursor gutter, soft-wrapped to the column;
* a 36-column rail panel at >= 108 columns, else a two- or three-row ``NEXT``
  strip above the footer;
* keys in accent, labels muted; one line at >= 80, two at 60.

Below 60x18 the layout is abandoned for the padded resize notice. The renderer
never raises and never emits ANSI itself: it builds ``Text``, the app decides
how to paint it.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime

from rich.cells import cell_len
from rich.text import Text

from .note import ARCHIVE_MARKER, parse_marker
from .notebuf import Pos, scroll_for, wrap_line
from .noterail import Rail, RailRow
from .textutil import fit, truncate
from .theme import DARK, Palette

__all__ = ["Frame", "render_frame"]

MIN_WIDTH = 60
MIN_HEIGHT = 18
PAD = 2

PANEL_MIN_WIDTH = 108
PANEL_WIDTH = 36
STRIP_MIN_WIDTH = 80
STRIP_ROWS = 3
STRIP_ROWS_SMALL = 2

# The rail's `when` column: wide enough for `fri 10:00`, `! 12d` and `· 10d`.
WHEN_COLUMN = 10

GHOST = "type a line — it sorts itself"
# The rail computes its designed empty state during ``build_rail`` and carries
# it on ``Rail.message``. A first frame may hold a bare ``Rail(())``; the
# generic line is the cheap fallback, so the renderer never re-parses the note.
EMPTY_MESSAGE = "nothing dated · the note is the list"
STALE_DAYS = 7

_STRIKE = " strike"
_CARET = " reverse"


@dataclass
class Frame:
    """One composed screen: exact rows, the adjusted scroll, the caret cell."""

    lines: list[Text]
    scroll: int
    caret: tuple[int, int] | None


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
    """``thu 03 dec · 09:41`` — lowercase, no locale surprises in the date."""
    return f"{now:%a %d %b}".lower() + f" · {now:%H:%M}"


def _day_label(day: date) -> str:
    return f"{day:%a %d %b}".lower()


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
        return palette.done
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
        return Text(text[start:end], style=base)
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
            out.append(text[index:cut_start], style=base)
        out.append(text[cut_start:cut_end], style=style)
        index = cut_end
    if index < end:
        out.append(text[index:end], style=base)
    return out


def _apply_caret(out: Text, local: int, style: str) -> None:
    """Reverse-style the cell at code-point ``local`` (clamped into the row)."""
    plain = out.plain
    if not plain:
        return
    local = max(local, 0)
    if local >= len(plain):
        local = len(plain) - 1
    out.stylize(style, local, local + 1)


# ---------------------------------------------------------------------------
# scroll and the visible window
# ---------------------------------------------------------------------------


def _wrap_rows(text: str, width: int) -> list[tuple[int, int]]:
    """Span list for one line; a line that fits never pays for a wrap scan."""
    if len(text) <= width:
        return [(0, len(text))]
    return wrap_line(text, width)


def _wrap_count(text: str, width: int) -> int:
    if len(text) <= width:
        return 1
    return len(wrap_line(text, width))


def _row_in_line(text: str, width: int, col: int) -> tuple[int, int]:
    """Visual row index inside a line, and the caret's display column."""
    if len(text) <= width:
        return 0, cell_len(text[:col])
    rows = wrap_line(text, width)
    for index, (start, end) in enumerate(rows):
        if start <= col < end:
            return index, cell_len(text[start:col])
    if not rows:
        return 0, 0
    start, _ = rows[-1]
    return len(rows) - 1, cell_len(text[start:col])


def _cursor_visual(lines: Sequence[str], width: int, cursor: Pos) -> tuple[int, int]:
    """Absolute visual row of the caret and its display column."""
    row = 0
    for index in range(min(cursor.line, len(lines))):
        row += _wrap_count(lines[index], width)
    in_line, column = _row_in_line(lines[cursor.line], width, cursor.col)
    return row + in_line, column


def _anchor(lines: Sequence[str], width: int, scroll: int) -> tuple[int, int]:
    """``(line, row_offset)`` for absolute visual row ``scroll``."""
    if scroll <= 0:
        return 0, 0
    seen = 0
    for index, text in enumerate(lines):
        count = _wrap_count(text, width)
        if seen + count > scroll:
            return index, scroll - seen
        seen += count
    return max(0, len(lines) - 1), 0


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


def _capture_line(lines: Sequence[str], today: date) -> int | None:
    """The first blank line directly under today's marker, if it is still blank."""
    for index, text in enumerate(lines):
        stripped = text.strip().lower()
        if stripped == ARCHIVE_MARKER:
            return None
        if not stripped.startswith("#"):
            continue
        if parse_marker(text, today) != today:
            continue
        following = index + 1
        if following < len(lines) and not lines[following].strip():
            return following
        return None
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


def _marker_row(day: date | None, width: int, palette: Palette) -> Text:
    label = _day_label(day) if day is not None else "top"
    out = Text(" " * PAD)
    out.append(label, style=palette.quiet)
    hint = "ctrl-t today"
    gap = width - PAD - cell_len(label) - cell_len(hint) - PAD
    out.append(" " * max(1, gap))
    out.append(hint, style=palette.quiet)
    return out


def _error_row(message: str, width: int, palette: Palette) -> Text:
    out = Text(" " * PAD)
    out.append(truncate(message, max(0, width - 2 * PAD)), style=palette.bad)
    return out


def _search_row(
    query: str,
    hits: Sequence[int],
    hit_index: int,
    width: int,
    palette: Palette,
) -> Text:
    left = Text()
    left.append("find ", style=palette.quiet)
    left.append(query, style=palette.body)
    left.append("█", style=palette.warm)

    if not hits:
        right = Text("no match · esc", style=palette.quiet)
    else:
        current = hit_index + 1 if 0 <= hit_index < len(hits) else 1
        right = Text(f"{current}/{len(hits)}", style=palette.quiet)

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
    ("ctrl-t", "today"),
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


def _keys(pairs: Sequence[tuple[str, str]], palette: Palette) -> Text:
    out = Text()
    for index, (key, label) in enumerate(pairs):
        if index:
            out.append("  ")
        out.append(key, style=palette.warm_bold)
        out.append(" ")
        out.append(label, style=palette.quiet)
    return out


def _footer_rows(width: int, palette: Palette) -> list[Text]:
    if width >= STRIP_MIN_WIDTH:
        pairs = _FOOT_FULL if width >= PANEL_MIN_WIDTH else _FOOT_MID
        out = Text(" " * PAD)
        out.append_text(_keys(pairs, palette))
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
    out.append(fit(row.when, WHEN_COLUMN), style=when_style)
    out.append("  ")
    title_width = max(0, width - 2 - WHEN_COLUMN - 2)
    out.append(truncate(row.title, title_width), style=palette.body)
    return out


def _empty_message(rail: Rail) -> str:
    """The rail's cached empty state, or the generic line for a bare rail.

    Never scans the note: a 50k-line prose note composes in the same time as a
    five-line one.
    """
    return getattr(rail, "message", "") or EMPTY_MESSAGE


def _rail_panel_rows(
    rail: Rail,
    width: int,
    height: int,
    palette: Palette,
) -> list[Text]:
    rows: list[Text] = []
    if rail.is_empty():
        for piece in _wrap_words(_empty_message(rail), width):
            rows.append(Text(piece, style=palette.quiet))
        return rows[:height]
    first = True
    for section in rail.sections:
        if not section.rows:
            continue
        if not first:
            rows.append(Text())
        first = False
        rows.append(Text(f"  {section.label}", style=palette.heading))
        for row in section.rows:
            rows.append(_rail_row_text(row, width, palette))
            if len(rows) >= height:
                return rows[:height]
    return rows[:height]


def _strip_rows(
    rail: Rail,
    width: int,
    count: int,
    palette: Palette,
) -> list[Text]:
    """`NEXT` strip: label plus the first row, then `count - 1` more rows."""
    rows: list[Text] = []
    if count <= 0:
        return rows
    if rail.is_empty():
        out = Text(" " * PAD)
        out.append("NEXT", style=palette.heading)
        out.append("  ")
        out.append(
            truncate(_empty_message(rail), max(1, width - PAD - 6)),
            style=palette.quiet,
        )
        rows.append(out)
    else:
        for index, row in enumerate(rail.rows[:count]):
            out = Text(" " * PAD)
            if index == 0:
                out.append("NEXT", style=palette.heading)
                out.append("  ")
            else:
                out.append(" " * 6)
            timed_today = row.section == "today" and not row.all_day
            when_style = palette.warm if timed_today else palette.quiet
            out.append(fit(row.when, WHEN_COLUMN), style=when_style)
            out.append("  ")
            title_width = max(0, width - PAD - 6 - WHEN_COLUMN - 2)
            out.append(truncate(row.title, title_width), style=palette.body)
            rows.append(out)
    while len(rows) < count:
        rows.append(Text())
    return rows


# ---------------------------------------------------------------------------
# the keys card
# ---------------------------------------------------------------------------

_KEYS_CARD: tuple[tuple[str, str], ...] = (
    ("type", "prints as you type"),
    ("enter", "newline and capture"),
    ("↑ ↓ ← →", "move"),
    ("ctrl-d", "done / reopen / promote"),
    ("ctrl-r", "rescue: move to today"),
    ("ctrl-shift-r/alt-r", "archive"),
    ("ctrl-f", "find in the note"),
    ("ctrl-t", "today: capture line"),
    ("ctrl-n", "next rail row"),
    ("ctrl-z", "undo"),
    ("ctrl-s", "save now (autosave on)"),
    ("ctrl-q", "quit"),
    ("ctrl-/", "this card"),
    ("esc", "close, never destroys"),
)


def _card_entry(key: str, label: str, width: int, palette: Palette) -> Text:
    out = Text()
    out.append(key, style=palette.warm_bold)
    out.append(" ")
    out.append(truncate(label, max(0, width - cell_len(key) - 1)), style=palette.quiet)
    return _pad_text(out, width)


def _card_rows(width: int, height: int, palette: Palette) -> list[Text]:
    rows: list[Text] = [Text("KEYS", style=palette.heading)]
    if height >= len(_KEYS_CARD) + 1:
        for key, label in _KEYS_CARD:
            rows.append(_card_entry(key, label, width, palette))
        return rows[:height]
    column = max(1, (width - 2) // 2)
    half = (len(_KEYS_CARD) + 1) // 2
    for index in range(half):
        out = Text()
        for slot, position in enumerate((index, index + half)):
            if position >= len(_KEYS_CARD):
                break
            if slot:
                out.append("  ")
            key, label = _KEYS_CARD[position]
            out.append_text(_card_entry(key, label, column, palette))
        rows.append(out)
        if len(rows) >= height:
            break
    return rows[:height]


# ---------------------------------------------------------------------------
# the note body
# ---------------------------------------------------------------------------


def _note_cell(gutter: str, gutter_style: str, piece: Text, note_width: int) -> Text:
    cell = Text(gutter, style=gutter_style or None)
    cell.append_text(piece)
    return _pad_text(cell, note_width)


def _resize_notice(width: int, height: int) -> Frame:
    safe_width = max(0, width)
    rows: list[Text] = [
        Text(fit("  helm", safe_width)),
        Text(fit(f"  needs 60x18 · this is {width}x{height}", safe_width), style=DARK.quiet),
        Text(fit("  resize the window or press q", safe_width), style=DARK.whisper),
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
) -> Frame:
    """Compose one screen. Exact ``height`` rows, exact ``width`` cells each.

    ``anchor`` (the selection end) and ``demo`` do not change the frame today:
    selection is painted by the app, and sample data is the CLI's job. They stay
    in the signature because the contract freezes it.
    """
    if width < MIN_WIDTH or height < MIN_HEIGHT:
        return _resize_notice(width, height)

    palette = DARK
    # Read-only: the renderer never mutates the note, and copying 50k lines on
    # every frame would be a scan disguised as hygiene.
    body_lines = lines if lines else [""]
    line_count = len(body_lines)

    # -- the caret, clamped into the document ---------------------------------
    cursor_line = min(max(cursor.line, 0), line_count - 1)
    cursor_col = min(max(cursor.col, 0), len(body_lines[cursor_line]))
    caret_pos = Pos(cursor_line, cursor_col)

    # -- layout budget --------------------------------------------------------
    panel = width >= PANEL_MIN_WIDTH and not card
    strip_rows = 0
    spacer = 0
    if not panel and not card:
        strip_rows = STRIP_ROWS if width >= STRIP_MIN_WIDTH else STRIP_ROWS_SMALL
        spacer = 1
    footer_rows = 1 if width >= STRIP_MIN_WIDTH else 2
    footer_rule = 1 if width >= STRIP_MIN_WIDTH else 0
    with_search = search_open or bool(query)

    fixed = 2  # header + rule
    fixed += 1 if error else 0
    fixed += 1 if with_search else 0
    fixed += 1  # sticky marker
    fixed += strip_rows + spacer
    fixed += footer_rule + footer_rows
    body_height = max(1, height - fixed)

    # -- widths ---------------------------------------------------------------
    content_width = max(4, width - 2 * PAD)
    note_width = content_width - (PANEL_WIDTH + 1) if panel else content_width
    note_width = max(8, note_width)
    text_width = max(1, note_width - 2)

    # -- body ----------------------------------------------------------------
    body: list[Text] = []
    caret_col: int | None = None
    caret_row_in_body: int | None = None
    marker_day: date | None
    new_scroll = max(0, scroll)

    if card:
        body = _card_rows(note_width, body_height, palette)
        marker_day = _marker_for(body_lines, 0, now.date())
    else:
        cursor_row, _cursor_column = _cursor_visual(body_lines, text_width, caret_pos)
        new_scroll = scroll_for(cursor_row, scroll, body_height)
        anchor_line, anchor_offset = _anchor(body_lines, text_width, new_scroll)
        visible = _visible_rows(body_lines, text_width, anchor_line, anchor_offset, body_height)
        first_line = visible[0][0] if visible else anchor_line
        marker_day = _marker_for(body_lines, first_line, now.date())
        stale = _stale_map(body_lines, [row[0] for row in visible], now)

        capture = _capture_line(body_lines, now.date())
        if capture is None and line_count == 1 and not body_lines[0].strip():
            capture = 0
        ghost_line = capture if capture == caret_pos.line else None

        caret_body_index = cursor_row - new_scroll
        hit_lines = set(hits)
        current_hit = hits[hit_index] if 0 <= hit_index < len(hits) else None
        kind_cache: dict[int, str] = {}
        span_cache: dict[int, list[tuple[int, int, str]]] = {}
        for body_index, (line_index, start, end) in enumerate(visible):
            text = body_lines[line_index]
            kind = kind_cache.get(line_index)
            if kind is None:
                kind = _kind_of(text, now.date())
                kind_cache[line_index] = kind
            age = stale.get(line_index)
            base = _base_style(kind, age, palette)
            spans: Sequence[tuple[int, int, str]] = ()
            if with_search:
                # Search dims in place: non-matches faint, matches body, the
                # current hit accent — one flat style per line, as the brief says.
                if line_index == current_hit:
                    base = palette.warm
                elif line_index in hit_lines:
                    base = palette.body
                else:
                    base = palette.whisper
            elif kind not in {"task-done", "marker"} and age is None:
                cached = span_cache.get(line_index)
                if cached is None:
                    cached = _token_spans(text, palette)
                    span_cache[line_index] = cached
                spans = cached

            if line_index == ghost_line:
                piece = Text(GHOST, style=palette.whisper)
            else:
                piece = _styled_slice(text, start, end, base, spans)
                if age is not None and end == len(text):
                    piece.append(f" · {age}d", style=palette.done)

            if show_caret and body_index == caret_body_index:
                # The caret is a code-point column; the screen cell is measured
                # with cell_len, so a wide glyph never shifts it.
                _pad_text(piece, text_width)
                local = min(max(cursor_col - start, 0), max(0, end - start))
                _apply_caret(piece, local, palette.warm + _CARET)
                caret_row_in_body = body_index
                caret_col = PAD + 2 + min(cell_len(piece.plain[:local]), text_width - 1)

            gutter = "▌ " if line_index == caret_pos.line else "  "
            gutter_style = palette.warm if line_index == caret_pos.line else ""
            body.append(_note_cell(gutter, gutter_style, piece, note_width))

    # -- rail / strip ---------------------------------------------------------
    strip: list[Text] = []
    rail_rows: list[Text] = []
    if panel:
        rail_rows = _rail_panel_rows(rail, PANEL_WIDTH, body_height, palette)
    elif not card:
        strip = _strip_rows(rail, width, strip_rows, palette)

    # -- assemble -------------------------------------------------------------
    rows: list[Text] = [
        _header(now, width, palette),
        _rule(width, palette),
    ]
    if error:
        rows.append(_error_row(error, width, palette))
    if with_search:
        rows.append(_search_row(query, hits, hit_index, width, palette))
    rows.append(_marker_row(marker_day, width, palette))
    body_start = len(rows)

    for index in range(body_height):
        row = Text(" " * PAD)
        piece = body[index] if index < len(body) else None
        if panel:
            if piece is None:
                row.append(" " * note_width)
            else:
                row.append_text(piece)
            row.append("│", style=palette.whisper)
            if index < len(rail_rows):
                row.append_text(rail_rows[index])
        elif piece is not None:
            row.append_text(piece)
        rows.append(row)

    if not panel and not card:
        rows.append(Text(" " * PAD))
        rows.extend(strip)

    if footer_rule:
        rows.append(_rule(width, palette))
    rows.extend(_footer_rows(width, palette))

    if len(rows) < height:
        rows.extend(Text(" " * width) for _ in range(height - len(rows)))
    rows = rows[:height]
    rows = [_pad_text(row, width) for row in rows]

    caret: tuple[int, int] | None = None
    if show_caret and caret_row_in_body is not None and caret_col is not None:
        caret = (body_start + caret_row_in_body, caret_col)

    return Frame(lines=rows, scroll=new_scroll, caret=caret)
