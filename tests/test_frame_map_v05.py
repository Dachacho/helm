"""The frame publishes the visible-row map the shell needs for the mouse.

``FrameRow.x`` is the cell its first code point is painted in, so a click maps
to ``(line, col)`` by walking the span's cells from ``x`` — no second wrap, no
re-wrapping on the UI thread, no disagreement between the caret, the cache and
the frame. ``RenderCache.rows_before`` is the same wrap counted from scratch, so
a cached frame and a lazy one publish the same map.
"""

from __future__ import annotations

from datetime import datetime
from itertools import pairwise

from rich.cells import cell_len

from helm.noteapp import mouse_caret
from helm.notebuf import Pos, row_count
from helm.noterail import build_rail
from helm.noteui import (
    GUTTER,
    PAD,
    FrameRow,
    RenderCache,
    _line_width,
    render_frame,
)

NOW = datetime(2026, 12, 3, 9, 41)
SIZES = ((60, 18), (80, 24), (120, 40))
#: The first screen row of the note body: header, rule, sticky marker.
BODY_START = 3
#: The body's row budget at each reference size (SPEC, "The screen").
BODY_ROWS = {60: 10, 80: 15, 120: 35}

NOTE = [
    "## thu 03 dec",
    "",
    "read the attention paper, take notes " * 3,
    "- [ ] a task line that has to wrap at the sixty column size because it is long",
    "日本語のテキスト" * 4,
    "🚀🧪 an emoji line with words after it so the row has to wrap somewhere",
    "  - [ ] a task with two leading spaces before its marker 14:00",
    "short",
    "",
]


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def render(width=80, height=24, lines=None, cursor=None, **kwargs):
    lines = NOTE if lines is None else lines
    cursor = Pos(1, 0) if cursor is None else cursor
    rail = kwargs.pop("rail", None)
    if rail is None:
        rail = build_rail(lines, NOW)
    return render_frame(lines, cursor, None, rail, NOW, width, height, **kwargs)


def text_width(width: int) -> int:
    """The note's text column in cells, mirroring the renderer's budget."""
    from helm.noteui import PANEL_MIN_WIDTH, PANEL_WIDTH

    content = width - 2 * PAD
    if width >= PANEL_MIN_WIDTH:
        content -= PANEL_WIDTH + 1 + 2
    return max(1, max(8, content) - GUTTER)


def line_runs(rows: tuple[FrameRow, ...]) -> dict[int, list[tuple[int, int]]]:
    runs: dict[int, list[tuple[int, int]]] = {}
    for row in rows:
        runs.setdefault(row.line, []).append((row.start, row.end))
    return runs


# ---------------------------------------------------------------------------
# x is the cell of start
# ---------------------------------------------------------------------------


def test_every_row_x_is_the_cell_its_span_starts_at():
    for width, height in SIZES:
        frame = render(width, height)
        assert frame.rows, f"{width}: no visible rows"
        assert frame.rows[0].screen_row == BODY_START
        for row in frame.rows:
            painted = frame.lines[row.screen_row].plain
            span = NOTE[row.line][row.start : row.end]
            assert cell_len(painted[: row.x]) == row.x, (width, row)
            # Only the outer padding, the gutter (the caret bar at most) and
            # the hanging indent sit before the row's first code point.
            assert painted[:PAD].strip() == "", (width, row)
            assert painted[row.x - row.indent : row.x].strip() == "", (width, row)
            assert row.x == PAD + GUTTER + row.indent, (width, row)
            if span:
                assert painted[row.x : row.x + len(span)] == span, (
                    width,
                    row,
                    repr(painted[row.x : row.x + len(span)]),
                    repr(span),
                )


def test_a_click_at_each_row_x_maps_back_to_its_start():
    """The product's own mapping, not a copy of it: ``noteapp.mouse_caret``."""
    for width, height in SIZES:
        frame = render(width, height)
        column = text_width(width)
        for row in frame.rows:
            assert mouse_caret(frame, NOTE, column, row.x, row.screen_row) == Pos(
                row.line, row.start
            )
            # A few cells into an ASCII span land a few code points in.
            span = NOTE[row.line][row.start : row.end]
            if span.isascii() and len(span) >= 4:
                assert mouse_caret(frame, NOTE, column, row.x + 3, row.screen_row) == Pos(
                    row.line, row.start + 3
                )


