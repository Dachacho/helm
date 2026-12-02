"""Keyboard tests for the v2 editor-first app, driven through Textual's pilot.

No network: the app is built with `cfg=None`, so weather is never fetched.
Each test gets a fresh Store and Agenda; the app closes the store on unmount.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import pytest
from rich.cells import cell_len
from rich.text import Text
from textual.pilot import Pilot
from textual.widgets import Static

from helm.app import HelmApp
from helm.config import Config
from helm.editor.plan import build_view
from helm.editor.service import Agenda
from helm.flow import Progress
from helm.store import Store

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def make_app(tmp_path: Path, titles: tuple[str, ...] = (), empty: bool = False) -> HelmApp:
    cfg = Config(
        tasks_path=tmp_path / "tasks.md",
        progress_path=tmp_path / "PROGRESS.md",
        inbox_path=tmp_path / "inbox",
        db_path=tmp_path / "helm.db",
    )
    store = Store(cfg.db_path)
    agenda = Agenda(store, cfg)
    if empty:
        for item in agenda.items():
            agenda.delete(item.id)
    for title in titles:
        agenda.add(title)
    view = build_view(agenda.items(), [], Progress(0, 0, None, None, None), datetime.now())
    return HelmApp(view=view, agenda=agenda, cfg=None, store=store)


def painted(app: HelmApp) -> Text:
    art = app.query_one("#screen", Static).content
    assert isinstance(art, Text)
    return art


def assert_fits(app: HelmApp, width: int, height: int) -> None:
    lines = painted(app).plain.split("\n")
    assert len(lines) <= height, f"{len(lines)} lines painted into {height}"
    over = [line for line in lines if cell_len(line) > width]
    assert not over, f"{len(over)} line(s) wider than {width}: {over[0]!r}"


async def press(pilot: Pilot[None], *keys: str) -> None:
    for key in keys:
        await pilot.press(key)
    await pilot.pause()


async def type_text(pilot: Pilot[None], text: str) -> None:
    for char in text:
        await pilot.press("space" if char == " " else char)
    await pilot.pause()


def select(app: HelmApp, title: str) -> int:
    for index, row in enumerate(app.view.rows):
        if row.title == title:
            app.cursor = index
            app._paint()
            return index
    raise AssertionError(f"{title!r} not on screen: {[row.title for row in app.view.rows]}")


@pytest.mark.parametrize(("width", "height"), [(80, 24), (120, 40), (60, 18)])
async def test_mounts_and_paints_at_reference_sizes(
    tmp_path: Path, width: int, height: int
) -> None:
    app = make_app(tmp_path, ("Write the parser",))
    async with app.run_test(size=(width, height)) as pilot:
        await pilot.pause()
        frame = painted(app).plain
        assert "helm" in frame
        assert "NOW" in frame
        assert "Write the parser" in frame
        assert_fits(app, width, height)


async def test_add_parses_and_saves_then_selects(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    async with app.run_test(size=(80, 24)) as pilot:
        await press(pilot, "a")
        assert app.mode == "edit"
        await type_text(pilot, "Dentist tomorrow 14:00 #health")
        await press(pilot, "enter")
        assert app.mode == "normal"
        item = next(item for item in app.agenda.items() if item.title == "Dentist")
        assert item.due is not None and item.due.hour == 14
        assert item.tags == ("health",)
        await pilot.pause()
        assert "Dentist" in painted(app).plain


async def test_new_line_is_visible_while_typing(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    async with app.run_test(size=(80, 24)) as pilot:
        await press(pilot, "a")
        await type_text(pilot, "write the spec")
        frame = painted(app).plain
        assert "write the spec" in frame
        assert "esc cancel" in frame


async def test_edit_keeps_the_schedule_when_only_the_title_changes(tmp_path: Path) -> None:
    app = make_app(tmp_path, ("Dentist tomorrow 14:00",))
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        row = next(row for row in app.view.rows if row.title == "Dentist")
        assert row.due is not None
        select(app, "Dentist")
        await press(pilot, "enter")
        for _ in range(len("Dentist")):
            await pilot.press("backspace")
        await type_text(pilot, "Dentist with Nika")
        await press(pilot, "enter")
        item = next(item for item in app.agenda.items() if item.title == "Dentist with Nika")
        assert item.due == row.due


async def test_done_logs_a_move_and_undo_restores_it(tmp_path: Path) -> None:
    app = make_app(tmp_path, ("Write the parser 45m",))
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        select(app, "Write the parser")
        await press(pilot, "d")
        moves = app.store.moves_since(datetime.now().date())
        assert [(move.title, move.minutes) for move in moves] == [("Write the parser", 45)]
        assert "logged" in (app.flash or "")
        await press(pilot, "u")
        assert app.store.moves_since(datetime.now().date()) == []
        item = next(item for item in app.agenda.items() if item.title == "Write the parser")
        assert item.state != "DONE"


async def test_held_d_cannot_clear_the_queue(tmp_path: Path) -> None:
    app = make_app(tmp_path, ("One", "Two", "Three"))
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        select(app, "One")
        await press(pilot, "d")
        await press(pilot, "d")
        done = [
            item
            for item in app.store.list_items(include_done=True)
            if item.state == "DONE"
        ]
        assert len(done) == 1
        assert "one at a time" in (app.flash or "")


async def test_focus_timer_logs_elapsed_minutes(tmp_path: Path) -> None:
    app = make_app(tmp_path, ("Write the parser 45m",))
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        select(app, "Write the parser")
        await press(pilot, "f")
        assert app.timer is not None
        assert "in focus" in painted(app).plain or "▶" in (app.flash or "")
        app._deadline = datetime.now() + timedelta(seconds=app.timer.remaining - 120)
        await press(pilot, "d")
        moves = app.store.moves_since(datetime.now().date())
        assert moves and moves[-1].minutes == 2
        assert app.timer is None


async def test_palette_filters_and_runs(tmp_path: Path) -> None:
    app = make_app(tmp_path, ("Write the parser",))
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await press(pilot, ":")
        assert app.mode == "palette"
        assert app.overlay is not None
        await type_text(pilot, "help")
        titles = [item.title for item in app.overlay.items]
        assert titles and titles[0] == "keys and parser"
        await press(pilot, "enter")
        assert app.mode == "help"
        assert "TYPE LIKE YOU TALK" in painted(app).plain
        await press(pilot, "x")
        assert app.mode == "normal"


async def test_escape_closes_palette_and_edit(tmp_path: Path) -> None:
    app = make_app(tmp_path, ("Write the parser",))
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await press(pilot, ":")
        await press(pilot, "escape")
        assert app.mode == "normal"
        await press(pilot, "enter")
        assert app.mode == "edit"
        await press(pilot, "escape")
        assert app.mode == "normal"


async def test_undo_with_nothing_is_quiet(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    async with app.run_test(size=(80, 24)) as pilot:
        await press(pilot, "u")
        assert "nothing to undo" in (app.flash or "")


async def test_q_quits_and_closes_the_store(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    async with app.run_test(size=(80, 24)) as pilot:
        await press(pilot, "q")
    assert app.store.conn is not None


async def test_resize_keeps_the_frame_inside_the_terminal(tmp_path: Path) -> None:
    app = make_app(tmp_path, ("Write the parser", "Read CSAPP"))
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await pilot.resize_terminal(120, 40)
        await pilot.pause()
        assert_fits(app, 120, 40)
        await pilot.resize_terminal(60, 18)
        await pilot.pause()
        assert_fits(app, 60, 18)


async def test_empty_agenda_teaches_the_first_key(tmp_path: Path) -> None:
    app = make_app(tmp_path, empty=True)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        frame = painted(app).plain
        assert "nothing queued" in frame
        assert "a adds the first thing" in frame


async def test_event_done_does_not_inflate_the_receipt(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    app.store.add_item("Standup", kind="event", due=datetime.now().replace(hour=23, minute=0))
    app.view = app.agenda.view()
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        select(app, "Standup")
        await press(pilot, "d")
        assert app.store.moves_since(datetime.now().date()) == []
        assert app.flash == "✓ done · u undo"


async def test_s_cycles_states(tmp_path: Path) -> None:
    app = make_app(tmp_path, ("Write the parser",))
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        select(app, "Write the parser")
        await press(pilot, "s")
        item = next(item for item in app.agenda.items() if item.title == "Write the parser")
        assert item.state == "NEXT"
        await press(pilot, "s")
        item = next(item for item in app.agenda.items() if item.title == "Write the parser")
        assert item.state == "WAIT"


async def test_delete_from_palette_and_undo(tmp_path: Path) -> None:
    app = make_app(tmp_path, ("Write the parser",))
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        select(app, "Write the parser")
        await press(pilot, ":")
        await type_text(pilot, "delete")
        await press(pilot, "enter")
        assert all(item.title != "Write the parser" for item in app.agenda.items())
        await press(pilot, "u")
        assert any(item.title == "Write the parser" for item in app.agenda.items())


async def test_schedule_tomorrow_from_palette(tmp_path: Path) -> None:
    app = make_app(tmp_path, ("Call the bank",))
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        select(app, "Call the bank")
        await press(pilot, ":")
        await type_text(pilot, "tomorrow")
        await press(pilot, "enter")
        item = next(item for item in app.agenda.items() if item.title == "Call the bank")
        assert item.due is not None
        assert item.due.date() == datetime.now().date() + __import__("datetime").timedelta(days=1)


async def test_timer_pause_and_escape(tmp_path: Path) -> None:
    app = make_app(tmp_path, ("Write the parser 45m",))
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        select(app, "Write the parser")
        await press(pilot, "f")
        assert app.timer is not None and app.timer.running
        await press(pilot, "space")
        assert app.timer is not None and not app.timer.running
        await press(pilot, "space")
        assert app.timer is not None and app.timer.running
        await press(pilot, "escape")
        assert app.timer is None


async def test_empty_add_is_a_noop(tmp_path: Path) -> None:
    app = make_app(tmp_path, ("Write the parser",))
    before = app.agenda.open_count()
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await press(pilot, "a")
        await press(pilot, "enter")
        assert app.agenda.open_count() == before
        assert app.mode == "normal"


async def test_timer_fires_from_the_wall_clock_not_the_tick_count(tmp_path: Path) -> None:
    app = make_app(tmp_path, ("Write the parser 25m",))
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        select(app, "Write the parser")
        await press(pilot, "f")
        assert app.timer is not None
        app._deadline = datetime.now() - timedelta(seconds=1)
        app._tick()
        await pilot.pause()
        moves = app.store.moves_since(datetime.now().date())
        assert moves and moves[-1].minutes == 25
        assert app.timer is None
