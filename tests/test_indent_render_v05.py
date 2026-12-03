"""P2.2: a wrapped bullet hangs under its text, not under its dash.

The marker stays on the first row at the gutter; every continuation row is
indented by the marker's width (clamped to half the text column) and paints its
slice from there. The indent is a blank prefix, never part of the line: the
caret adds it, the selection starts after it, and a click maps through it via
``FrameRow.x``. Nothing is truncated to make room: the line wraps at the
column less the indent, so every row -- first and continuation -- fits exactly.
"""

from __future__ import annotations

from datetime import datetime

from rich.cells import cell_len

from helm.notebuf import Pos, row_count, wrap_line
from helm.noterail import build_rail
from helm.noteui import (
    GUTTER,
    PAD,
    PANEL_MIN_WIDTH,
    PANEL_WIDTH,
    RenderCache,
    _hanging_indent,
    _line_width,
    render_frame,
)
from helm.theme import DARK

NOW = datetime(2026, 12, 3, 9, 41)
SIZES = ((60, 18), (80, 24), (120, 40))
BODY_START = 3
TASK = "- [ ] " + "a long task line that has to wrap at this size, twice over " * 2
BULLET = "- " + "a plain bullet that also has to wrap at every one of the sizes "
DONE = "- [x] " + "a finished task whose wrapped rows hang under its text too " * 2


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def text_width(width: int) -> int:
    content = width - 2 * PAD
    if width >= PANEL_MIN_WIDTH:
        content -= PANEL_WIDTH + 1 + 2
    return max(1, max(8, content) - GUTTER)


def render(width=80, height=24, lines=None, cursor=None, anchor=None, **kwargs):
    lines = lines if lines is not None else ["## thu 03 dec", "", TASK, "short", ""]
    cursor = Pos(0, 0) if cursor is None else cursor
    rail = kwargs.pop("rail", None)
    if rail is None:
        rail = build_rail(lines, NOW)
    return render_frame(lines, cursor, anchor, rail, NOW, width, height, **kwargs)


def row_for(result, line: int) -> list:
    return [row for row in result.rows if row.line == line]


def assert_exact(result, width, height):
    assert len(result.lines) == height
    for index, row in enumerate(result.lines):
        assert cell_len(row.plain) == width, (index, cell_len(row.plain))


def slab_cells(row) -> set[int]:
    cells: set[int] = set()
    for span in row.spans:
        if f"on {DARK.select}" in str(span.style):
            cells.update(range(span.start, span.end))
    return cells


# ---------------------------------------------------------------------------
# geometry
# ---------------------------------------------------------------------------


def test_a_wrapped_task_hangs_under_the_text_at_every_size():
    for width, height in SIZES:
        result = render(width, height)
        rows = row_for(result, 2)
        assert len(rows) >= 2, (width, rows)
        marker = cell_len("- [ ] ")
        assert rows[0].indent == 0 and rows[0].start == 0
        for row in rows[1:]:
            assert row.indent == marker, (width, row)
            # The first row's text starts after the marker; continuation rows
            # start in that same cell.
            assert row.x == PAD + GUTTER + marker, (width, row)
            painted = result.lines[row.screen_row].plain
            assert painted[: row.x].strip() == "", (width, painted[: row.x])
            assert painted[row.x : row.x + (row.end - row.start)] == TASK[row.start : row.end]
        # The marker is painted once, on the first row only.
        assert result.lines[rows[0].screen_row].plain[PAD + GUTTER :].startswith("- [ ] ")
        for row in rows[1:]:
            assert "- [ ]" not in result.lines[row.screen_row].plain


def test_a_done_task_and_a_plain_bullet_hang_by_their_own_marker():
    for line, marker in ((DONE, "- [x] "), (BULLET, "- ")):
        result = render(60, 18, lines=["## thu 03 dec", "", line, ""])
        rows = row_for(result, 2)
        assert len(rows) >= 2, rows
        for row in rows[1:]:
            assert row.indent == cell_len(marker), (marker, row)
            assert row.x == PAD + GUTTER + cell_len(marker)


def test_no_text_is_lost_to_the_indent():
    for width, height in SIZES:
        result = render(width, height)
        rows = row_for(result, 2)
        joined = "".join(TASK[row.start : row.end] for row in rows)
        assert joined == TASK, (width, joined)
        for row in rows:
            painted = result.lines[row.screen_row].plain
            slice_text = painted[row.x : row.x + (row.end - row.start)]
            assert slice_text == TASK[row.start : row.end], (width, row, slice_text)


def test_the_caret_on_a_continuation_row_is_under_the_text():
    lines = ["## thu 03 dec", "", TASK, ""]
    width, height = 60, 18
    result = render(width, height, lines=lines, cursor=Pos(0, 0))
    rows = row_for(result, 2)
    assert len(rows) >= 2
    second = rows[1]
    middle = (second.start + second.end) // 2
    caret = render(width, height, lines=lines, cursor=Pos(2, middle), show_caret=True)
    assert caret.caret is not None
    screen_row, column = caret.caret
    assert screen_row == second.screen_row
    expected = (
        PAD
        + GUTTER
        + second.indent
        + cell_len(TASK[second.start : middle])
    )
    assert column == expected, (column, expected)
    # The caret's row is the only row with the accent bar, and it sits in the
    # gutter, left of the indent.
    assert caret.lines[screen_row].plain[PAD] == "▌"


