"""v0.5 P1.1/P1.6 — word and paragraph motion, on the buffer's one rule.

The contract (`docs/v05/03-contracts.md` §1):

* A word is a maximal run of ASCII letters/digits/underscore; punctuation and
  whitespace separate words; each CJK character (and any other non-ASCII
  letter) is a word on its own; ``#tag``, ``2026-12-05`` and ``- [ ] `` split on
  their punctuation.
* ``word_right`` lands after the word's last character, ``word_left`` on its
  first. Across a line end the caret joins the neighbouring word: it skips the
  gap (including blank lines) and lands on the word itself.
* ``delete_word_left``/``delete_word_right`` delete that same range in one undo
  step, deleting a selection instead when there is one.
* ``paragraph_up``/``paragraph_down`` stop on a blank line or a ``## `` marker,
  in column 0, clamped at the first and last line.

The tables below are the whole boundary rule; the line-join cases are called out
because that is where a word rule usually drifts.
"""

from __future__ import annotations

import pytest

from helm.notebuf import Buffer, Pos

FAMILY = "👨\u200d👩\u200d👦"


def buf(text: str, col: int = 0) -> Buffer:
    return Buffer.from_lines([text], Pos(0, col))


def snapshots(buffer: Buffer) -> int:
    return len(buffer._undo)


# ---------------------------------------------------------------------------
# the boundary table
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "start", "end"),
    (
        # a plain sentence, from inside, from a gap, and from the end
        ("the quick brown", 0, 3),
        ("the quick brown", 3, 9),
        ("the quick brown", 4, 9),
        ("the quick brown", 9, 15),
        ("the quick brown", 10, 15),
        ("the quick brown", 15, 15),
        # punctuation separates words
        ("hello, world!", 0, 5),
        ("hello, world!", 5, 12),
        ("hello, world!", 12, 13),
        # a task marker splits on its punctuation
        ("- [ ] apply to one job", 0, 11),
        ("- [ ] apply to one job", 11, 14),
        # a tag and a date split too
        ("#tag #health", 0, 4),
        ("#tag #health", 4, 12),
        ("2026-12-05", 0, 4),
        ("2026-12-05", 4, 7),
        ("2026-12-05", 7, 10),
        # each CJK character is its own word
        ("你好世界", 0, 1),
        ("你好世界", 1, 2),
        ("你好世界", 2, 3),
        ("你好世界", 3, 4),
        # an ASCII run stops where the CJK word starts
        ("abc你好", 0, 3),
        ("abc你好", 3, 4),
        # an emoji is a separator, not a word
        ("a 🎉 b", 0, 1),
        ("a 🎉 b", 1, 5),
        # an accented letter is its own word
        ("café", 0, 3),
        ("café", 3, 4),
        # underscores are word characters
        ("_id x", 0, 3),
        # empty and whitespace-only lines stay put
        ("", 0, 0),
        ("   ", 0, 3),
    ),
)
def test_word_right_lands_after_the_word(text: str, start: int, end: int) -> None:
    buffer = buf(text, start)
    buffer.word_right()
    assert buffer.cursor == Pos(0, end)


@pytest.mark.parametrize(
    ("text", "start", "end"),
    (
        ("the quick brown", 0, 0),
        ("the quick brown", 3, 0),
        ("the quick brown", 4, 0),
        ("the quick brown", 9, 4),
        ("the quick brown", 10, 4),
        ("the quick brown", 15, 10),
        ("hello, world!", 13, 7),
        ("hello, world!", 12, 7),
        ("hello, world!", 5, 0),
        ("hello, world!", 7, 0),
        ("- [ ] apply to one job", 11, 6),
        ("- [ ] apply to one job", 14, 12),
        ("#tag #health", 12, 6),
        ("#tag #health", 4, 1),
        ("2026-12-05", 10, 8),
        ("2026-12-05", 7, 5),
        ("2026-12-05", 5, 0),
        ("2026-12-05", 4, 0),
        ("你好世界", 4, 3),
        ("你好世界", 1, 0),
        ("abc你好", 4, 3),
        ("abc你好", 3, 0),
        ("a 🎉 b", 5, 4),
        ("a 🎉 b", 4, 0),
        ("café", 4, 3),
        ("café", 3, 0),
        ("_id x", 4, 0),
        ("", 0, 0),
        ("   ", 3, 0),
    ),
)
def test_word_left_lands_on_the_word(text: str, start: int, end: int) -> None:
    buffer = buf(text, start)
    buffer.word_left()
    assert buffer.cursor == Pos(0, end)


