"""P0.1: the selection is painted, and only when it should be.

Every assertion here reads the frame the way a terminal would: plain cells and
the style each cell carries. A selected cell keeps its token's foreground and
gains the one graphite slab; the two-cell gutter never takes it; the caret's
``▌`` stays the only accent on its row. With no selection the frame is
byte-identical to the frame before the slab existed — the exact-frame tests in
``test_noteui`` and the raw hashes recorded for this commit are the proof.
"""

from __future__ import annotations

from datetime import datetime

from rich.cells import cell_len
from rich.text import Text

from helm.notebuf import Buffer, Pos
from helm.noterail import build_rail
from helm.noteui import GUTTER, PAD, render_frame
from helm.theme import DARK, MONO, Palette

NOW = datetime(2026, 12, 3, 9, 41)
SIZES = ((60, 18), (80, 24), (120, 40))
#: The first screen row of the note body: header, rule, sticky marker.
BODY = 3

NOTE = [
    "## thu 03 dec",
    "",
    "apply to one job today",
    "- [ ] dentist today 14:00 #health",
    "read the attention paper, take notes",
    "- [x] ship the parser fix",
    "",
]


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def frame(lines=None, cursor=None, anchor=None, width=80, height=24, **kwargs):
    lines = NOTE if lines is None else lines
    cursor = Pos(2, 0) if cursor is None else cursor
    rail = kwargs.pop("rail", None)
    if rail is None:
        rail = build_rail(lines, NOW)
    return render_frame(lines, cursor, anchor, rail, NOW, width, height, **kwargs)


def assert_exact(result, width, height):
    assert len(result.lines) == height
    for index, line in enumerate(result.lines):
        assert cell_len(line.plain) == width, (index, cell_len(line.plain))


def styles_at(line: Text, index: int) -> list[str]:
    """Every style that applies to code-point ``index`` of a painted row."""
    styles = [str(line.style)] if line.style else []
    styles.extend(str(span.style) for span in line.spans if span.start <= index < span.end)
    return styles


def slab_cells(line: Text) -> set[int]:
    """The code-point indices painted with the selection background."""
    cells: set[int] = set()
    for span in line.spans:
        style = str(span.style)
        if DARK.selection and f"on {DARK.select}" in style:
            cells.update(range(span.start, span.end))
    return cells


def row_for(result, needle: str) -> Text:
    for line in result.lines:
        if needle in line.plain:
            return line
    raise AssertionError(f"no row contains {needle!r}")


def accent_cells(line: Text) -> int:
    return sum(
        span.end - span.start
        for span in line.spans
        if DARK.accent in str(span.style)
    )


def selected_style(line: Text, index: int) -> str:
    for style in styles_at(line, index):
        if f"on {DARK.select}" in style:
            return style
    raise AssertionError(f"cell {index} carries no slab: {styles_at(line, index)}")


# ---------------------------------------------------------------------------
# geometry
# ---------------------------------------------------------------------------


def test_a_shift_arrow_selection_paints_exactly_its_cells_at_every_size():
    for width, height in SIZES:
        # `apply` is five cells at column 0; the space after it is the sixth.
        result = frame(cursor=Pos(2, 6), anchor=Pos(2, 0), width=width, height=height)
        assert_exact(result, width, height)
        row = row_for(result, "apply to one job")
        start = PAD + GUTTER
        assert slab_cells(row) == set(range(start, start + 6)), slab_cells(row)
        # The two-cell cursor gutter is never selected, and the rest of the
        # line keeps its body weight with no slab.
        assert not slab_cells(row) & set(range(PAD, start))
        assert start + 6 not in slab_cells(row)

    done = frame(cursor=Pos(2, 6), anchor=Pos(2, 0))
    assert selected_style(row_for(done, "apply to one job"), 4) == (
        f"{DARK.text} {DARK.selection}"
    )
    assert done.selection == (Pos(2, 0), Pos(2, 6))


def test_selection_geometry_is_cells_not_code_points_on_a_cjk_line():
    lines = ["## thu 03 dec", "", "日本語のテキスト"]
    result = frame(lines=lines, cursor=Pos(2, 3), anchor=Pos(2, 0))
    row = row_for(result, "日本語")
    start = PAD + GUTTER
    # Three wide glyphs are three code points and six cells; the slab spans
    # the code points and covers six terminal cells.
    assert slab_cells(row) == set(range(start, start + 3)), slab_cells(row)
    assert cell_len(row.plain[start : start + 3]) == 6
    assert start + 3 not in slab_cells(row)
    assert_exact(result, 80, 24)


