"""Autosave: a trailing debounce is not enough when typing never pauses.

The note may not sit dirty for more than a second. These tests pin the constants,
the dirty clock, the forced tick, and the real thing: keeping a key down and
finding the text on disk without ever stopping.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from pathlib import Path

import pytest
from textual.pilot import Pilot

from helm import noteapp as noteapp_mod
from helm.noteapp import NoteApp

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


async def type_text(pilot: Pilot[None], text: str) -> None:
    for char in text:
        await pilot.press("space" if char == " " else char)
    await pilot.pause()


async def until[T](check: Callable[[], T], message: str, timeout: float = 3.0) -> T:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while loop.time() < deadline:
        value = check()
        if value:
            return value
        await asyncio.sleep(0.01)
    raise AssertionError(message)


def text_of(path: Path) -> str:
    return path.read_text(encoding="utf-8") if path.exists() else ""


# ---------------------------------------------------------------------------
# the constants and the dirty clock
# ---------------------------------------------------------------------------


def test_autosave_constants_match_the_contract() -> None:
    assert noteapp_mod.AUTOSAVE_SECONDS == 0.4
    assert noteapp_mod.AUTOSAVE_MAX == 1.0
    assert noteapp_mod.AUTOSAVE_TICK < noteapp_mod.AUTOSAVE_MAX


async def test_dirty_since_is_set_once_and_reset_after_a_save(tmp_path: Path) -> None:
    path = tmp_path / "helm.md"
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        assert app._dirty_since is None

        await type_text(pilot, "x")
        assert app.dirty
        since = app._dirty_since
        assert since is not None

        # More typing does not restart the maximum-interval clock.
        await type_text(pilot, "y")
        assert app._dirty_since == since

        await pilot.press("ctrl+s")
        await until(lambda: not app.dirty, "ctrl-s never finished")
        assert app._dirty_since is None

        await type_text(pilot, "z")
        assert app._dirty_since is not None
        assert app._dirty_since >= since


# ---------------------------------------------------------------------------
# the forced flush
# ---------------------------------------------------------------------------


async def test_the_tick_flushes_a_dirty_note_past_the_max_interval(tmp_path: Path) -> None:
    path = tmp_path / "helm.md"
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await type_text(pilot, "waiting behind the debounce")
        assert app.dirty

        # The idle debounce is still pending; only the max-interval tick can save.
        app._dirty_since = time.monotonic() - noteapp_mod.AUTOSAVE_MAX - 0.05
        app._autosave_tick()
        await until(
            lambda: "waiting behind the debounce" in text_of(path),
            "the max-interval tick did not save",
        )


async def test_continuous_typing_is_saved_before_the_typing_stops(tmp_path: Path) -> None:
    path = tmp_path / "helm.md"
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        text = "continuous typing never pauses"
        typed = ""
        saved = ""
        started = time.monotonic()
        # Keep a key landing well inside the debounce window until the disk has
        # the line. Without the max interval this loop never sees a save.
        while time.monotonic() - started < 4.0:
            char = text[len(typed) % len(text)]
            await pilot.press("space" if char == " " else char)
            typed += char
            await asyncio.sleep(0.05)
            on_disk = text_of(path)
            if on_disk:
                saved = on_disk.splitlines()[-1]
                break
        assert saved, "continuous typing was never flushed inside the max interval"
        assert typed.startswith(saved), (saved, typed)
        assert len(typed) >= 8, "the loop gave up before any real typing happened"
