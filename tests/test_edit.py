from __future__ import annotations

import unicodedata
from dataclasses import FrozenInstanceError

import pytest
from rich.cells import cell_len

from helm.editor.edit import (
    Cursor,
    backspace,
    delete,
    end,
    home,
    insert,
    kill_line,
    kill_word,
    move_left,
    move_right,
    split_words,
    window,
    word_left,
    word_right,
)


def is_mark(ch: str) -> bool:
    return unicodedata.combining(ch) != 0 or unicodedata.category(ch) in ("Mn", "Me")


# ---------------------------------------------------------------------------
# cursor
# ---------------------------------------------------------------------------


def test_cursor_defaults_to_empty() -> None:
    cursor = Cursor()
    assert cursor.buffer == ""
    assert cursor.pos == 0


def test_cursor_clamps_a_negative_position() -> None:
    assert Cursor("abc", -3).pos == 0


def test_cursor_clamps_a_position_past_the_end() -> None:
    assert Cursor("abc", 99).pos == 3


def test_cursor_is_frozen() -> None:
    cursor = Cursor("abc", 1)
    with pytest.raises(FrozenInstanceError):
        cursor.pos = 2  # type: ignore[misc]


# ---------------------------------------------------------------------------
# insert
# ---------------------------------------------------------------------------


def test_insert_into_an_empty_buffer() -> None:
    assert insert(Cursor(), "hi") == Cursor("hi", 2)


def test_insert_at_the_start() -> None:
    assert insert(Cursor("world", 0), "hello ") == Cursor("hello world", 6)


def test_insert_in_the_middle() -> None:
    assert insert(Cursor("helo", 2), "l") == Cursor("hello", 3)


def test_insert_at_the_end() -> None:
    assert insert(Cursor("hel", 3), "lo") == Cursor("hello", 5)


def test_insert_strips_newlines_and_tabs() -> None:
    assert insert(Cursor(), "a\nb\tc\r\nd") == Cursor("abcd", 4)


def test_insert_of_only_control_characters_is_a_no_op() -> None:
    cursor = Cursor("keep", 2)
    assert insert(cursor, "\n\t\r") is cursor


def test_insert_of_empty_text_is_a_no_op() -> None:
    cursor = Cursor("keep", 2)
    assert insert(cursor, "") is cursor


def test_insert_keeps_unicode_whole() -> None:
    assert insert(Cursor("ab", 1), "👍日") == Cursor("a👍日b", 3)


# ---------------------------------------------------------------------------
# backspace / delete
# ---------------------------------------------------------------------------


def test_backspace_at_the_start_is_a_no_op() -> None:
    cursor = Cursor("abc", 0)
    assert backspace(cursor) is cursor


def test_backspace_in_the_middle() -> None:
    assert backspace(Cursor("abc", 2)) == Cursor("ac", 1)


def test_backspace_at_the_end() -> None:
    assert backspace(Cursor("abc", 3)) == Cursor("ab", 2)


def test_backspace_keeps_unicode_whole() -> None:
    assert backspace(Cursor("a👍", 2)) == Cursor("a", 1)
    assert backspace(Cursor("日本", 1)) == Cursor("本", 0)


def test_backspace_removes_one_code_point_at_a_time() -> None:
    # "e" + combining acute is two code points, so the first press takes the mark.
    assert backspace(Cursor("e\u0301", 2)) == Cursor("e", 1)


def test_delete_at_the_end_is_a_no_op() -> None:
    cursor = Cursor("abc", 3)
    assert delete(cursor) is cursor


def test_delete_at_the_start() -> None:
    assert delete(Cursor("abc", 0)) == Cursor("bc", 0)


def test_delete_in_the_middle() -> None:
    assert delete(Cursor("abcd", 1)) == Cursor("acd", 1)


def test_delete_keeps_unicode_whole() -> None:
    assert delete(Cursor("a👍b", 1)) == Cursor("ab", 1)


# ---------------------------------------------------------------------------
# movement
# ---------------------------------------------------------------------------


def test_move_left_clamps_at_zero() -> None:
    cursor = Cursor("abc", 0)
    assert move_left(cursor) is cursor


def test_move_right_clamps_at_the_end() -> None:
    cursor = Cursor("abc", 3)
    assert move_right(cursor) is cursor


def test_move_left_and_right_walk_one_character() -> None:
    assert move_left(Cursor("abc", 2)) == Cursor("abc", 1)
    assert move_right(Cursor("abc", 1)) == Cursor("abc", 2)


def test_arrows_step_over_emoji_once() -> None:
    cursor = Cursor("a👍b", 1)
    assert move_right(cursor) == Cursor("a👍b", 2)
    assert move_left(Cursor("a👍b", 2)) == Cursor("a👍b", 1)


def test_word_left_from_the_middle_of_a_word() -> None:
    assert word_left(Cursor("hello world", 8)) == Cursor("hello world", 6)


def test_word_left_from_the_end_of_a_word_lands_on_its_start() -> None:
    assert word_left(Cursor("hello world", 5)) == Cursor("hello world", 0)


def test_word_left_skips_whitespace_backwards() -> None:
    assert word_left(Cursor("hello   world", 8)) == Cursor("hello   world", 0)


def test_word_left_at_the_start_is_a_no_op() -> None:
    cursor = Cursor("hello", 0)
    assert word_left(cursor) is cursor


def test_word_left_with_punctuation() -> None:
    assert word_left(Cursor("foo, bar", 8)) == Cursor("foo, bar", 5)


def test_word_right_lands_on_the_next_word() -> None:
    assert word_right(Cursor("hello world", 2)) == Cursor("hello world", 6)


