"""Behavioural tests for ``helm.note`` — the one plain-text note.

Every clock-sensitive assertion is pinned to ``NOW`` (thu 03 dec 2026, the day
the brief was written). Nothing here reads the network or the real clock except
the two helpers whose public signature has no clock (``marker_above``), and
those tests build their markers from ``date.today()``.
"""

from __future__ import annotations

import time
from datetime import date, datetime, timedelta
from datetime import time as clock_time
from pathlib import Path

import pytest

from helm import note as note_mod
from helm.editor.parse import parse_quick_add
from helm.note import (
    ARCHIVE_MARKER,
    LineInfo,
    Note,
    archive_lines,
    capture_index,
    complete_text,
    ensure_capture,
    marker_above,
    parse_done,
    parse_line,
    parse_marker,
    rescue_text,
    search_lines,
    stale_age,
    today_marker,
    unarchive_lines,
)
from helm.textutil import sanitize_text

NOW = datetime(2026, 12, 3, 9, 41)  # Thursday
TODAY = date(2026, 12, 3)
MARKER = "## thu 03 dec"


# ---------------------------------------------------------------------------
# day markers
# ---------------------------------------------------------------------------


def test_today_marker_is_lowercase_and_two_digit() -> None:
    assert today_marker(NOW) == MARKER


def test_parse_marker_round_trips_today() -> None:
    assert parse_marker(MARKER, TODAY) == TODAY
    assert parse_marker(today_marker(datetime(2026, 1, 9, 8, 0)), date(2026, 1, 9)) == date(
        2026, 1, 9
    )


def test_parse_marker_uses_nearest_non_future_year() -> None:
    # The marker was written in 2026; opening the note in 2027, or later in
    # 2026, must not invent a future day marker.
    assert parse_marker(MARKER, date(2027, 2, 10)) == date(2026, 12, 3)
    assert parse_marker(MARKER, date(2026, 12, 20)) == date(2026, 12, 3)


def test_parse_marker_is_case_forgiving_but_not_inventive() -> None:
    assert parse_marker("## THU 03 DEC", TODAY) == TODAY
    assert parse_marker("## thursday 3 december", TODAY) == TODAY
    assert parse_marker(ARCHIVE_MARKER, TODAY) is None
    assert parse_marker("## notes", TODAY) is None
    assert parse_marker("## thu 32 dec", TODAY) is None
    assert parse_marker("- [ ] thu 03 dec", TODAY) is None


def test_parse_done_reads_only_a_real_stamp() -> None:
    assert parse_done("- [ ] gym every mon,wed @done 2026-12-03") == TODAY
    assert parse_done("@done 2026-02-30") is None
    assert parse_done("no stamp here") is None


# ---------------------------------------------------------------------------
# line kinds
# ---------------------------------------------------------------------------


def test_blank_and_marker_lines() -> None:
    blank = parse_line("   ", NOW)
    assert blank.kind == "blank"
    assert blank.text == "   "
    assert blank.title == ""

    marker = parse_line(MARKER, NOW)
    assert marker.kind == "marker"
    assert marker.marker == TODAY
    assert marker.due is None

    archive = parse_line(ARCHIVE_MARKER, NOW)
    assert archive.kind == "marker"
    assert archive.marker is None


def test_task_line_lifts_title_due_and_tag() -> None:
    info = parse_line("- [ ] dentist tomorrow 14:00 #health", NOW)
    assert info.kind == "task"
    assert info.text == "- [ ] dentist tomorrow 14:00 #health"
    assert info.title == "dentist"
    assert info.due == datetime(2026, 12, 4, 14, 0)
    assert info.all_day is False
    assert info.tags == ("health",)
    assert info.has_box is True
    assert info.checked is False
    assert info.done is None


def test_done_task_keeps_its_line() -> None:
    info = parse_line("- [x] ship the parser fix", NOW)
    assert info.kind == "task-done"
    assert info.checked is True
    assert info.title == "ship the parser fix"


def test_prose_reminder_and_plain_bullet() -> None:
    prose = parse_line("read the attention paper, take notes", NOW)
    assert prose.kind == "prose"
    assert prose.title == "read the attention paper, take notes"
    assert prose.has_box is False

    bullet = parse_line("- read the paper", NOW)
    assert bullet.kind == "prose"
    assert bullet.title == "read the paper"
    assert bullet.has_box is False

    reminder = parse_line("dentist 14:00", NOW)
    assert reminder.kind == "reminder"
    assert reminder.title == "dentist"
    assert reminder.due == datetime(2026, 12, 3, 14, 0)

    dated = parse_line("renew passport 12 dec", NOW)
    assert dated.kind == "reminder"
    assert dated.due == datetime(2026, 12, 12, 0, 0)
    assert dated.all_day is True


