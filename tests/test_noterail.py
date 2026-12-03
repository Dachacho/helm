"""Focused tests for the rail projection: order, sections, ages, empty states.

``now`` is a Thursday, 3 December 2026, 09:41 — the clock used by the design
frames. The rail is a pure projection of the lines and does not depend on the
note's day order, so fixtures are written in whichever order makes a line
index clearest.
"""

from __future__ import annotations

from datetime import datetime

from helm.noterail import Rail, build_rail, empty_message

NOW = datetime(2026, 12, 3, 9, 41)


def section(rail, key):
    for candidate in rail.sections:
        if candidate.label == key.upper():
            return candidate
    return None


def rows_of(rail, key):
    found = section(rail, key)
    assert found is not None, f"missing {key.upper()} section in {rail.sections}"
    return found.rows


def titles(rail, key):
    return [row.title for row in rows_of(rail, key)]


def test_empty_rail_has_no_sections():
    rail = build_rail(
        ["## thu 03 dec", "", "- [ ] water plants", "read a paper, take notes"],
        NOW,
    )

    assert rail.sections == ()
    assert rail.rows == ()
    assert rail.is_empty() is True
    assert rail.by_line(2) is None
    assert rail.next_after(0) is None


def test_overdue_oldest_first_with_age():
    rail = build_rail(
        [
            "## thu 03 dec",
            "- [ ] water plants",
            "## mon 23 nov",
            "- [ ] pay rent 2026-11-28",
            "- [ ] renew passport 2026-11-30",
            "- [ ] dentist 2026-12-02",
        ],
        NOW,
    )

    assert [s.label for s in rail.sections] == ["OVERDUE"]
    rows = rows_of(rail, "overdue")
    assert [row.title for row in rows] == ["pay rent", "renew passport", "dentist"]
    assert [row.when for row in rows] == ["5d late", "3d late", "1d late"]
    assert [row.age_days for row in rows] == [5, 3, 1]
    assert all(row.section == "overdue" and row.overdue for row in rows)
    assert [row.line for row in rows] == [3, 4, 5]


def test_today_timed_rows_come_before_all_day():
    rail = build_rail(
        [
            "## thu 03 dec",
            "- [ ] write the brief today",
            "standup today 10:00",
            "- [ ] dentist today 14:00",
        ],
        NOW,
    )

    rows = rows_of(rail, "today")
    assert [row.title for row in rows] == ["standup", "dentist", "write the brief"]
    assert [row.when for row in rows] == ["10:00", "14:00", "all day"]
    assert [row.all_day for row in rows] == [False, False, True]
    assert [row.age_days for row in rows] == [0, 0, 0]
    assert all(row.due is not None and row.due.date() == NOW.date() for row in rows)


def test_next_and_later_fourteen_day_boundary_and_formats():
    rail = build_rail(
        [
            "## thu 03 dec",
            "- [ ] standup tomorrow 10:00",
            "- [ ] review 2026-12-10",
            "- [ ] eleven 2026-12-11",
            "- [ ] seventeen 2026-12-17",
            "- [ ] eighteen 2026-12-18",
            "- [ ] year 2027-01-02",
            "- [ ] taxes 2027-03-01",
        ],
        NOW,
    )

    assert [s.label for s in rail.sections] == ["NEXT", "LATER"]
    assert titles(rail, "next") == ["standup", "review", "eleven", "seventeen"]
    assert [row.when for row in rows_of(rail, "next")] == [
        "fri 10:00",
        "thu",
        "11 dec",
        "17 dec",
    ]
    assert titles(rail, "later") == ["eighteen", "year", "taxes"]
    assert [row.when for row in rows_of(rail, "later")] == ["dec", "jan", "mar"]


def test_stale_boundary_is_older_than_seven_days_and_oldest_first():
    rail = build_rail(
        [
            "## thu 03 dec",
            "- [ ] fresh undated",
            "read a paper, take notes",
            "## thu 26 nov",
            "- [ ] exactly seven",
            "## wed 25 nov",
            "- [ ] eight days",
            "## tue 24 nov",
            "- [ ] nine days",
            "## mon 23 nov",
            "- [ ] ten days",
            "- [x] done old",
        ],
        NOW,
    )

    assert [s.label for s in rail.sections] == ["STALE"]
    rows = rows_of(rail, "stale")
    assert [row.title for row in rows] == ["ten days", "nine days", "eight days"]
    assert [row.when for row in rows] == ["10d", "9d", "8d"]
    assert [row.age_days for row in rows] == [10, 9, 8]
    assert [row.line for row in rows] == [10, 8, 6]
    assert all(row.due is None and not row.overdue for row in rows)


def test_undated_task_without_a_marker_is_not_stale():
    rail = build_rail(["- [ ] orphan", "prose above any marker"], NOW)

    assert rail.is_empty() is True


def test_checked_non_repeating_tasks_never_appear():
    rail = build_rail(
        [
            "## thu 03 dec",
            "- [x] ship the parser fix",
            "- [x] old dated 2026-11-28",
            "- [ ] keep me today",
        ],
        NOW,
    )

    assert [row.title for row in rail.rows] == ["keep me"]
    assert rail.by_line(1) is None
    assert rail.by_line(2) is None