# ---------------------------------------------------------------------------
# line joins: the caret joins the neighbouring word, not the line break
# ---------------------------------------------------------------------------


def test_word_motion_crosses_a_line_end() -> None:
    buffer = Buffer.from_lines(["abc", "def"], Pos(0, 0))
    buffer.word_right()
    assert buffer.cursor == Pos(0, 3)
    buffer.word_right()  # skips the line break and takes "def" whole
    assert buffer.cursor == Pos(1, 3)
    buffer.word_right()  # end of the note
    assert buffer.cursor == Pos(1, 3)

    buffer.word_left()
    assert buffer.cursor == Pos(1, 0)
    buffer.word_left()  # back over the line break to the start of "abc"
    assert buffer.cursor == Pos(0, 0)
    buffer.word_left()
    assert buffer.cursor == Pos(0, 0)


def test_word_motion_skips_blank_lines() -> None:
    buffer = Buffer.from_lines(["abc", "", "def"], Pos(0, 3))
    buffer.word_right()
    assert buffer.cursor == Pos(2, 3)
    buffer.word_left()
    assert buffer.cursor == Pos(2, 0)
    buffer.word_left()
    assert buffer.cursor == Pos(0, 0)


def test_word_motion_skips_trailing_punctuation_at_a_line_end() -> None:
    buffer = Buffer.from_lines(["abc.", "def"], Pos(0, 3))
    buffer.word_right()
    assert buffer.cursor == Pos(1, 3)
    buffer.word_left()
    assert buffer.cursor == Pos(1, 0)
    buffer.word_left()
    assert buffer.cursor == Pos(0, 0)


def test_word_motion_in_an_empty_buffer_is_a_no_op() -> None:
    buffer = Buffer.from_lines([""], Pos(0, 0))
    buffer.word_right()
    assert buffer.cursor == Pos(0, 0)
    buffer.word_left()
    assert buffer.cursor == Pos(0, 0)


# ---------------------------------------------------------------------------
# selection
# ---------------------------------------------------------------------------


def test_extending_by_word_keeps_the_anchor() -> None:
    buffer = buf("hello world", 0)
    buffer.word_right(extend=True)
    assert buffer.anchor == Pos(0, 0)
    assert buffer.cursor == Pos(0, 5)
    assert buffer.selected_text() == "hello"

    cleared = buf("hello world", 11)
    cleared.word_left(extend=True)
    assert cleared.anchor == Pos(0, 11)
    assert cleared.cursor == Pos(0, 6)
    assert cleared.selected_text() == "world"


def test_a_plain_word_move_drops_the_selection() -> None:
    buffer = buf("hello world", 0)
    buffer.word_right(extend=True)
    assert buffer.selection() is not None
    buffer.word_right()
    assert buffer.selection() is None
    assert buffer.cursor == Pos(0, 11)


# ---------------------------------------------------------------------------
# delete by word: one step, and the same boundaries
# ---------------------------------------------------------------------------


def test_delete_word_left_is_one_step() -> None:
    buffer = buf("hello world", 11)
    buffer.delete_word_left()
    assert buffer.lines == ["hello "]
    assert buffer.cursor == Pos(0, 6)
    assert snapshots(buffer) == 1

    buffer.undo()
    assert buffer.lines == ["hello world"]
    assert buffer.cursor == Pos(0, 11)


def test_delete_word_left_from_inside_a_word_takes_that_word() -> None:
    buffer = buf("hello world", 5)
    buffer.delete_word_left()
    assert buffer.lines == [" world"]
    assert buffer.cursor == Pos(0, 0)


def test_delete_word_left_takes_the_gap_before_the_word() -> None:
    buffer = buf("hello world", 6)  # just after the space
    buffer.delete_word_left()
    assert buffer.lines == ["world"]
    assert buffer.cursor == Pos(0, 0)


def test_delete_word_left_joins_lines() -> None:
    buffer = Buffer.from_lines(["abc", "def"], Pos(1, 0))
    buffer.delete_word_left()
    assert buffer.lines == ["def"]
    assert buffer.cursor == Pos(0, 0)

    partial = Buffer.from_lines(["abc", "def"], Pos(1, 2))
    partial.delete_word_left()
    assert partial.lines == ["abc", "f"]
    assert partial.cursor == Pos(1, 0)