def test_estimate_is_text_not_a_due_date() -> None:
    info = parse_line("- [ ] write the spec 45m", NOW)
    assert info.minutes == 45
    assert info.title == "write the spec"
    assert info.due is None


def test_relative_words_are_anchored_to_the_day_marker() -> None:
    # Written under wed 02 dec, so "tomorrow" is thu 03 dec, not the day the
    # note happens to be opened.
    info = parse_line("dentist tomorrow 14:00", NOW, marker=date(2026, 12, 2))
    assert info.due == datetime(2026, 12, 3, 14, 0)


# ---------------------------------------------------------------------------
# recurrence
# ---------------------------------------------------------------------------


def test_repeat_without_stamp_is_due_that_marker_day() -> None:
    info = parse_line("- [ ] gym every mon,wed 18:00", NOW, marker=date(2026, 12, 2))
    assert info.repeat == "mon,wed"
    assert info.due == datetime(2026, 12, 2, 18, 0)


def test_repeat_with_stamp_advances_past_the_stamp() -> None:
    info = parse_line(
        "- [ ] gym every mon,wed 18:00 @done 2026-12-02",
        NOW,
        marker=date(2026, 12, 2),
    )
    assert info.done == date(2026, 12, 2)
    assert info.checked is False
    assert info.kind == "task"
    assert info.due == datetime(2026, 12, 7, 18, 0)  # next Monday, 18:00


def test_daily_stamp_today_returns_tomorrow() -> None:
    info = parse_line("- [ ] water plants daily @done 2026-12-03", NOW)
    assert info.repeat == "daily"
    assert info.all_day is True
    assert info.due == datetime(2026, 12, 4, 0, 0)


def test_stale_monthly_stamp_advances_to_the_next_occurrence() -> None:
    # One month of the stamp, not one month of the clock: the line is overdue,
    # which is exactly what the rail must show.
    info = parse_line("- [ ] pay rent monthly @done 2026-10-03", NOW)
    assert info.due == datetime(2026, 11, 3, 0, 0)


# ---------------------------------------------------------------------------
# the plain-prose fast path
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "v0.4 shipped",
        "prose line 000123: a note about the parser and the rail",
        "version 2.0 is out",
    ],
)
def test_plain_numbers_are_not_a_date_hint(text: str) -> None:
    info = parse_line(text, NOW)
    assert info.kind == "prose"
    assert info.title == text
    assert info.due is None
    assert info.repeat is None
    assert info.tags == ()
    assert info.minutes is None
    assert info.done is None


def test_fast_prose_trims_edge_characters() -> None:
    info = parse_line("— follow up on the parser", NOW)
    assert info.kind == "prose"
    assert info.title == "follow up on the parser"
    # A plain bullet is prose that looks like a task; it still titles cleanly.
    assert parse_line("- read the paper", NOW).title == "read the paper"


@pytest.mark.parametrize(
    "text",
    [
        "standup today 10:00",
        "dentist tomorrow",
        "DENTIST TOMORROW",
        "gym mon 18:00",
        "gym friday",
        "review dec 12",
        "review december 12",
        "taxes 2027-03-01",
        "water plants daily",
        "read weekly",
        "pay rent monthly",
        "gym every mon,wed",
        "gym Every Mon,Wed",
        "call 9am",
        "call 9 pm",
        "call 9 a.m.",
        "standup 14:00",
    ],
)
def test_date_hints_still_reach_the_full_parser(text: str) -> None:
    info = parse_line(text, NOW)
    assert info.kind == "reminder"
    assert info.due is not None or info.repeat is not None


def test_tagged_prose_still_uses_the_grammar() -> None:
    info = parse_line("read #health notes", NOW)
    assert info.kind == "prose"
    assert info.tags == ("health",)
    assert info.title == "read notes"


# ---------------------------------------------------------------------------
# complete / uncomplete / promote
# ---------------------------------------------------------------------------