def test_repeating_done_today_moves_to_next_occurrence():
    rail = build_rail(
        [
            "## thu 03 dec",
            "- [ ] gym daily 18:00 @done 2026-12-03",
            "- [ ] standup daily 18:00 @done 2026-12-02",
            "- [ ] review every mon,wed 18:00 @done 2026-12-03",
        ],
        NOW,
    )

    assert titles(rail, "today") == ["standup"]
    assert [row.when for row in rows_of(rail, "today")] == ["18:00"]
    assert titles(rail, "next") == ["gym", "review"]
    assert [row.when for row in rows_of(rail, "next")] == ["fri 18:00", "mon 18:00"]
    assert all(row.repeating for row in rail.rows)
    assert not any(row.overdue for row in rail.rows)


def test_repeating_done_long_ago_returns_as_overdue_not_done():
    rail = build_rail(
        ["## thu 03 dec", "- [ ] water plants weekly @done 2026-11-10"],
        NOW,
    )

    rows = rows_of(rail, "overdue")
    assert [row.title for row in rows] == ["water plants"]
    assert rows[0].when == "16d late"
    assert rows[0].repeating is True
    assert rows[0].overdue is True


def test_archive_lines_never_appear():
    rail = build_rail(
        [
            "## thu 03 dec",
            "- [ ] keep today",
            "## archive",
            "- [ ] forgotten 2026-11-28",
            "- [ ] archived task",
        ],
        NOW,
    )

    assert [row.title for row in rail.rows] == ["keep"]
    assert rail.by_line(3) is None
    assert rail.by_line(4) is None


def test_next_after_walks_the_rail_top_down_and_wraps():
    rail = build_rail(
        [
            "## thu 03 dec",
            "- [ ] upcoming 2026-12-07",
            "- [ ] today thing today 14:00",
            "## mon 23 nov",
            "- [ ] overdue 2026-11-20",
            "- [ ] old undated",
        ],
        NOW,
    )

    assert [row.line for row in rail.rows] == [4, 2, 1, 5]
    assert rail.by_line(2) is not None and rail.by_line(2).section == "today"
    assert rail.by_line(3) is None

    # Rail order, not note order: overdue comes first, then today, next, stale.
    assert rail.next_after(0).line == 4
    assert rail.next_after(4).line == 2
    assert rail.next_after(2).line == 1
    assert rail.next_after(1).line == 5
    assert rail.next_after(5).line == 4  # wraps
    assert rail.next_after(3).line == 4  # off-rail, below: first in rail order
    assert rail.next_after(99).line == 4


def test_reminders_and_repeating_prose_appear_but_plain_bullets_do_not():
    rail = build_rail(
        [
            "## thu 03 dec",
            "- buy milk",
            "#idea for later",
            "dentist tomorrow 14:00",
            "gym every mon,wed 18:00",
        ],
        NOW,
    )

    assert [row.title for row in rail.rows] == ["dentist", "gym"]
    assert [row.when for row in rail.rows] == ["fri 14:00", "mon 18:00"]
    assert [row.repeating for row in rail.rows] == [False, True]


def test_empty_messages_are_the_designed_states():
    assert empty_message([]) == "no dates yet — add one to a line"
    assert empty_message(["## thu 03 dec", ""]) == "no dates yet — add one to a line"
    assert (
        empty_message(["## thu 03 dec", "read the attention paper", "take notes"])
        == "no dates — ctrl-d makes a task"
    )
    assert (
        empty_message(["## thu 03 dec", "read the paper", "- [ ] apply to one job"])
        == "no dates yet — add one to a line"
    )
    # A done-only note is not `nothing dated`: everything open is finished.
    assert (
        empty_message(["## thu 03 dec", "- [x] ship the parser fix 2026-12-01"])
        == "nothing due today"
    )
    assert (
        empty_message(
            [
                "## thu 03 dec",
                "- [x] ship the parser fix 2026-12-01",
                "a done day, read the paper",
            ]
        )
        == "nothing due today"
    )
    assert (
        empty_message(["## thu 03 dec", "## archive", "- [ ] old"])
        == "no dates yet — add one to a line"
    )


def test_projection_carries_the_same_empty_message_as_the_helper():
    lines = ["## thu 03 dec", "read the attention paper", "take notes"]

    rail = build_rail(lines, NOW)

    assert rail.is_empty()
    assert rail.message == empty_message(lines)


def test_fifty_thousand_line_prose_note_builds_its_message_in_one_pass():
    prose = "read the attention paper and take notes"
    lines = ["## thu 03 dec"] + [prose] * 49_999
    assert len(lines) == 50_000

    rail = build_rail(lines, NOW)

    assert rail.is_empty()
    assert rail.message == "no dates — ctrl-d makes a task"


def test_empty_rail_default_has_no_message_and_rows_suppress_it():
    assert Rail(()).message == ""
    assert Rail(()).is_empty()

    rail = build_rail(["## thu 03 dec", "- [ ] dentist today 14:00"], NOW)
    assert not rail.is_empty()
    assert rail.message == ""


def test_when_is_words_that_fit_the_column():
    """`when` is a short phrase: no `!`, no `·`, and inside the 10-cell column."""
    from rich.cells import cell_len

    from helm.noteui import WHEN_COLUMN

    rail = build_rail(
        [
            "## thu 03 dec",
            "- [ ] all day thing",
            "- [ ] dentist today 14:00",
            "## mon 23 nov",
            "- [ ] overdue 2026-11-20",
            "- [ ] stale undated",
            "- [ ] next 2026-12-07",
            "- [ ] later 2027-03-01",
        ],
        NOW,
    )

    whens = [row.when for row in rail.rows]
    assert whens, "the note should project at least one row"
    for when in whens:
        assert "·" not in when, f"the middot belongs to the note body, not {when!r}"
        assert "!" not in when, f"overdue is words now, not {when!r}"
        assert cell_len(when) <= WHEN_COLUMN, f"{when!r} overflows the when column"
