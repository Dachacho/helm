"""Keyboard-driven tests for `HelmApp`, run through Textual's test pilot.

Rules kept here:

* No network. Weather is served from the store cache and `fetch_weather` is patched out.
* A fresh `Store` per app, because `HelmApp.on_unmount` closes it.
* Every app is built from a real `build_state`, never from `fake_state`.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from datetime import date, datetime
from pathlib import Path

import pytest
from rich.cells import cell_len
from rich.text import Text
from textual.containers import Horizontal
from textual.pilot import Pilot
from textual.widgets import Input, Static

import helm.app as app_module
from helm.app import HelmApp
from helm.config import Config
from helm.flow import build_state
from helm.store import Store

PROGRESS = "| [ ] | 0.2 | Matmul |\n| [ ] | 0.3 | Softmax |\n"
WEATHER_CURRENT = "3° overcast"
WEATHER_DETAIL = "no rain today"

# Every test here is async: Textual's pilot drives the app inside a live event loop.
pytestmark = pytest.mark.anyio


# ---------------------------------------------------------------------------
# fixtures and helpers
# ---------------------------------------------------------------------------


@pytest.fixture
def anyio_backend() -> str:
    """Pin the backend: `App.run_test` needs asyncio."""
    return "asyncio"


@pytest.fixture(autouse=True)
def offline(monkeypatch: pytest.MonkeyPatch) -> None:
    """Never touch Open-Meteo from a test."""

    def fake_fetch_weather(_cfg: Config) -> tuple[str, str]:
        return "—", "weather unavailable"

    monkeypatch.setattr(app_module, "fetch_weather", fake_fetch_weather)


def make_cfg(tmp_path: Path) -> Config:
    return Config(
        tasks_path=tmp_path / "tasks.md",
        progress_path=tmp_path / "PROGRESS.md",
        inbox_path=tmp_path / "inbox",
        db_path=tmp_path / "helm.db",
    )


def build_app(
    cfg: Config,
    *,
    done: tuple[str, ...] = (),
    prepare: Callable[[Store], None] | None = None,
) -> HelmApp:
    """Wire a fresh store, a real State, and the app, the way `helm` does."""
    store = Store(cfg.db_path)
    # A fresh cache entry keeps `_maybe_fetch_weather` from spawning a worker.
    store.cache_set("weather.current", WEATHER_CURRENT)
    store.cache_set("weather.detail", WEATHER_DETAIL)
    for key in done:
        store.mark_done(date.today(), key)
    if prepare is not None:
        prepare(store)
    return HelmApp(state=build_state(cfg, store), cfg=cfg, store=store, welcome=False)


async def type_text(pilot: Pilot[None], text: str) -> None:
    for char in text:
        await pilot.press("space" if char == " " else char)
    await pilot.pause()


def painted(app: HelmApp) -> Text:
    art = app.query_one("#screen", Static).content
    assert isinstance(art, Text)
    return art


def assert_paint_fits(app: HelmApp, width: int, height: int) -> None:
    lines = painted(app).plain.split("\n")
    assert len(lines) <= height, f"{len(lines)} lines painted into {height}"
    over = [line for line in lines if cell_len(line) > width]
    assert not over, f"{len(over)} line(s) wider than {width}: {over[0]!r}"


def prompt_row(app: HelmApp) -> Horizontal:
    return app.query_one("#prompt-row", Horizontal)


def prompt_input(app: HelmApp) -> Input:
    return app.query_one("#prompt-input", Input)


# ---------------------------------------------------------------------------
# 1. mount
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("width", "height"), [(80, 24), (120, 40)])
async def test_mounts_and_paints_real_state(tmp_path: Path, width: int, height: int) -> None:
    cfg = make_cfg(tmp_path)
    cfg.tasks_path.write_text("- [ ] first\n")
    cfg.progress_path.write_text(PROGRESS)
    app = build_app(cfg)

    async with app.run_test(size=(width, height)) as pilot:
        await pilot.pause()

        assert app.state.now.date() == date.today()
        assert app.state.do_now is not None and app.state.do_now.kind == "job"
        assert app.state.open_tasks == 1
        assert app.state.momentum.lessons_total == 2
        assert app.prompt_kind is None
        assert app.return_code is None
        assert_paint_fits(app, width, height)


# ---------------------------------------------------------------------------
# 2. `a` adds a task
# ---------------------------------------------------------------------------


async def test_add_task_writes_file_and_flashes(tmp_path: Path) -> None:
    cfg = make_cfg(tmp_path)
    app = build_app(cfg)

    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.press("a")
        await pilot.pause()

        assert app.prompt_kind == "task"
        assert prompt_row(app).display is True
        assert prompt_input(app).disabled is False
        assert app.focused is prompt_input(app)

        await type_text(pilot, "write tests")
        assert prompt_input(app).value == "write tests"

        await pilot.press("enter")
        await pilot.pause()

        assert cfg.tasks_path.read_text() == "- [ ] write tests\n"
        assert app.state.open_tasks == 1
        assert app.prompt_kind is None
        assert prompt_row(app).display is False
        assert prompt_input(app).disabled is True
        assert app.flash is not None and app.flash.startswith("✓")


# ---------------------------------------------------------------------------
# 3. escape cancels the prompt
# ---------------------------------------------------------------------------


async def test_escape_cancels_task_prompt(tmp_path: Path) -> None:
    cfg = make_cfg(tmp_path)
    app = build_app(cfg)

    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.press("a")
        await pilot.pause()
        await type_text(pilot, "discard me")

        await pilot.press("escape")
        await pilot.pause()

        assert app.prompt_kind is None
        assert prompt_row(app).display is False
        assert not cfg.tasks_path.exists()
        assert app.flash is None


# ---------------------------------------------------------------------------
# 4. `n` writes a note
# ---------------------------------------------------------------------------


async def test_note_prompt_writes_inbox_file(tmp_path: Path) -> None:
    cfg = make_cfg(tmp_path)
    app = build_app(cfg)

    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.press("n")
        await pilot.pause()

        assert app.prompt_kind == "note"
        assert app.focused is prompt_input(app)

        await type_text(pilot, "call back later")
        await pilot.press("enter")
        await pilot.pause()

        notes = sorted(cfg.inbox_path.glob("*.md"))
        assert len(notes) == 1
        assert notes[0].read_text() == "call back later\n"
        assert app.prompt_kind is None
        assert app.state.inbox_count == 1
        assert app.flash is not None and app.flash.startswith("✓")


# ---------------------------------------------------------------------------
# 5. empty submit writes nothing
# ---------------------------------------------------------------------------


async def test_empty_submit_writes_nothing_and_closes(tmp_path: Path) -> None:
    cfg = make_cfg(tmp_path)
    app = build_app(cfg)

    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.press("a")
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()

        assert app.prompt_kind is None
        assert prompt_row(app).display is False
        assert not cfg.tasks_path.exists()
        assert app.flash is None


# ---------------------------------------------------------------------------
# 6. the input owns `q`, not the app
# ---------------------------------------------------------------------------


async def test_q_inside_prompt_does_not_quit(tmp_path: Path) -> None:
    cfg = make_cfg(tmp_path)
    app = build_app(cfg)

    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.press("a")
        await pilot.pause()
        await pilot.press("q")
        await pilot.pause()

        assert app.return_code is None
        assert app.prompt_kind == "task"
        assert prompt_input(app).value == "q"

        await pilot.press("enter")
        await pilot.pause()

        assert cfg.tasks_path.read_text() == "- [ ] q\n"


# ---------------------------------------------------------------------------
# 7. `d` completes the daily job nudge
# ---------------------------------------------------------------------------


async def test_d_done_marks_job(tmp_path: Path) -> None:
    cfg = make_cfg(tmp_path)
    app = build_app(cfg)

    async with app.run_test(size=(80, 24)) as pilot:
        assert app.state.do_now is not None and app.state.do_now.kind == "job"

        await pilot.press("d")
        await pilot.pause()

        assert app.store is not None
        assert app.store.is_done(date.today(), "job")
        assert app.state.do_now is None or app.state.do_now.kind != "job"
        assert app.flash is not None and app.flash.startswith("✓ done")


# ---------------------------------------------------------------------------
# 8. `d` ticks the first task line
# ---------------------------------------------------------------------------


async def test_d_done_ticks_first_task(tmp_path: Path) -> None:
    cfg = make_cfg(tmp_path)
    cfg.tasks_path.write_text("- [ ] first\n- [ ] second\n")
    app = build_app(cfg, done=("job",))

    async with app.run_test(size=(80, 24)) as pilot:
        assert app.state.do_now is not None and app.state.do_now.kind == "task"
        assert app.state.do_now.title == "first"

        await pilot.press("d")
        await pilot.pause()

        lines = cfg.tasks_path.read_text().splitlines()
        assert lines[0] == "- [x] first"
        assert lines[1] == "- [ ] second"
        assert app.state.do_now is not None and app.state.do_now.title == "second"
        assert app.flash is not None and app.flash.startswith("✓ done")


# ---------------------------------------------------------------------------
# 9. `d` ticks the next lesson
# ---------------------------------------------------------------------------


async def test_d_done_ticks_lesson(tmp_path: Path) -> None:
    cfg = make_cfg(tmp_path)
    cfg.progress_path.write_text(PROGRESS)
    app = build_app(cfg, done=("job",))

    async with app.run_test(size=(80, 24)) as pilot:
        assert app.state.do_now is not None and app.state.do_now.kind == "lesson"
        assert app.state.do_now.id == "lesson:0.2"

        await pilot.press("d")
        await pilot.pause()

        rows = cfg.progress_path.read_text().splitlines()
        assert rows[0] == "| [x] | 0.2 | Matmul |"
        assert rows[1] == "| [ ] | 0.3 | Softmax |"
        assert app.flash is not None and app.flash.startswith("✓ done")


# ---------------------------------------------------------------------------
# 10. `d` with nothing to do
# ---------------------------------------------------------------------------


async def test_d_done_with_no_action_flashes(tmp_path: Path) -> None:
    cfg = make_cfg(tmp_path)
    app = build_app(cfg, done=("job",))

    async with app.run_test(size=(80, 24)) as pilot:
        assert app.state.do_now is None

        await pilot.press("d")
        await pilot.pause()

        assert app.flash is not None and "nothing queued" in app.flash
        assert app.return_code is None


# ---------------------------------------------------------------------------
# 11. help toggle
# ---------------------------------------------------------------------------


async def test_help_toggles_and_q_closes_help(tmp_path: Path) -> None:
    cfg = make_cfg(tmp_path)
    app = build_app(cfg)

    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.press("?")
        await pilot.pause()
        assert app.show_help is True

        await pilot.press("escape")
        await pilot.pause()
        assert app.show_help is False

        await pilot.press("?")
        await pilot.pause()
        assert app.show_help is True

        # `q` in help closes help; it must not quit the app.
        await pilot.press("q")
        await pilot.pause()
        assert app.show_help is False
        assert app.return_code is None

        await pilot.press("q")
        await pilot.pause()
        assert app.return_code == 0


# ---------------------------------------------------------------------------
# 12. `r` refreshes and drops the flash
# ---------------------------------------------------------------------------


async def test_r_refreshes_and_clears_flash(tmp_path: Path) -> None:
    cfg = make_cfg(tmp_path)
    app = build_app(cfg, done=("job",))

    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.press("d")
        await pilot.pause()
        assert app.flash is not None and "nothing queued" in app.flash

        before = app.last_refresh
        await pilot.press("r")
        await pilot.pause()

        assert app.flash is not None and app.flash.startswith("refreshed")
        assert app.last_refresh >= before
        assert app.state.sources["agenda"].ok is True
        assert app.return_code is None


# ---------------------------------------------------------------------------
# 13. resize keeps the screen drawable
# ---------------------------------------------------------------------------


def add_dentist(store: Store) -> None:
    now = datetime.now().replace(minute=0, second=0, microsecond=0)
    store.add_event("Dentist", now.replace(hour=14), 60)


async def test_resize_keeps_app_alive_and_paint_fits(tmp_path: Path) -> None:
    cfg = make_cfg(tmp_path)
    cfg.tasks_path.write_text("- [ ] first\n- [ ] second\n")
    cfg.progress_path.write_text(PROGRESS)
    app = build_app(cfg, prepare=add_dentist)

    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        assert_paint_fits(app, 80, 24)

        for width, height in ((120, 40), (60, 20), (50, 16), (120, 40)):
            await pilot.resize_terminal(width, height)
            await pilot.pause()
            assert app.return_code is None
            assert_paint_fits(app, width, height)

        # The screen still answers keys after all that resizing.
        await pilot.press("?")
        await pilot.pause()
        assert app.show_help is True
        assert_paint_fits(app, 120, 40)


# ---------------------------------------------------------------------------
# 14. clean exit
# ---------------------------------------------------------------------------


async def test_q_exits_cleanly_and_closes_store(tmp_path: Path) -> None:
    cfg = make_cfg(tmp_path)
    app = build_app(cfg)
    store = app.store
    assert store is not None

    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await pilot.press("q")

    assert app.return_code == 0
    # `on_unmount` closed the connection; a closed sqlite handle raises.
    with pytest.raises(sqlite3.ProgrammingError):
        store.conn.execute("SELECT 1")


# ---------------------------------------------------------------------------
# 15. first run
# ---------------------------------------------------------------------------


async def test_first_run_shows_welcome_and_any_key_starts(tmp_path: Path) -> None:
    cfg = make_cfg(tmp_path)
    store = Store(cfg.db_path)
    store.cache_set("weather.current", WEATHER_CURRENT)
    store.cache_set("weather.detail", WEATHER_DETAIL)
    app = HelmApp(state=build_state(cfg, store), cfg=cfg, store=store)

    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        assert app.show_welcome is True

        await pilot.press("x")
        await pilot.pause()
        assert app.show_welcome is False
        assert store.cache_get("seen_welcome") == "1"

        # A second launch with the same store goes straight to the cockpit.
        second = HelmApp(state=build_state(cfg, store), cfg=cfg, store=store)
        assert second.show_welcome is False


# ---------------------------------------------------------------------------
# 16. undo
# ---------------------------------------------------------------------------


async def test_u_undoes_the_job_nudge(tmp_path: Path) -> None:
    cfg = make_cfg(tmp_path)
    app = build_app(cfg)

    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await pilot.press("d")
        await pilot.pause()
        assert app.store is not None
        assert app.store.is_done(date.today(), "job")

        await pilot.press("u")
        await pilot.pause()
        assert not app.store.is_done(date.today(), "job")
        assert app.state.do_now is not None and app.state.do_now.kind == "job"


async def test_u_undoes_a_task(tmp_path: Path) -> None:
    cfg = make_cfg(tmp_path)
    cfg.tasks_path.write_text("- [ ] first\n- [ ] second\n")
    app = build_app(cfg, done=("job",))

    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await pilot.press("d")
        await pilot.pause()
        assert "- [x] first" in cfg.tasks_path.read_text()

        await pilot.press("u")
        await pilot.pause()
        assert "- [ ] first" in cfg.tasks_path.read_text()
        assert app.state.do_now is not None and app.state.do_now.title == "first"


async def test_u_undoes_a_lesson(tmp_path: Path) -> None:
    cfg = make_cfg(tmp_path)
    cfg.progress_path.write_text("| [ ] | 0.2 | Matmul |\n| [ ] | 0.3 | Softmax |\n")
    # Job already done, no tasks, no events: the lesson is NOW.
    app = build_app(cfg, done=("job",))
    assert app.state.do_now is not None and app.state.do_now.kind == "lesson"

    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await pilot.press("d")
        await pilot.pause()
        assert "| [x] | 0.2 |" in cfg.progress_path.read_text()

        await pilot.press("u")
        await pilot.pause()
        assert "| [ ] | 0.2 |" in cfg.progress_path.read_text()


async def test_u_with_nothing_to_undo_is_quiet(tmp_path: Path) -> None:
    cfg = make_cfg(tmp_path)
    app = build_app(cfg)

    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await pilot.press("u")
        await pilot.pause()
        assert app.flash == "nothing to undo"


async def test_rapid_d_presses_cannot_clear_the_queue(tmp_path: Path) -> None:
    """A held `d` is the failure mode that wiped a real queue; it must stop at one."""
    cfg = make_cfg(tmp_path)
    cfg.tasks_path.write_text("- [ ] first\n- [ ] second\n- [ ] third\n")
    app = build_app(cfg, done=("job",))

    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await pilot.press("d", "d", "d", "d")
        await pilot.pause()

        text = cfg.tasks_path.read_text()
        assert text.count("- [x]") == 1
        assert len(app.undo_stack) == 1
