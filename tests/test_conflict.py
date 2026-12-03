"""The save conflict is a choice, never a loss.

Two writers, one file. The app must not quit over a buffer it could not write,
must not overwrite the other writer without an explicit key, and must never
replace the note with an empty buffer. The signal path has the same duty: a
refused save restores the terminal, says one line on stderr and exits 1.

The outside writers here are honest: a plain ``write_text`` with a new line and
the real ``helm add`` subprocess. Both change the file the way a second window
does, after this app loaded it.
"""

from __future__ import annotations

import asyncio
import os
import signal
import subprocess
import sys
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import pytest
from textual.pilot import Pilot

from helm.note import today_marker
from helm.noteapp import CONFLICT_MESSAGE, NoteApp

pytestmark = pytest.mark.anyio

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def today_note(tmp_path: Path, *body: str) -> Path:
    path = tmp_path / "helm.md"
    path.write_text("\n".join([today_marker(datetime.now()), "", *body]) + "\n", encoding="utf-8")
    return path


async def type_text(pilot: Pilot[None], text: str) -> None:
    for char in text:
        await pilot.press("space" if char == " " else char)
    await pilot.pause()


async def until[T](check: Callable[[], T], message: str, timeout: float = 2.0) -> T:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while loop.time() < deadline:
        value = check()
        if value:
            return value
        await asyncio.sleep(0.01)
    raise AssertionError(message)


def external_write(path: Path, *lines: str) -> str:
    """A second writer's whole note, returned as the exact bytes it left."""
    text = "\n".join([today_marker(datetime.now()), "", *lines]) + "\n"
    path.write_text(text, encoding="utf-8")
    return text


def screen(app: NoteApp) -> str:
    return app.painted()


async def conflict_open(pilot: Pilot[None], app: NoteApp) -> None:
    await type_text(pilot, "from window B")
    await pilot.press("ctrl+s")
    await until(lambda: app.conflict, "the save conflict never opened")


# ---------------------------------------------------------------------------
# an outside write becomes a question
# ---------------------------------------------------------------------------


async def test_an_outside_write_turns_the_save_into_a_prompt(tmp_path: Path) -> None:
    path = today_note(tmp_path, "- [ ] one")
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        theirs = external_write(path, "- [ ] from the other window")

        await conflict_open(pilot, app)

        assert app.buffer.lines[-1] == "from window B"
        assert app.dirty
        assert CONFLICT_MESSAGE in screen(app)
        assert path.read_text(encoding="utf-8") == theirs, "the conflict wrote the file"
        # Autosave is off until the question is answered.
        await asyncio.sleep(1.2)
        assert app.dirty
        assert path.read_text(encoding="utf-8") == theirs


async def test_ctrl_o_writes_exactly_this_buffer_over_theirs(tmp_path: Path) -> None:
    path = today_note(tmp_path, "- [ ] one")
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        external_write(path, "- [ ] from the other window")
        await conflict_open(pilot, app)

        await pilot.press("ctrl+o")
        await until(lambda: not app.conflict, "ctrl-o never resolved the conflict")
        await until(lambda: not app.dirty, "ctrl-o never saved")

        assert path.read_text(encoding="utf-8").splitlines() == app.buffer.lines
        assert "- [ ] from the other window" not in path.read_text(encoding="utf-8")
        assert "saved over the file on disk" in screen(app)


async def test_escape_keeps_editing_and_quit_still_refuses(tmp_path: Path) -> None:
    path = today_note(tmp_path, "- [ ] one")
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        theirs = external_write(path, "- [ ] from the other window")
        await conflict_open(pilot, app)

        await pilot.press("escape")
        await pilot.pause()
        assert app.message is None
        assert app.conflict
        assert "changed on disk" not in screen(app)

        # Still editable, still not autosaved, still not quittable.
        await type_text(pilot, " and on")
        await asyncio.sleep(1.2)
        assert app.buffer.lines[-1] == "from window B and on"
        assert app.dirty
        assert path.read_text(encoding="utf-8") == theirs

        await pilot.press("ctrl+q")
        await pilot.pause()
        assert app.return_code is None, "ctrl-q exited over an unwritten line"
        assert CONFLICT_MESSAGE in screen(app)
        assert app.buffer.lines[-1] == "from window B and on"