def test_delete_word_left_at_the_start_is_a_no_op_without_a_snapshot() -> None:
    buffer = buf("hello", 0)
    buffer.delete_word_left()
    assert buffer.lines == ["hello"]
    assert snapshots(buffer) == 0


def test_delete_word_right_is_one_step() -> None:
    buffer = buf("hello world", 0)
    buffer.delete_word_right()
    assert buffer.lines == [" world"]
    assert buffer.cursor == Pos(0, 0)
    assert snapshots(buffer) == 1
    buffer.undo()
    assert buffer.lines == ["hello world"]


def test_delete_word_right_takes_the_gap_before_the_next_word() -> None:
    buffer = buf("hello world", 5)
    buffer.delete_word_right()
    assert buffer.lines == ["hello"]
    assert buffer.cursor == Pos(0, 5)


def test_delete_word_right_joins_lines() -> None:
    buffer = Buffer.from_lines(["abc", "def"], Pos(0, 1))
    buffer.delete_word_right()  # inside the word: its own end, no join
    assert buffer.lines == ["a", "def"]
    assert buffer.cursor == Pos(0, 1)

    joined = Buffer.from_lines(["abc", "def"], Pos(0, 3))
    joined.delete_word_right()  # the line break and the next word
    assert joined.lines == ["abc"]
    assert joined.cursor == Pos(0, 3)


def test_delete_word_right_at_the_end_is_a_no_op_without_a_snapshot() -> None:
    buffer = buf("hello", 5)
    buffer.delete_word_right()
    assert buffer.lines == ["hello"]
    assert snapshots(buffer) == 0


def test_delete_word_left_deletes_a_selection_instead() -> None:
    buffer = buf("hello world", 0)
    buffer.goto(Pos(0, 5), extend=True)
    assert buffer.selected_text() == "hello"
    buffer.delete_word_left()
    assert buffer.lines == [" world"]
    assert snapshots(buffer) == 1
    buffer.undo()
    assert buffer.selection() == (Pos(0, 0), Pos(0, 5))


def test_delete_word_right_deletes_a_selection_instead() -> None:
    buffer = buf("hello world", 0)
    buffer.goto(Pos(0, 5), extend=True)
    buffer.delete_word_right()
    assert buffer.lines == [" world"]
    assert snapshots(buffer) == 1


def test_alt_backspace_is_the_same_call_as_delete_word_left() -> None:
    # The shell maps alt+backspace and ctrl+backspace onto this; the buffer has
    # exactly one delete-word-left behaviour.
    buffer = buf("dentist fri 14:00", 11)
    buffer.delete_word_left()
    assert buffer.lines == ["dentist  14:00"]
    assert buffer.cursor == Pos(0, 8)


def test_delete_word_left_takes_one_cjk_character() -> None:
    buffer = buf("你好", 2)
    buffer.delete_word_left()
    assert buffer.lines == ["你"]
    assert buffer.cursor == Pos(0, 1)


def test_delete_word_motion_closes_the_typing_run() -> None:
    buffer = Buffer.from_lines([""], Pos(0, 0))
    buffer.insert("ab", run=True)
    buffer.delete_word_left()
    assert buffer.lines == [""]
    assert snapshots(buffer) == 2


# ---------------------------------------------------------------------------
# paragraph motion
# ---------------------------------------------------------------------------

NOTE = [
    "## wed 02 dec",
    "- [ ] a",
    "- [ ] b",
    "",
    "## thu 03 dec",
    "prose that belongs to the day",
    "",
    "## archive",
    "- [ ] an old thing",
]


def test_paragraph_down_stops_on_blank_lines_and_markers() -> None:
    buffer = Buffer.from_lines(NOTE, Pos(0, 0))
    seen = []
    for _ in range(6):
        buffer.paragraph_down()
        seen.append(buffer.cursor)
    # 3 is the blank line, 4 the next marker, 6 the blank, 7 the archive marker,
    # 8 the last line (clamped), and then it stays.
    assert seen == [Pos(3, 0), Pos(4, 0), Pos(6, 0), Pos(7, 0), Pos(8, 0), Pos(8, 0)]


