"""P0.5: the caret is an editor bar, set once and restored on every exit.

The sequence is best effort: a terminal that ignores DECSCUSR loses nothing and
the painted ``▌`` cell is still the caret. What this file holds still is the
wiring — one write on mount, no blink timer behind it, and a restore on the
normal quit, on unmount and on the signal path.
"""

from __future__ import annotations

import asyncio
import signal
from pathlib import Path

import pytest

from helm.noteapp import CARET_RESTORE, CARET_SHAPE, CURSOR_HIDE, CURSOR_SHOW, NoteApp
from helm.notebuf import Pos

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


class RecordingDriver:
    """The two driver calls the caret code is allowed to make, recorded."""

    def __init__(self) -> None:
        self.writes: list[str] = []
        self.stopped = 0

    def write(self, data: str) -> None:
        self.writes.append(data)

    def stop_application_mode(self) -> None:
        self.stopped += 1


class BareDriver:
    """A driver with no ``write`` and no ``stop_application_mode`` at all."""


def record(app: NoteApp) -> list[str]:
    """Replace the one terminal seam with a list; the app calls it as a method."""
    writes: list[str] = []
    app._write_terminal = lambda data: writes.append(data) or True  # type: ignore[method-assign]
    return writes


# ---------------------------------------------------------------------------
# the two sequences, through a driver
# ---------------------------------------------------------------------------


def test_a_recording_driver_receives_the_set_and_the_restore(tmp_path: Path) -> None:
    app = NoteApp(tmp_path / "helm.md")
    driver = RecordingDriver()
    app._driver = driver

    app._set_caret_shape()
    assert driver.writes == [CARET_SHAPE]
    assert CARET_SHAPE == "\x1b[5 q"

    app._restore_terminal()
    assert driver.writes == [CARET_SHAPE, CARET_RESTORE]
    assert CARET_RESTORE == "\x1b[0 q"
    assert driver.stopped == 1


def test_a_driver_without_write_does_not_raise(tmp_path: Path) -> None:
    app = NoteApp(tmp_path / "helm.md")
    app._driver = BareDriver()
    app._set_caret_shape()
    app._restore_terminal()


def test_no_driver_at_all_does_not_raise(tmp_path: Path) -> None:
    app = NoteApp(tmp_path / "helm.md")
    app._driver = None
    app._set_caret_shape()
    app._restore_terminal()


def test_a_writer_that_raises_is_swallowed(tmp_path: Path) -> None:
    app = NoteApp(tmp_path / "helm.md")

    class Broken:
        def write(self, data: str) -> None:
            raise OSError("the terminal went away")

    app._driver = Broken()
    assert app._write_terminal(CARET_SHAPE) is False
    app._set_caret_shape()
    app._restore_caret_shape()


# ---------------------------------------------------------------------------
# the wiring: mount sets, every exit path restores, and nothing blinks
# ---------------------------------------------------------------------------


async def test_the_set_lands_on_mount_and_the_restore_on_unmount(tmp_path: Path) -> None:
    app = NoteApp(tmp_path / "helm.md")
    writes = record(app)
    async with app.run_test(size=(60, 18)) as pilot:
        await pilot.pause()
        # The bar's shape, then the bar itself: the driver starts with the
        # terminal caret hidden, so a DECSCUSR shape alone would draw nothing.
        assert writes == [CARET_SHAPE, CURSOR_SHOW]
        # No blink timer, no animation: a few event-loop turns later the
        # sequence was asked for exactly once.
        await asyncio.sleep(0.25)
        assert writes == [CARET_SHAPE, CURSOR_SHOW]
        assert not hasattr(app, "_caret_timer")

    assert writes == [CARET_SHAPE, CURSOR_SHOW, CARET_RESTORE]


async def test_the_bar_sits_on_the_frame_caret_not_the_line_start(tmp_path: Path) -> None:
    """A caret in the middle of a line is visible there, not only at the gutter."""
    app = NoteApp(tmp_path / "helm.md")
    record(app)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        app.buffer.lines[:] = ["hello there"]
        app.buffer.goto(Pos(0, 5))
        app._paint()
        await pilot.pause()
        assert app.frame is not None and app.frame.caret is not None
        row, column = app.frame.caret
        assert (app.cursor_position.y, app.cursor_position.x) == (row, column)
        assert column > 2 + 2  # past the outer pad and the two-cell gutter


async def test_the_bar_hides_while_no_note_caret_owns_the_screen(tmp_path: Path) -> None:
    app = NoteApp(tmp_path / "helm.md")
    writes = record(app)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        assert writes[-1] == CURSOR_SHOW

        await pilot.press("ctrl+/")  # the keys card replaces the note
        await pilot.pause()
        assert writes[-1] == CURSOR_HIDE

        await pilot.press("escape")  # any key closes the card
        await pilot.pause()
        assert writes[-1] == CURSOR_SHOW

        await pilot.press("ctrl+f")  # the search band owns the keys
        await pilot.pause()
        assert writes[-1] == CURSOR_HIDE

        await pilot.press("escape")
        await pilot.pause()
        assert writes[-1] == CURSOR_SHOW


async def test_the_bar_stays_hidden_on_a_read_only_note(tmp_path: Path) -> None:
    path = tmp_path / "helm.md"
    path.mkdir()  # a directory is not a note
    app = NoteApp(path)
    writes = record(app)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        assert app.read_only
        assert CURSOR_SHOW not in writes
        assert CURSOR_HIDE not in writes  # the driver never showed it


async def test_ctrl_q_restores_the_caret_on_the_normal_quit(tmp_path: Path) -> None:
    app = NoteApp(tmp_path / "helm.md")
    writes = record(app)
    async with app.run_test(size=(60, 18)) as pilot:
        await pilot.pause()
        await pilot.press("ctrl+q")
        await pilot.pause()

    assert app.return_code == 0
    assert writes.count(CARET_SHAPE) == 1
    assert writes.count(CARET_RESTORE) >= 1


async def test_a_signal_exit_restores_the_caret(tmp_path: Path) -> None:
    app = NoteApp(tmp_path / "helm.md")
    writes = record(app)
    async with app.run_test(size=(60, 18)) as pilot:
        await pilot.pause()
        app._on_signal(signal.SIGTERM, None)
        await pilot.pause()

    assert app.return_code == 0
    assert writes.count(CARET_RESTORE) >= 1
