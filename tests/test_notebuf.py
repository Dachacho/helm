"""Tests for the modeless v0.4 note buffer.

Every test drives the public surface from the contract: ``Pos``, ``Buffer`` and
the pure wrap/scroll helpers. Widths 60/80/120 are the three frame sizes; the
CJK/emoji cases check that wrapping and movement are cell-aware and never split
a glyph.
"""

from __future__ import annotations

import itertools
import time
import unicodedata

import pytest

from helm.notebuf import (
    Buffer,
    Pos,
    pos_to_visual,
    scroll_for,
    visual_rows,
    visual_to_pos,
    wrap_line,
)

WIDTHS = (60, 80, 120)
FAMILY = "👨\u200d👩\u200d👦"  # one emoji glyph, five code points, two cells


# ---------------------------------------------------------------------------
# positions and construction
# ---------------------------------------------------------------------------


def test_pos_orders_by_line_then_column() -> None:
    assert Pos(0, 5) < Pos(1, 0)
    assert Pos(1, 2) < Pos(1, 3)
    assert Pos(1, 3) == Pos(1, 3)


def test_from_lines_copies_and_clamps() -> None:
    source = ["a", "b"]
    buf = Buffer.from_lines(source, Pos(9, 9))
    assert buf.lines == ["a", "b"]
    assert buf.cursor == Pos(1, 1)
    source.append("c")
    assert buf.lines == ["a", "b"]

    empty = Buffer.from_lines([], Pos(4, 4))
    assert empty.lines == [""]
    assert empty.cursor == Pos(0, 0)


def test_text_is_lines_joined_with_newlines() -> None:
    buf = Buffer.from_lines(["one", "", "three"])
    assert buf.text() == "one\n\nthree"
    assert Buffer.from_lines([""]).text() == ""


def test_goto_clamps_into_the_document() -> None:
    buf = Buffer.from_lines(["ab", "cd"])
    buf.goto(Pos(9, 9))
    assert buf.cursor == Pos(1, 2)
    buf.goto(Pos(-3, -3))
    assert buf.cursor == Pos(0, 0)


# ---------------------------------------------------------------------------
# typing and editing
# ---------------------------------------------------------------------------


def test_typing_inserts_at_the_caret() -> None:
    buf = Buffer.from_lines(["abc"], Pos(0, 1))
    buf.insert("X")
    assert buf.lines == ["aXbc"]
    assert buf.cursor == Pos(0, 2)
    buf.insert("yz")
    assert buf.text() == "aXyzbc"
    assert buf.cursor == Pos(0, 4)
    assert buf.anchor is None


def test_insert_empty_text_is_a_no_op() -> None:
    buf = Buffer.from_lines(["ab"], Pos(0, 1))
    buf.insert("")
    assert buf.lines == ["ab"]
    buf.undo()
    assert buf.lines == ["ab"]


def test_insert_with_newlines_splits_and_keeps_the_tail() -> None:
    buf = Buffer.from_lines(["ab"], Pos(0, 1))
    buf.insert("1\n2")
    assert buf.lines == ["a1", "2b"]
    assert buf.cursor == Pos(1, 1)


def test_insert_normalises_crlf() -> None:
    buf = Buffer.from_lines([""], Pos(0, 0))
    buf.insert("one\r\ntwo")
    assert buf.lines == ["one", "two"]
    assert buf.cursor == Pos(1, 3)


def test_insert_replaces_the_selection() -> None:
    buf = Buffer.from_lines(["hello world"], Pos(0, 6))
    buf.goto(Pos(0, 11), extend=True)
    assert buf.selected_text() == "world"
    buf.insert("helm")
    assert buf.lines == ["hello helm"]
    assert buf.cursor == Pos(0, 10)
    assert buf.selection() is None


def test_insert_sanitises_but_keeps_joiners_and_separators() -> None:
    family = "👨\u200d👩\u200d👦"
    buf = Buffer.from_lines([""], Pos(0, 0))
    buf.insert("a\tb\x1b[2J\x07c\u200cd\u2028e" + family)
    assert buf.lines == ["a  b[2Jc\u200cd\u2028e" + family]
    assert buf.cursor == Pos(0, len(buf.lines[0]))


