"""Behavioural tests for ``helm.editor.parse`` — type like you talk.

Every clock-sensitive assertion is pinned to ``NOW`` (a Thursday) so the parser
stays reproducible. Nothing here touches a file, the network or the real clock;
``parse_quick_add`` must obey the ``now`` it is handed.
"""

from __future__ import annotations

from datetime import datetime

from helm.editor.parse import (
    format_when,
    next_due,
    parse_estimate,
    parse_quick_add,
    parse_when,
)

NOW = datetime(2026, 12, 3, 10, 4)  # Thursday


def parse(text: str, now: datetime = NOW):
    return parse_quick_add(text, now)


# ---------------------------------------------------------------------------
# dates and times
# ---------------------------------------------------------------------------


def test_full_example_lifts_title_due_and_tag() -> None:
    item = parse("Dentist tomorrow 14:00 #health")
    assert item.title == "Dentist"
    assert item.due == datetime(2026, 12, 4, 14, 0)
    assert item.all_day is False
    assert item.tags == ("health",)
    assert item.minutes is None


def test_meridiem_with_at_keyword() -> None:
    item = parse("dentist tomorrow at 2pm")
    assert item.title == "dentist"
    assert item.due == datetime(2026, 12, 4, 14, 0)


def test_time_only_today_or_tomorrow_if_passed() -> None:
    today = parse("call mom at 6pm")
    assert today.title == "call mom"
    assert today.due == datetime(2026, 12, 3, 18, 0)

    evening = parse("call mom at 6pm", datetime(2026, 12, 3, 19, 30))
    assert evening.due == datetime(2026, 12, 4, 18, 0)


def test_repeat_weekday_list() -> None:
    item = parse("every mon,wed gym 18:00")
    assert item.title == "gym"
    assert item.repeat == "mon,wed"
    assert item.due == datetime(2026, 12, 7, 18, 0)  # the Monday after Thu 3 Dec


def test_repeat_weekday_list_with_and() -> None:
    item = parse("every monday and friday yoga")
    assert item.title == "yoga"
    assert item.repeat == "mon,fri"
    assert item.due == datetime(2026, 12, 4, 0, 0)  # tomorrow is a Friday


def test_repeat_daily_keeps_the_clock_time() -> None:
    item = parse("standup daily 09:30")
    assert item.title == "standup"
    assert item.repeat == "daily"
    # 09:30 has already gone today, so the first open occurrence is tomorrow.
    assert item.due == datetime(2026, 12, 4, 9, 30)

    early = parse("standup daily 09:30", datetime(2026, 12, 3, 8, 0))
    assert early.due == datetime(2026, 12, 3, 9, 30)


def test_weekday_is_all_day() -> None:
    item = parse("ship v0.3 fri")
    assert item.title == "ship v0.3"
    assert item.due == datetime(2026, 12, 4, 0, 0)
    assert item.all_day is True
    assert item.minutes is None


def test_weekday_today_and_next_weekday() -> None:
    friday = datetime(2026, 12, 4, 10, 0)
    assert parse("ship fri", friday).due == datetime(2026, 12, 4, 0, 0)
    assert parse("ship next fri", friday).due == datetime(2026, 12, 11, 0, 0)


def test_month_day_both_word_orders() -> None:
    day_first = parse("renew passport 12 dec")
    month_first = parse("renew passport dec 12")
    for item in (day_first, month_first):
        assert item.title == "renew passport"
        assert item.due == datetime(2026, 12, 12, 0, 0)
        assert item.all_day is True


def test_month_day_rolls_to_next_year() -> None:
    later = datetime(2026, 12, 20, 9, 0)
    assert parse("renew passport 12 dec", later).due == datetime(2027, 12, 12, 0, 0)


def test_iso_date_with_a_time_before_the_title() -> None:
    item = parse("2026-12-24 18:00 dinner")
    assert item.title == "dinner"
    assert item.due == datetime(2026, 12, 24, 18, 0)
    assert item.all_day is False


def test_bare_tomorrow_is_all_day() -> None:
    item = parse("tomorrow")
    assert item.title == "Untitled"
    assert item.due == datetime(2026, 12, 4, 0, 0)
    assert item.all_day is True


def test_time_range_keeps_the_start_and_leaves_a_clean_title() -> None:
    item = parse("14:00-15:00 therapy")
    assert item.title == "therapy"
    assert item.due == datetime(2026, 12, 3, 14, 0)

    meridiem = parse("2pm-3pm call")
    assert meridiem.title == "call"
    assert meridiem.due == datetime(2026, 12, 3, 14, 0)


def test_dangling_connector_is_trimmed() -> None:
    item = parse("Dentist on 12 dec")
    assert item.title == "Dentist"
    assert item.due == datetime(2026, 12, 12, 0, 0)


# ---------------------------------------------------------------------------
# estimates
# ---------------------------------------------------------------------------


def test_minutes_estimate_has_no_due() -> None:
    item = parse("read 45m")
    assert item.title == "read"
    assert item.minutes == 45
    assert item.due is None


def test_hour_and_minute_estimate() -> None:
    item = parse("write spec 1h30")
    assert item.title == "write spec"
    assert item.minutes == 90