def test_paragraph_up_stops_on_blank_lines_and_markers() -> None:
    buffer = Buffer.from_lines(NOTE, Pos(8, 0))
    seen = []
    for _ in range(6):
        buffer.paragraph_up()
        seen.append(buffer.cursor)
    assert seen == [Pos(7, 0), Pos(6, 0), Pos(4, 0), Pos(3, 0), Pos(0, 0), Pos(0, 0)]


def test_paragraph_motion_lands_in_column_zero() -> None:
    buffer = Buffer.from_lines(NOTE, Pos(5, 9))
    buffer.paragraph_down()
    assert buffer.cursor == Pos(6, 0)
    buffer.paragraph_up()
    assert buffer.cursor == Pos(4, 0)


def test_paragraph_clamps_at_the_note_ends() -> None:
    first = Buffer.from_lines(["## wed 02 dec", "prose"], Pos(0, 3))
    first.paragraph_up()  # nothing above the first line
    assert first.cursor == Pos(0, 3)

    last = Buffer.from_lines(["## wed 02 dec", "prose"], Pos(1, 3))
    last.paragraph_down()  # nothing below
    assert last.cursor == Pos(1, 3)

    no_breaks = Buffer.from_lines(["a", "b"], Pos(0, 1))
    no_breaks.paragraph_down()  # no boundary: the last line, column 0
    assert no_breaks.cursor == Pos(1, 0)
    no_breaks.paragraph_up()  # no boundary: the first line
    assert no_breaks.cursor == Pos(0, 0)


def test_paragraph_motion_extends_the_selection() -> None:
    buffer = Buffer.from_lines(NOTE, Pos(0, 0))
    buffer.paragraph_down(extend=True)
    assert buffer.anchor == Pos(0, 0)
    assert buffer.cursor == Pos(3, 0)
    assert buffer.selected_text().splitlines() == NOTE[:3]

    buffer.clear_selection()
    buffer.goto(Pos(8, 0))
    buffer.paragraph_up(extend=True)
    assert buffer.anchor == Pos(8, 0)
    assert buffer.cursor == Pos(7, 0)


def test_paragraph_motion_closes_the_typing_run() -> None:
    buffer = Buffer.from_lines(["## wed 02 dec", ""], Pos(1, 0))
    buffer.insert("ab", run=True)
    buffer.paragraph_up()  # to the marker, column 0
    buffer.insert("c", run=True)
    assert buffer.lines == ["c## wed 02 dec", "ab"]
    assert snapshots(buffer) == 2


def test_word_motion_closes_the_typing_run() -> None:
    buffer = Buffer.from_lines(["ab"], Pos(0, 0))
    buffer.insert("x", run=True)
    buffer.word_right()  # to the end of "ab"
    buffer.insert("y", run=True)
    assert buffer.lines == ["xaby"]
    assert snapshots(buffer) == 2


# ---------------------------------------------------------------------------
# logical home and end (contract §1: line_home / line_end)
# ---------------------------------------------------------------------------


def test_line_home_lands_on_the_first_non_blank() -> None:
    buffer = Buffer.from_lines(["    task here"], Pos(0, 9))
    buffer.line_home()
    assert buffer.cursor == Pos(0, 4)


def test_line_home_toggles_between_the_indent_and_column_zero() -> None:
    buffer = Buffer.from_lines(["    task here"], Pos(0, 9))
    buffer.line_home()
    assert buffer.cursor == Pos(0, 4)
    buffer.line_home()
    assert buffer.cursor == Pos(0, 0)
    buffer.line_home()
    assert buffer.cursor == Pos(0, 4)


def test_line_home_is_column_zero_when_there_is_no_indent() -> None:
    buffer = Buffer.from_lines(["prose"], Pos(0, 3))
    buffer.line_home()
    assert buffer.cursor == Pos(0, 0)
    buffer.line_home()
    assert buffer.cursor == Pos(0, 0)


def test_line_home_on_a_blank_line_is_the_line_end_then_zero() -> None:
    buffer = Buffer.from_lines(["   "], Pos(0, 1))
    buffer.line_home()
    assert buffer.cursor == Pos(0, 3)
    buffer.line_home()
    assert buffer.cursor == Pos(0, 0)