def test_insert_sanitises_every_line_of_a_paste() -> None:
    buf = Buffer.from_lines([""], Pos(0, 0))
    buf.insert("one\t1\n\x00two\x07")
    assert buf.lines == ["one  1", "two"]
    assert buf.cursor == Pos(1, 3)


# ---------------------------------------------------------------------------
# replacing one line: ctrl-d, ctrl-r, ctrl-g
# ---------------------------------------------------------------------------


def test_replace_line_is_one_undo_step() -> None:
    buf = Buffer.from_lines(["ship the par"], Pos(0, 8))
    buf.replace_line(0, "- [ ] ship the par", 8)
    assert buf.lines == ["- [ ] ship the par"]
    assert buf.cursor == Pos(0, 8)
    buf.undo()
    assert buf.lines == ["ship the par"]
    assert buf.cursor == Pos(0, 8)
    buf.redo()
    assert buf.lines == ["- [ ] ship the par"]


def test_replace_line_keeps_the_column_when_the_caret_is_none() -> None:
    buf = Buffer.from_lines(["- [ ] dentist"], Pos(0, 3))
    buf.replace_line(0, "- [x] dentist")
    assert buf.lines == ["- [x] dentist"]
    assert buf.cursor == Pos(0, 3)


def test_replace_line_clamps_the_caret_into_the_new_text() -> None:
    buf = Buffer.from_lines(["a much longer line"], Pos(0, 17))
    buf.replace_line(0, "short", 99)
    assert buf.lines == ["short"]
    assert buf.cursor == Pos(0, 5)

    buf.replace_line(0, "", -4)
    assert buf.lines == [""]
    assert buf.cursor == Pos(0, 0)


def test_replace_line_on_an_unchanged_line_is_a_no_op() -> None:
    buf = Buffer.from_lines(["same line"], Pos(0, 6))
    buf.goto(Pos(0, 4), extend=True)
    buf.replace_line(0, "same line", 0)
    # no snapshot, no caret move, selection kept: nothing happened at all
    assert buf.cursor == Pos(0, 4)
    assert buf.selection() is not None
    buf.undo()
    assert buf.lines == ["same line"]
    assert buf.cursor == Pos(0, 4)


def test_replace_line_clears_the_selection() -> None:
    buf = Buffer.from_lines(["one", "two"], Pos(0, 0))
    buf.goto(Pos(1, 3), extend=True)
    buf.replace_line(1, "- [ ] two")
    assert buf.lines == ["one", "- [ ] two"]
    assert buf.selection() is None


def test_replace_line_only_moves_a_caret_that_is_on_the_line() -> None:
    buf = Buffer.from_lines(["one", "two"], Pos(1, 1))
    buf.replace_line(0, "many more words", 4)
    assert buf.lines == ["many more words", "two"]
    assert buf.cursor == Pos(1, 1)


def test_replace_line_sanitises_and_never_splits() -> None:
    buf = Buffer.from_lines(["old"], Pos(0, 0))
    buf.replace_line(0, "a\tb\x1b[2J\nsecond line\x07\u200d")
    assert buf.lines == ["a  b[2Jsecond line\u200d"]


def test_replace_line_outside_the_document_is_a_no_op() -> None:
    buf = Buffer.from_lines(["only"], Pos(0, 2))
    for index in (-1, 1, 99):
        buf.replace_line(index, "clobber")
    assert buf.lines == ["only"]
    assert buf.cursor == Pos(0, 2)


def test_backspace_deletes_the_selection_across_lines() -> None:
    buf = Buffer.from_lines(["abc", "def"], Pos(0, 1))
    buf.goto(Pos(1, 2), extend=True)
    assert buf.selected_text() == "bc\nde"
    buf.backspace()
    assert buf.lines == ["af"]
    assert buf.cursor == Pos(0, 1)
    buf.undo()
    assert buf.lines == ["abc", "def"]
    assert buf.cursor == Pos(1, 2)
    assert buf.anchor == Pos(0, 1)