def test_complete_and_uncomplete_a_task() -> None:
    assert complete_text("- [ ] dentist #health", NOW) == "- [x] dentist #health"
    assert complete_text("- [x] dentist #health", NOW) == "- [ ] dentist #health"


def test_promote_prose_and_plain_bullets() -> None:
    assert complete_text("read the paper", NOW) == "- [ ] read the paper"
    assert complete_text("- read the paper", NOW) == "- [ ] read the paper"


def test_complete_never_touches_markers_reminders_or_blank_lines() -> None:
    assert complete_text(MARKER, NOW) == MARKER
    assert complete_text("   ", NOW) == "   "
    assert complete_text("dentist 14:00", NOW) == "dentist 14:00"


def test_repeating_task_writes_and_removes_todays_stamp() -> None:
    line = "- [ ] gym every mon,wed 18:00"
    stamped = complete_text(line, NOW)
    assert stamped == f"{line} @done 2026-12-03"
    # A checked box that silently returns is a lie; a second press is an undo.
    assert complete_text(stamped, NOW) == line


def test_old_stamp_is_replaced_by_today() -> None:
    line = "- [ ] gym every mon,wed 18:00 @done 2026-11-30"
    assert complete_text(line, NOW) == "- [ ] gym every mon,wed 18:00 @done 2026-12-03"


# ---------------------------------------------------------------------------
# rescue
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("renew passport 30 nov", "renew passport today"),
        ("renew passport 12 dec", "renew passport today"),
        ("review the year dec 12", "review the year today"),
        ("dentist tomorrow 14:00", "dentist today 14:00"),
        ("read csapp mon", "read csapp today"),
        ("taxes 2027-03-01", "taxes today"),
        ("clean the desk", "clean the desk today"),
        ("standup 10:00", "standup 10:00 today"),
    ],
)
def test_rescue_redates_to_today_and_keeps_the_clock(before: str, after: str) -> None:
    assert rescue_text(before, NOW) == after


def test_rescued_line_parses_as_today() -> None:
    for before in ("renew passport 30 nov", "dentist tomorrow 14:00", "clean the desk"):
        parsed = parse_quick_add(rescue_text(before, NOW), NOW)
        assert parsed.due is not None
        assert parsed.due.date() == TODAY
    assert parse_quick_add(rescue_text("dentist tomorrow 14:00", NOW), NOW).due == datetime(
        2026, 12, 3, 14, 0
    )


def test_rescue_does_not_rewrite_a_repeat_phrase() -> None:
    # `mon` and `wed` are part of the recurrence, not a date word to replace.
    assert rescue_text("gym every mon,wed 18:00", NOW) == "gym every mon,wed 18:00 today"


def test_rescue_leaves_empty_lines_alone() -> None:
    assert rescue_text("", NOW) == ""
    assert rescue_text("   ", NOW) == "   "


# ---------------------------------------------------------------------------
# capture
# ---------------------------------------------------------------------------


def test_capture_on_an_empty_note() -> None:
    lines, index = ensure_capture([], NOW)
    assert lines == [MARKER, ""]
    assert index == 1
    assert capture_index([], NOW) == 1


def test_capture_reuses_the_blank_line_at_the_end_of_todays_block() -> None:
    lines = [MARKER, "- [ ] x", ""]
    once, index = ensure_capture(lines, NOW)
    twice, index_again = ensure_capture(once, NOW)
    assert once == lines
    assert twice == lines
    assert (index, index_again) == (2, 2)
    assert capture_index(lines, NOW) == 2


def test_capture_ignores_a_whitespace_only_line() -> None:
    lines = [MARKER, "- [ ] x", "   "]
    body, index = ensure_capture(lines, NOW)
    assert body == lines
    assert index == 2


def test_capture_appends_a_blank_below_the_last_line_of_today() -> None:
    lines = [MARKER, "- [ ] dentist", "- [ ] gym"]
    body, index = ensure_capture(lines, NOW)
    assert body == [MARKER, "- [ ] dentist", "- [ ] gym", ""]
    assert index == 3


def test_capture_appends_todays_marker_at_the_end() -> None:
    lines = ["## wed 02 dec", "- [ ] gym"]
    body, index = ensure_capture(lines, NOW)
    assert body == ["## wed 02 dec", "- [ ] gym", "", MARKER, ""]
    assert index == 4