def test_a_click_outside_the_note_column_is_inert():
    """The margin, the header and a cell past the text column map to nothing."""
    frame = render(60, 18)
    column = text_width(60)
    first = frame.rows[0]
    assert mouse_caret(frame, NOTE, column, 0, first.screen_row) is None
    assert mouse_caret(frame, NOTE, column, 2, first.screen_row) is None
    assert mouse_caret(frame, NOTE, column, PAD + GUTTER + column, first.screen_row) is None
    assert mouse_caret(frame, NOTE, column, first.x, 0) is None
    assert mouse_caret(None, NOTE, column, first.x, first.screen_row) is None


def test_a_click_inside_a_wide_glyph_stops_before_it():
    lines = ["## thu 03 dec", "", "日本語のテキスト"]
    frame = render(60, 18, lines=lines, cursor=Pos(2, 0))
    row = next(entry for entry in frame.rows if entry.line == 2)
    column = text_width(60)
    assert mouse_caret(frame, lines, column, row.x, row.screen_row) == Pos(2, 0)
    assert mouse_caret(frame, lines, column, row.x + 1, row.screen_row) == Pos(2, 0)
    assert mouse_caret(frame, lines, column, row.x + 2, row.screen_row) == Pos(2, 1)


# ---------------------------------------------------------------------------
# the rows tile the body
# ---------------------------------------------------------------------------


def test_the_rows_tile_the_visible_body_in_screen_order():
    for width, height in SIZES:
        frame = render(width, height)
        body_rows = BODY_ROWS[width]
        screen_rows = [row.screen_row for row in frame.rows]
        assert screen_rows == list(range(BODY_START, BODY_START + len(screen_rows)))
        total = sum(row_count(t, _line_width(t, text_width(width))) for t in NOTE)
        assert len(frame.rows) == min(body_rows, total)
        # Every body screen row is either a note row or blank: nothing is
        # painted outside the map, and no row of the map is missing.
        for index in range(len(frame.rows), body_rows):
            note_cell = frame.lines[BODY_START + index].plain.split("│")[0]
            assert note_cell[PAD:].strip() == "", (width, index, note_cell)

        runs = line_runs(frame.rows)
        assert list(runs) == sorted(runs), "rows are not in note order"
        for line, spans in runs.items():
            assert spans[0][0] == 0, (width, line, spans)
            for (_, end), (start, _) in pairwise(spans):
                assert end == start, (width, line, spans)
            # Only the final visible line can be cut by the viewport.
            if line != frame.rows[-1].line:
                assert spans[-1][1] == len(NOTE[line]), (width, line, spans)


def test_a_note_that_fits_tiles_completely():
    frame = render(120, 40)
    runs = line_runs(frame.rows)
    assert list(runs) == list(range(len(NOTE)))
    for line, spans in runs.items():
        assert spans[-1][1] == len(NOTE[line])
    # The frame is exactly what the note's own rows add up to.
    assert len(frame.rows) == sum(row_count(t, _line_width(t, text_width(120))) for t in NOTE)


def test_the_map_is_the_note_body_only():
    card = render(80, 24, card=True)
    assert card.rows == ()
    read_only = render_frame(
        [],
        Pos(0, 0),
        None,
        build_rail([], NOW),
        NOW,
        80,
        24,
        error="note unavailable · ctrl-l retry",
        read_only=True,
    )
    assert read_only.rows == ()
    small = render(width=50, height=16)
    assert small.rows == ()


# ---------------------------------------------------------------------------
# one wrap rule: the cache and the lazy frame agree
# ---------------------------------------------------------------------------


def test_render_cache_rows_before_is_the_row_count_cumulative():
    for width, height in SIZES:
        tw = text_width(width)
        cache = RenderCache.build(NOTE, NOW, width=tw)
        expected = [0]
        for text in NOTE:
            # The hanging indent narrows a bulleted line's wrap; the cache and
            # the frame both count the rows at that effective width.
            expected.append(expected[-1] + row_count(text, _line_width(text, tw)))
        assert cache.rows_before == tuple(expected), width


def test_the_cached_frame_publishes_the_same_map_as_the_lazy_one():
    for lines in (NOTE, ["## thu 03 dec", "", "word " * 40, "short"]):
        for width, height in SIZES:
            lazy = render(width, height, lines=lines, cursor=Pos(1, 0))
            cached = render(
                width,
                height,
                lines=lines,
                cursor=Pos(1, 0),
                cache=RenderCache.build(lines, NOW, width=text_width(width)),
            )
            assert cached.rows == lazy.rows, (width, lines[0])
            assert [line.plain for line in cached.lines] == [
                line.plain for line in lazy.lines
            ]