def test_newline_splits_the_line_at_the_caret() -> None:
    buf = Buffer.from_lines(["abcdef"], Pos(0, 3))
    buf.newline()
    assert buf.lines == ["abc", "def"]
    assert buf.cursor == Pos(1, 0)

    end = Buffer.from_lines(["ab"], Pos(0, 2))
    end.newline()
    assert end.lines == ["ab", ""]
    assert end.cursor == Pos(1, 0)


def test_newline_replaces_the_selection_first() -> None:
    buf = Buffer.from_lines(["abcdef"], Pos(0, 1))
    buf.goto(Pos(0, 4), extend=True)
    buf.newline()
    assert buf.lines == ["a", "ef"]
    assert buf.cursor == Pos(1, 0)


def test_backspace_joins_with_the_previous_line() -> None:
    buf = Buffer.from_lines(["ab", "cd"], Pos(1, 0))
    buf.backspace()
    assert buf.lines == ["abcd"]
    assert buf.cursor == Pos(0, 2)
    buf.undo()
    assert buf.lines == ["ab", "cd"]
    assert buf.cursor == Pos(1, 0)


def test_backspace_deletes_one_character_inside_a_line() -> None:
    buf = Buffer.from_lines(["ab", "cd"], Pos(1, 2))
    buf.backspace()
    assert buf.lines == ["ab", "c"]
    assert buf.cursor == Pos(1, 1)


def test_backspace_at_the_start_is_a_no_op_without_a_snapshot() -> None:
    buf = Buffer.from_lines([""], Pos(0, 0))
    buf.insert("a")
    buf.backspace()
    assert buf.lines == [""]
    buf.backspace()  # no-op, must not push an undo entry
    buf.undo()
    assert buf.lines == ["a"]
    assert buf.cursor == Pos(0, 1)


def test_delete_joins_with_the_next_line() -> None:
    buf = Buffer.from_lines(["ab", "cd"], Pos(0, 2))
    buf.delete()
    assert buf.lines == ["abcd"]
    assert buf.cursor == Pos(0, 2)
    buf.undo()
    assert buf.lines == ["ab", "cd"]
    assert buf.cursor == Pos(0, 2)


def test_delete_at_the_end_of_the_note_is_a_no_op() -> None:
    buf = Buffer.from_lines(["ab"], Pos(0, 2))
    buf.delete()
    assert buf.lines == ["ab"]
    buf.undo()
    assert buf.lines == ["ab"]
    assert buf.cursor == Pos(0, 2)


def test_delete_line_removes_the_row_and_its_newline() -> None:
    buf = Buffer.from_lines(["one", "two", "three"], Pos(1, 2))
    buf.delete_line()
    assert buf.lines == ["one", "three"]
    assert buf.cursor == Pos(1, 0)
    assert buf.anchor is None
    buf.undo()
    assert buf.lines == ["one", "two", "three"]
    assert buf.cursor == Pos(1, 2)


def test_delete_line_removes_an_empty_row() -> None:
    buf = Buffer.from_lines(["one", "", "three"], Pos(1, 0))
    buf.delete_line()
    assert buf.lines == ["one", "three"]
    assert buf.cursor == Pos(1, 0)


def test_delete_line_at_the_end_lands_on_the_previous_line_end() -> None:
    buf = Buffer.from_lines(["one", "two"], Pos(1, 1))
    buf.delete_line()
    assert buf.lines == ["one"]
    assert buf.cursor == Pos(0, 3)


def test_delete_line_empties_the_last_remaining_line_instead_of_removing_it() -> None:
    buf = Buffer.from_lines(["only"], Pos(0, 2))
    buf.delete_line()
    assert buf.lines == [""]
    assert buf.cursor == Pos(0, 0)
    buf.undo()
    assert buf.lines == ["only"]