def test_capture_keeps_the_archive_at_the_bottom() -> None:
    lines = ["## wed 02 dec", "- [ ] gym", "", ARCHIVE_MARKER, "- [ ] old"]
    body, index = ensure_capture(lines, NOW)
    assert body == ["## wed 02 dec", "- [ ] gym", "", MARKER, "", ARCHIVE_MARKER, "- [ ] old"]
    assert index == 4


def test_capture_does_not_mistake_the_archive_for_today() -> None:
    lines = [MARKER, "- [ ] x", "", ARCHIVE_MARKER, "- [ ] old"]
    body, index = ensure_capture(lines, NOW)
    assert body == lines
    assert index == 2


def test_capture_never_treats_a_marker_below_the_archive_as_today() -> None:
    """The archive is a hard boundary, even for a marker with today's date."""
    malformed = [
        ARCHIVE_MARKER,
        "- [ ] archived one",
        MARKER,
        "- [ ] today line",
        "## tue 24 nov",
        "- [ ] old line",
    ]
    body, capture = ensure_capture(malformed, NOW)
    expected = [MARKER, "", *malformed]
    assert body == expected
    assert capture == 1

    # Idempotent: a second call finds the new marker above the archive.
    again, index = ensure_capture(body, NOW)
    assert (again, index) == (body, capture)

    # The new line lands above the archive; the archive itself is untouched.
    body[capture] = "- [ ] x"
    archive = body.index(ARCHIVE_MARKER)
    assert body.index("- [ ] x") < archive
    assert body[archive:] == malformed


def test_capture_uses_the_last_marker_that_resolves_to_today() -> None:
    """A note can cross years, so two markers may resolve to the same date."""
    lines = ["## thu 03 dec", "- [ ] old", "", "## wed 03 dec", "- [ ] today"]
    body, capture = ensure_capture(lines, NOW)
    assert body == [*lines, ""]
    assert capture == len(lines)
    assert body[capture - 1] == "- [ ] today"

    again, index = ensure_capture(body, NOW)
    assert (again, index) == (body, capture)


def test_capture_uses_the_last_of_three_same_date_markers() -> None:
    lines = ["## sat 03 dec", "- a", "## fri 03 dec", "- b", "## thu 03 dec", "- c"]
    body, capture = ensure_capture(lines, NOW)
    assert body[-1] == ""
    assert capture == len(lines)
    assert body[capture - 1] == "- c"


def test_capture_ignores_same_date_markers_below_the_archive() -> None:
    lines = [MARKER, "- [ ] above", "", ARCHIVE_MARKER, MARKER, "- [ ] archived"]
    body, capture = ensure_capture(lines, NOW)
    assert body == lines
    assert capture == 2


# ---------------------------------------------------------------------------
# marker_above and stale age
# ---------------------------------------------------------------------------


def test_marker_above_finds_the_governing_day() -> None:
    real_today = date.today()
    today_start = datetime.combine(real_today, clock_time.min)
    yesterday = real_today - timedelta(days=1)
    lines = [
        today_marker(today_start),
        "",
        "- [ ] a",
        today_marker(datetime.combine(yesterday, clock_time.min)),
        "- [ ] b",
    ]
    assert marker_above(lines, 2) == (0, real_today)
    assert marker_above(lines, 4) == (3, yesterday)
    assert marker_above(["- [ ] no marker"], 0) is None
    assert marker_above([today_marker(today_start), "", ARCHIVE_MARKER, "- [ ] old"], 3) is None


def test_stale_age_boundary_is_more_than_seven_days() -> None:
    eight = "## wed 25 nov"
    seven = "## thu 26 nov"
    assert stale_age([eight, "clean the desk"], 1, NOW) == 8
    assert stale_age([seven, "clean the desk"], 1, NOW) is None
    assert stale_age(["## tue 24 nov", "clean the desk"], 1, NOW) == 9


def test_stale_age_ignores_dated_done_marker_and_blank_lines() -> None:
    old = "## wed 25 nov"
    assert stale_age([old, "dentist 30 nov"], 1, NOW) is None
    assert stale_age([old, "read 10:00"], 1, NOW) is None
    assert stale_age([old, "- [x] ship the parser fix"], 1, NOW) is None
    assert stale_age([old], 0, NOW) is None
    assert stale_age([old, ""], 1, NOW) is None
    assert stale_age([old, "clean the desk"], 7, NOW) is None