def test_line_home_uses_the_logical_line_not_the_wrapped_row() -> None:
    # The caret is on the second visual row; line_home still goes to the first
    # non-blank cell of the line, not of the row.
    buffer = Buffer.from_lines(["    the quick brown fox"], Pos(0, 15))
    buffer.line_home()
    assert buffer.cursor == Pos(0, 4)


def test_line_home_after_a_move_goes_to_the_indent_again() -> None:
    buffer = Buffer.from_lines(["    task"], Pos(0, 0))
    buffer.line_home()
    assert buffer.cursor == Pos(0, 4)
    buffer.goto(Pos(0, 7))
    buffer.line_home()  # the memory is not "already at the indent": it goes there
    assert buffer.cursor == Pos(0, 4)


def test_line_home_extends_the_selection() -> None:
    buffer = Buffer.from_lines(["    task here"], Pos(0, 9))
    buffer.line_home(extend=True)
    assert buffer.anchor == Pos(0, 9)
    assert buffer.cursor == Pos(0, 4)
    assert buffer.selected_text() == "task "
    buffer.line_home(extend=True)  # the second press extends on to column 0
    assert buffer.anchor == Pos(0, 9)
    assert buffer.cursor == Pos(0, 0)


def test_line_home_closes_the_typing_run() -> None:
    buffer = Buffer.from_lines(["    "], Pos(0, 4))
    buffer.insert("a", run=True)
    buffer.line_home()
    buffer.insert("b", run=True)
    assert snapshots(buffer) == 2


def test_line_end_is_the_logical_line_end() -> None:
    line = "the quick brown fox jumps over the lazy dog"
    buffer = Buffer.from_lines([line], Pos(0, 3))
    buffer.line_end()
    assert buffer.cursor == Pos(0, len(line))

    # Wrapped or not: no width is involved, so the end is the line's end.
    wrapped = Buffer.from_lines([line], Pos(0, 3))
    wrapped.line_end()
    assert wrapped.cursor.col == len(line)


def test_line_end_extends_the_selection() -> None:
    buffer = Buffer.from_lines(["abc def"], Pos(0, 2))
    buffer.line_end(extend=True)
    assert buffer.anchor == Pos(0, 2)
    assert buffer.cursor == Pos(0, 7)
    assert buffer.selected_text() == "c def"


def test_line_end_closes_the_typing_run() -> None:
    buffer = Buffer.from_lines(["ab"], Pos(0, 0))
    buffer.insert("x", run=True)
    buffer.line_end()
    buffer.insert("y", run=True)
    assert snapshots(buffer) == 2


def test_home_and_end_are_untouched() -> None:
    # The v0.4 callers keep their behaviour; line_home/line_end are additions.
    buffer = Buffer.from_lines(["    task"], Pos(0, 7))
    buffer.home()
    assert buffer.cursor == Pos(0, 0)
    buffer.end()
    assert buffer.cursor == Pos(0, 8)
    buffer.home(width=4)
    assert buffer.cursor == Pos(0, 4)


# ---------------------------------------------------------------------------
# select the word under the caret (double-click)
# ---------------------------------------------------------------------------


def selected(buffer: Buffer) -> str:
    return buffer.selected_text()


def test_select_word_selects_the_whole_word() -> None:
    buffer = buf("hello world", 2)
    buffer.select_word()
    assert buffer.anchor == Pos(0, 0)
    assert buffer.cursor == Pos(0, 5)
    assert selected(buffer) == "hello"


def test_select_word_at_the_end_of_a_word_takes_that_word() -> None:
    buffer = buf("hello world", 5)
    buffer.select_word()
    assert selected(buffer) == "hello"
    assert (buffer.anchor, buffer.cursor) == (Pos(0, 0), Pos(0, 5))


def test_select_word_at_the_start_of_a_word_takes_it() -> None:
    buffer = buf("hello world", 6)
    buffer.select_word()
    assert (buffer.anchor, buffer.cursor) == (Pos(0, 6), Pos(0, 11))
    assert selected(buffer) == "world"


def test_select_word_matches_the_span_word_motion_uses() -> None:
    for text, col in (
        ("hello, world", 8),
        ("#tag", 2),
        ("- [ ] apply", 8),
        ("2026-12-05", 6),
        ("café", 1),
        ("你好世界", 2),
        ("a  b", 0),
    ):
        buffer = Buffer.from_lines([text], Pos(0, col))
        buffer.select_word()
        start, end = buffer.anchor, buffer.cursor
        assert start is not None
        moved = Buffer.from_lines([text], Pos(0, col))
        moved.word_left()
        assert moved.cursor == start, (text, col, start)
        moved.word_right()
        assert moved.cursor == end, (text, col, end)