def test_delete_line_on_an_empty_note_is_a_no_op_without_a_snapshot() -> None:
    buf = Buffer.from_lines([""], Pos(0, 0))
    buf.delete_line()  # no-op, must not push an undo entry
    assert buf._undo == []
    buf.insert("a")
    buf.undo()
    assert buf.lines == [""]


# ---------------------------------------------------------------------------
# horizontal movement
# ---------------------------------------------------------------------------


def test_left_right_wrap_between_lines() -> None:
    buf = Buffer.from_lines(["ab", "cd"], Pos(1, 0))
    buf.left()
    assert buf.cursor == Pos(0, 2)
    buf.right()
    assert buf.cursor == Pos(1, 0)

    start = Buffer.from_lines(["ab"], Pos(0, 0))
    start.left()
    assert start.cursor == Pos(0, 0)

    end = Buffer.from_lines(["ab"], Pos(0, 2))
    end.right()
    assert end.cursor == Pos(0, 2)


def test_left_and_right_collapse_a_selection() -> None:
    buf = Buffer.from_lines(["abcd"], Pos(0, 1))
    buf.goto(Pos(0, 3), extend=True)
    assert buf.selected_text() == "bc"
    buf.left()
    assert buf.cursor == Pos(0, 1)
    assert buf.selection() is None

    buf.goto(Pos(0, 3), extend=True)
    buf.right()
    assert buf.cursor == Pos(0, 3)
    assert buf.selection() is None


@pytest.mark.parametrize("width", WIDTHS)
def test_up_and_down_walk_wrapped_rows(width: int) -> None:
    text = "x" * (width * 2 + 5)
    buf = Buffer.from_lines([text], Pos(0, 0))
    buf.down(width)
    assert buf.cursor == Pos(0, width)
    buf.down(width)
    assert buf.cursor == Pos(0, width * 2)
    buf.down(width)  # last row
    assert buf.cursor == Pos(0, width * 2)
    buf.up(width)
    assert buf.cursor == Pos(0, width)
    buf.up(width)
    assert buf.cursor == Pos(0, 0)
    buf.up(width)  # first row
    assert buf.cursor == Pos(0, 0)


@pytest.mark.parametrize("width", WIDTHS)
def test_home_and_end_follow_the_visual_row(width: int) -> None:
    text = "y" * (width * 2 + 5)
    buf = Buffer.from_lines([text], Pos(0, width + 3))
    buf.home(width=width)
    assert buf.cursor == Pos(0, width)
    buf.end(width=width)
    assert buf.cursor == Pos(0, width * 2)
    # A caret on a wrap boundary belongs to the next row, so end again moves
    # through the last, shorter row.
    buf.end(width=width)
    assert buf.cursor == Pos(0, width * 2 + 5)
    buf.home(width=width)
    assert buf.cursor == Pos(0, width * 2)

    buf.goto(Pos(0, width * 2 + 2))
    buf.end(width=width)
    assert buf.cursor == Pos(0, width * 2 + 5)
    buf.home(width=width)
    assert buf.cursor == Pos(0, width * 2)


def test_home_and_end_without_width_use_the_logical_line() -> None:
    buf = Buffer.from_lines(["abcdef"], Pos(0, 3))
    buf.home()
    assert buf.cursor == Pos(0, 0)
    buf.end()
    assert buf.cursor == Pos(0, 6)


def test_up_down_preserve_the_display_column_across_wrapped_lines() -> None:
    line = "0123456789abcdefghij"  # 20 code points, two rows at width 10
    buf = Buffer.from_lines([line, line, line], Pos(0, 3))
    buf.down(10)
    assert buf.cursor == Pos(0, 13)
    buf.down(10)
    assert buf.cursor == Pos(1, 3)
    buf.down(10)
    assert buf.cursor == Pos(1, 13)
    buf.down(10)
    assert buf.cursor == Pos(2, 3)
    buf.down(10)
    assert buf.cursor == Pos(2, 13)
    buf.down(10)  # bottom of the note
    assert buf.cursor == Pos(2, 13)

    buf.up(10)
    assert buf.cursor == Pos(2, 3)
    buf.up(10)
    assert buf.cursor == Pos(1, 13)
    buf.up(10)
    assert buf.cursor == Pos(1, 3)
    buf.up(10)
    assert buf.cursor == Pos(0, 13)
    buf.up(10)
    assert buf.cursor == Pos(0, 3)