def test_approximate_hours() -> None:
    item = parse("deep work ~2h")
    assert item.title == "deep work"
    assert item.minutes == 120


def test_estimate_does_not_eat_a_clock_time() -> None:
    assert parse_estimate("call mom at 6pm") == (None, "call mom at 6pm")
    item = parse("call mom at 6pm")
    assert item.minutes is None
    assert item.due == datetime(2026, 12, 3, 18, 0)


def test_word_units() -> None:
    assert parse_estimate("review deck 3 hours")[0] == 180
    assert parse_estimate("tidy up 20 min")[0] == 20
    assert parse_estimate("no duration here")[0] is None


# ---------------------------------------------------------------------------
# titles and tags
# ---------------------------------------------------------------------------


def test_lesson_number_is_not_a_time() -> None:
    item = parse("Lesson 3.3")
    assert item.title == "Lesson 3.3"
    assert item.due is None
    assert item.minutes is None


def test_bare_trailing_number_needs_a_date_word() -> None:
    assert parse("call mom 6").due is None
    assert parse("call mom 6").title == "call mom 6"
    assert parse("dentist tomorrow 6").due == datetime(2026, 12, 4, 6, 0)


def test_tags_are_deduped_in_order() -> None:
    item = parse("ping sam #work #urgent #work")
    assert item.tags == ("work", "urgent")
    assert item.title == "ping sam"


def test_hash_inside_a_word_is_not_a_tag() -> None:
    item = parse("C# practice #code")
    assert item.tags == ("code",)
    assert item.title == "C# practice"
    assert parse("learn C#").title == "learn C#"


def test_title_case_and_internal_punctuation_survive() -> None:
    item = parse("Wire the weather pane, then test")
    assert item.title == "Wire the weather pane, then test"
    assert item.due is None
    assert item.tags == ()


def test_no_trailing_separators() -> None:
    assert parse("Ship v0.3.").title == "Ship v0.3"
    assert parse("Dentist, tomorrow 14:00").title == "Dentist"
    assert parse("  dentist   tomorrow   14:00  ").title == "dentist"


def test_empty_input_is_untitled() -> None:
    for text in ("", "   ", "\t"):
        item = parse(text)
        assert item.title == "Untitled"
        assert item.due is None
        assert item.repeat is None
        assert item.tags == ()
        assert item.minutes is None


def test_parse_when_strips_tags_too() -> None:
    due, all_day, repeat, title = parse_when("dentist #x", NOW)
    assert (due, all_day, repeat, title) == (None, False, None, "dentist")


def test_now_comes_from_the_caller() -> None:
    item = parse("call mom at 6pm", datetime(2030, 1, 1, 10, 0))
    assert item.due == datetime(2030, 1, 1, 18, 0)


# ---------------------------------------------------------------------------
# next_due
# ---------------------------------------------------------------------------


def test_all_day_daily_advances_to_midnight_not_the_clock() -> None:
    due = datetime(2026, 12, 3, 0, 0)
    assert next_due(due, "daily", NOW) == datetime(2026, 12, 4, 0, 0)


def test_timed_daily_keeps_its_hour() -> None:
    due = datetime(2026, 12, 3, 9, 30)
    assert next_due(due, "daily", NOW) == datetime(2026, 12, 4, 9, 30)


def test_weekday_repeat_preserves_the_hour_and_minute() -> None:
    wednesday = datetime(2026, 12, 2, 18, 30)
    assert next_due(wednesday, "mon,wed", NOW) == datetime(2026, 12, 7, 18, 30)

    upcoming = datetime(2026, 12, 9, 18, 0)
    assert next_due(upcoming, "mon,wed", NOW) == datetime(2026, 12, 14, 18, 0)


def test_weekly_and_monthly_advance_one_occurrence() -> None:
    assert next_due(datetime(2026, 12, 3, 9, 0), "weekly", NOW) == datetime(2026, 12, 10, 9, 0)
    assert next_due(datetime(2026, 12, 3, 0, 0), "monthly", NOW) == datetime(2027, 1, 3, 0, 0)


def test_next_due_without_a_repeat_or_due_is_none() -> None:
    assert next_due(None, "daily", NOW) is None
    assert next_due(datetime(2026, 12, 3, 9, 0), None, NOW) is None
    assert next_due(datetime(2026, 12, 3, 9, 0), "not a repeat", NOW) is None


# ---------------------------------------------------------------------------
# format_when
# ---------------------------------------------------------------------------


def test_format_when_labels() -> None:
    assert format_when(datetime(2026, 12, 3, 14, 0), False, NOW) == "Today 14:00"
    assert format_when(datetime(2026, 12, 3, 0, 0), True, NOW) == "Today"
    assert format_when(datetime(2026, 12, 4, 0, 0), True, NOW) == "Tomorrow"
    assert format_when(datetime(2026, 12, 2, 9, 0), False, NOW) == "Yesterday 09:00"
    assert format_when(datetime(2026, 11, 28, 0, 0), True, NOW) == "5d overdue"
    assert format_when(datetime(2026, 12, 5, 0, 0), True, NOW) == "Sat"
    assert format_when(datetime(2026, 12, 12, 0, 0), True, NOW) == "12 Dec"
    assert format_when(None, True, NOW) == "someday"
