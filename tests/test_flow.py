from __future__ import annotations

import os
from datetime import datetime, timedelta
from pathlib import Path

from helm.config import Config
from helm.flow import (
    Candidate,
    add_task,
    build_state,
    complete_lesson,
    complete_task,
    free_blocks,
    free_window,
    inbox_stats,
    parse_progress,
    parse_tasks,
    rank,
)
from helm.state import Action, Event
from helm.store import Store


def make_cfg(tmp_path: Path) -> Config:
    return Config(
        tasks_path=tmp_path / "tasks.md",
        progress_path=tmp_path / "PROGRESS.md",
        inbox_path=tmp_path / "inbox",
        db_path=tmp_path / "helm.db",
    )


def test_parse_tasks_keeps_lines_and_state(tmp_path: Path) -> None:
    path = tmp_path / "tasks.md"
    path.write_text("# Tasks\n\n- [ ] one\n- [x] two\n  - [ ] three\nnot a task\n")
    tasks = parse_tasks(path)
    assert [(task.line, task.title, task.done) for task in tasks] == [
        (2, "one", False),
        (3, "two", True),
        (4, "three", False),
    ]


def test_parse_tasks_missing_file_is_empty(tmp_path: Path) -> None:
    assert parse_tasks(tmp_path / "nope.md") == []


def test_add_task_appends_with_newline(tmp_path: Path) -> None:
    path = tmp_path / "tasks.md"
    path.write_text("- [ ] one")
    add_task(path, "two")
    assert path.read_text() == "- [ ] one\n- [ ] two\n"


def test_complete_task_by_line_and_fallback(tmp_path: Path) -> None:
    path = tmp_path / "tasks.md"
    path.write_text("- [ ] one\n- [ ] two\n")
    assert complete_task(path, "two", line=1)
    assert path.read_text() == "- [ ] one\n- [x] two\n"
    assert complete_task(path, "one", line=99)
    assert path.read_text() == "- [x] one\n- [x] two\n"
    assert not complete_task(path, "missing")


def test_parse_progress_next_lesson(tmp_path: Path) -> None:
    path = tmp_path / "PROGRESS.md"
    path.write_text(
        "| Status | # | Lesson |\n"
        "|:---:|---|---|\n"
        "| [x] | 0.0 | Pipeline |\n"
        "| [x] | 0.1 | Tensors |\n"
        "| [ ] | 0.2 | Matmul |\n"
        "| [ ] | 0.3 | Softmax |\n"
    )
    progress = parse_progress(path)
    assert progress.done == 2
    assert progress.total == 4
    assert progress.next_id == "0.2"
    assert progress.next_title == "Matmul"


def test_complete_lesson_ticks_the_right_row(tmp_path: Path) -> None:
    path = tmp_path / "PROGRESS.md"
    path.write_text("| [ ] | 0.2 | Matmul |\n| [ ] | 0.3 | Softmax |\n")
    assert complete_lesson(path, "0.2")
    assert path.read_text().startswith("| [x] | 0.2 |")
    assert not complete_lesson(path, "0.2")


def test_inbox_stats_counts_age(tmp_path: Path) -> None:
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    old = inbox / "old.md"
    old.write_text("x")
    ten_days = (datetime.now() - timedelta(days=10)).timestamp()
    os.utime(old, (ten_days, ten_days))
    stats = inbox_stats(inbox)
    assert stats.count == 1
    assert stats.oldest_days >= 9


def test_free_window_and_blocks() -> None:
    now = datetime(2026, 12, 2, 10, 0)
    events = [
        Event("a", "Standup", now.replace(hour=9), 30),
        Event("b", "Dentist", now.replace(hour=14), 60),
        Event("c", "Dinner", now.replace(hour=19), 60),
    ]
    current, nxt, free = free_window(events, now)
    assert current is None
    assert nxt is not None and nxt.title == "Dentist"
    assert free == 240
    blocks = free_blocks(events, now, now.replace(hour=22))
    assert blocks == [
        (now, now.replace(hour=14)),
        (now.replace(hour=15), now.replace(hour=19)),
        (now.replace(hour=20), now.replace(hour=22)),
    ]


def test_free_window_inside_event() -> None:
    now = datetime(2026, 12, 2, 9, 10)
    event = Event("a", "Standup", now.replace(hour=9), 30)
    nxt = Event("b", "Dentist", now.replace(hour=14), 60)
    current, upcoming, free = free_window([event, nxt], now)
    assert current is event
    assert upcoming is nxt
    assert free == 4 * 60 + 30


def test_rank_is_deterministic_and_breaks_ties_by_id() -> None:
    a = Candidate(Action("b", "B", "x", "task"), 50)
    b = Candidate(Action("a", "A", "x", "task"), 50)
    c = Candidate(Action("c", "C", "x", "job"), 60)
    assert [item.id for item in rank([a, b, c])] == ["c", "a", "b"]


def test_build_state_prefers_job_then_lesson_when_it_fits(tmp_path: Path) -> None:
    cfg = make_cfg(tmp_path)
    cfg.tasks_path.write_text("- [ ] first\n- [ ] second\n")
    cfg.progress_path.write_text("| [ ] | 0.2 | Matmul |\n")
    store = Store(cfg.db_path)
    now = datetime(2026, 12, 2, 10, 0)
    store.add_event("Dentist", now.replace(hour=14), 60)

    state = build_state(cfg, store, now=now)
    assert state.do_now is not None and state.do_now.kind == "job"
    assert [action.kind for action in state.then] == ["lesson", "task"]
    assert "fits before 14:00" in state.then[0].reason

    store.mark_done(now.date(), "job")
    state = build_state(cfg, store, now=now)
    assert state.do_now is not None and state.do_now.kind == "lesson"
    assert state.open_tasks == 2


def test_build_state_marks_missing_sources(tmp_path: Path) -> None:
    cfg = make_cfg(tmp_path)
    store = Store(cfg.db_path)
    state = build_state(cfg, store, now=datetime(2026, 12, 2, 10, 0))
    assert state.do_now is not None and state.do_now.kind == "job"
    assert state.sources["tasks"].ok is False
    assert state.sources["learning"].ok is False
    assert state.sources["weather"].ok is False
    assert state.rotting == []
    assert "nothing" not in state.age