def test_up_down_clamp_the_column_on_a_short_line() -> None:
    buf = Buffer.from_lines(["0123456789abcdefghij", "xy"], Pos(0, 15))
    buf.down(10)
    assert buf.cursor == Pos(1, 2)
    buf.up(10)
    assert buf.cursor == Pos(0, 12)  # column 2 into the second row


def test_extending_up_and_down_keeps_the_anchor() -> None:
    buf = Buffer.from_lines(["a", "b", "c"], Pos(1, 0))
    buf.down(80, extend=True)
    assert buf.anchor == Pos(1, 0)
    assert buf.cursor == Pos(2, 0)
    assert buf.selected_text() == "b\n"

    buf.clear_selection()
    buf.down(80)
    assert buf.anchor is None


# ---------------------------------------------------------------------------
# cell-aware wrapping and CJK / emoji
# ---------------------------------------------------------------------------


def test_wrap_line_spans_tile_the_line() -> None:
    for text, width in (
        ("abcdef", 3),
        ("你好世界", 4),
        ("a" + FAMILY + "b", 2),
        ("hello", 120),
    ):
        spans = wrap_line(text, width)
        assert spans[0][0] == 0
        assert spans[-1][1] == len(text)
        for (_, end), (start, _) in itertools.pairwise(spans):
            assert end == start
        assert all(end > start for start, end in spans)
    assert wrap_line("", 10) == [(0, 0)]


def test_wrap_line_counts_cjk_as_two_cells() -> None:
    assert wrap_line("你好世界", 4) == [(0, 2), (2, 4)]
    assert wrap_line("你好", 3) == [(0, 1), (1, 2)]
    assert wrap_line("a你b", 2) == [(0, 1), (1, 2), (2, 3)]


def test_wrap_line_never_splits_an_emoji_cluster() -> None:
    assert wrap_line(FAMILY, 2) == [(0, len(FAMILY))]
    assert wrap_line(FAMILY * 2, 2) == [(0, 5), (5, 10)]
    assert wrap_line("🇬🇪🇬🇪", 2) == [(0, 2), (2, 4)]
    # A combining mark stays attached to its base, never heads a row.
    spans = wrap_line("e\u0301e\u0301", 1)
    assert spans == [(0, 2), (2, 4)]
    for start, _ in spans:
        assert unicodedata.combining("e\u0301e\u0301"[start]) == 0


def test_wrap_line_handles_silly_widths() -> None:
    assert wrap_line("abc", 0) == [(0, 1), (1, 2), (2, 3)]
    assert wrap_line("你好", 0) == [(0, 1), (1, 2)]


def test_visual_rows_cover_wrapped_and_empty_lines() -> None:
    rows = visual_rows(["ab", "", "cdef"], 2)
    assert rows == [(0, 0, 2), (1, 0, 0), (2, 0, 2), (2, 2, 4)]


def test_pos_to_visual_uses_display_cells() -> None:
    lines = ["0123456789abcdefghij"]
    assert pos_to_visual(lines, 10, Pos(0, 0)) == (0, 0)
    assert pos_to_visual(lines, 10, Pos(0, 9)) == (0, 9)
    assert pos_to_visual(lines, 10, Pos(0, 10)) == (1, 0)
    assert pos_to_visual(lines, 10, Pos(0, 15)) == (1, 5)
    assert pos_to_visual(lines, 10, Pos(0, 20)) == (1, 10)