def test_stale_age_counts_an_open_task_with_an_estimate() -> None:
    lines = ["## wed 25 nov", "- [ ] clean the desk 45m"]
    assert stale_age(lines, 1, NOW) == 8


def test_archived_lines_are_never_stale() -> None:
    lines = ["## wed 25 nov", "", ARCHIVE_MARKER, "- [ ] clean the desk"]
    assert stale_age(lines, 3, NOW) is None


def test_lines_above_any_marker_are_never_stale() -> None:
    assert stale_age(["clean the desk"], 0, NOW) is None


# ---------------------------------------------------------------------------
# archive
# ---------------------------------------------------------------------------


def test_archive_creates_the_section_and_moves_the_line() -> None:
    lines = [MARKER, "", "- [ ] one", "- [ ] two"]
    body, index = archive_lines(lines, 2)
    assert body == [MARKER, "", "- [ ] two", "", ARCHIVE_MARKER, "- [ ] one"]
    assert index == 5
    assert body[index] == "- [ ] one"
    assert body.count(ARCHIVE_MARKER) == 1


def test_archiving_twice_puts_the_newest_first_and_reuses_the_marker() -> None:
    lines = [MARKER, "", "- [ ] one", "- [ ] two"]
    body, _ = archive_lines(lines, 2)
    body, index = archive_lines(body, 2)  # "- [ ] two"
    assert body.count(ARCHIVE_MARKER) == 1
    assert body[body.index(ARCHIVE_MARKER) + 1] == "- [ ] two"
    assert body[index] == "- [ ] two"
    assert "- [ ] one" in body


def test_archive_refuses_markers_headings_and_blanks() -> None:
    for index, text in ((0, MARKER), (1, ""), (2, "## notes")):
        lines = [MARKER, "", "## notes"]
        body, position = archive_lines(lines, index)
        assert body == lines
        assert position == index
        assert ARCHIVE_MARKER not in body


def test_archive_out_of_range_is_a_no_op() -> None:
    lines = [MARKER, "", "- [ ] one"]
    assert archive_lines(lines, 9) == (lines, 9)


def test_unarchive_restores_above_the_capture_line() -> None:
    lines = [MARKER, "- [ ] keep", "", ARCHIVE_MARKER, "- [ ] one"]
    body, index = unarchive_lines(lines, 4, NOW)
    assert body == [MARKER, "- [ ] keep", "- [ ] one", "", ARCHIVE_MARKER]
    assert index == 2
    assert body[3] == ""  # the capture line is the last line of today's block
    assert body[-1] == ARCHIVE_MARKER


def test_unarchive_creates_todays_section_when_absent() -> None:
    lines = ["## wed 02 dec", "- [ ] keep", ARCHIVE_MARKER, "- [ ] one"]
    body, index = unarchive_lines(lines, 3, NOW)
    assert body == [
        "## wed 02 dec",
        "- [ ] keep",
        "",
        MARKER,
        "- [ ] one",
        "",
        ARCHIVE_MARKER,
    ]
    assert body[index] == "- [ ] one"
    assert body[index + 1] == ""
    assert "## archive" in body


def test_archive_then_unarchive_keeps_every_line() -> None:
    lines = [MARKER, "", "- [ ] one", "- [ ] two"]
    archived, _ = archive_lines(lines, 2)
    restored, index = unarchive_lines(archived, archived.index("- [ ] one"), NOW)
    assert sorted(restored) == sorted(lines + [ARCHIVE_MARKER, ""])
    assert restored[index] == "- [ ] one"


# ---------------------------------------------------------------------------
# search
# ---------------------------------------------------------------------------


def test_search_is_case_insensitive_and_needs_three_characters() -> None:
    lines = ["Dentist tomorrow", "read the paper", "dental", "- [ ] dentist"]
    assert search_lines(lines, "de") == []
    assert search_lines(lines, "  d  ") == []
    assert search_lines(lines, "DENT") == [0, 2, 3]
    assert search_lines(lines, "den") == [0, 2, 3]


def test_search_is_literal_not_a_regex() -> None:
    assert search_lines(["axb"], "a.b") == []
    assert search_lines(["a.b"], "a.b") == [0]


def test_search_finds_archive_and_cjk() -> None:
    lines = ["日本語のメモ", ARCHIVE_MARKER, "- [ ] old 日本語"]
    assert search_lines(lines, "日本語") == [0, 2]
    assert search_lines(lines, "archive") == [1]


