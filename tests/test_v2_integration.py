"""End-to-end tests for the editor-first data flow, without the TUI.

The chain under test is the one in ``docs/V2-CONTRACT.md``::

    Store (SQLite) -> Agenda -> View (rows, focus, receipt)

Every test builds a real SQLite file under ``tmp_path``, passes a fixed ``NOW``
and never touches the network or the wall clock for scheduling. ``Agenda`` seeds
the daily "Apply to one job" nudge plus any upcoming events on first
construction; assertions account for that seed instead of assuming an empty
store.

A few tests pin a generous wall-clock bound (a 200-item view) only to catch a
quadratic regression; they are not micro-benchmarks.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from datetime import time as clock
from pathlib import Path

import pytest

from helm.config import Config
from helm.editor.model import Item
from helm.editor.service import Agenda
from helm.store import Store

NOW = datetime(2026, 12, 3, 10, 0)  # a Thursday


@dataclass
class Rig:
    agenda: Agenda
    store: Store
    cfg: Config


def build(tmp_path: Path, *, tasks: str | None = None, progress: str | None = None) -> Rig:
    cfg = Config(
        tasks_path=tmp_path / "tasks.md",
        progress_path=tmp_path / "PROGRESS.md",
        inbox_path=tmp_path / "inbox",
        db_path=tmp_path / "helm.db",
    )
    if tasks is not None:
        cfg.tasks_path.write_text(tasks, encoding="utf-8")
    if progress is not None:
        cfg.progress_path.write_text(progress, encoding="utf-8")
    store = Store(cfg.db_path)
    return Rig(Agenda(store, cfg), store, cfg)


@pytest.fixture
def rig(tmp_path: Path) -> Rig:
    return build(tmp_path)


def ids(rows) -> list[str]:
    return [row.item_id for row in rows]


# ---------------------------------------------------------------------------
# the whole loop: add -> view -> focus -> complete -> receipt -> undo
# ---------------------------------------------------------------------------


def test_one_morning_end_to_end(rig: Rig) -> None:
    agenda = rig.agenda
    standup = agenda.add("standup today 09:00 15m", now=NOW)
    dentist = agenda.add("dentist tomorrow 14:00 45m", now=NOW)
    spec = agenda.add("write the spec #helm", now=NOW)
    assert standup is not None
    assert dentist is not None
    assert spec is not None

    view = agenda.view(now=NOW)

    # Focus: the overdue standup wins, and the view agrees with its own ranking.
    assert view.focus is not None
    assert view.focus.item_id == standup.id
    assert "overdue" in view.focus.reason
    assert view.focus is view.focus_candidates[0]

    # Agenda: due order, one row per dated item; the undated task is open.
    assert view.agenda[0].title == "Apply to one job"
    assert [entry for entry in ids(view.agenda) if entry in {standup.id, dentist.id}] == [
        standup.id,
        dentist.id,
    ]
    assert ids(view.open_rows) == [spec.id]
    assert view.next_row is not None
    assert view.next_row == view.agenda[0]

    # Complete the focus: one move, counted today, item out of the queue.
    completion = agenda.complete_focus(view.focus, now=NOW)
    assert completion.item_id == standup.id

    after = agenda.view(now=NOW)
    assert standup.id not in ids(after.rows)
    assert after.focus is not None
    assert after.focus.item_id != standup.id

    receipt = agenda.receipt(now=NOW)
    assert (receipt.today_moves, receipt.today_minutes) == (1, 15)
    assert receipt.best is not None
    assert receipt.best.iso == "2026-12-03"

    # Undo puts the standup back at the top of the queue and empties the receipt.
    label = agenda.undo()
    assert label is not None
    restored = agenda.view(now=NOW)
    assert restored.focus is not None
    assert restored.focus.item_id == standup.id
    assert agenda.receipt(now=NOW).today_moves == 0
    assert rig.store.moves_for_day(NOW.date()) == []


def test_lesson_focus_logs_a_move_and_ticks_the_file(tmp_path: Path) -> None:
    rig = build(
        tmp_path,
        progress="| [x] | 0.1 | Intro |\n| [ ] | 0.2 | Matmul |\n",
    )
    view = rig.agenda.view(now=NOW)
    lesson = next(candidate for candidate in view.focus_candidates if candidate.kind == "lesson")
    assert lesson.lesson_id == "0.2"

    completion = rig.agenda.complete_focus(lesson, now=NOW)

    assert completion.lesson_id == "0.2"
    assert "| [x] | 0.2 | Matmul |" in rig.cfg.progress_path.read_text(encoding="utf-8")
    moves = rig.store.moves_for_day(NOW.date())
    assert len(moves) == 1
    assert moves[0].kind == "lesson"
    assert moves[0].minutes == lesson.minutes
    assert rig.agenda.receipt(now=NOW).today_moves == 1

    rig.agenda.undo()

    assert "| [ ] | 0.2 | Matmul |" in rig.cfg.progress_path.read_text(encoding="utf-8")
    assert rig.store.moves_for_day(NOW.date()) == []


# ---------------------------------------------------------------------------
# rows
# ---------------------------------------------------------------------------


def test_agenda_rows_run_in_due_order(rig: Rig) -> None:
    agenda = rig.agenda
    late = agenda.add("late thing tomorrow 18:00", now=NOW)
    early = agenda.add("early thing today 11:00", now=NOW)
    far = agenda.add("far thing 12 dec", now=NOW)
    assert late is not None
    assert early is not None
    assert far is not None

    view = agenda.view(now=NOW)

    dues = [row.due for row in view.agenda]
    assert dues == sorted(dues)
    assert all(row.section == "agenda" for row in view.agenda)
    ordered = [entry for entry in ids(view.agenda) if entry in {late.id, early.id, far.id}]
    assert ordered == [early.id, late.id, far.id]
    assert view.agenda[0].when == "Today"


def test_open_rows_group_by_state(rig: Rig) -> None:
    agenda = rig.agenda
    someday = agenda.add("ski trip", now=NOW)
    next_one = agenda.add("draft the email", now=NOW)
    waiting = agenda.add("waiting on the bank", now=NOW)
    todo = agenda.add("buy milk", now=NOW)
    assert someday is not None
    assert next_one is not None
    assert waiting is not None
    assert todo is not None
    agenda.set_state(someday.id, "SOMEDAY")
    agenda.set_state(next_one.id, "NEXT")
    agenda.set_state(waiting.id, "WAIT")

    view = agenda.view(now=NOW)

    assert [row.state for row in view.open_rows] == ["NEXT", "TODO", "WAIT", "SOMEDAY"]
    assert ids(view.open_rows) == [next_one.id, todo.id, waiting.id, someday.id]
    assert all(row.due is None and row.section == "open" for row in view.open_rows)
    assert all(row.item_id not in ids(view.agenda) for row in view.open_rows)


def test_view_reflects_an_edit_immediately(rig: Rig) -> None:
    agenda = rig.agenda
    item = agenda.add("dentist tomorrow 14:00 45m", now=NOW)
    assert item is not None

    before = next(row for row in agenda.view(now=NOW).rows if row.item_id == item.id)
    agenda.update(item.id, "dentist friday 09:00 30m", now=NOW)
    after = next(row for row in agenda.view(now=NOW).rows if row.item_id == item.id)

    assert after.title == "dentist"
    assert after.when == "Tomorrow 09:00"
    assert after.due == datetime(2026, 12, 4, 9, 0)
    assert after.minutes == 30
    assert after.overdue is False
    assert after != before


def test_an_empty_agenda_still_renders_the_seeded_nudge(rig: Rig) -> None:
    view = rig.agenda.view(now=NOW)

    assert [row.title for row in view.agenda] == ["Apply to one job"]
    assert view.agenda[0].repeat == "daily"
    assert view.agenda[0].meta == "↻ daily"
    assert view.open_rows == ()
    assert view.focus is not None
    assert view.focus.kind == "apply"
    assert view.focus.score == 60
    assert view.focus.reason == "daily nudge · not done today"


# ---------------------------------------------------------------------------
# purity and determinism
# ---------------------------------------------------------------------------


def test_view_is_pure_at_a_fixed_now(rig: Rig) -> None:
    agenda = rig.agenda
    agenda.add("dentist tomorrow 14:00", now=NOW)
    agenda.add("write the spec 45m", now=NOW)
    before_count = rig.store.item_count()

    first = agenda.view(now=NOW)
    second = agenda.view(now=NOW)

    assert first == second
    assert rig.store.item_count() == before_count
    assert rig.store.moves_for_day(NOW.date()) == []


def test_focus_rotates_by_index_without_reordering(rig: Rig) -> None:
    agenda = rig.agenda
    agenda.add("dentist tomorrow 14:00 45m", now=NOW)
    agenda.add("write the spec 45m", now=NOW)

    zero = agenda.view(now=NOW, focus_index=0)
    one = agenda.view(now=NOW, focus_index=1)

    assert len(zero.focus_candidates) >= 2
    assert zero.focus == zero.focus_candidates[0]
    assert one.focus == one.focus_candidates[1]
    assert zero.focus_candidates == one.focus_candidates
    assert zero.agenda == one.agenda


# ---------------------------------------------------------------------------
# isolation: the same database, a second connection
# ---------------------------------------------------------------------------


def test_a_second_connection_sees_the_same_items_and_moves(rig: Rig) -> None:
    agenda = rig.agenda
    item = agenda.add("dentist tomorrow 14:00 45m", now=NOW)
    assert item is not None
    agenda.complete(item.id, now=NOW)

    other_store = Store(rig.cfg.db_path)
    other = Agenda(other_store, rig.cfg)

    assert sorted(entry.id for entry in other.items()) == sorted(
        entry.id for entry in agenda.items()
    )
    assert [move.id for move in other_store.moves_for_day(NOW.date())] == [
        move.id for move in rig.store.moves_for_day(NOW.date())
    ]
    # Seeding is idempotent across connections.
    assert [entry.title for entry in other.items()].count("Apply to one job") == 1
    assert other.view(now=NOW) == agenda.view(now=NOW)
    assert other.receipt(now=NOW) == agenda.receipt(now=NOW)


def test_a_write_through_one_connection_is_visible_through_another(rig: Rig) -> None:
    other_store = Store(rig.cfg.db_path)
    other = Agenda(other_store, rig.cfg)
    item = other.add("call the bank 15m", now=NOW)
    assert item is not None

    seen = rig.agenda.get(item.id)

    assert seen is not None
    assert seen.title == "call the bank"
    assert item.id in ids(rig.agenda.view(now=NOW).open_rows)


# ---------------------------------------------------------------------------
# receipt across real completions
# ---------------------------------------------------------------------------


def test_receipt_counts_only_moves_from_the_last_seven_days(rig: Rig) -> None:
    agenda = rig.agenda
    for days_ago, title in [(8, "ancient thing"), (6, "old thing"), (3, "midweek thing")]:
        when = NOW - timedelta(days=days_ago)
        item = agenda.add(title, now=when)
        assert item is not None
        agenda.complete(item.id, minutes=20, now=when)
    today_item = agenda.add("today thing", now=NOW)
    assert today_item is not None
    agenda.complete(today_item.id, minutes=5, now=NOW)

    receipt = agenda.receipt(now=NOW)

    assert len(receipt.days) == 7
    assert receipt.moves == 3  # the move eight days ago is outside the window
    assert receipt.minutes == 45
    assert (receipt.today_moves, receipt.today_minutes) == (1, 5)
    assert [cell.iso for cell in receipt.days] == [
        (NOW.date() - timedelta(days=offset)).isoformat() for offset in range(6, -1, -1)
    ]
    assert sum(cell.moves for cell in receipt.days) == receipt.moves
    assert sum(cell.minutes for cell in receipt.days) == receipt.minutes
    assert receipt.best is not None


# ---------------------------------------------------------------------------
# containment and cost
# ---------------------------------------------------------------------------


def test_missing_tasks_and_progress_never_raise(tmp_path: Path) -> None:
    cfg = Config(
        tasks_path=tmp_path / "gone" / "tasks.md",
        progress_path=tmp_path / "gone" / "PROGRESS.md",
        inbox_path=tmp_path / "gone" / "inbox",
        db_path=tmp_path / "helm.db",
    )
    store = Store(cfg.db_path)

    agenda = Agenda(store, cfg)
    view = agenda.view(now=NOW)
    receipt = agenda.receipt(now=NOW)

    assert view.focus is not None
    assert [row.title for row in view.agenda] == ["Apply to one job"]
    assert view.weather == "—"
    assert receipt.moves == 0


def test_upcoming_events_are_seeded_into_the_agenda(tmp_path: Path) -> None:
    cfg = Config(
        tasks_path=tmp_path / "tasks.md",
        progress_path=tmp_path / "PROGRESS.md",
        inbox_path=tmp_path / "inbox",
        db_path=tmp_path / "helm.db",
    )
    store = Store(cfg.db_path)
    # Seeding uses the real clock for "is this event still ahead", so pin the
    # event to today rather than to NOW.
    start = datetime.combine(datetime.now().date(), clock(23, 0))
    store.add_event("Dentist", start, 60)

    agenda = Agenda(store, cfg)
    seeded = next(entry for entry in agenda.items() if entry.kind == "event")

    assert seeded.title == "Dentist"
    assert seeded.due == start
    assert seeded.minutes == 60
    assert seeded.all_day is False


def test_two_hundred_items_build_a_view_quickly(rig: Rig) -> None:
    day = NOW.date()
    for index in range(200):
        rig.store.add_item(
            f"task {index:03d}",
            due=datetime.combine(day + timedelta(days=index % 20), clock(9, 0)),
            minutes=index % 45 + 5,
        )

    started = time.perf_counter()
    view = rig.agenda.view(now=NOW)
    elapsed = time.perf_counter() - started

    assert len(view.agenda) >= 200
    assert view.focus is not None
    assert view.rows
    assert elapsed < 1.0, f"200-item view took {elapsed:.3f}s"


def test_items_survive_a_round_trip_unchanged(rig: Rig) -> None:
    agenda = rig.agenda
    item = agenda.add("gym every mon,wed 18:00 60m #health", now=NOW)
    assert item is not None

    reread: Item | None = Store(rig.cfg.db_path).get_item(item.id)

    assert reread == item
    assert reread is not None
    assert reread.repeat == "mon,wed"
    assert reread.tags == ("health",)
    assert reread.minutes == 60


def test_a_far_future_item_is_still_on_the_agenda(rig: Rig) -> None:
    far = NOW + timedelta(days=60)
    item = rig.agenda.add("Renew the passport", now=NOW)
    assert item is not None
    rig.store.update_item(item.id, due=far, all_day=True)
    view = rig.agenda.view(now=NOW)
    assert any(row.item_id == item.id for row in view.agenda)