async def test_ctrl_s_asks_again_after_escape(tmp_path: Path) -> None:
    path = today_note(tmp_path, "- [ ] one")
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        external_write(path, "- [ ] from the other window")
        await conflict_open(pilot, app)

        await pilot.press("escape")
        await pilot.pause()
        assert app.message is None

        await pilot.press("ctrl+s")
        await pilot.pause()
        assert app.conflict
        assert CONFLICT_MESSAGE in screen(app)


async def test_ctrl_l_in_the_conflict_takes_theirs(tmp_path: Path) -> None:
    path = today_note(tmp_path, "- [ ] one")
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        theirs = external_write(path, "- [ ] from the other window")
        await conflict_open(pilot, app)

        await pilot.press("ctrl+l")
        await until(lambda: not app.conflict, "ctrl-l never cleared the conflict")
        await until(
            lambda: "- [ ] from the other window" in app.buffer.lines,
            "ctrl-l never loaded their file",
        )
        assert not app.dirty
        assert path.read_text(encoding="utf-8") == theirs
        assert "reloaded from disk" in screen(app)


async def test_helm_add_while_typing_is_not_lost_by_quit(tmp_path: Path) -> None:
    path = today_note(tmp_path, "- [ ] one")
    app = NoteApp(path)
    env = dict(os.environ)
    env["PYTHONPATH"] = str(SRC)
    env["HELM_NOTE"] = str(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        added = await asyncio.to_thread(
            subprocess.run,
            [sys.executable, "-m", "helm", "add", "external line fri 10:00"],
            cwd=str(ROOT),
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        assert added.returncode == 0, added.stderr
        assert "external line fri 10:00" in path.read_text(encoding="utf-8")

        await type_text(pilot, "typing continues after add")
        await pilot.press("ctrl+q")
        await pilot.pause()

        # The quit was refused: both lines survive, one in the file, one in the
        # buffer, and the prompt is on screen.
        assert app.return_code is None
        assert "external line fri 10:00" in path.read_text(encoding="utf-8")
        assert app.buffer.lines[-1] == "typing continues after add"
        assert CONFLICT_MESSAGE in screen(app)

        await pilot.press("ctrl+o")
        await until(lambda: not app.dirty, "ctrl-o never wrote the kept line")
        # ctrl-o is exactly that: this buffer, over theirs, once. The outside
        # line is not merged and not silently kept in a second file.
        assert path.read_text(encoding="utf-8").splitlines() == app.buffer.lines
        assert "external line fri 10:00" not in path.read_text(encoding="utf-8")


async def test_the_prompt_at_sixty_columns_says_every_key(tmp_path: Path) -> None:
    path = today_note(tmp_path, "- [ ] one")
    app = NoteApp(path)
    async with app.run_test(size=(60, 18)) as pilot:
        await pilot.pause()
        external_write(path, "- [ ] from the other window")
        await conflict_open(pilot, app)

        painted = screen(app)
        for word in ("changed on disk", "ctrl-l reloads", "ctrl-o overwrites", "esc keeps editing"):
            assert word in painted, painted


# ---------------------------------------------------------------------------
# the signal path: restore, say it, exit 1
# ---------------------------------------------------------------------------


async def test_a_signal_after_a_conflict_exits_one_and_says_why(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    path = today_note(tmp_path, "- [ ] one")
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        external_write(path, "- [ ] from the other window")
        await conflict_open(pilot, app)

        app._on_signal(signal.SIGTERM, None)
        await pilot.pause()

    assert app.return_code == 1
    assert "helm: not saved — file changed on disk" in capfd.readouterr().err
    assert "from window B" not in path.read_text(encoding="utf-8")
