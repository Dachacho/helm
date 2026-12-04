from __future__ import annotations

import pytest

from helm.textutil import (
    cell_width,
    fit,
    humanize_age,
    humanize_minutes,
    pad_right,
    plural,
    strip_ansi,
    truncate,
)

ELLIPSIS = "…"


def test_cell_width_ascii_and_empty() -> None:
    assert cell_width("") == 0
    assert cell_width("hello") == 5
    assert cell_width("a b") == 3


def test_truncate_ascii() -> None:
    assert truncate("hello world", 5) == "hell…"
    assert truncate("hello world", 8) == "hello w…"
    assert truncate("hello world", 11) == "hello world"
    assert truncate("hello world", 20) == "hello world"


def test_truncate_exact_width_is_unchanged() -> None:
    assert truncate("hello", 5) == "hello"
    assert truncate("hello", 4) == "hel…"


def test_truncate_zero_and_negative_width() -> None:
    assert truncate("hello", 0) == ""
    assert truncate("hello", -3) == ""
    assert truncate("", 10) == ""
    assert truncate("", 0) == ""


def test_truncate_without_room_for_ellipsis_cuts_plainly() -> None:
    assert truncate("hello", 2, ellipsis="...") == "he"
    assert truncate("hello", 1, ellipsis="...") == "h"
    assert cell_width(truncate("hello", 1, ellipsis="...")) <= 1


def test_pad_right() -> None:
    assert pad_right("hi", 5) == "hi   "
    assert pad_right("hello", 5) == "hello"
    assert pad_right("hello!", 3) == "hello!"
    assert pad_right("", 2) == "  "
    assert pad_right("hi", 0) == ""
    assert pad_right("hi", -1) == ""


def test_fit() -> None:
    assert fit("hi", 5) == "hi   "
    assert fit("hi", 5, "right") == "   hi"
    assert fit("hello", 5) == "hello"
    assert fit("hello", 5, "right") == "hello"
    assert fit("hello world", 5) == "hell…"
    assert fit("hello world", 5, "right") == "hell…"
    assert fit("hello world", 20, "right") == "         hello world"
    assert fit("hi", 0) == ""
    assert len(fit("hello", 8)) == 8


def test_fit_rejects_unknown_alignment() -> None:
    with pytest.raises(ValueError):
        fit("hi", 5, "center")


def test_cjk_width_and_truncation() -> None:
    assert cell_width("日本語") == 6
    assert truncate("日本語", 6) == "日本語"
    assert truncate("日本語", 5) == "日本…"
    assert truncate("日本語", 4) == "日…"
    for width in range(12):
        cut = truncate("日本語", width)
        assert cell_width(cut) <= width


def test_emoji_and_zwj_sequences_are_not_split() -> None:
    assert cell_width("👍") == 2
    assert cell_width("👩‍💻") == 2
    assert truncate("👩‍💻", 2) == "👩‍💻"
    assert truncate("👩‍💻👩‍💻", 3) == "👩‍💻…"
    assert truncate("👩‍💻👩‍💻", 3).endswith(ELLIPSIS)
    assert not truncate("👩‍💻👩‍💻", 3).endswith("\u200d")
    assert cell_width(truncate("a👩‍💻b", 3)) <= 3


def test_combining_marks() -> None:
    assert cell_width("e\u0301") == 1
    assert truncate("e\u0301", 1) == "e\u0301"
    assert truncate("e\u0301", 0) == ""
    assert truncate("ae\u0301", 2) == "ae\u0301"
    for width in range(5):
        assert cell_width(truncate("ae\u0301x", width)) <= width


def test_truncate_never_ends_on_a_joiner_or_half_flag() -> None:
    for width in range(1, 12):
        cut = truncate("🇬🇪👩‍💻", width)
        assert cell_width(cut) <= width
        assert not cut.endswith("\u200d")
    assert truncate("🇬🇪", 2) == "🇬🇪"
    assert truncate("🇬🇪", 1) == "…"