def test_visual_to_pos_round_trips() -> None:
    lines = ["0123456789abcdefghij"]
    assert visual_to_pos(lines, 10, 0, 7) == Pos(0, 7)
    assert visual_to_pos(lines, 10, 1, 0) == Pos(0, 10)
    assert visual_to_pos(lines, 10, 1, 10) == Pos(0, 20)
    assert visual_to_pos(lines, 10, 1, 99) == Pos(0, 20)
    assert visual_to_pos(lines, 10, 99, 0) == Pos(0, 10)


def test_visual_positions_respect_wide_glyphs() -> None:
    lines = ["你好世界"]
    assert pos_to_visual(lines, 4, Pos(0, 0)) == (0, 0)
    assert pos_to_visual(lines, 4, Pos(0, 1)) == (0, 2)
    assert pos_to_visual(lines, 4, Pos(0, 2)) == (1, 0)
    assert pos_to_visual(lines, 4, Pos(0, 4)) == (1, 4)
    # Column 3 is the second cell of a wide character; never land inside it.
    assert visual_to_pos(lines, 4, 0, 3) == Pos(0, 1)
    assert visual_to_pos(lines, 4, 1, 2) == Pos(0, 3)
    assert visual_to_pos(lines, 4, 9, 9) == Pos(0, 4)


def test_empty_document_visual_helpers_do_not_raise() -> None:
    assert pos_to_visual([], 80, Pos(0, 0)) == (0, 0)
    assert visual_to_pos([], 80, 0, 0) == Pos(0, 0)
    assert visual_rows([], 80) == []


def test_cjk_movement_is_cell_aware() -> None:
    buf = Buffer.from_lines(["你好世界"], Pos(0, 0))
    buf.down(4)
    assert buf.cursor == Pos(0, 2)
    buf.down(4)
    assert buf.cursor == Pos(0, 2)
    buf.up(4)
    assert buf.cursor == Pos(0, 0)
    buf.goto(Pos(0, 4))
    buf.up(4)
    assert buf.cursor == Pos(0, 2)


def test_cjk_columns_are_measured_in_cells() -> None:
    buf = Buffer.from_lines(["你好世界", "abcdefgh"], Pos(0, 1))
    assert pos_to_visual(buf.lines, 4, buf.cursor) == (0, 2)
    buf.down(4)
    assert buf.cursor == Pos(0, 3)
    buf.down(4)
    assert buf.cursor == Pos(1, 2)
    buf.up(4)
    assert buf.cursor == Pos(0, 3)


def test_emoji_movement_does_not_split_the_cluster() -> None:
    text = "a" + FAMILY + "b"
    assert visual_rows([text], 2) == [(0, 0, 1), (0, 1, 6), (0, 6, 7)]

    buf = Buffer.from_lines([text], Pos(0, 1))
    buf.right()
    assert buf.cursor == Pos(0, 2)  # code points, one at a time
    buf.left()
    assert buf.cursor == Pos(0, 1)
    buf.down(2)
    assert buf.cursor == Pos(0, 6)  # the row after the whole family glyph
    assert buf.lines[0][1:6] == FAMILY


# ---------------------------------------------------------------------------
# paging, note ends, selection
# ---------------------------------------------------------------------------


def test_page_moves_viewport_minus_three_rows() -> None:
    lines = [f"line {index}" for index in range(30)]
    buf = Buffer.from_lines(lines, Pos(5, 0))
    buf.page(1, 80, 10)
    assert buf.cursor == Pos(12, 0)
    buf.page(-1, 80, 10)
    assert buf.cursor == Pos(5, 0)
    buf.page(-1, 80, 10)
    assert buf.cursor == Pos(0, 0)
    buf.page(1, 80, 10)
    assert buf.cursor == Pos(7, 0)
    buf.page(100, 80, 10)
    assert buf.cursor == Pos(29, 0)
    buf.page(-100, 80, 10)
    assert buf.cursor == Pos(0, 0)


def test_page_clamps_the_step_for_a_tiny_viewport() -> None:
    buf = Buffer.from_lines([f"line {index}" for index in range(10)], Pos(4, 0))
    buf.page(1, 80, 2)
    assert buf.cursor == Pos(5, 0)


