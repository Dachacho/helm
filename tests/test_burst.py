"""A burst of typing paints the latest state, not a queue of old frames.

Two checks, one deterministic and one real:

* 400 keys handled in one turn coalesce into one paint, and that paint is the
  final buffer — the caret row cannot be behind a backlog.
* a real pty receives 400 lines at 2 ms per line and shows the newest line
  within 100 ms of the last keystroke, then the file is exact 400/400 with its
  order and its emoji intact.

The pty check is the grinder's repro from ``docs/v04/review/08``. It reads the
master while writing, because an undrained pty is a deadlock, not a test.
"""

from __future__ import annotations

import asyncio
import fcntl
import os
import pty
import select
import struct
import subprocess
import sys
import termios
import time
import unicodedata
from pathlib import Path

import pytest
from textual import events

from helm.noteapp import NoteApp

pytestmark = pytest.mark.anyio

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
BURST_LINES = 400
#: The grinder's cadence, per line rather than per character. A whole line in
#: one write is a harsher queue than one character every 2 ms.
LINE_DELAY = 0.002
#: The budget from the change plan: the caret line arrives within 100 ms.
PAINT_BUDGET = 0.1
EMOJI_LINE = 100


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def burst_line(index: int) -> str:
    """The 400 lines, deterministic, with one café/emoji line in the middle."""
    if index == EMOJI_LINE:
        return f"café ☕ {index:03d}"
    return f"line {index:03d}"


# ---------------------------------------------------------------------------
# deterministic: one turn, one frame
# ---------------------------------------------------------------------------


async def test_four_hundred_keys_in_one_turn_are_one_paint(tmp_path: Path) -> None:
    app = NoteApp(tmp_path / "helm.md")
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        before = app.paints

        # The whole burst lands before the loop gets a turn, which is exactly
        # what a queued pty burst looks like from inside the app.
        for _ in range(400):
            app.on_key(events.Key("x", "x"))

        assert app.buffer.lines[1] == "x" * 400
        assert app.paints == before, "a frame was painted in the middle of the burst"
        assert app._paint_pending

        await asyncio.sleep(0)

        assert app.paints == before + 1, f"{app.paints - before} frames for one burst"
        assert app.painted().count("x") >= 60, "the caret row is not on screen"


# ---------------------------------------------------------------------------
# the grinder's repro, in a real pty
# ---------------------------------------------------------------------------


class Pty:
    """One helm process on a pty master, read without ever blocking on it."""

    def __init__(self, note: Path, width: int = 60, height: int = 18) -> None:
        self.note = note
        self.master, slave = pty.openpty()
        self.raw = bytearray()
        env = dict(os.environ)
        env["PYTHONPATH"] = str(SRC)
        env["HELM_NOTE"] = str(note)
        env["TERM"] = "xterm-256color"
        self.process = subprocess.Popen(
            [sys.executable, "-m", "helm"],
            cwd=str(ROOT),
            env=env,
            stdin=slave,
            stdout=slave,
            stderr=slave,
            start_new_session=True,
            close_fds=True,
        )
        os.close(slave)
        self.set_size(width, height)
        os.set_blocking(self.master, False)

    def set_size(self, width: int, height: int) -> None:
        packed = struct.pack("HHHH", height, width, 0, 0)
        fcntl.ioctl(self.master, termios.TIOCSWINSZ, packed)

    def pump(self) -> bytes:
        """Read everything the terminal has right now; never waits."""
        chunks: list[bytes] = []
        while True:
            try:
                data = os.read(self.master, 65536)
            except (BlockingIOError, OSError):
                break
            if not data:
                break
            chunks.append(data)
            self.raw.extend(data)
        return b"".join(chunks)

    def send(self, data: bytes) -> None:
        view = memoryview(data)
        while view:
            try:
                written = os.write(self.master, view)
            except BlockingIOError:
                select.select([], [self.master], [], 0.05)
                continue
            view = view[written:]

    def close(self) -> int:
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline:
            self.pump()
            if self.process.poll() is not None:
                break
            time.sleep(0.02)
        if self.process.poll() is None:
            self.process.kill()
        self.pump()
        os.close(self.master)
        return int(self.process.wait())


@pytest.mark.skipif(sys.platform == "win32", reason="a pty is not a Windows thing")
def test_a_four_hundred_line_burst_lands_without_parking_the_viewport(
    tmp_path: Path,
) -> None:
    note = tmp_path / "helm.md"
    session = Pty(note)
    try:
        # The first frame, then the burst. Each line is written and the master
        # is drained immediately so the app's frames never fill the pty.
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            session.pump()
            time.sleep(0.02)
        for index in range(BURST_LINES):
            session.send(burst_line(index).encode("utf-8") + b"\r")
            session.pump()
            time.sleep(LINE_DELAY)

        # The last keystroke has landed. What the terminal receives in the next
        # 100 ms must already contain the newest line, fully spelled.
        window = bytearray()
        deadline = time.monotonic() + PAINT_BUDGET
        while time.monotonic() < deadline:
            window.extend(session.pump())
            time.sleep(0.002)
        newer = burst_line(BURST_LINES - 1).encode("utf-8")
        assert newer in bytes(window), (
            "the newest line was not painted within 100 ms of the last keystroke"
        )

        session.send(b"\x11")  # ctrl-q
        status = session.close()
    finally:
        if session.process.poll() is None:
            session.process.kill()
            session.close()

    assert status == 0, f"helm exited {status}"
    lines = note.read_text(encoding="utf-8").splitlines()
    assert lines[0].startswith("## "), lines[:2]
    assert lines[1] == "", "the capture line under today's marker did not survive"
    typed = [line for line in lines if line.strip()]
    assert len(typed) == BURST_LINES + 1, f"{len(typed)} lines on disk"
    # Newest first: the last line typed sits at the top of today.
    for offset, expected in enumerate(reversed(range(BURST_LINES))):
        assert lines[2 + offset] == burst_line(expected), lines[2 + offset]
    assert unicodedata.normalize("NFC", burst_line(EMOJI_LINE)) in lines
    assert "☕" in "\n".join(lines) and "café" in "\n".join(lines)