def test_word_right_skips_punctuation_and_space() -> None:
    assert word_right(Cursor("foo, bar", 0)) == Cursor("foo, bar", 5)


def test_word_right_at_the_end_is_a_no_op() -> None:
    cursor = Cursor("hello world", 11)
    assert word_right(cursor) is cursor


def test_home_and_end() -> None:
    assert home(Cursor("hello", 3)) == Cursor("hello", 0)
    assert end(Cursor("hello", 3)) == Cursor("hello", 5)


def test_home_and_end_at_the_bounds_are_no_ops() -> None:
    start = Cursor("hello", 0)
    finish = Cursor("hello", 5)
    assert home(start) is start
    assert end(finish) is finish


# ---------------------------------------------------------------------------
# kill
# ---------------------------------------------------------------------------


def test_kill_word_removes_the_word_before_the_caret() -> None:
    assert kill_word(Cursor("hello world", 11)) == Cursor("hello ", 6)


def test_kill_word_takes_the_space_before_it() -> None:
    assert kill_word(Cursor("hello world ", 12)) == Cursor("hello ", 6)


def test_kill_word_at_the_start_is_a_no_op() -> None:
    cursor = Cursor("hello", 0)
    assert kill_word(cursor) is cursor


def test_kill_word_with_punctuation() -> None:
    assert kill_word(Cursor("a, b", 4)) == Cursor("a, ", 3)


def test_kill_word_keeps_unicode_whole() -> None:
    assert kill_word(Cursor("héllo wörld", 11)) == Cursor("héllo ", 6)


def test_kill_line_empties_the_buffer() -> None:
    assert kill_line(Cursor("hello", 3)) == Cursor()


def test_kill_line_on_an_empty_buffer_is_a_no_op() -> None:
    cursor = Cursor()
    assert kill_line(cursor) is cursor


# ---------------------------------------------------------------------------
# window
# ---------------------------------------------------------------------------


def test_window_of_an_empty_buffer() -> None:
    assert window("", 0, 20) == ("", 0)
    assert window("", 5, 0) == ("", 0)


def test_window_with_no_room() -> None:
    assert window("hello", 3, 0) == ("", 0)
    assert window("hello", 3, -4) == ("", 0)


def test_window_returns_the_whole_short_buffer() -> None:
    assert window("hello", 2, 20) == ("hello", 2)
    assert window("hello", 5, 20) == ("hello", 5)


def test_window_scrolls_to_show_the_caret_at_the_end() -> None:
    visible, caret = window("hello world", 11, 10)
    assert visible == "llo world"
    assert caret == 9


def test_window_keeps_the_start_when_the_caret_is_at_the_start() -> None:
    visible, caret = window("hello world", 0, 10)
    assert visible == "hello worl"
    assert caret == 0


def test_window_scrolls_when_the_line_exactly_fills_it() -> None:
    # One cell is held for the caret, so an exact fit loses the first character.
    assert window("abcdefghij", 10, 10) == ("bcdefghij", 9)


def test_window_never_exceeds_the_width() -> None:
    for width in range(1, 14):
        for pos in range(len("hello world!") + 1):
            visible, caret = window("hello world!", pos, width)
            assert cell_len(visible) <= width
            assert 0 <= caret <= width - 1


def test_window_does_not_split_cjk() -> None:
    assert window("日本語です", 0, 5) == ("日本", 0)
    visible, caret = window("日本語", 3, 5)
    assert visible == "本語"
    assert caret == 4


def test_window_does_not_split_an_emoji() -> None:
    assert window("a👍b", 1, 2) == ("a", 1)
    assert window("a👍b", 1, 3) == ("a👍", 1)


def test_window_never_opens_with_an_orphaned_combining_mark() -> None:
    # The caret sits between "e" and its combining acute, on a one-cell row.
    assert window("e\u0301c", 1, 1) == ("c", 0)
    visible, caret = window("e\u0301c", 1, 2)
    assert visible == "e\u0301c"
    assert caret == 1


def test_window_when_the_width_is_smaller_than_one_glyph() -> None:
    assert window("日本", 0, 1) == ("", 0)
    assert window("👍", 2, 1) == ("", 0)
    assert window("ab", 0, 1) == ("a", 0)
    assert window("ab", 1, 1) == ("b", 0)


def test_window_clamps_the_caret() -> None:
    assert window("abc", -5, 10) == ("abc", 0)
    assert window("abc", 99, 10) == ("abc", 3)


@pytest.mark.parametrize(
    "buffer",
    ["", "hi", "hello world", "日本語です", "a👍b", "e\u0301clair", "ünïcodé", "a,b;c"],
)
@pytest.mark.parametrize("width", [0, 1, 2, 3, 5, 8, 13])
def test_window_invariants(buffer: str, width: int) -> None:
    for pos in range(len(buffer) + 1):
        visible, caret = window(buffer, pos, width)
        assert visible in buffer
        assert cell_len(visible) <= width
        assert 0 <= caret <= cell_len(visible)
        if visible:
            assert not is_mark(visible[0])
        if width >= 1 and buffer:
            assert caret <= width - 1


# ---------------------------------------------------------------------------
# words
# ---------------------------------------------------------------------------


def test_split_words_on_plain_text() -> None:
    assert split_words("log 25 wrote the parser") == ["log", "25", "wrote", "the", "parser"]


def test_split_words_drops_punctuation_and_keeps_underscores() -> None:
    assert split_words("  :focus   done_thing, now!") == ["focus", "done_thing", "now"]


def test_split_words_keeps_unicode() -> None:
    assert split_words("café 日本語") == ["café", "日本語"]


def test_split_words_of_empty_text() -> None:
    assert split_words("") == []
    assert split_words("   ") == []
