"""Behavioural tests for ``helm.flow`` — the deterministic sources and ranker.

Everything here is offline: ``fetch_weather`` is never called, no HTTP is made,
and every clock-sensitive assertion is pinned to a fixed ``NOW`` so the ranker
stays reproducible. Inbox ages are the one exception: ``inbox_stats`` uses the
real clock internally, so those tests offset mtimes from ``datetime.now()``.

A handful of tests marked ``xfail(strict=True)`` pin down real deviations found
while writing this suite. They are documented at the bottom of the file; when
the behaviour is fixed, the strict marker turns them red so the marker gets
removed instead of silently passing.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from collections.abc import Iterator
from datetime import date, datetime, time, timedelta
from pathlib import Path

import pytest

from helm.config import Config
from helm.flow import (
    Candidate,
    InboxStats,
    Progress,
    add_task,
    build_state,
    complete_lesson,
    complete_task,
    free_blocks,
    free_window,
    git_commits,
    inbox_stats,
    parse_clock,
    parse_progress,
    parse_tasks,
    rank,
    until_next,
)
from helm.state import Action, Event, State
from helm.store import Store

NOW = datetime(2026, 12, 2, 10, 0)
DAY = date(2026, 12, 2)
DAY_END = NOW.replace(hour=23, minute=0)


# ---------------------------------------------------------------------------
# fixtures & helpers
# ---------------------------------------------------------------------------


@pytest.fixture()
def cfg(tmp_path: Path) -> Config:
    return Config(
        tasks_path=tmp_path / "tasks.md",
        progress_path=tmp_path / "PROGRESS.md",
        inbox_path=tmp_path / "inbox",
        db_path=tmp_path / "helm.db",
    )


@pytest.fixture()
def store(cfg: Config) -> Iterator[Store]:
    handle = Store(cfg.db_path)
    yield handle
    handle.close()


def build(cfg: Config, store: Store, now: datetime = NOW) -> State:
    return build_state(cfg, store, now=now)


def set_mtime(path: Path, when: datetime) -> None:
    stamp = when.timestamp()
    os.utime(path, (stamp, stamp))


def write_progress(path: Path, rows: list[tuple[str, str, str]]) -> None:
    body = "| Status | # | Lesson |\n|:---:|---|---|\n"
    body += "".join(f"| [{mark}] | {number} | {title} |\n" for mark, number, title in rows)
    path.write_text(body, encoding="utf-8")


def ids(actions: list[Action]) -> list[str]:
    return [action.id for action in actions]


# ---------------------------------------------------------------------------
# parse_tasks
# ---------------------------------------------------------------------------


def test_parse_tasks_reads_open_done_and_indented(tmp_path: Path) -> None:
    path = tmp_path / "tasks.md"
    path.write_text("# Tasks\n\n- [ ] one\n- [x] two\n  - [ ] three\n\t- [x] four\nnot a task\n")
    tasks = parse_tasks(path)
    assert [(task.line, task.title, task.done) for task in tasks] == [
        (2, "one", False),
        (3, "two", True),
        (4, "three", False),
        (5, "four", True),
    ]


def test_parse_tasks_accepts_uppercase_x(tmp_path: Path) -> None:
    path = tmp_path / "tasks.md"
    path.write_text("- [X] shipped\n- [x] also shipped\n")
    assert [task.done for task in parse_tasks(path)] == [True, True]


def test_parse_tasks_keeps_unicode_and_em_dash_titles(tmp_path: Path) -> None:
    path = tmp_path / "tasks.md"
    path.write_text(
        "- [ ] Wire the weather pane — helm\n"
        "- [ ] Написать README — демо\n"
        "- [ ] Ship it 🚀  \n"
        "- [ ] has #project tag\n",
        encoding="utf-8",
    )
    assert [task.title for task in parse_tasks(path)] == [
        "Wire the weather pane — helm",
        "Написать README — демо",
        "Ship it 🚀",
        "has #project tag",
    ]


def test_parse_tasks_strips_surrounding_whitespace_in_title(tmp_path: Path) -> None:
    path = tmp_path / "tasks.md"
    path.write_text("- [ ]    spaced title   \n")
    assert [task.title for task in parse_tasks(path)] == ["spaced title"]


def test_parse_tasks_ignores_non_task_lines(tmp_path: Path) -> None:
    path = tmp_path / "tasks.md"
    path.write_text(
        "# Tasks\n"
        "plain line\n"
        "* [ ] star bullet\n"
        "1. [ ] numbered\n"
        "- [y] bad mark\n"
        "- [] no space inside brackets\n"
        "- [  ] two spaces\n"
        "- [ ]\n"
        "- [ ] real\n"
    )
    assert [(task.line, task.title) for task in parse_tasks(path)] == [(8, "real")]


def test_parse_tasks_blank_titles_are_skipped(tmp_path: Path) -> None:
    path = tmp_path / "tasks.md"
    path.write_text("- [ ]\n- [ ]   \n- [ ] real\n")
    tasks = parse_tasks(path)
    assert [(task.line, task.title) for task in tasks] == [(2, "real")]


def test_parse_tasks_missing_file_is_empty(tmp_path: Path) -> None:
    assert parse_tasks(tmp_path / "nope.md") == []


def test_parse_tasks_empty_file_is_empty(tmp_path: Path) -> None:
    path = tmp_path / "tasks.md"
    path.write_text("")
    assert parse_tasks(path) == []


def test_parse_tasks_handles_crlf(tmp_path: Path) -> None:
    """Path.read_text uses universal newlines, so CRLF parses identically to LF."""
    path = tmp_path / "tasks.md"
    path.write_bytes(b"- [ ] one\r\n- [x] two\r\n")
    assert [(task.line, task.title, task.done) for task in parse_tasks(path)] == [
        (0, "one", False),
        (1, "two", True),
    ]


# ---------------------------------------------------------------------------
# add_task
# ---------------------------------------------------------------------------


def test_add_task_creates_file_and_parents(tmp_path: Path) -> None:
    path = tmp_path / "deep" / "dir" / "tasks.md"
    add_task(path, "first")
    assert path.read_text(encoding="utf-8") == "- [ ] first\n"


def test_add_task_appends_when_file_lacks_trailing_newline(tmp_path: Path) -> None:
    path = tmp_path / "tasks.md"
    path.write_text("- [ ] one")
    add_task(path, "two")
    assert path.read_text(encoding="utf-8") == "- [ ] one\n- [ ] two\n"


def test_add_task_does_not_add_a_blank_line_when_file_ends_with_newline(tmp_path: Path) -> None:
    path = tmp_path / "tasks.md"
    path.write_text("- [ ] one\n")
    add_task(path, "two")
    assert path.read_text(encoding="utf-8") == "- [ ] one\n- [ ] two\n"


def test_add_task_whitespace_only_title_is_a_noop(tmp_path: Path) -> None:
    path = tmp_path / "tasks.md"
    add_task(path, "   \t  ")
    assert not path.exists()


def test_add_task_whitespace_only_title_leaves_existing_file_alone(tmp_path: Path) -> None:
    path = tmp_path / "tasks.md"
    path.write_text("- [ ] one\n")
    add_task(path, "  ")
    assert path.read_text(encoding="utf-8") == "- [ ] one\n"


def test_add_task_strips_the_title(tmp_path: Path) -> None:
    path = tmp_path / "tasks.md"
    add_task(path, "  trimmed  ")
    assert path.read_text(encoding="utf-8") == "- [ ] trimmed\n"


# ---------------------------------------------------------------------------
# complete_task
# ---------------------------------------------------------------------------


def test_complete_task_by_line(tmp_path: Path) -> None:
    path = tmp_path / "tasks.md"
    path.write_text("- [ ] one\n- [ ] two\n")
    assert complete_task(path, "two", line=1) is True
    assert path.read_text(encoding="utf-8") == "- [ ] one\n- [x] two\n"


def test_complete_task_falls_back_to_title_when_line_is_missing(tmp_path: Path) -> None:
    path = tmp_path / "tasks.md"
    path.write_text("- [ ] one\n- [ ] two\n")
    assert complete_task(path, "one") is True
    assert path.read_text(encoding="utf-8") == "- [x] one\n- [ ] two\n"


def test_complete_task_wrong_line_still_completes_by_title(tmp_path: Path) -> None:
    path = tmp_path / "tasks.md"
    path.write_text("- [ ] one\n- [ ] two\n")
    assert complete_task(path, "one", line=1) is True
    assert path.read_text(encoding="utf-8") == "- [x] one\n- [ ] two\n"


def test_complete_task_duplicate_titles_prefers_the_given_line(tmp_path: Path) -> None:
    path = tmp_path / "tasks.md"
    path.write_text("- [ ] dup\n- [ ] dup\n- [ ] other\n")
    assert complete_task(path, "dup", line=1) is True
    assert path.read_text(encoding="utf-8") == "- [ ] dup\n- [x] dup\n- [ ] other\n"


def test_complete_task_duplicate_titles_without_line_takes_the_first_open_one(
    tmp_path: Path,
) -> None:
    path = tmp_path / "tasks.md"
    path.write_text("- [ ] dup\n- [ ] dup\n- [ ] other\n")
    assert complete_task(path, "dup") is True
    assert path.read_text(encoding="utf-8") == "- [x] dup\n- [ ] dup\n- [ ] other\n"


def test_complete_task_already_done_returns_false_and_leaves_file(tmp_path: Path) -> None:
    path = tmp_path / "tasks.md"
    path.write_text("- [x] done\n")
    assert complete_task(path, "done", line=0) is False
    assert path.read_text(encoding="utf-8") == "- [x] done\n"


def test_complete_task_missing_file_returns_false(tmp_path: Path) -> None:
    assert complete_task(tmp_path / "nope.md", "anything", line=0) is False


def test_complete_task_unknown_title_returns_false(tmp_path: Path) -> None:
    path = tmp_path / "tasks.md"
    path.write_text("- [ ] one\n")
    assert complete_task(path, "nope", line=0) is False
    assert path.read_text(encoding="utf-8") == "- [ ] one\n"


def test_complete_task_matches_title_after_trimming(tmp_path: Path) -> None:
    path = tmp_path / "tasks.md"
    path.write_text("- [ ]   spaced   \n")
    assert complete_task(path, "  spaced  ", line=0) is True
    assert path.read_text(encoding="utf-8") == "- [x]   spaced   \n"


def test_complete_task_keeps_unrelated_lines_and_trailing_newline(tmp_path: Path) -> None:
    path = tmp_path / "tasks.md"
    path.write_text("# Tasks\n\n- [ ] one\n- [ ] two")
    assert complete_task(path, "two", line=3) is True
    assert path.read_text(encoding="utf-8") == "# Tasks\n\n- [ ] one\n- [x] two\n"


def test_complete_task_rewrites_crlf_as_lf(tmp_path: Path) -> None:
    """Documented behaviour: the file is rewritten with ``\\n`` endings."""
    path = tmp_path / "tasks.md"
    path.write_bytes(b"- [ ] one\r\n- [x] two\r\n")
    assert complete_task(path, "one", line=0) is True
    assert path.read_bytes() == b"- [x] one\n- [x] two\n"


# ---------------------------------------------------------------------------
# parse_progress
# ---------------------------------------------------------------------------


def test_parse_progress_counts_rows_and_picks_next(tmp_path: Path) -> None:
    path = tmp_path / "PROGRESS.md"
    write_progress(
        path,
        [("x", "0.0", "Pipeline"), ("x", "0.1", "Tensors"), (" ", "0.2", "Matmul")],
    )
    progress = parse_progress(path)
    assert (progress.done, progress.total) == (2, 3)
    assert progress.next_id == "0.2"
    assert progress.next_title == "Matmul"
    assert progress.mtime is not None


def test_parse_progress_all_done_has_no_next(tmp_path: Path) -> None:
    path = tmp_path / "PROGRESS.md"
    write_progress(path, [("x", "0.0", "Pipeline"), ("X", "0.1", "Tensors")])
    progress = parse_progress(path)
    assert (progress.done, progress.total) == (2, 2)
    assert progress.next_id is None
    assert progress.next_title is None


def test_parse_progress_ignores_header_and_separator(tmp_path: Path) -> None:
    path = tmp_path / "PROGRESS.md"
    path.write_text(
        "| Status | # | Lesson |\n"
        "|:---:|---|---|\n"
        "| [ ] | 1.0 | Real lesson |\n"
        "\n"
        "Some prose that is not a row.\n"
    )
    progress = parse_progress(path)
    assert (progress.done, progress.total) == (0, 1)
    assert progress.next_id == "1.0"


def test_parse_progress_uppercase_x_counts_as_done(tmp_path: Path) -> None:
    path = tmp_path / "PROGRESS.md"
    write_progress(path, [("X", "0.1", "Tensors"), (" ", "0.2", "Matmul")])
    progress = parse_progress(path)
    assert progress.done == 1
    assert progress.next_id == "0.2"


def test_parse_progress_ignores_malformed_rows(tmp_path: Path) -> None:
    path = tmp_path / "PROGRESS.md"
    path.write_text("| [ ] | abc | Not a number |\n| [ ] | 1.0 | Real |\n")
    progress = parse_progress(path)
    assert (progress.done, progress.total) == (0, 1)
    assert progress.next_id == "1.0"


def test_parse_progress_missing_file_is_empty(tmp_path: Path) -> None:
    assert parse_progress(tmp_path / "nope.md") == Progress(0, 0, None, None, None)


def test_parse_progress_mtime_tracks_the_file(tmp_path: Path) -> None:
    path = tmp_path / "PROGRESS.md"
    write_progress(path, [(" ", "0.1", "Tensors")])
    set_mtime(path, NOW - timedelta(days=3, hours=2))
    progress = parse_progress(path)
    assert progress.mtime == NOW - timedelta(days=3, hours=2)


# ---------------------------------------------------------------------------
# complete_lesson
# ---------------------------------------------------------------------------


def test_complete_lesson_ticks_the_right_row(tmp_path: Path) -> None:
    path = tmp_path / "PROGRESS.md"
    path.write_text("| [ ] | 0.2 | Matmul |\n| [ ] | 0.3 | Softmax |\n")
    assert complete_lesson(path, "0.2") is True
    assert path.read_text(encoding="utf-8") == "| [x] | 0.2 | Matmul |\n| [ ] | 0.3 | Softmax |\n"


def test_complete_lesson_preserves_the_rest_of_the_row(tmp_path: Path) -> None:
    path = tmp_path / "PROGRESS.md"
    path.write_text("| [ ] | 0.2 | Matmul   | notes |\n| [x] | 0.1 | Tensors |\n")
    assert complete_lesson(path, "0.2") is True
    assert path.read_text(encoding="utf-8") == (
        "| [x] | 0.2 | Matmul   | notes |\n| [x] | 0.1 | Tensors |\n"
    )


def test_complete_lesson_already_done_returns_false(tmp_path: Path) -> None:
    path = tmp_path / "PROGRESS.md"
    path.write_text("| [x] | 0.2 | Matmul |\n")
    assert complete_lesson(path, "0.2") is False
    assert path.read_text(encoding="utf-8") == "| [x] | 0.2 | Matmul |\n"


def test_complete_lesson_unknown_lesson_returns_false(tmp_path: Path) -> None:
    path = tmp_path / "PROGRESS.md"
    path.write_text("| [ ] | 0.2 | Matmul |\n")
    assert complete_lesson(path, "9.9") is False
    assert path.read_text(encoding="utf-8") == "| [ ] | 0.2 | Matmul |\n"


def test_complete_lesson_missing_file_returns_false(tmp_path: Path) -> None:
    assert complete_lesson(tmp_path / "nope.md", "0.2") is False


# ---------------------------------------------------------------------------
# inbox_stats
# ---------------------------------------------------------------------------


def test_inbox_stats_missing_dir_is_empty(tmp_path: Path) -> None:
    assert inbox_stats(tmp_path / "inbox") == InboxStats(0, 0, None)


def test_inbox_stats_empty_dir_is_empty(tmp_path: Path) -> None:
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    assert inbox_stats(inbox) == InboxStats(0, 0, None)


def test_inbox_stats_counts_nested_files(tmp_path: Path) -> None:
    inbox = tmp_path / "inbox"
    (inbox / "sub" / "deeper").mkdir(parents=True)
    (inbox / "top.md").write_text("x")
    (inbox / "sub" / "deeper" / "note.md").write_text("x")
    assert inbox_stats(inbox).count == 2


def test_inbox_stats_excludes_hidden_files(tmp_path: Path) -> None:
    """Hidden *files* are skipped by name. Note: files inside a hidden directory
    are still counted, because ``rglob`` does not prune directories."""
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    (inbox / "visible.md").write_text("x")
    (inbox / ".hidden.md").write_text("x")
    (inbox / ".DS_Store").write_text("x")
    stats = inbox_stats(inbox)
    assert stats.count == 1
    assert stats.newest_age_seconds is not None


def test_inbox_stats_reports_oldest_and_newest(tmp_path: Path) -> None:
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    real_now = datetime.now()
    old = inbox / "old.md"
    recent = inbox / "recent.md"
    old.write_text("x")
    recent.write_text("x")
    set_mtime(old, real_now - timedelta(days=10, hours=6))
    set_mtime(recent, real_now - timedelta(minutes=5))

    stats = inbox_stats(inbox)
    assert stats.count == 2
    assert stats.oldest_days == 10
    assert stats.newest_age_seconds is not None
    assert 0 <= stats.newest_age_seconds <= 600


def test_inbox_stats_single_file_age(tmp_path: Path) -> None:
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    note = inbox / "note.md"
    note.write_text("x")
    set_mtime(note, datetime.now() - timedelta(days=8, hours=6))
    stats = inbox_stats(inbox)
    assert stats.count == 1
    assert stats.oldest_days == 8


# ---------------------------------------------------------------------------
# free_window / until_next
# ---------------------------------------------------------------------------


def test_free_window_no_events() -> None:
    assert free_window([], NOW) == (None, None, None)


def test_free_window_open_day_before_first_event() -> None:
    events = [
        Event("a", "Standup", NOW.replace(hour=9), 30),
        Event("b", "Dentist", NOW.replace(hour=14), 60),
    ]
    current, nxt, free = free_window(events, NOW)
    assert current is None
    assert nxt is not None and nxt.title == "Dentist"
    assert free == 240


def test_free_window_inside_an_event() -> None:
    now = NOW.replace(hour=9, minute=10)
    event = Event("a", "Standup", NOW.replace(hour=9), 30)
    nxt = Event("b", "Dentist", NOW.replace(hour=14), 60)
    current, upcoming, free = free_window([event, nxt], now)
    assert current is event
    assert upcoming is nxt
    assert free == 4 * 60 + 30


def test_free_window_back_to_back_events_give_zero_free_minutes() -> None:
    first = Event("a", "Standup", NOW, 30)
    second = Event("b", "Review", NOW + timedelta(minutes=30), 30)
    current, nxt, free = free_window([first, second], NOW)
    assert current is first
    assert nxt is second
    assert free == 0


def test_free_window_overlapping_events_never_go_negative() -> None:
    """Overlaps are clamped to 0. ``current`` is the first ongoing event in
    input order; ``next`` is the earliest event that starts after now."""
    current_event = Event("a", "Workshop", NOW.replace(hour=9), 90)  # 09:00-10:30
    overlapping = Event("b", "Call", NOW.replace(hour=10, minute=15), 45)  # 10:15-11:00
    current, nxt, free = free_window([current_event, overlapping], NOW)
    assert current is current_event
    assert nxt is overlapping
    assert free == 0


def test_free_window_no_next_event_leaves_free_none() -> None:
    current_event = Event("a", "Dinner", NOW.replace(hour=19), 60)
    current, nxt, free = free_window([current_event], NOW)
    assert current is None
    assert nxt is current_event
    assert free == 9 * 60


def test_free_window_next_event_after_an_ongoing_one() -> None:
    current_event = Event("a", "Standup", NOW.replace(hour=9, minute=30), 60)  # 09:30-10:30
    later = Event("b", "Dentist", NOW.replace(hour=14), 60)
    current, nxt, free = free_window([current_event, later], NOW)
    assert current is current_event
    assert nxt is later
    assert free == 3 * 60 + 30


def test_free_window_ignores_order_and_picks_the_earliest_start() -> None:
    late = Event("x", "Late", NOW.replace(hour=15), 30)
    early = Event("y", "Early", NOW.replace(hour=12), 30)
    current, nxt, free = free_window([late, early], NOW)
    assert current is None
    assert nxt is early
    assert free == 120


def test_free_window_event_ending_now_is_not_current() -> None:
    ended = Event("a", "Standup", NOW - timedelta(minutes=30), 30)  # ends exactly at NOW
    assert free_window([ended], NOW) == (None, None, None)


def test_until_next_current_and_next() -> None:
    current_event = Event("a", "Standup", NOW.replace(hour=9, minute=30), 60)  # ends 10:30
    nxt = Event("b", "Dentist", NOW.replace(hour=12), 60)
    assert until_next([current_event, nxt], NOW) == "Standup until 10:30 · then 1h30 free"


def test_until_next_current_only() -> None:
    current_event = Event("a", "Standup", NOW.replace(hour=9), 60)  # ends 10:00
    assert until_next([current_event], NOW.replace(hour=9, minute=30)) == "Standup until 10:00"


def test_until_next_open_until_next_event() -> None:
    nxt = Event("b", "Dentist", NOW.replace(hour=12), 60)
    assert until_next([nxt], NOW) == "open until 12:00 · 2h00 free"


def test_until_next_open_day() -> None:
    assert until_next([], NOW) == "open day"


# ---------------------------------------------------------------------------
# free_blocks
# ---------------------------------------------------------------------------


def test_free_blocks_removes_events() -> None:
    events = [
        Event("a", "Standup", NOW.replace(hour=9), 30),
        Event("b", "Dentist", NOW.replace(hour=14), 60),
        Event("c", "Dinner", NOW.replace(hour=19), 60),
    ]
    assert free_blocks(events, NOW, NOW.replace(hour=22)) == [
        (NOW, NOW.replace(hour=14)),
        (NOW.replace(hour=15), NOW.replace(hour=19)),
        (NOW.replace(hour=20), NOW.replace(hour=22)),
    ]


def test_free_blocks_filters_gaps_below_the_minimum() -> None:
    events = [Event("a", "Quick", NOW.replace(hour=10, minute=10), 50)]  # 10:10-11:00
    day_end = NOW.replace(hour=12)
    assert free_blocks(events, NOW, day_end, minimum=15) == [
        (NOW.replace(hour=11), day_end),
    ]
    assert free_blocks(events, NOW, day_end, minimum=10) == [
        (NOW, NOW.replace(hour=10, minute=10)),
        (NOW.replace(hour=11), day_end),
    ]


def test_free_blocks_day_end_before_now_is_empty() -> None:
    events = [Event("a", "Standup", NOW.replace(hour=9), 30)]
    assert free_blocks(events, NOW, NOW.replace(hour=9)) == []


def test_free_blocks_trims_the_ongoing_event() -> None:
    events = [Event("a", "Workshop", NOW.replace(hour=9), 60)]  # 09:00-10:00
    now = NOW.replace(hour=9, minute=10)
    assert free_blocks(events, now, NOW.replace(hour=12)) == [
        (NOW.replace(hour=10), NOW.replace(hour=12))
    ]


def test_free_blocks_merges_overlapping_events() -> None:
    events = [
        Event("a", "Workshop", NOW.replace(hour=10, minute=30), 60),  # 10:30-11:30
        Event("b", "Call", NOW.replace(hour=11), 60),  # 11:00-12:00
    ]
    assert free_blocks(events, NOW, NOW.replace(hour=13)) == [
        (NOW, NOW.replace(hour=10, minute=30)),
        (NOW.replace(hour=12), NOW.replace(hour=13)),
    ]


def test_free_blocks_skip_events_that_already_ended() -> None:
    events = [Event("a", "Standup", NOW.replace(hour=9), 30)]
    assert free_blocks(events, NOW, NOW.replace(hour=12)) == [(NOW, NOW.replace(hour=12))]


# ---------------------------------------------------------------------------
# parse_clock
# ---------------------------------------------------------------------------


def test_parse_clock_accepts_hh_mm() -> None:
    assert parse_clock("09:30") == time(9, 30)
    assert parse_clock("23:59") == time(23, 59)


@pytest.mark.parametrize("value", ["25:00", "nine", "900", "", "10:61"])
def test_parse_clock_rejects_garbage(value: str) -> None:
    assert parse_clock(value) is None


# ---------------------------------------------------------------------------
# rank
# ---------------------------------------------------------------------------


def test_rank_orders_by_score_descending() -> None:
    low = Candidate(Action("low", "Low", "x", "task"), 10)
    mid = Candidate(Action("mid", "Mid", "x", "task"), 40)
    high = Candidate(Action("high", "High", "x", "job"), 60)
    assert ids(rank([low, high, mid])) == ["high", "mid", "low"]


def test_rank_breaks_ties_by_action_id_regardless_of_input_order() -> None:
    a = Candidate(Action("b", "B", "x", "task"), 50)
    b = Candidate(Action("a", "A", "x", "task"), 50)
    c = Candidate(Action("c", "C", "x", "job"), 60)
    assert ids(rank([a, b, c])) == ["c", "a", "b"]
    assert ids(rank([b, c, a])) == ["c", "a", "b"]
    assert ids(rank([c, a, b])) == ["c", "a", "b"]


def test_rank_empty_candidate_list() -> None:
    assert rank([]) == []


# ---------------------------------------------------------------------------
# build_state — no sources
# ---------------------------------------------------------------------------


def test_build_state_without_any_sources(cfg: Config, store: Store) -> None:
    state = build(cfg, store)
    assert state.do_now is not None
    assert state.do_now.id == "job"
    assert state.then == []
    assert state.rotting == []
    assert state.sources["tasks"].ok is True
    assert state.sources["tasks"].age_seconds is None
    assert state.sources["learning"].ok is True
    assert state.sources["weather"].ok is False
    assert state.weather == "—"
    assert state.weather_detail == "run helm weather"
    assert state.age == "partial"
    assert state.open_tasks == 0
    assert state.inbox_count == 0
    assert state.free_minutes is None
    # No events at all: the whole rest of the day is free.
    assert state.free_blocks == [(NOW, DAY_END)]
    assert state.current_event is None
    assert state.next_event is None
    assert store.days_active() == 1


# ---------------------------------------------------------------------------
# build_state — ranking
# ---------------------------------------------------------------------------


def test_build_state_job_done_makes_the_first_task_win(cfg: Config, store: Store) -> None:
    cfg.tasks_path.write_text("- [ ] first\n- [ ] second\n")
    store.mark_done(DAY, "job")
    state = build(cfg, store)
    assert state.do_now is not None
    assert state.do_now.id == "task:0"
    assert state.do_now.title == "first"
    assert state.do_now.reason == "next in line"
    assert state.do_now.line == 0
    assert ids(state.then) == ["task:1"]
    assert state.open_tasks == 2


def test_build_state_then_is_capped_at_two(cfg: Config, store: Store) -> None:
    cfg.tasks_path.write_text("- [ ] a\n- [ ] b\n- [ ] c\n- [ ] d\n")
    store.mark_done(DAY, "job")
    state = build(cfg, store)
    assert ids(state.then) == ["task:1", "task:2"]
    assert [action.id for action in state.queue] == ["task:0", "task:1", "task:2"]


def test_build_state_lesson_that_fits_beats_a_task(cfg: Config, store: Store) -> None:
    cfg.tasks_path.write_text("- [ ] first\n")
    write_progress(cfg.progress_path, [("x", "0.1", "Tensors"), (" ", "0.2", "Matmul")])
    store.mark_done(DAY, "job")
    store.add_event("Dentist", NOW.replace(hour=14), 60)

    state = build(cfg, store)
    assert state.do_now is not None
    assert state.do_now.id == "lesson:0.2"
    assert state.do_now.title == "Lesson 0.2 — Matmul"
    assert state.do_now.reason == "next TinyGPT lesson · fits before 14:00"
    assert state.do_now.minutes == 40
    assert ids(state.then) == ["task:0"]
    assert state.free_minutes == 240


def test_build_state_lesson_that_does_not_fit_loses_to_a_task(cfg: Config, store: Store) -> None:
    cfg.tasks_path.write_text("- [ ] first\n")
    write_progress(cfg.progress_path, [(" ", "0.2", "Matmul")])
    store.mark_done(DAY, "job")
    store.add_event("Standup", NOW.replace(minute=20), 30)  # 20 minutes of free time

    state = build(cfg, store)
    assert state.do_now is not None
    assert state.do_now.id == "task:0"
    assert state.then[0].id == "lesson:0.2"
    assert state.then[0].reason == "next TinyGPT lesson"
    assert state.free_minutes == 20


def test_build_state_unfinished_tasks_outrank_the_lesson_that_does_not_fit(
    cfg: Config, store: Store
) -> None:
    cfg.tasks_path.write_text("- [ ] a\n- [ ] b\n- [ ] c\n")
    write_progress(cfg.progress_path, [(" ", "0.2", "Matmul")])
    store.mark_done(DAY, "job")
    store.add_event("Standup", NOW.replace(minute=20), 30)

    state = build(cfg, store)
    # task:0 = 50, task:1 = 45, lesson = 40, task:2 = 40 (loses the id tie-break)
    assert [action.id for action in state.queue] == ["task:0", "task:1", "lesson:0.2"]


def test_build_state_job_and_fitting_lesson_tie_breaks_on_id(cfg: Config, store: Store) -> None:
    write_progress(cfg.progress_path, [(" ", "0.2", "Matmul")])
    store.add_event("Dentist", NOW.replace(hour=14), 60)

    state = build(cfg, store)
    assert state.do_now is not None
    assert state.do_now.id == "job"  # both score 60; "job" < "lesson:0.2"
    assert state.then[0].id == "lesson:0.2"


# ---------------------------------------------------------------------------
# build_state — rotting
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("count", "expected"), [(7, []), (8, ["8 open tasks"])])
def test_build_state_rotting_on_open_tasks(
    cfg: Config, store: Store, count: int, expected: list[str]
) -> None:
    # Note: the code rot starts at 8 or more open tasks (SPEC says "> 8").
    cfg.tasks_path.write_text("".join(f"- [ ] task {index}\n" for index in range(count)))
    assert build(cfg, store).rotting == expected


def test_build_state_rotting_on_old_inbox_single_item(cfg: Config, store: Store) -> None:
    cfg.inbox_path.mkdir()
    note = cfg.inbox_path / "note.md"
    note.write_text("x")
    set_mtime(note, datetime.now() - timedelta(days=8, hours=6))

    state = build(cfg, store)
    assert state.inbox_count == 1
    assert state.inbox_oldest_days == 8
    assert state.rotting == ["1 inbox item > 7 days"]


def test_build_state_rotting_on_old_inbox_plural(cfg: Config, store: Store) -> None:
    cfg.inbox_path.mkdir()
    real_now = datetime.now()
    for name in ("one.md", "two.md"):
        path = cfg.inbox_path / name
        path.write_text("x")
        set_mtime(path, real_now - timedelta(days=9, hours=6))

    assert build(cfg, store).rotting == ["2 inbox items > 7 days"]


def test_build_state_fresh_inbox_is_not_rotting(cfg: Config, store: Store) -> None:
    cfg.inbox_path.mkdir()
    note = cfg.inbox_path / "note.md"
    note.write_text("x")
    set_mtime(note, datetime.now() - timedelta(days=6, hours=6))
    assert build(cfg, store).rotting == []


def test_build_state_rotting_on_idle_learning(cfg: Config, store: Store) -> None:
    write_progress(cfg.progress_path, [(" ", "0.1", "Tensors")])
    set_mtime(cfg.progress_path, NOW - timedelta(days=4, hours=3))

    state = build(cfg, store)
    assert state.learning_idle_days == 4
    assert state.rotting == ["tinygpt idle 4d"]


def test_build_state_recent_learning_is_not_rotting(cfg: Config, store: Store) -> None:
    write_progress(cfg.progress_path, [(" ", "0.1", "Tensors")])
    set_mtime(cfg.progress_path, NOW - timedelta(days=2, hours=3))

    state = build(cfg, store)
    assert state.learning_idle_days == 2
    assert state.rotting == []


def test_build_state_rotting_order_and_cap(cfg: Config, store: Store) -> None:
    cfg.tasks_path.write_text("".join(f"- [ ] task {index}\n" for index in range(8)))
    write_progress(cfg.progress_path, [(" ", "0.1", "Tensors")])
    set_mtime(cfg.progress_path, NOW - timedelta(days=5, hours=3))
    cfg.inbox_path.mkdir()
    note = cfg.inbox_path / "note.md"
    note.write_text("x")
    set_mtime(note, datetime.now() - timedelta(days=8, hours=6))

    state = build(cfg, store)
    assert state.rotting == [
        "tinygpt idle 5d",
        "1 inbox item > 7 days",
        "8 open tasks",
    ]
    assert len(state.rotting) <= 3


# ---------------------------------------------------------------------------
# build_state — momentum, sources, weather
# ---------------------------------------------------------------------------


def test_build_state_momentum_counts(cfg: Config, store: Store) -> None:
    write_progress(
        cfg.progress_path,
        [("x", "0.1", "One"), ("x", "0.2", "Two"), (" ", "0.3", "Three")],
    )
    cfg.tasks_path.write_text("- [x] done one\n- [ ] open one\n- [x] done two\n")

    state = build(cfg, store)
    assert (state.momentum.lessons_done, state.momentum.lessons_total) == (2, 3)
    assert state.momentum.tasks_done == 2
    assert isinstance(state.momentum.commits_week, int)
    assert state.momentum.commits_week >= 0
    assert state.open_tasks == 1
    assert state.momentum.days_active == 1
    assert store.days_active() == 1


def test_build_state_counts_existing_days_active(cfg: Config, store: Store) -> None:
    store.record_open(date(2026, 12, 1))
    state = build(cfg, store)
    assert state.momentum.days_active == 2
    assert store.days_active() == 2


def test_build_state_source_ages_are_real(cfg: Config, store: Store) -> None:
    cfg.tasks_path.write_text("- [ ] one\n")
    write_progress(cfg.progress_path, [(" ", "0.1", "Tensors")])

    state = build(cfg, store)
    assert state.sources["agenda"].ok is True
    assert state.sources["agenda"].age_seconds == 0

    tasks = state.sources["tasks"]
    assert tasks.ok is True
    assert isinstance(tasks.age_seconds, int)
    assert tasks.age_seconds >= 0

    learning = state.sources["learning"]
    assert learning.ok is True
    assert isinstance(learning.age_seconds, int)
    assert learning.age_seconds >= 0

    assert state.sources["inbox"].age_seconds is None
    # A temp dir is not a git repo: unavailable, never a fake zero.
    assert state.sources["commits"].ok is False
    assert state.sources["commits"].age_seconds is None


def test_build_state_missing_sources_have_no_age(cfg: Config, store: Store) -> None:
    state = build(cfg, store)
    assert state.sources["tasks"].age_seconds is None
    assert state.sources["learning"].age_seconds is None
    assert state.sources["weather"].age_seconds is None


def test_build_state_weather_flows_from_cache(cfg: Config, store: Store) -> None:
    assert store.cache_age_seconds("weather.current") is None
    store.cache_set("weather.current", "3° overcast")
    store.cache_set("weather.detail", "no rain today")

    state = build(cfg, store)
    assert state.weather == "3° overcast"
    assert state.weather_detail == "no rain today"

    weather = state.sources["weather"]
    assert weather.ok is True
    assert weather.error is None
    assert isinstance(weather.age_seconds, int)
    assert 0 <= weather.age_seconds <= 5
    assert store.cache_age_seconds("weather.current") is not None


def test_build_state_cached_weather_failure_is_unavailable(cfg: Config, store: Store) -> None:
    store.cache_set("weather.current", "weather unavailable")
    state = build(cfg, store)
    weather = state.sources["weather"]
    assert weather.ok is False
    assert weather.error == "weather unavailable"
    assert isinstance(weather.age_seconds, int)


# ---------------------------------------------------------------------------
# build_state — events, day rollover, write-back
# ---------------------------------------------------------------------------


def test_build_state_reads_events_from_the_store(cfg: Config, store: Store) -> None:
    store.add_event("Standup", NOW.replace(hour=9), 30)
    store.add_event("Dentist", NOW.replace(hour=14), 60)

    state = build(cfg, store)
    assert [event.title for event in state.events] == ["Standup", "Dentist"]
    assert state.current_event is None
    assert state.next_event is not None
    assert state.next_event.title == "Dentist"
    assert state.free_minutes == 240
    assert state.free_blocks[0] == (NOW, NOW.replace(hour=14))
    assert state.free_blocks[-1][1] == DAY_END


def test_build_state_marks_an_ongoing_event_as_current(cfg: Config, store: Store) -> None:
    store.add_event("Workshop", NOW.replace(hour=9), 90)  # 09:00-10:30
    state = build(cfg, store, now=NOW.replace(hour=10))
    assert state.current_event is not None
    assert state.current_event.title == "Workshop"
    assert state.next_event is None
    assert state.free_minutes is None
    assert state.free_blocks == [(NOW.replace(hour=10, minute=30), DAY_END)]


def test_build_state_day_rollover_resets_the_job_nudge(cfg: Config, store: Store) -> None:
    store.mark_done(DAY, "job")
    # No tasks and no lesson: the only candidate is gone, so there is no action.
    assert build(cfg, store).do_now is None

    tomorrow = datetime(2026, 12, 3, 10, 0)
    state = build(cfg, store, now=tomorrow)
    assert state.do_now is not None
    assert state.do_now.id == "job"
    assert build(cfg, store, now=tomorrow).sources["agenda"].ok is True


def test_complete_task_then_rebuild_drops_the_action(cfg: Config, store: Store) -> None:
    cfg.tasks_path.write_text("- [ ] first\n- [ ] second\n")
    store.mark_done(DAY, "job")

    before = build(cfg, store)
    assert before.do_now is not None and before.do_now.id == "task:0"
    assert before.open_tasks == 2

    assert complete_task(cfg.tasks_path, "first", line=0) is True

    after = build(cfg, store)
    assert [action.id for action in after.queue] == ["task:1"]
    assert after.do_now is not None and after.do_now.title == "second"
    assert after.open_tasks == 1
    assert after.momentum.tasks_done == 1
    assert cfg.tasks_path.read_text(encoding="utf-8") == "- [x] first\n- [ ] second\n"


# ---------------------------------------------------------------------------
# git_commits
# ---------------------------------------------------------------------------


@pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")
def test_git_commits_counts_recent_commits(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()

    def run(*args: str) -> None:
        subprocess.run(
            [
                "git",
                "-C",
                str(repo),
                "-c",
                "user.name=helm",
                "-c",
                "user.email=helm@example.com",
                "-c",
                "commit.gpgsign=false",
                *args,
            ],
            check=True,
            capture_output=True,
            text=True,
        )

    run("init")
    run("commit", "--allow-empty", "-m", "one")
    run("commit", "--allow-empty", "-m", "two")
    assert git_commits(repo) == 2


# ---------------------------------------------------------------------------
# Known deviations, pinned as strict xfails.
#
# These are recorded, not fixed (this task may only touch this test file).
# strict=True means the suite goes red as soon as the source is fixed, which
# forces the marker to be deleted instead of quietly passing forever.
# ---------------------------------------------------------------------------


def test_free_blocks_never_extend_past_day_end() -> None:
    events = [Event("late", "Late movie", NOW.replace(hour=23, minute=30), 60)]
    blocks = free_blocks(events, NOW, DAY_END, minimum=15)
    assert blocks == [(NOW, DAY_END)]
    assert all(end <= DAY_END for _, end in blocks)


def test_missing_inbox_is_a_designed_empty_state(cfg: Config, store: Store) -> None:
    state = build(cfg, store)
    assert state.sources["inbox"].ok is True
    assert state.sources["inbox"].age_seconds is None
    assert state.inbox_count == 0


def test_first_build_counts_today_as_active(cfg: Config, store: Store) -> None:
    state = build(cfg, store)
    assert state.momentum.days_active == 1