def test_select_word_on_punctuation_selects_nothing() -> None:
    for text, col in (("hello, world", 6), ("#tag", 0), ("- [ ] apply", 0), ("hello,", 6), ("a - b", 2)):
        buffer = Buffer.from_lines([text], Pos(0, col))
        buffer.select_word()
        assert buffer.selection() is None, (text, col)
        assert buffer.anchor is None
        assert buffer.cursor == Pos(0, col), "a clear must not move the caret"


def test_select_word_selects_one_cjk_character() -> None:
    assert_span("你好世界", 0, 0, 1)
    assert_span("你好世界", 1, 0, 1)
    assert_span("你好世界", 2, 1, 2)
    assert_span("你好世界", 4, 3, 4)


def assert_span(text: str, col: int, start: int, end: int) -> None:
    buffer = Buffer.from_lines([text], Pos(0, col))
    buffer.select_word()
    assert (buffer.anchor, buffer.cursor) == (Pos(0, start), Pos(0, end)), (text, col)
    assert selected(buffer) == text[start:end]


def test_select_word_treats_an_emoji_as_a_separator() -> None:
    # "a 🎉 b": the emoji is a symbol, not a word; the spaces beside it select
    # nothing, while the caret at the end of "a" belongs to "a".
    for col in (2, 3):
        buffer = Buffer.from_lines(["a 🎉 b"], Pos(0, col))
        buffer.select_word()
        assert buffer.selection() is None, col
    assert_span("a 🎉 b", 4, 4, 5)
    assert_span("a 🎉 b", 1, 0, 1)
    assert_span("a 🎉 b", 0, 0, 1)


def test_select_word_on_whitespace_selects_nothing() -> None:
    for text, col in (("   ", 1), ("", 0), ("one  two", 4), ("abc  ", 5)):
        buffer = Buffer.from_lines([text], Pos(0, col))
        buffer.select_word()
        assert buffer.selection() is None, (text, col)
        assert buffer.anchor is None


def test_select_word_at_a_line_end() -> None:
    assert_span("abc", 3, 0, 3)
    buffer = Buffer.from_lines(["abc  "], Pos(0, 5))
    buffer.select_word()  # past the word, on the trailing spaces
    assert buffer.selection() is None


def test_select_word_with_an_explicit_pos() -> None:
    buffer = Buffer.from_lines(["one", "two three"], Pos(0, 1))
    buffer.select_word(Pos(1, 6))
    assert (buffer.anchor, buffer.cursor) == (Pos(1, 4), Pos(1, 9))
    assert selected(buffer) == "three"


def test_select_word_clamps_an_out_of_range_pos() -> None:
    buffer = Buffer.from_lines(["one", "two three"], Pos(0, 1))
    buffer.select_word(Pos(9, 99))  # clamped to the end of the last line
    assert (buffer.anchor, buffer.cursor) == (Pos(1, 4), Pos(1, 9))
    assert selected(buffer) == "three"


def test_select_word_clears_a_selection_it_cannot_replace() -> None:
    buffer = Buffer.from_lines(["one  two"], Pos(0, 0))
    buffer.goto(Pos(0, 3), extend=True)
    assert buffer.selection() is not None
    buffer.select_word(Pos(0, 4))  # between two spaces: no word
    assert buffer.selection() is None
    assert buffer.anchor is None
    assert buffer.cursor == Pos(0, 3)


def test_select_word_keeps_a_combining_mark_with_its_base() -> None:
    # "e" plus a combining acute is one cluster; the selection never ends
    # between the base and its mark.
    assert_span("e\u0301", 0, 0, 2)
    assert_span("e\u0301", 1, 0, 2)
    assert_span("e\u0301", 2, 0, 2)


def test_select_word_closes_the_typing_run() -> None:
    buffer = Buffer.from_lines(["hello"], Pos(0, 0))
    buffer.insert("x", run=True)
    buffer.select_word(Pos(0, 0))
    assert selected(buffer) == "xhello"
    buffer.insert("y", run=True)  # replaces the selection: a new step
    assert snapshots(buffer) == 2