def test_a_selection_across_wrapped_rows_paints_every_row():
    lines = ["## thu 03 dec", "", "word " * 40, "after the wrapped line"]
    result = frame(
        lines=lines, cursor=Pos(2, len(lines[2])), anchor=Pos(2, 0), width=60, height=18
    )
    assert_exact(result, 60, 18)
    # The long line wraps over several rows; every row of it is fully selected.
    rows = [line for line in result.lines[BODY:] if "word" in line.plain]
    assert len(rows) >= 3, [line.plain for line in rows]
    start = PAD + GUTTER
    for line in rows:
        content = line.plain[start:]
        slab = slab_cells(line)
        # Every character of the row is on the slab...
        every_char = {start + index for index, char in enumerate(content) if char != " "}
        assert every_char <= slab, (line.plain, sorted(slab))
        # ...and the slab never reaches past the row's own text.
        assert max(slab) < start + len(content.rstrip()) + 1, (line.plain, sorted(slab))
        # The gutter stays blank on every wrapped row, selected or not.
        assert not slab & set(range(PAD, start))


def test_a_selection_that_spans_lines_paints_each_row_its_own_part():
    result = frame(cursor=Pos(4, 4), anchor=Pos(2, 5))
    first = row_for(result, "apply to one job")
    middle = row_for(result, "dentist today")
    last = row_for(result, "read the attention")
    start = PAD + GUTTER

    # Line 2 from column 5 to its end.
    assert slab_cells(first) == set(range(start + 5, start + len("apply to one job today")))
    # Line 3 is fully inside the selection: every cell, brackets included.
    assert slab_cells(middle) == set(range(start, start + len(NOTE[3])))
    # Line 4 only the first four cells.
    assert slab_cells(last) == set(range(start, start + 4))


def test_a_selected_empty_line_paints_nothing():
    lines = ["## thu 03 dec", "one", "", "three"]
    result = frame(lines=lines, cursor=Pos(3, 3), anchor=Pos(1, 0))
    blank = [
        line
        for line in result.lines[BODY:]
        if not line.plain[PAD + GUTTER :].strip() and "## " not in line.plain
    ]
    assert blank, "the empty line must still be on screen"
    for line in blank:
        assert slab_cells(line) == set()


def test_selected_tag_and_box_switch_from_faint_to_muted():
    result = frame(cursor=Pos(3, len(NOTE[3])), anchor=Pos(3, 0))
    row = row_for(result, "dentist today")
    start = PAD + GUTTER
    tag_index = start + NOTE[3].index("#health")
    box_index = start + NOTE[3].index("- [ ]")
    assert DARK.muted in selected_style(row, tag_index)
    assert DARK.faint not in selected_style(row, tag_index)
    assert DARK.muted in selected_style(row, box_index)
    # Unselected, they are faint again: the lift is the selection's, not a
    # global change to the token.
    plain = frame(cursor=Pos(3, 0))
    clean_row = row_for(plain, "dentist today")
    assert any(DARK.faint in style for style in styles_at(clean_row, tag_index))


def test_the_caret_stays_the_only_accent_on_its_selected_row():
    result = frame(cursor=Pos(2, 8), anchor=Pos(2, 0), show_caret=True)
    row = row_for(result, "apply to one job")
    assert accent_cells(row) == 1
    assert "▌" in row.plain
    assert result.caret is not None
    assert result.caret[0] == BODY + 2


def test_a_selection_taller_than_the_viewport_paints_only_what_is_shown():
    lines = ["## thu 03 dec"] + [f"line {index}" for index in range(60)]
    result = frame(lines=lines, cursor=Pos(55, 0), anchor=Pos(0, 0))
    assert_exact(result, 80, 24)
    assert result.selection == (Pos(0, 0), Pos(55, 0))
    # Every visible row inside the selection is fully painted; the row the
    # caret is on stops at column 0, so it has no slab at all.
    painted = [line for line in result.lines[BODY:] if slab_cells(line)]
    assert painted
    for line in painted:
        assert line.plain[PAD + GUTTER :].startswith("line "), line.plain
        assert slab_cells(line) == set(
            range(PAD + GUTTER, PAD + GUTTER + len(line.plain[PAD + GUTTER :].rstrip()))
        )
    assert all("▌" not in line.plain or not slab_cells(line) for line in result.lines)


