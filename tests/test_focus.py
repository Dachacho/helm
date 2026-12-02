"""Behavioural tests for ``helm.editor.focus`` — scoring, receipt, sparkline, timer.

Everything is pinned to a fixed clock (``NOW``), there is no sleep, no file and
no network. Each test states one rule from the module docstring so a failure
names the decision that changed.
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from helm.editor.focus import (
    KIND_MINUTES,
    build_receipt,
    build_tracker,
    elapsed_minutes,
    focus_candidates,
    pause_timer,
    resume_timer,
    sparkline,
    start_timer,
    tick_timer,
    timer_label,
)
from helm.editor.model import Focus, Item, Move, Receipt, ReceiptDay, TimerState
from helm.flow import Progress

NOW = datetime(2026, 12, 3, 10, 0)  # a Thursday, 10:00
NO_LESSONS = Progress(done=8, total=32, next_id=None, next_title=None, mtime=NOW)
LESSONS = Progress(done=8, total=32, next_id="0.3", next_title="attention", mtime=NOW)


def item(
    item_id: str,
    title: str,
    *,
    state: str = "TODO",
    kind: str = "task",
    due: datetime | None = None,
    minutes: int | None = None,
    all_day: bool = False,
    repeat: str | None = None,
) -> Item:
    return Item(
        id=item_id,
        title=title,
        state=state,
        kind=kind,
        due=due,
        repeat=repeat,
        minutes=minutes,
        all_day=all_day,
        created_at=NOW - timedelta(days=1),
    )


def at(day_offset: int, hour: int = 0, minute: int = 0) -> datetime:
    return (NOW + timedelta(days=day_offset)).replace(
        hour=hour, minute=minute, second=0, microsecond=0
    )


def move(move_id: int, day_offset: int, minutes: int, title: str = "wrote the parser") -> Move:
    when = NOW + timedelta(days=day_offset)
    return Move(
        id=move_id,
        item_id=None,
        day=when.date().isoformat(),
        kind="task",
        title=title,
        minutes=minutes,
        at=when,
    )


def keys(candidates: tuple[Focus, ...]) -> list[str]:
    return [focus.key for focus in candidates]


def find(candidates: tuple[Focus, ...], key: str) -> Focus | None:
    return next((focus for focus in candidates if focus.key == key), None)


def focus(minutes: int = 25, kind: str = "task") -> Focus:
    return Focus(key="item:1", title="Write the parser", reason="open", kind=kind, minutes=minutes)


# ---------------------------------------------------------------------------
# scoring order
# ---------------------------------------------------------------------------


def test_overdue_comes_first() -> None:
    items = [
        item("1", "Write the parser", minutes=30),
        item("2", "Send the invoice", due=at(-3, 9)),
        item("3", "Apply to one job", kind="apply", due=at(0, 0), all_day=True, minutes=20),
    ]
    candidates = focus_candidates(items, NO_LESSONS, NOW)
    assert keys(candidates)[0] == "item:2"
    assert candidates[0].score == 90
    assert candidates[0].reason == "3d overdue"


def test_full_score_table_order() -> None:
    """90 > 80 > 60 > 55 > 50 > 40 > 30, one candidate per signal, ties by key."""
    items = [
        item("todo", "Tidy the desk"),
        item("next", "Outline the essay", state="NEXT"),
        item("timed", "Standup", due=at(0, 14)),
        item("apply", "Apply to one job", kind="apply", due=at(0, 0), all_day=True),
        item("exam", "Interview", due=at(1, 11)),
        item("late", "Renew passport", due=at(-2, 0), all_day=True),
        item("prep-only", "Midterm", due=at(2, 15)),
    ]
    candidates = focus_candidates(items, LESSONS, NOW)
    assert keys(candidates) == [
        "item:late",  # 90 overdue
        "prep:exam",  # 80 prep for an interview tomorrow
        "prep:prep-only",  # 80 too, tie broken by key
        "item:apply",  # 60 daily nudge
        "item:timed",  # 55 due today
        "item:next",  # 50 next in line
        "lesson:0.3",  # 40 next lesson
        "item:exam",  # 30 open, still a candidate in its own right
        "item:prep-only",  # 30 open
        "item:todo",  # 30 open
    ]


def test_scores_are_exactly_the_documented_numbers() -> None:
    items = [
        item("late", "Renew passport", due=at(-2, 0), all_day=True),
        item("exam", "Exam", due=at(1, 9)),
        item("apply", "Apply to one job", kind="apply", due=at(0, 0), all_day=True),
        item("timed", "Standup", due=at(0, 14)),
        item("next", "Outline the essay", state="NEXT"),
        item("todo", "Tidy the desk"),
    ]
    candidates = focus_candidates(items, LESSONS, NOW)
    scores = {focus.key: focus.score for focus in candidates}
    assert scores == {
        "item:late": 90,
        "prep:exam": 80,
        "item:exam": 30,
        "item:apply": 60,
        "item:timed": 55,
        "lesson:0.3": 40,
        "item:next": 50,
        "item:todo": 30,
    }


def test_ties_break_by_key_ascending() -> None:
    items = [
        item("3", "Third"),
        item("1", "First"),
        item("2", "Second"),
    ]
    candidates = focus_candidates(items, NO_LESSONS, NOW)
    assert keys(candidates) == ["item:1", "item:2", "item:3"]
    assert {focus.score for focus in candidates} == {30}


def test_done_items_never_appear() -> None:
    items = [
        item("1", "Finished task", state="DONE", due=at(-1, 9)),
        item("2", "Finished exam", state="DONE", due=at(1, 9)),
        item("3", "Finished nudge", state="DONE", kind="apply", due=at(0, 0), all_day=True),
    ]
    assert focus_candidates(items, NO_LESSONS, NOW) == ()


def test_no_duplicate_keys() -> None:
    items = [
        item("1", "Exam", due=at(0, 14)),
        item("1", "Exam", due=at(0, 14)),
        item("2", "Write the parser"),
    ]
    candidates = focus_candidates(items, LESSONS, NOW)
    assert len(keys(candidates)) == len(set(keys(candidates)))
    assert keys(candidates).count("item:1") == 1
    assert keys(candidates).count("prep:1") == 1


# ---------------------------------------------------------------------------
# overdue
# ---------------------------------------------------------------------------


def test_overdue_by_days_reads_as_days() -> None:
    candidates = focus_candidates([item("1", "Invoice", due=at(-3, 0), all_day=True)], NO_LESSONS, NOW)
    assert candidates[0].reason == "3d overdue"


def test_overdue_yesterday_is_named() -> None:
    candidates = focus_candidates([item("1", "Invoice", due=at(-1, 0), all_day=True)], NO_LESSONS, NOW)
    assert candidates[0].reason == "yesterday"


def test_past_time_today_is_overdue_not_due_today() -> None:
    candidates = focus_candidates([item("1", "Standup", due=at(0, 9))], NO_LESSONS, NOW)
    assert candidates[0].score == 90
    assert candidates[0].reason == "overdue · 09:00"
    assert "due today" not in candidates[0].reason


def test_later_today_is_not_overdue() -> None:
    candidates = focus_candidates([item("1", "Dentist", due=at(0, 14))], NO_LESSONS, NOW)
    assert candidates[0].score == 55
    assert candidates[0].reason == "due 14:00"


# ---------------------------------------------------------------------------
# prep
# ---------------------------------------------------------------------------


def test_prep_reason_names_the_day() -> None:
    due = at(2, 15)
    candidates = focus_candidates([item("1", "Interview", due=due)], NO_LESSONS, NOW)
    prep = find(candidates, "prep:1")
    assert prep is not None
    assert prep.title == "Prepare for Interview"
    assert prep.reason == f"prepare for Interview · {due.strftime('%A').lower()}"
    assert prep.kind == "prep"
    assert prep.source_title == "Interview"


def test_prep_today_and_tomorrow_wording() -> None:
    today = focus_candidates([item("1", "Quiz", due=at(0, 16))], NO_LESSONS, NOW)
    tomorrow = focus_candidates([item("2", "Quiz", due=at(1, 16))], NO_LESSONS, NOW)
    allday = focus_candidates([item("3", "Quiz", due=at(0, 0), all_day=True)], NO_LESSONS, NOW)
    assert "· today 16:00" in find(today, "prep:1").reason
    assert "· tomorrow" in find(tomorrow, "prep:2").reason
    assert "· today" in find(allday, "prep:3").reason


@pytest.mark.parametrize("offset", [0, 1, 2])
def test_prep_window_includes_zero_to_two_days(offset: int) -> None:
    candidates = focus_candidates([item("1", "Midterm", due=at(offset, 18))], NO_LESSONS, NOW)
    assert find(candidates, "prep:1") is not None


@pytest.mark.parametrize("offset", [3, 4, 9])
def test_prep_window_excludes_later(offset: int) -> None:
    candidates = focus_candidates([item("1", "Midterm", due=at(offset, 9))], NO_LESSONS, NOW)
    assert find(candidates, "prep:1") is None


def test_prep_skips_an_appointment_already_past() -> None:
    candidates = focus_candidates([item("1", "Interview", due=at(0, 9))], NO_LESSONS, NOW)
    assert find(candidates, "prep:1") is None
    assert candidates[0].score == 90


def test_prep_needs_a_whole_word() -> None:
    later = focus_candidates([item("1", "Read the latest news", due=at(2, 9))], NO_LESSONS, NOW)
    plural = focus_candidates([item("2", "Finals week", due=at(2, 9))], NO_LESSONS, NOW)
    assert find(later, "prep:1") is None
    assert find(plural, "prep:2") is not None


# ---------------------------------------------------------------------------
# apply nudge
# ---------------------------------------------------------------------------


def test_apply_nudge_scores_60_with_the_plain_reason() -> None:
    candidates = focus_candidates(
        [item("1", "Apply to one job", kind="apply", due=at(0, 0), all_day=True)], NO_LESSONS, NOW
    )
    nudge = candidates[0]
    assert nudge.score == 60
    assert nudge.reason == "daily nudge · not done today"
    assert nudge.kind == "apply"
    assert nudge.minutes == 20


def test_apply_nudge_without_a_due_date_is_still_a_nudge() -> None:
    candidates = focus_candidates(
        [item("1", "Apply to one job", kind="apply")], NO_LESSONS, NOW
    )
    assert candidates[0].score == 60


def test_apply_nudge_steps_aside_once_today_is_done() -> None:
    """A daily nudge that repeats today has already advanced to tomorrow."""
    candidates = focus_candidates(
        [
            item(
                "1",
                "Apply to one job",
                kind="apply",
                due=at(1, 0),
                all_day=True,
                repeat="daily",
            )
        ],
        NO_LESSONS,
        NOW,
    )
    assert candidates[0].score == 30
    assert "daily nudge" not in candidates[0].reason


# ---------------------------------------------------------------------------
# kinds and minutes
# ---------------------------------------------------------------------------


def test_item_estimate_wins() -> None:
    candidates = focus_candidates([item("1", "Write the parser", minutes=45)], NO_LESSONS, NOW)
    assert candidates[0].minutes == 45


@pytest.mark.parametrize(
    ("kind", "expected"),
    [("apply", 20), ("lesson", 25), ("task", 20), ("series", 20)],
)
def test_kind_default_minutes(kind: str, expected: int) -> None:
    candidates = focus_candidates([item("1", "Something", kind=kind)], NO_LESSONS, NOW)
    assert candidates[0].minutes == expected


def test_kind_minutes_table_is_what_the_docstring_says() -> None:
    assert KIND_MINUTES == {"apply": 20, "lesson": 25, "prep": 25, "task": 20, "event": 20}


def test_prep_minutes_default_to_25() -> None:
    candidates = focus_candidates([item("1", "Exam", due=at(1, 9))], NO_LESSONS, NOW)
    assert find(candidates, "prep:1").minutes == 25


def test_a_lesson_item_still_completes_as_a_task() -> None:
    """Only the `apply` kind routes to the nudge completion path."""
    candidates = focus_candidates([item("1", "Lesson 0.2", kind="lesson")], NO_LESSONS, NOW)
    assert candidates[0].kind == "task"


def test_events_are_appointments_not_moves() -> None:
    candidates = focus_candidates(
        [item("1", "Standup", kind="event", due=at(0, 14))], NO_LESSONS, NOW
    )
    assert candidates == ()
    prepared = focus_candidates(
        [item("2", "Interview", kind="event", due=at(1, 14))], NO_LESSONS, NOW
    )
    assert keys(prepared) == ["prep:2"]


def test_waiting_and_someday_are_not_moves() -> None:
    items = [
        item("1", "Waiting on Nika", state="WAIT"),
        item("2", "Learn Rust", state="SOMEDAY"),
        item("3", "Tidy the desk"),
    ]
    assert keys(focus_candidates(items, NO_LESSONS, NOW)) == ["item:3"]


# ---------------------------------------------------------------------------
# lessons
# ---------------------------------------------------------------------------


def test_next_lesson_is_40_with_a_stable_key() -> None:
    candidates = focus_candidates([], LESSONS, NOW)
    assert len(candidates) == 1
    lesson = candidates[0]
    assert lesson.key == "lesson:0.3"
    assert lesson.score == 40
    assert lesson.kind == "lesson"
    assert lesson.minutes == 25
    assert lesson.lesson_id == "0.3"
    assert lesson.reason == "next lesson"


def test_no_lesson_means_no_candidate() -> None:
    assert focus_candidates([], NO_LESSONS, NOW) == ()


# ---------------------------------------------------------------------------
# receipt
# ---------------------------------------------------------------------------


def test_receipt_is_seven_days_oldest_first_ending_today() -> None:
    receipt = build_receipt([], NOW)
    assert len(receipt.days) == 7
    assert receipt.days[-1].iso == NOW.date().isoformat()
    assert receipt.days[0].iso == (NOW.date() - timedelta(days=6)).isoformat()
    isos = [day.iso for day in receipt.days]
    assert isos == sorted(isos)


def test_receipt_is_zero_filled() -> None:
    receipt = build_receipt([], NOW)
    assert receipt.moves == 0
    assert receipt.minutes == 0
    assert all(day.moves == 0 and day.minutes == 0 for day in receipt.days)


def test_receipt_labels_are_short_and_lowercase() -> None:
    receipt = build_receipt([], NOW)
    assert all(len(day.label) == 3 and day.label.islower() for day in receipt.days)
    assert receipt.days[-1].label == NOW.strftime("%a").lower()


def test_receipt_honours_a_shorter_window() -> None:
    receipt = build_receipt([move(1, -4, 90), move(2, -1, 20)], NOW, days=3)
    assert len(receipt.days) == 3
    assert receipt.moves == 1
    assert receipt.minutes == 20
    assert receipt.best is not None and receipt.best.minutes == 20


def test_receipt_sums_the_window() -> None:
    moves = [move(1, 0, 25), move(2, -1, 30), move(3, -6, 10)]
    receipt = build_receipt(moves, NOW)
    assert receipt.moves == 3
    assert receipt.minutes == 65
    assert receipt.today_moves == 1
    assert receipt.today_minutes == 25
    assert receipt.days[-1].moves == 1


def test_receipt_filters_moves_outside_the_window() -> None:
    moves = [move(1, -7, 90), move(2, 1, 90), move(3, -99, 90), move(4, -3, 20)]
    receipt = build_receipt(moves, NOW)
    assert receipt.moves == 1
    assert receipt.minutes == 20


def test_receipt_ignores_unparseable_days() -> None:
    broken = Move(id=9, item_id=None, day="nope", kind="task", title="x", minutes=30, at=NOW)
    assert build_receipt([broken], NOW).moves == 0


def test_receipt_best_is_the_deepest_day() -> None:
    moves = [move(1, -5, 30), move(2, -5, 60), move(3, -2, 40)]
    receipt = build_receipt(moves, NOW)
    assert receipt.best is not None
    assert receipt.best.iso == (NOW.date() - timedelta(days=5)).isoformat()
    assert receipt.best.minutes == 90


def test_receipt_best_is_none_without_minutes() -> None:
    assert build_receipt([], NOW).best is None
    zero = build_receipt([move(1, 0, 0)], NOW)
    assert zero.best is None


def test_receipt_best_tie_keeps_the_older_day() -> None:
    moves = [move(1, -1, 50), move(2, -4, 50)]
    receipt = build_receipt(moves, NOW)
    assert receipt.best.iso == (NOW.date() - timedelta(days=4)).isoformat()


def test_a_zero_minute_move_still_counts_as_a_move() -> None:
    receipt = build_receipt([move(1, -1, 0)], NOW)
    day = receipt.days[-2]
    assert day.moves == 1
    assert day.minutes == 0
    assert day.active is True
    assert receipt.moves == 1
    assert receipt.minutes == 0


def test_receipt_average_minutes_divides_by_seven() -> None:
    receipt = build_receipt([move(1, -1, 70)], NOW)
    assert receipt.average_minutes == 10


def test_tracker_matches_the_same_seven_days() -> None:
    tracker = build_tracker([move(1, 0, 20), move(2, -3, 30), move(3, -20, 60)], NOW)
    assert len(tracker.days) == 7
    assert tracker.done_today == 1
    assert tracker.minutes_today == 20
    assert tracker.week_moves == 2
    assert sum(1 for day in tracker.days if day.active) == 2


# ---------------------------------------------------------------------------
# sparkline
# ---------------------------------------------------------------------------


def test_sparkline_has_seven_cells() -> None:
    line = sparkline(build_receipt([move(1, 0, 25)], NOW))
    assert len(line) == 7


def test_sparkline_marks_empty_days_with_a_dot() -> None:
    line = sparkline(build_receipt([move(1, -1, 25)], NOW))
    assert line[-1] == "·"
    assert line[-2] != "·"


def test_sparkline_makes_the_peak_a_full_block() -> None:
    line = sparkline(build_receipt([move(1, -1, 25), move(2, -1, 95)], NOW))
    assert line[-2] == "█"


def test_sparkline_keeps_zero_weeks_flat() -> None:
    assert sparkline(build_receipt([], NOW)) == "·" * 7


def test_sparkline_of_an_empty_receipt_is_empty() -> None:
    assert sparkline(Receipt()) == ""


def test_sparkline_scales_with_minutes() -> None:
    quiet = sparkline(build_receipt([move(1, -1, 5), move(2, -2, 120)], NOW))
    busy = sparkline(build_receipt([move(1, -1, 90), move(2, -2, 120)], NOW))
    blocks = "▁▂▃▄▅▆▇█"
    assert blocks.index(busy[-2]) > blocks.index(quiet[-2])
    assert busy[-1] == quiet[-1] == "·"


def test_sparkline_survives_a_zero_receipt_day_sequence() -> None:
    zero = Receipt(
        days=(
            ReceiptDay(label="mon", iso="2026-11-30", moves=0, minutes=0),
            ReceiptDay(label="tue", iso="2026-12-01", moves=1, minutes=0),
        )
    )
    assert sparkline(zero) == "··"


# ---------------------------------------------------------------------------
# timer
# ---------------------------------------------------------------------------


def test_start_timer_uses_the_focus_minutes() -> None:
    timer = start_timer(focus(minutes=25))
    assert timer.total == 25 * 60
    assert timer.remaining == timer.total
    assert timer.running is True
    assert timer.done is False
    assert timer.title == "Write the parser"
    assert timer.kind == "task"


def test_start_timer_accepts_an_override() -> None:
    assert start_timer(focus(minutes=25), 45).total == 45 * 60


def test_start_timer_is_never_shorter_than_a_minute() -> None:
    assert start_timer(focus(minutes=25), 1).total == 60
    assert start_timer(focus(minutes=25), -5).total == 60


def test_start_timer_falls_back_to_25_minutes() -> None:
    empty = Focus(key="k", title="t", reason="r", kind="task", minutes=0)
    assert start_timer(empty).total == 25 * 60
    assert start_timer(focus(minutes=25), 0).total == 25 * 60


def test_tick_decrements_a_running_timer() -> None:
    timer = start_timer(focus(minutes=25))
    ticked = tick_timer(timer, 90)
    assert ticked.remaining == timer.total - 90
    assert ticked.running is True
    assert ticked.done is False


def test_tick_does_nothing_when_paused() -> None:
    timer = pause_timer(start_timer(focus(minutes=25)))
    assert tick_timer(timer, 60) is timer


def test_tick_clamps_at_zero_and_finishes() -> None:
    timer = start_timer(focus(minutes=1))
    ticked = tick_timer(timer, 999)
    assert ticked.remaining == 0
    assert ticked.running is False
    assert ticked.done is True


def test_tick_does_nothing_on_a_finished_timer() -> None:
    done = tick_timer(start_timer(focus(minutes=1)), 60)
    assert tick_timer(done, 60) is done


def test_tick_ignores_a_negative_step() -> None:
    timer = start_timer(focus(minutes=25))
    assert tick_timer(timer, -30).remaining == timer.remaining


def test_pause_keeps_the_remaining_time() -> None:
    timer = tick_timer(start_timer(focus(minutes=25)), 300)
    paused = pause_timer(timer)
    assert paused.remaining == timer.remaining
    assert paused.running is False
    assert paused.done is False


def test_resume_keeps_going_where_it_stopped() -> None:
    paused = pause_timer(tick_timer(start_timer(focus(minutes=25)), 300))
    resumed = resume_timer(paused)
    assert resumed.remaining == paused.remaining
    assert resumed.running is True
    assert resumed.done is False


def test_resume_of_a_finished_timer_stays_finished() -> None:
    done = tick_timer(start_timer(focus(minutes=1)), 60)
    resumed = resume_timer(done)
    assert resumed.done is True
    assert resumed.running is False
    assert resumed.remaining == 0


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [(25 * 60, "25:00"), (24 * 60 + 59, "24:59"), (7, "0:07"), (0, "0:00"), (60 * 60, "60:00")],
)
def test_timer_label_is_mm_ss(seconds: int, expected: str) -> None:
    assert timer_label(seconds) == expected


@pytest.mark.parametrize("seconds", [-1, -60, -999])
def test_timer_label_never_goes_negative(seconds: int) -> None:
    assert timer_label(seconds) == "0:00"


def test_elapsed_minutes_logs_at_least_one() -> None:
    timer = start_timer(focus(minutes=25))
    assert elapsed_minutes(timer) == 1
    assert elapsed_minutes(tick_timer(timer, 5)) == 1


def test_elapsed_minutes_rounds_to_the_nearest_minute() -> None:
    timer = start_timer(focus(minutes=25))
    assert elapsed_minutes(tick_timer(timer, 9 * 60)) == 9
    assert elapsed_minutes(tick_timer(timer, 9 * 60 + 40)) == 10


def test_elapsed_minutes_never_exceeds_the_block() -> None:
    timer = start_timer(focus(minutes=25))
    assert elapsed_minutes(tick_timer(timer, 25 * 60)) == 25
    assert elapsed_minutes(tick_timer(timer, 99 * 60)) == 25


def test_elapsed_minutes_of_an_unstarted_timer_is_zero() -> None:
    assert elapsed_minutes(TimerState(title="t", total=0, remaining=0, kind="task")) == 0


def test_elapsed_minutes_ignores_a_paused_timer_without_progress() -> None:
    timer = pause_timer(start_timer(focus(minutes=25)))
    assert elapsed_minutes(timer) == 1


def test_timer_remembers_what_it_is_for() -> None:
    lesson = Focus(
        key="lesson:0.3",
        title="TinyGPT lesson 0.3",
        reason="next lesson",
        kind="lesson",
        minutes=25,
        lesson_id="0.3",
    )
    timer = start_timer(lesson)
    assert timer.lesson_id == "0.3"
    assert timer.kind == "lesson"