# ---------------------------------------------------------------------------
# unicode
# ---------------------------------------------------------------------------


def test_cjk_and_emoji_survive_the_parser_and_actions() -> None:
    info = parse_line("日本語のメモ 🧠 tomorrow 14:00", NOW)
    assert isinstance(info, LineInfo)
    assert info.title == "日本語のメモ 🧠"
    assert info.due == datetime(2026, 12, 4, 14, 0)
    assert complete_text("日本語のメモ 🧠", NOW) == "- [ ] 日本語のメモ 🧠"
    assert rescue_text("日本語 12 dec", NOW) == "日本語 today"


# ---------------------------------------------------------------------------
# the file
# ---------------------------------------------------------------------------


def test_missing_file_loads_as_empty(tmp_path: Path) -> None:
    note = Note.load(tmp_path / "helm.md")
    assert note.lines() == []
    assert note.path == tmp_path / "helm.md"


def test_round_trip_is_exact_and_ends_with_one_newline(tmp_path: Path) -> None:
    path = tmp_path / "helm.md"
    lines = [MARKER, "", "- [ ] dentist today 14:00 #health", "prose only"]
    Note(path).save(lines)
    assert path.read_bytes() == ("\n".join(lines) + "\n").encode()
    assert Note.load(path).lines() == lines


def test_empty_note_saves_an_empty_file(tmp_path: Path) -> None:
    path = tmp_path / "helm.md"
    Note(path).save([])
    assert path.read_bytes() == b""
    assert Note.load(path).lines() == []


def _joined_bytes(lines: list[str]) -> bytes:
    """The old whole-file shape, as the streamed save must still produce."""
    body = [sanitize_text(line, keep_newlines=False) for line in lines]
    text = "\n".join(body)
    if body:
        text += "\n"
    return text.encode("utf-8")


@pytest.mark.parametrize(
    ("name", "lines"),
    [
        ("empty", []),
        ("one line", ["one line"]),
        ("no trailing blank", ["one", "two"]),
        ("crlf input", ["one\r\n", "two\rthree"]),
        ("tabs and controls", ["tab\there", "bell\x07", "nul\x00del\x7f"]),
        ("cjk and emoji", ["日本語のメモ 🧠", "👨‍👩‍👧‍👦 café"]),
        ("fifty thousand lines", [f"line {index:05d}" for index in range(50_000)]),
    ],
)
def test_streamed_save_matches_the_joined_bytes_and_is_idempotent(
    name: str, lines: list[str], tmp_path: Path
) -> None:
    """Streaming changes no byte: the disk is the old join, then the same again."""
    path = tmp_path / "helm.md"
    note = Note(path)
    note.save(lines)
    expected = _joined_bytes(lines)
    assert path.read_bytes() == expected, name

    loaded = Note.load(path).lines()
    assert loaded == [sanitize_text(line, keep_newlines=False) for line in lines], name
    note.save(loaded)
    assert path.read_bytes() == expected, name
    assert sorted(entry.name for entry in tmp_path.iterdir()) == ["helm.md"], name


def test_a_failed_load_writes_nothing_and_leaves_no_temp(tmp_path: Path) -> None:
    directory = tmp_path / "not-a-note"
    directory.mkdir()
    note = Note.load(directory)
    assert note.load_error

    with pytest.raises(OSError):
        note.save(["must not be written"])

    assert list(tmp_path.iterdir()) == [directory]


def test_a_changed_file_is_refused_before_a_temp_exists(tmp_path: Path) -> None:
    path = tmp_path / "helm.md"
    path.write_text("original\n", encoding="utf-8")
    note = Note.load(path)
    path.write_text("theirs\n", encoding="utf-8")

    with pytest.raises(note_mod.NoteChangedOnDisk):
        note.save(["mine"])

    assert path.read_text(encoding="utf-8") == "theirs\n"
    assert sorted(entry.name for entry in tmp_path.iterdir()) == ["helm.md"]


def test_load_handles_crlf_and_lone_cr(tmp_path: Path) -> None:
    path = tmp_path / "helm.md"
    path.write_bytes(b"## thu 03 dec\r\n\r\n- [ ] x\r\nprose\rmore\r\n")
    assert Note.load(path).lines() == [MARKER, "", "- [ ] x", "prose", "more"]