# ---------------------------------------------------------------------------
# Frame.selection
# ---------------------------------------------------------------------------


def test_frame_selection_is_normalised_whichever_end_came_first():
    forward = frame(cursor=Pos(3, 4), anchor=Pos(2, 5))
    backward = frame(cursor=Pos(2, 5), anchor=Pos(3, 4))
    assert forward.selection == (Pos(2, 5), Pos(3, 4))
    assert backward.selection == (Pos(2, 5), Pos(3, 4))
    assert slab_cells(row_for(forward, "apply to one job")) == slab_cells(
        row_for(backward, "apply to one job")
    )


def test_frame_selection_is_clamped_into_the_note():
    result = frame(cursor=Pos(2, 5), anchor=Pos(99, 99))
    last = len(NOTE) - 1
    assert result.selection == (Pos(2, 5), Pos(last, len(NOTE[last])))
    assert frame(cursor=Pos(2, 5), anchor=Pos(2, 5)).selection is None
    assert frame(cursor=Pos(2, 5), anchor=None).selection is None


def test_frame_selection_is_none_without_a_note_to_select():
    result = render_frame(
        [],
        Pos(0, 0),
        Pos(0, 0),
        build_rail([], NOW),
        NOW,
        80,
        24,
        error="note unavailable · ctrl-l retry",
        read_only=True,
    )
    assert result.selection is None
    card = frame(anchor=Pos(2, 0), cursor=Pos(2, 6), card=True)
    assert card.selection is None
    assert all(slab_cells(line) == set() for line in card.lines)


# ---------------------------------------------------------------------------
# typing, esc, and the search band
# ---------------------------------------------------------------------------


def test_typing_replaces_the_selection_and_the_slab_goes():
    buffer = Buffer.from_lines(NOTE, Pos(2, 6))
    buffer.goto(Pos(2, 0), extend=True)
    before = frame(buffer.lines, buffer.cursor, buffer.anchor)
    assert slab_cells(row_for(before, "apply to one job")) == set(
        range(PAD + GUTTER, PAD + GUTTER + 6)
    )

    buffer.insert("read ")
    after = frame(buffer.lines, buffer.cursor, buffer.anchor)
    assert buffer.lines[2] == "read to one job today"
    assert after.selection is None
    assert all(slab_cells(line) == set() for line in after.lines)
    assert row_for(after, "read to one job") is not None


def test_esc_clears_the_selection_without_touching_the_text():
    buffer = Buffer.from_lines(NOTE, Pos(2, 6))
    buffer.goto(Pos(2, 0), extend=True)
    assert frame(buffer.lines, buffer.cursor, buffer.anchor).selection is not None
    buffer.clear_selection()
    result = frame(buffer.lines, buffer.cursor, buffer.anchor)
    assert result.selection is None
    assert buffer.lines[2] == NOTE[2]
    assert all(slab_cells(line) == set() for line in result.lines)


def test_the_search_band_owns_the_keyboard_so_no_slab_is_painted():
    open_band = frame(
        cursor=Pos(2, 6),
        anchor=Pos(2, 0),
        query="job",
        hits=[2],
        hit_index=0,
        search_open=True,
    )
    assert open_band.selection == (Pos(2, 0), Pos(2, 6))
    assert all(slab_cells(line) == set() for line in open_band.lines)

    # esc closed the band: the selection it was hiding is painted again.
    closed = frame(cursor=Pos(2, 6), anchor=Pos(2, 0))
    assert slab_cells(row_for(closed, "apply to one job")) == set(
        range(PAD + GUTTER, PAD + GUTTER + 6)
    )


# ---------------------------------------------------------------------------
# the palette
# ---------------------------------------------------------------------------


def test_the_slab_is_a_gray_and_the_accent_is_not_in_it():
    assert DARK.select == "#2E323A"
    assert DARK.selection == f"on {DARK.select}"
    assert DARK.selected == f"{DARK.text} on {DARK.select}"
    assert DARK.accent not in DARK.selection


def test_mono_has_no_slab():
    mono = Palette(mono=True)
    assert mono.selection == ""
    assert mono.selected == ""
    assert MONO.selection == "" and MONO.selected == ""