def test_page_extends_the_selection() -> None:
    buf = Buffer.from_lines([f"line {index}" for index in range(30)], Pos(5, 0))
    buf.page(1, 80, 10, extend=True)
    assert buf.anchor == Pos(5, 0)
    assert buf.cursor == Pos(12, 0)
    selected = buf.selected_text().splitlines()
    assert selected[0] == "line 5"
    assert selected[-1] == "line 11"  # the end position is exclusive
    assert "line 12" not in selected


def test_page_steps_through_wrapped_rows() -> None:
    buf = Buffer.from_lines(["x" * 100], Pos(0, 0))
    buf.page(1, 10, 6)  # a 6-row viewport pages by 3 visual rows
    assert pos_to_visual(buf.lines, 10, buf.cursor) == (3, 0)
    buf.page(1, 10, 6)
    assert pos_to_visual(buf.lines, 10, buf.cursor) == (6, 0)
    buf.page(-1, 10, 6)
    assert pos_to_visual(buf.lines, 10, buf.cursor) == (3, 0)


def test_note_home_and_note_end() -> None:
    buf = Buffer.from_lines(["abc", "de"], Pos(0, 1))
    buf.note_end()
    assert buf.cursor == Pos(1, 2)
    buf.note_home()
    assert buf.cursor == Pos(0, 0)
    buf.note_end(extend=True)
    assert buf.anchor == Pos(0, 0)
    assert buf.selected_text() == "abc\nde"
    buf.insert("x")
    assert buf.lines == ["x"]


def test_select_line_and_select_all() -> None:
    buf = Buffer.from_lines(["one", "two"], Pos(1, 1))
    buf.select_line()
    assert buf.selection() == (Pos(1, 0), Pos(1, 3))
    assert buf.selected_text() == "two"
    buf.insert("x")
    assert buf.lines == ["one", "x"]

    buf.select_all()
    assert buf.selected_text() == "one\nx"
    buf.backspace()
    assert buf.lines == [""]
    assert buf.cursor == Pos(0, 0)
    buf.undo()
    assert buf.lines == ["one", "x"]


def test_selected_text_across_lines() -> None:
    buf = Buffer.from_lines(["abc", "de", "fg"], Pos(0, 1))
    buf.goto(Pos(2, 1), extend=True)
    assert buf.selected_text() == "bc\nde\nf"


def test_clear_selection_keeps_the_caret() -> None:
    buf = Buffer.from_lines(["abcd"], Pos(0, 1))
    buf.goto(Pos(0, 3), extend=True)
    assert buf.selection() is not None
    buf.clear_selection()
    assert buf.selection() is None
    assert buf.cursor == Pos(0, 3)


def test_collapsed_anchor_is_not_a_selection() -> None:
    buf = Buffer.from_lines(["ab"], Pos(0, 1))
    buf.goto(Pos(0, 1), extend=True)
    assert buf.selection() is None
    assert buf.selected_text() == ""


# ---------------------------------------------------------------------------
# undo / redo
# ---------------------------------------------------------------------------


def test_undo_and_redo_walk_the_edit_stack() -> None:
    # v0.5: undo is by action. A typed run is one step, a newline is one, and
    # the next typed run is one — not one step per character.
    buf = Buffer.from_lines([""])
    buf.insert("a", run=True)
    buf.insert("b", run=True)
    buf.newline()
    buf.insert("c", run=True)
    assert buf.lines == ["ab", "c"]
    assert buf.cursor == Pos(1, 1)

    buf.undo()  # the typed "c"
    assert buf.lines == ["ab", ""]
    assert buf.cursor == Pos(1, 0)
    buf.undo()  # the newline
    assert buf.lines == ["ab"]
    assert buf.cursor == Pos(0, 2)
    buf.undo()  # the run "ab", not "b"
    assert buf.lines == [""]
    assert buf.cursor == Pos(0, 0)
    buf.undo()  # nothing left
    assert buf.lines == [""]

    buf.redo()
    assert buf.lines == ["ab"]
    assert buf.cursor == Pos(0, 2)
    buf.redo()
    assert buf.lines == ["ab", ""]
    assert buf.cursor == Pos(1, 0)
    buf.redo()
    assert buf.lines == ["ab", "c"]
    assert buf.cursor == Pos(1, 1)
    buf.redo()  # nothing left
    assert buf.lines == ["ab", "c"]