def test_save_always_writes_lf(tmp_path: Path) -> None:
    path = tmp_path / "helm.md"
    Note(path).save([MARKER, "- [ ] x"])
    data = path.read_bytes()
    assert b"\r" not in data
    assert data == b"## thu 03 dec\n- [ ] x\n"


def test_load_survives_a_broken_byte(tmp_path: Path) -> None:
    path = tmp_path / "helm.md"
    path.write_bytes(b"caf\xe9 au lait\n")
    assert Note.load(path).lines()[0].startswith("caf")


def test_load_handles_a_directory_path(tmp_path: Path) -> None:
    assert Note.load(tmp_path).lines() == []


def test_save_creates_missing_parents(tmp_path: Path) -> None:
    path = tmp_path / "deep" / "helm.md"
    Note(path).save(["one line"])
    assert Note.load(path).lines() == ["one line"]


def test_save_is_atomic_and_leaves_no_temp_file(tmp_path: Path, monkeypatch) -> None:
    path = tmp_path / "helm.md"
    Note(path).save(["old"])

    calls: list[tuple[Path, Path]] = []
    real_replace = note_mod.os.replace

    def spy(src: object, dst: object) -> None:
        calls.append((Path(str(src)), Path(str(dst))))
        real_replace(src, dst)

    monkeypatch.setattr(note_mod.os, "replace", spy)
    Note(path).save(["new", "note"])

    assert calls
    assert calls[0][0].parent == path.parent
    assert calls[0][1] == path
    assert sorted(entry.name for entry in tmp_path.iterdir()) == ["helm.md"]
    assert Note.load(path).lines() == ["new", "note"]


def test_a_failed_replace_keeps_the_old_note(tmp_path: Path, monkeypatch) -> None:
    path = tmp_path / "helm.md"
    Note(path).save(["original"])

    def boom(src: object, dst: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(note_mod.os, "replace", boom)
    with pytest.raises(OSError):
        Note(path).save(["half written"])

    assert path.read_text(encoding="utf-8") == "original\n"
    assert sorted(entry.name for entry in tmp_path.iterdir()) == ["helm.md"]


def test_unicode_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "helm.md"
    lines = [MARKER, "- [ ] 日本語のメモ 🧠", "café — “quotes”"]
    Note(path).save(lines)
    assert Note.load(path).lines() == lines


def test_fifty_thousand_lines_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "helm.md"
    lines: list[str] = []
    for index in range(50_000):
        if index % 100 == 0:
            day = date(2026, 12, 3) - timedelta(days=index // 100)
            lines.append(today_marker(datetime.combine(day, clock_time.min)))
        elif index % 9 == 0:
            lines.append(f"- [x] shipped item {index} 🧠")
        elif index % 5 == 0:
            lines.append("")
        else:
            lines.append(f"prose line {index}")
    note = Note(path)
    note.save(lines)
    loaded = Note.load(path)
    assert len(loaded.lines()) == 50_000
    assert loaded.lines() == lines


# ---------------------------------------------------------------------------
# the rail on a real-sized note
# ---------------------------------------------------------------------------

AUDIT_DAYS = 1000  # 1000 days x 50 lines = 50,000


def audit_note() -> list[str]:
    """A note shaped like the usage audit: prose-heavy, few dates, one marker a day."""
    lines: list[str] = []
    serial = 0
    start = date(2026, 12, 3)
    for offset in range(AUDIT_DAYS):
        day = start - timedelta(days=offset)
        lines.append(today_marker(datetime.combine(day, clock_time.min)))
        lines.append(f"- [x] shipped item {offset:04d}")
        lines.append(f"- [ ] call back about item {offset:04d}")
        lines.append(f"- [ ] dentist {day.isoformat()} 14:00")
        lines.append(f"standup {day.isoformat()} 10:00")
        lines.append("")
        for _ in range(44):
            lines.append(f"prose line {serial:06d}: a note about the parser and the rail")
            serial += 1
    return lines


def test_fifty_thousand_line_audit_note_builds_a_rail_under_a_second() -> None:
    noterail = pytest.importorskip("helm.noterail")  # projected in the merged build
    lines = audit_note()
    assert len(lines) == 50_000

    started = time.perf_counter()
    rail = noterail.build_rail(lines, NOW)
    elapsed = time.perf_counter() - started

    assert len(rail.rows) > 0  # it really projected the dated lines
    assert elapsed < 1.0, f"build_rail took {elapsed * 1000:.0f} ms on 50k lines"