def test_selection_on_a_continuation_row_paints_under_the_text():
    lines = ["## thu 03 dec", "", TASK, ""]
    width, height = 60, 18
    result = render(width, height, lines=lines, cursor=Pos(0, 0))
    second = row_for(result, 2)[1]
    start = second.start + 2
    end = min(second.end, second.start + 10)
    chosen = render(
        width, height, lines=lines, cursor=Pos(2, end), anchor=Pos(2, start)
    )
    row = chosen.lines[second.screen_row]
    slab = slab_cells(row)
    assert slab, "the selection on the continuation row painted nothing"
    assert min(slab) == second.x + cell_len(TASK[second.start : start])
    assert max(slab) < second.x + cell_len(TASK[second.start : end]) + 1
    # The gutter and the hanging indent are never selected.
    assert not slab & set(range(PAD, second.x))


# ---------------------------------------------------------------------------
# what does not hang
# ---------------------------------------------------------------------------


def test_prose_markers_and_blank_lines_do_not_hang():
    lines = [
        "## thu 03 dec",
        "",
        "read the attention paper, take notes and keep reading past the column " * 2,
        "",
        "## wed 02 dec",
        "plain",
    ]
    for width, height in SIZES:
        result = render(width, height, lines=lines, cursor=Pos(0, 0))
        for row in result.rows:
            if row.line in (2,):
                if row.start > 0:
                    assert row.indent == 0, (width, row)
                    assert row.x == PAD + GUTTER
            else:
                assert row.indent == 0, (width, row)
                assert row.x == PAD + GUTTER
        prose_rows = [row for row in result.rows if row.line == 2]
        assert len(prose_rows) >= 2
        assert all(row.indent == 0 for row in prose_rows)


def test_a_task_that_fits_never_hangs_and_keeps_its_column():
    for width, height in SIZES:
        result = render(width, height, lines=["## thu 03 dec", "", "- [ ] short one", ""])
        rows = row_for(result, 2)
        assert len(rows) == 1
        assert rows[0].indent == 0 and rows[0].x == PAD + GUTTER


def test_a_leading_space_before_the_marker_does_not_hang():
    line = "  - [ ] " + "words that wrap after a marker that is not in column zero " * 2
    result = render(60, 18, lines=["## thu 03 dec", "", line, ""], cursor=Pos(0, 0))
    rows = row_for(result, 2)
    assert len(rows) >= 2
    for row in rows[1:]:
        assert row.indent == 0, row
        assert row.x == PAD + GUTTER


# ---------------------------------------------------------------------------
# the clamp and the one wrap rule
# ---------------------------------------------------------------------------


def test_the_indent_is_clamped_to_half_the_text_column():
    assert _hanging_indent("- [ ] x", 54) == 6
    assert _hanging_indent("- " + "x" * 10, 54) == 2
    assert _hanging_indent("plain prose", 54) == 0
    assert _hanging_indent("  - [ ] x", 54) == 0
    assert _hanging_indent("## thu 03 dec", 54) == 0
    # Six cells of marker in an eight-cell column may hang only four.
    assert _hanging_indent("- [ ] x", 8) == 4
    assert _hanging_indent("- [ ] x", 1) == 0


def test_the_line_wraps_at_the_column_less_the_indent():
    tw = text_width(60)
    assert _line_width(TASK, tw) == tw - 6
    assert _line_width("plain", tw) == tw
    # The wrap really is narrower: no row is wider than the reduced column,
    # and a hard-split word takes more rows than it would at the full one.
    spans = wrap_line(TASK, _line_width(TASK, tw))
    assert max(cell_len(TASK[start:end]) for start, end in spans) <= tw - 6
    hard = "- [ ] " + "x" * 100
    assert row_count(hard, tw) != row_count(hard, _line_width(hard, tw))


def test_the_cache_counts_the_hanging_rows():
    lines = ["## thu 03 dec", "", TASK, DONE, BULLET, ""]
    for width, height in SIZES:
        tw = text_width(width)
        cache = RenderCache.build(lines, NOW, width=tw)
        expected = [0]
        for text in lines:
            expected.append(expected[-1] + row_count(text, _line_width(text, tw)))
        assert cache.rows_before == tuple(expected), width
        # And the frame, rendered with that cache, agrees row for row.
        cached = render(width, height, lines=lines, cache=cache)
        lazy = render(width, height, lines=lines)
        assert cached.rows == lazy.rows, width


def test_frames_stay_exactly_the_width_with_hanging_indents():
    lines = [
        "## thu 03 dec",
        "",
        TASK,
        "- [ ] " + "日本語のテキスト" * 8 + " 🚀🧪",
        "- [x] " + "a done task line that wraps too, at every single size " * 2,
        "",
    ]
    for width, height in SIZES:
        result = render(width, height, lines=lines, cursor=Pos(0, 0))
        assert_exact(result, width, height)
        for row in result.rows:
            assert row.x + (row.end - row.start) >= row.x
            assert row.x <= PAD + GUTTER + text_width(width)