def test_a_non_run_insert_is_still_one_step_per_call() -> None:
    # The default path the shell does not use for typing: a paste, a tab, a
    # test. One call, one snapshot — the v0.4 behaviour, kept for every caller
    # that does not ask for a run.
    buf = Buffer.from_lines([""])
    buf.insert("a")
    buf.insert("b")
    buf.undo()
    assert buf.lines == ["a"]
    buf.undo()
    assert buf.lines == [""]


def test_a_new_edit_clears_redo() -> None:
    buf = Buffer.from_lines([""])
    buf.insert("a")
    buf.undo()
    assert buf.text() == ""
    buf.insert("b")
    buf.redo()
    assert buf.text() == "b"


def test_undo_restores_cursor_and_selection_after_a_join() -> None:
    buf = Buffer.from_lines(["ab", "cd"], Pos(1, 0))
    buf.backspace()
    assert buf.lines == ["abcd"]
    buf.undo()
    assert buf.lines == ["ab", "cd"]
    assert buf.cursor == Pos(1, 0)
    assert buf.anchor is None


def test_movements_do_not_push_undo_snapshots() -> None:
    buf = Buffer.from_lines(["ab", "cd"], Pos(0, 0))
    buf.insert("x")
    buf.right()
    buf.down(80)
    buf.home()
    buf.end()
    buf.select_all()
    buf.clear_selection()
    buf.undo()
    assert buf.lines == ["ab", "cd"]
    assert buf.cursor == Pos(0, 0)


def test_undo_history_is_deep_on_a_normal_note() -> None:
    buf = Buffer.from_lines([""])
    for _ in range(200):
        buf.insert("x")
    assert buf.lines == ["x" * 200]
    for _ in range(200):
        buf.undo()
    assert buf.lines == [""]
    assert buf.cursor == Pos(0, 0)


# ---------------------------------------------------------------------------
# scrolling
# ---------------------------------------------------------------------------


def test_scroll_for_is_minimal_at_the_edges() -> None:
    assert scroll_for(0, 0, 10) == 0
    assert scroll_for(9, 0, 10) == 0
    assert scroll_for(10, 0, 10) == 1
    assert scroll_for(25, 0, 10) == 16
    assert scroll_for(15, 10, 10) == 10  # already visible, do not move
    assert scroll_for(5, 10, 10) == 5  # above: caret on the top edge
    assert scroll_for(3, 10, 10) == 3
    assert scroll_for(25, 20, 10) == 20  # already visible
    assert scroll_for(25, 10, 10) == 16  # below: caret on the bottom edge


def test_scroll_for_normalises_silly_inputs() -> None:
    assert scroll_for(0, 5, 5) == 0
    assert scroll_for(-3, 4, 5) == 0
    assert scroll_for(7, 3, 0) == 7
    assert scroll_for(7, -4, 5) == 3


# ---------------------------------------------------------------------------
# the big note
# ---------------------------------------------------------------------------


def test_50k_line_note_stays_fast_to_edit_and_move() -> None:
    lines = [f"- [ ] line {index} with a little prose" for index in range(50_000)]
    buf = Buffer.from_lines(lines, Pos(25_000, 6))
    started = time.perf_counter()
    for _ in range(100):
        buf.insert("x")
    for _ in range(10):
        buf.backspace()
    for _ in range(200):
        buf.down(120)
    elapsed = time.perf_counter() - started

    assert len(buf.lines) == 50_000
    assert buf.lines[25_000].startswith("- [ ] " + "x" * 90)
    assert elapsed < 2.0
