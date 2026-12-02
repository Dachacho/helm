"""Behavioural tests for ``helm.editor.service.Agenda`` — the only writer.

Everything here is offline and clock-pinned: ``NOW`` is a fixed Thursday, every
store lives under ``tmp_path``, no test sleeps and nothing touches the network.
``Agenda`` seeds itself with the daily "Apply to one job" nudge on first
construction, so tests that count items start from ``item_count()`` rather than
from zero or use the item returned by ``add``.

Six cases across five tests carry ``xfail(strict=True)``: they pin real
deviations from ``docs/V2-CONTRACT.md`` found while writing this suite
(invariant 2 says every mutation is undoable; invariant 5 says a finished item
logs exactly one move). When the foundation is fixed, the strict marker turns
red and forces its removal instead of passing silently. Every reason names the
call that misbehaves, so ``pytest --runxfail`` is enough to see the bug.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from helm.config import Config
from helm.editor.model import Item
from helm.editor.service import Agenda
from helm.store import Store

NOW = datetime(2026, 12, 3, 10, 0)  # a Thursday
MISSING_TASKS = Path("/nonexistent/helm-tests/tasks.md")
MISSING_PROGRESS = Path("/nonexistent/helm-tests/PROGRESS.md")


@dataclass
class Rig:
    agenda: Agenda
    store: Store
    cfg: Config


def build(tmp_path: Path, *, tasks: str | None = None, progress: str | None = None) -> Rig:
    """A real SQLite store plus an Agenda whose sources are all disposable."""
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


def moves_today(rig: Rig, day: datetime = NOW) -> list:
    return rig.store.moves_for_day(day.date())


# ---------------------------------------------------------------------------
# add
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "title", "due", "all_day", "repeat", "tags", "minutes"),
    [
        ("call the bank", "call the bank", None, True, None, (), None),
        ("dentist tomorrow 14:00", "dentist", datetime(2026, 12, 4, 14, 0), False, None, (), None),
        ("standup today at 09:00", "standup", datetime(2026, 12, 3, 9, 0), False, None, (), None),
        ("write the spec 45m", "write the spec", None, True, None, (), 45),
        (
            "gym every mon,wed 18:00 60m",
            "gym",
            datetime(2026, 12, 7, 18, 0),
            False,
            "mon,wed",
            (),
            60,
        ),
        ("pay rent monthly", "pay rent", datetime(2026, 12, 3, 0, 0), True, "monthly", (), None),
        ("submit report 20 dec", "submit report", datetime(2026, 12, 20), True, None, (), None),
        ("party 12 dec #social", "party", datetime(2026, 12, 12), True, None, ("social",), None),
        (
            "read chapter 1h30 #deep-work #health",
            "read chapter",
            None,
            True,
            None,
            ("deep-work", "health"),
            90,
        ),
    ],
)
def test_add_lifts_the_right_fields(
    rig: Rig,
    text: str,
    title: str,
    due: datetime | None,
    all_day: bool,
    repeat: str | None,
    tags: tuple[str, ...],
    minutes: int | None,
) -> None:
    item = rig.agenda.add(text, now=NOW)

    assert isinstance(item, Item)
    assert item.title == title
    assert item.due == due
    assert item.repeat == repeat
    assert item.tags == tags
    assert item.minutes == minutes
    assert item.state == "TODO"
    assert item.kind == "task"
    if due is not None:
        assert item.all_day is all_day

    # A second read comes back from SQLite, not from the object we were handed.
    assert rig.agenda.get(item.id) == item


@pytest.mark.xfail(
    strict=True,
    reason="a trailing ISO date is eaten as a time: '2026-12-20' becomes 20:00 today",
)
def test_add_keeps_a_trailing_iso_date(rig: Rig) -> None:
    item = rig.agenda.add("submit report 2026-12-20", now=NOW)

    assert item is not None
    assert item.title == "submit report"
    assert item.due == datetime(2026, 12, 20)
    assert item.all_day is True


@pytest.mark.parametrize("text", ["", "   ", "\t", "45m", "#tag", "tomorrow", "  #a 30m "])
def test_add_with_nothing_left_to_say_adds_nothing(rig: Rig, text: str) -> None:
    before = rig.store.item_count()

    assert rig.agenda.add(text, now=NOW) is None
    assert rig.store.item_count() == before


def test_tags_and_minutes_round_trip_through_sqlite(tmp_path: Path) -> None:
    rig = build(tmp_path)
    item = rig.agenda.add("write the spec 1h30 #deep-work #health", now=NOW)
    assert item is not None

    reread = Store(rig.cfg.db_path).get_item(item.id)

    assert reread is not None
    assert reread.tags == ("deep-work", "health")
    assert reread.minutes == 90
    assert reread.title == "write the spec"


# ---------------------------------------------------------------------------
# edit
# ---------------------------------------------------------------------------


def test_edit_title_keeps_the_schedule(rig: Rig) -> None:
    item = rig.agenda.add("dentist tomorrow 14:00 #health 45m", now=NOW)
    assert item is not None

    updated = rig.agenda.update(item.id, "dentist appointment", now=NOW)

    assert updated is not None
    assert updated.title == "dentist appointment"
    assert updated.due == datetime(2026, 12, 4, 14, 0)
    assert updated.all_day is False
    assert updated.repeat is None
    assert updated.tags == ("health",)
    assert updated.minutes == 45


def test_edit_title_keeps_a_repeat(rig: Rig) -> None:
    item = rig.agenda.add("gym every mon,wed 18:00 60m", now=NOW)
    assert item is not None

    updated = rig.agenda.update(item.id, "gym session", now=NOW)

    assert updated is not None
    assert updated.title == "gym session"
    assert updated.repeat == "mon,wed"
    assert updated.due == item.due
    assert updated.minutes == 60


def test_edit_new_date_moves_the_due(rig: Rig) -> None:
    item = rig.agenda.add("dentist tomorrow 14:00 45m", now=NOW)
    assert item is not None

    updated = rig.agenda.update(item.id, "dentist 2026-12-20 14:00", now=NOW)

    assert updated is not None
    assert updated.due == datetime(2026, 12, 20, 14, 0)
    assert updated.all_day is False
    assert updated.minutes == 45


def test_edit_estimate_overrides_minutes_only(rig: Rig) -> None:
    item = rig.agenda.add("dentist tomorrow 14:00 #health 45m", now=NOW)
    assert item is not None

    updated = rig.agenda.update(item.id, "dentist 20m", now=NOW)

    assert updated is not None
    assert updated.minutes == 20
    assert updated.due == datetime(2026, 12, 4, 14, 0)
    assert updated.tags == ("health",)


@pytest.mark.xfail(strict=True, reason="update() turns an emptied buffer into the title 'Untitled'")
@pytest.mark.parametrize("text", ["", "   "])
def test_edit_emptied_buffer_keeps_the_item_unchanged(rig: Rig, text: str) -> None:
    item = rig.agenda.add("dentist tomorrow 14:00 #health 45m", now=NOW)
    assert item is not None

    rig.agenda.update(item.id, text, now=NOW)

    assert rig.agenda.get(item.id) == item


# ---------------------------------------------------------------------------
# complete
# ---------------------------------------------------------------------------


def test_complete_marks_done_and_logs_one_move(rig: Rig) -> None:
    item = rig.agenda.add("dentist tomorrow 14:00 45m", now=NOW)
    assert item is not None

    completion = rig.agenda.complete(item.id, now=NOW)

    assert completion is not None
    assert completion.item_id == item.id
    done = rig.agenda.get(item.id)
    assert done is not None
    assert done.state == "DONE"
    assert done.done_at == NOW
    assert done.due == item.due

    moves = moves_today(rig)
    assert len(moves) == 1
    assert moves[0].item_id == item.id
    assert moves[0].kind == "task"
    assert moves[0].title == "dentist"
    assert moves[0].minutes == 45
    assert moves[0].day == "2026-12-03"

    # A finished item leaves the queue.
    assert item.id not in [entry.id for entry in rig.agenda.items()]


def test_complete_explicit_minutes_beat_the_estimate(rig: Rig) -> None:
    item = rig.agenda.add("dentist tomorrow 14:00 45m", now=NOW)
    assert item is not None

    rig.agenda.complete(item.id, minutes=12, now=NOW)

    assert [move.minutes for move in moves_today(rig)] == [12]
    kept = rig.agenda.get(item.id)
    assert kept is not None
    assert kept.minutes == 45


def test_complete_repeat_advances_due_and_logs_one_move(rig: Rig) -> None:
    item = rig.agenda.add("gym every mon,wed 18:00 60m", now=NOW)
    assert item is not None
    assert item.due == datetime(2026, 12, 7, 18, 0)

    rig.agenda.complete(item.id, now=NOW)

    after = rig.agenda.get(item.id)
    assert after is not None
    assert after.state == "TODO"
    assert after.done_at is None
    assert after.due == datetime(2026, 12, 9, 18, 0)
    assert after.due != item.due

    moves = moves_today(rig)
    assert len(moves) == 1
    assert moves[0].minutes == 60
    assert item.id in [entry.id for entry in rig.agenda.items()]


@pytest.mark.xfail(
    strict=True, reason="complete() logs a second move for an item that is already DONE"
)
def test_complete_twice_logs_one_move(rig: Rig) -> None:
    item = rig.agenda.add("dentist 45m", now=NOW)
    assert item is not None

    rig.agenda.complete(item.id, now=NOW)
    again = rig.agenda.complete(item.id, now=NOW)

    assert again is None or len(moves_today(rig)) == 1


# ---------------------------------------------------------------------------
# undo
# ---------------------------------------------------------------------------


def test_undo_complete_removes_the_move_and_restores_state(rig: Rig) -> None:
    item = rig.agenda.add("dentist tomorrow 14:00 45m", now=NOW)
    assert item is not None
    rig.agenda.complete(item.id, now=NOW)

    label = rig.agenda.undo()

    assert label is not None
    assert label.startswith("finished")
    assert moves_today(rig) == []
    restored = rig.agenda.get(item.id)
    assert restored is not None
    assert restored.state == "TODO"
    assert restored.done_at is None
    assert restored.due == item.due
    assert item.id in [entry.id for entry in rig.agenda.items()]


def test_undo_repeat_completion_restores_the_due(rig: Rig) -> None:
    item = rig.agenda.add("gym every mon,wed 18:00 60m", now=NOW)
    assert item is not None
    rig.agenda.complete(item.id, now=NOW)
    advanced = rig.agenda.get(item.id)
    assert advanced is not None
    assert advanced.due != item.due

    rig.agenda.undo()

    restored = rig.agenda.get(item.id)
    assert restored is not None
    assert restored.due == item.due
    assert moves_today(rig) == []


def test_undo_state_puts_the_old_state_back(rig: Rig) -> None:
    item = rig.agenda.add("maybe ski", now=NOW)
    assert item is not None
    rig.agenda.set_state(item.id, "SOMEDAY")

    rig.agenda.undo()

    restored = rig.agenda.get(item.id)
    assert restored is not None
    assert restored.state == "TODO"


def test_undo_delete_restores_the_exact_item(rig: Rig) -> None:
    item = rig.agenda.add("call the bank tomorrow 10:00 #admin 15m", now=NOW)
    assert item is not None

    assert rig.agenda.delete(item.id) is True
    assert rig.agenda.get(item.id) is None

    label = rig.agenda.undo()

    assert label is not None
    assert label.startswith("deleted")
    assert rig.agenda.get(item.id) == item
    assert item.id in [entry.id for entry in rig.agenda.items()]


@pytest.mark.xfail(strict=True, reason="undo of an add leaves the new item in place")
def test_undo_add_removes_the_item(rig: Rig) -> None:
    item = rig.agenda.add("call the bank", now=NOW)
    assert item is not None

    rig.agenda.undo()

    assert rig.agenda.get(item.id) is None
    assert item.id not in [entry.id for entry in rig.agenda.items()]


@pytest.mark.xfail(strict=True, reason="undo of an edit does not restore the old fields")
def test_undo_edit_restores_the_old_fields(rig: Rig) -> None:
    item = rig.agenda.add("dentist tomorrow 14:00 #health 45m", now=NOW)
    assert item is not None
    rig.agenda.update(item.id, "dentist 2026-12-20 09:00 30m", now=NOW)

    rig.agenda.undo()

    assert rig.agenda.get(item.id) == item


def test_undo_with_nothing_to_undo_returns_none(rig: Rig) -> None:
    assert rig.agenda.undo() is None


def test_undo_walks_back_one_mutation_at_a_time(rig: Rig) -> None:
    item = rig.agenda.add("call the bank", now=NOW)
    assert item is not None
    rig.agenda.set_state(item.id, "SOMEDAY")

    assert rig.agenda.undo() == f"{item.title} -> SOMEDAY"
    assert rig.agenda.undo() == f"added {item.title}"
    assert rig.agenda.undo() is None


# ---------------------------------------------------------------------------
# delete
# ---------------------------------------------------------------------------


def test_delete_removes_the_item(rig: Rig) -> None:
    item = rig.agenda.add("call the bank 15m", now=NOW)
    assert item is not None

    assert rig.agenda.delete(item.id) is True
    assert rig.agenda.get(item.id) is None
    assert item.id not in [entry.id for entry in rig.agenda.items()]


def test_delete_unknown_id_is_false(rig: Rig) -> None:
    assert rig.agenda.delete("nope") is False


# ---------------------------------------------------------------------------
# state
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("state", ["NEXT", "WAIT", "SOMEDAY", "DONE"])
def test_set_state_writes_every_state(rig: Rig, state: str) -> None:
    item = rig.agenda.add("call the bank", now=NOW)
    assert item is not None

    assert rig.agenda.set_state(item.id, state) is True
    stored = rig.agenda.get(item.id)
    assert stored is not None
    assert stored.state == state


def test_set_state_reopens_a_done_item(rig: Rig) -> None:
    item = rig.agenda.add("call the bank 15m", now=NOW)
    assert item is not None
    rig.agenda.complete(item.id, now=NOW)

    assert rig.agenda.set_state(item.id, "NEXT") is True

    reopened = rig.agenda.get(item.id)
    assert reopened is not None
    assert reopened.state == "NEXT"
    assert reopened.done_at is None


def test_toggle_completes_then_reopens(rig: Rig) -> None:
    item = rig.agenda.add("dentist 45m", now=NOW)
    assert item is not None

    assert rig.agenda.toggle(item.id, now=NOW) == "done"
    done = rig.agenda.get(item.id)
    assert done is not None
    assert done.state == "DONE"
    assert len(moves_today(rig)) == 1

    assert rig.agenda.toggle(item.id, now=NOW) == "reopened"
    reopened = rig.agenda.get(item.id)
    assert reopened is not None
    assert reopened.state == "TODO"


def test_unknown_ids_stay_quiet(rig: Rig) -> None:
    assert rig.agenda.get("nope") is None
    assert rig.agenda.update("nope", "anything", now=NOW) is None
    assert rig.agenda.set_state("nope", "NEXT") is False
    assert rig.agenda.delete("nope") is False
    assert rig.agenda.complete("nope", now=NOW) is None
    assert rig.agenda.toggle("nope", now=NOW) == "not found"


# ---------------------------------------------------------------------------
# receipt
# ---------------------------------------------------------------------------


def test_empty_receipt_is_seven_empty_days(rig: Rig) -> None:
    receipt = rig.agenda.receipt(now=NOW)

    assert len(receipt.days) == 7
    assert (receipt.moves, receipt.minutes) == (0, 0)
    assert (receipt.today_moves, receipt.today_minutes) == (0, 0)
    assert receipt.best is None
    assert all(cell.moves == 0 and cell.minutes == 0 for cell in receipt.days)
    assert receipt.days[-1].iso == "2026-12-03"
    assert receipt.days[0].iso == "2026-11-27"


def test_receipt_keeps_the_seven_day_window(rig: Rig) -> None:
    for days_ago, minutes in [(8, 60), (7, 60), (6, 10), (1, 20), (0, 30)]:
        rig.store.add_move(
            item_id=None,
            kind="task",
            title=f"move {days_ago}d ago",
            minutes=minutes,
            at=NOW - timedelta(days=days_ago),
        )

    receipt = rig.agenda.receipt(now=NOW)

    assert len(receipt.days) == 7
    assert (receipt.moves, receipt.minutes) == (3, 60)
    assert (receipt.today_moves, receipt.today_minutes) == (1, 30)
    assert sum(cell.moves for cell in receipt.days) == receipt.moves
    assert [cell.iso for cell in receipt.days] == [
        (NOW.date() - timedelta(days=offset)).isoformat() for offset in range(6, -1, -1)
    ]
    assert receipt.best is not None
    assert receipt.best.iso == "2026-12-03"


def test_log_writes_a_move_outside_the_agenda(rig: Rig) -> None:
    move_id = rig.agenda.log("wrote the parser", 25, now=NOW)

    moves = moves_today(rig)
    assert [move.id for move in moves] == [move_id]
    assert moves[0].item_id is None
    assert moves[0].title == "wrote the parser"
    assert moves[0].minutes == 25
    assert rig.agenda.receipt(now=NOW).today_minutes == 25


# ---------------------------------------------------------------------------
# health
# ---------------------------------------------------------------------------


def test_missing_sources_do_not_raise(tmp_path: Path) -> None:
    cfg = Config(
        tasks_path=tmp_path / "nowhere" / "tasks.md",
        progress_path=tmp_path / "nowhere" / "PROGRESS.md",
        inbox_path=tmp_path / "nowhere" / "inbox",
        db_path=tmp_path / "helm.db",
    )
    store = Store(cfg.db_path)

    agenda = Agenda(store, cfg)  # seeding reads both missing files
    view = agenda.view(now=NOW)
    receipt = agenda.receipt(now=NOW)

    assert view.agenda and view.agenda[0].title == "Apply to one job"
    assert view.focus is not None
    assert view.weather == "—"
    assert view.weather_detail == "run helm weather"
    assert receipt.moves == 0


def test_agenda_works_on_an_in_memory_store() -> None:
    cfg = Config(tasks_path=MISSING_TASKS, progress_path=MISSING_PROGRESS)
    store = Store(Path(":memory:"))
    agenda = Agenda(store, cfg)

    item = agenda.add("buy milk 15m", now=NOW)

    assert item is not None
    stored = agenda.get(item.id)
    assert stored is not None
    assert stored.minutes == 15
    assert agenda.view(now=NOW).open_rows