def test_truncate_keeps_every_whole_flag_in_a_run() -> None:
    """A run of flags is whole pairs: only an odd trailing half is trimmed.

    Reading "a regional indicator followed by another" as half a pair erased a
    run of flags one indicator at a time, so a title or a find query of flags
    collapsed to a bare ellipsis.
    """
    # Two cells per flag, one for the ellipsis: every full pair that fits stays.
    assert truncate("🇯🇵🇯🇵🇯🇵", 5) == "🇯🇵🇯🇵…"
    assert cell_width(truncate("🇯🇵🇯🇵🇯🇵", 5)) == 5
    assert truncate("x🇯🇵🇯🇵🇯🇵", 6) == "x🇯🇵🇯🇵…"
    assert truncate("🇯🇵🇺🇸🇬🇧🇫🇷🇩🇪", 9) == "🇯🇵🇺🇸🇬🇧🇫🇷…"
    # The audit's exact case: one flag plus the ellipsis is three cells.
    assert cell_width(truncate("🇬🇪🇬🇪", 3)) == 3
    assert truncate("🇬🇪🇬🇪", 3) == "🇬🇪…"
    # A pair that fits whole is never split or dropped.
    assert truncate("🇯🇵🇯🇵", 4) == "🇯🇵🇯🇵"
    assert truncate("🇯🇵🇯🇵", 3) == "🇯🇵…"
    # Every width keeps whole pairs only: an even run of indicators.
    for width in range(1, 12):
        cut = truncate("🇯🇵🇺🇸🇬🇧🇫🇷🇩🇪", width)
        assert cell_width(cut) <= width
        body = cut.removesuffix("…")
        assert not body.endswith("\u200d")
        assert sum(1 for char in body if 0x1F1E6 <= ord(char) <= 0x1F1FF) % 2 == 0, cut


def test_pad_right_reaches_width_after_a_trailing_joiner() -> None:
    text = "e\u0301👩\u200d"
    padded = pad_right(text, cell_width(text) + 2)
    assert cell_width(padded) == cell_width(text) + 2


def test_strip_ansi() -> None:
    assert strip_ansi("") == ""
    assert strip_ansi("plain") == "plain"
    assert strip_ansi("\x1b[31mred\x1b[0m") == "red"
    assert strip_ansi("\x1b[1;32mgo\x1b[0m now") == "go now"
    assert strip_ansi("\x1b[?25lhidden cursor") == "hidden cursor"
    assert strip_ansi("\x1b]0;helm title\x07body") == "body"
    assert strip_ansi("\x1b]8;;https://example.com\x1b\\link\x1b]8;;\x1b\\") == "link"


def test_ansi_width_and_truncation() -> None:
    coloured = "\x1b[31mhello world\x1b[0m"
    assert cell_width(coloured) == 11
    assert cell_width(coloured) == cell_width("hello world")
    assert truncate(coloured, 8) == truncate("hello world", 8)
    assert truncate(coloured, 8) == "hello w…"
    assert "\x1b" not in truncate(coloured, 8)
    assert cell_width(truncate(coloured, 8)) == 8


def test_humanize_age_boundaries() -> None:
    assert humanize_age(0) == "now"
    assert humanize_age(-1) == "now"
    assert humanize_age(-3600) == "now"
    assert humanize_age(0.5) == "now"
    assert humanize_age(59) == "59s"
    assert humanize_age(59.9) == "59s"
    assert humanize_age(60) == "1m"
    assert humanize_age(3599) == "59m"
    assert humanize_age(3600) == "1h"
    assert humanize_age(86399) == "23h"
    assert humanize_age(86400) == "1d"
    assert humanize_age(90000) == "1d"


def test_humanize_minutes() -> None:
    assert humanize_minutes(0) == "0m"
    assert humanize_minutes(-10) == "0m"
    assert humanize_minutes(45) == "45m"
    assert humanize_minutes(59) == "59m"
    assert humanize_minutes(60) == "1h"
    assert humanize_minutes(65) == "1h05"
    assert humanize_minutes(120) == "2h"
    assert humanize_minutes(605) == "10h05"


def test_plural() -> None:
    assert plural(0, "item") == "0 items"
    assert plural(1, "item") == "1 item"
    assert plural(3, "item") == "3 items"
    assert plural(1, "person", "people") == "1 person"
    assert plural(2, "person", "people") == "2 people"
    assert plural(0, "entry", "entries") == "0 entries"
