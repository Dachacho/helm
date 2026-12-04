"""P1.2: copy, cut and paste — one slot, the terminal, and a fallback that waits.

The clipboard must never block a paint: OSC 52 goes out through the driver and
the native helper runs in a worker that no frame awaits. Every assertion here is
about the slot, the exact footer copy, and the payload the terminal receives.
"""

from __future__ import annotations

import asyncio
import base64
import threading
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import pytest
from textual.pilot import Pilot

from helm import noteapp as noteapp_module
from helm.note import today_marker
from helm.noteapp import (
    CLIPBOARD_EMPTY,
    CLIPBOARD_MAX,
    CLIPBOARD_SKIPPED,
    COPIED,
    CUT,
    NoteApp,
)
from helm.notebuf import Pos

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture(autouse=True)
def quiet_native(monkeypatch: pytest.MonkeyPatch) -> None:
    """Never touch the developer's real clipboard from a test."""
    monkeypatch.setattr(noteapp_module, "_native_copy", lambda text: False)


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def seeded(tmp_path: Path, *lines: str) -> Path:
    path = tmp_path / "helm.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def today_note(tmp_path: Path, *body: str) -> Path:
    return seeded(tmp_path, today_marker(datetime.now()), "", *body)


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


def put(app: NoteApp, lines: list[str], cursor: Pos) -> None:
    app.buffer.lines[:] = lines
    app.buffer.goto(cursor)
    app.buffer.clear_selection()


def record(app: NoteApp) -> list[str]:
    """Record what the app asks the terminal to write; return the list."""
    writes: list[str] = []
    app._write_terminal = lambda data: writes.append(data) or True  # type: ignore[method-assign]
    return writes


def osc_payloads(writes: list[str]) -> list[str]:
    return [w for w in writes if w.startswith("\x1b]52;c;")]


def decode(sequence: str) -> str:
    assert sequence.startswith("\x1b]52;c;")
    assert sequence.endswith("\a")
    return base64.b64decode(sequence[len("\x1b]52;c;") : -1]).decode("utf-8")


# ---------------------------------------------------------------------------
# copy: the selection, then the logical line
# ---------------------------------------------------------------------------


async def test_copy_a_selection_puts_it_on_the_slot_and_the_terminal(
    tmp_path: Path,
) -> None:
    app = NoteApp(tmp_path / "helm.md")
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        put(app, [today_marker(datetime.now()), "", "hello world"], Pos(2, 0))
        for _ in range(5):
            await pilot.press("shift+right")
        writes = record(app)
        await pilot.press("ctrl+c")
        await pilot.pause()

        assert app.clipboard == "hello"
        assert app.buffer.lines[2] == "hello world"
        assert COPIED in app.painted()
        payloads = osc_payloads(writes)
        assert len(payloads) == 1
        assert decode(payloads[0]) == "hello"


async def test_copy_without_a_selection_copies_the_logical_line(
    tmp_path: Path,
) -> None:
    app = NoteApp(tmp_path / "helm.md")
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        put(app, [today_marker(datetime.now()), "", "line one", "line two"], Pos(3, 4))
        writes = record(app)
        await pilot.press("ctrl+c")
        await pilot.pause()

        # No selection: the whole logical line, without a newline.
        assert app.clipboard == "line two"
        assert decode(osc_payloads(writes)[0]) == "line two"


# ---------------------------------------------------------------------------
# cut: the same range, one undo step
# ---------------------------------------------------------------------------


async def test_cut_a_selection_then_undo_brings_it_back(tmp_path: Path) -> None:
    app = NoteApp(tmp_path / "helm.md")
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        put(app, [today_marker(datetime.now()), "", "hello world"], Pos(2, 0))
        for _ in range(5):
            await pilot.press("shift+right")
        await pilot.press("ctrl+x")
        await pilot.pause()

        assert app.buffer.lines[2] == " world"
        assert app.clipboard == "hello"
        assert CUT in app.painted()

        await pilot.press("ctrl+z")
        await pilot.pause()
        assert app.buffer.lines[2] == "hello world"


async def test_cut_without_a_selection_removes_the_whole_line_in_one_step(
    tmp_path: Path,
) -> None:
    app = NoteApp(tmp_path / "helm.md")
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        marker = today_marker(datetime.now())
        put(app, [marker, "", "keep", "cut me", "tail", ""], Pos(2, 2))
        await pilot.press("ctrl+x")
        await pilot.pause()

        assert app.buffer.lines == [marker, "", "cut me", "tail", ""]
        assert app.clipboard == "keep"
        assert app.buffer.cursor == Pos(2, 0)
        assert CUT in app.painted()
        await pilot.press("ctrl+z")
        await pilot.pause()
        assert app.buffer.lines == [marker, "", "keep", "cut me", "tail", ""]
        assert app.buffer.cursor == Pos(2, 2)


async def test_cut_removes_an_empty_line_too(tmp_path: Path) -> None:
    """The blank row a line delete leaves behind is itself deletable."""
    app = NoteApp(tmp_path / "helm.md")
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        put(app, [today_marker(datetime.now()), "", "one", "", "three"], Pos(3, 0))
        await pilot.press("ctrl+x")
        await pilot.pause()

        assert app.buffer.lines == [today_marker(datetime.now()), "", "one", "three"]
        assert app.clipboard == ""
        assert app.buffer.cursor == Pos(3, 0)


async def test_cut_never_deletes_todays_capture_line(tmp_path: Path) -> None:
    """The blank line at the end of today's block is the place to write."""
    app = NoteApp(tmp_path / "helm.md")
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        put(app, [today_marker(datetime.now()), "", "one", ""], Pos(3, 0))
        await pilot.press("ctrl+x")
        await pilot.pause()

        assert app.buffer.lines == [today_marker(datetime.now()), "", "one", ""]
        assert app.buffer.cursor == Pos(3, 0)
        assert CUT not in app.painted()


# ---------------------------------------------------------------------------
# paste: the slot, replacing a selection, one step
# ---------------------------------------------------------------------------


async def test_paste_over_a_selection_is_one_step(tmp_path: Path) -> None:
    app = NoteApp(tmp_path / "helm.md")
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        put(app, [today_marker(datetime.now()), "", "abc def"], Pos(2, 0))
        for _ in range(3):
            await pilot.press("shift+right")
        await pilot.press("ctrl+c")
        await pilot.pause()
        assert app.clipboard == "abc"

        # Select "def" and paste "abc" over it.
        app.buffer.goto(Pos(2, 4))
        for _ in range(3):
            await pilot.press("shift+right")
        await pilot.press("ctrl+v")
        await pilot.pause()
        assert app.buffer.lines[2] == "abc abc"

        await pilot.press("ctrl+z")
        await pilot.pause()
        assert app.buffer.lines[2] == "abc def"


async def test_a_paste_that_works_says_nothing_and_dismisses_the_copy_hint(
    tmp_path: Path,
) -> None:
    app = NoteApp(tmp_path / "helm.md")
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        put(app, [today_marker(datetime.now()), "", "abc"], Pos(2, 0))
        app.buffer.select_line()
        await pilot.press("ctrl+c")
        await pilot.pause()
        assert COPIED in app.painted()

        await pilot.press("ctrl+v")
        await pilot.pause()
        # The still-active selection is replaced by the pasted slot.
        assert app.buffer.lines[2] == "abc"
        assert app.message is None
        assert COPIED not in app.painted()


async def test_paste_with_an_empty_slot_says_so_and_changes_nothing(    tmp_path: Path,
) -> None:
    app = NoteApp(tmp_path / "helm.md")
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        before = list(app.buffer.lines)
        await pilot.press("ctrl+v")
        await pilot.pause()
        assert app.buffer.lines == before
        assert CLIPBOARD_EMPTY in app.painted()
        assert not any(line.startswith("v") for line in app.buffer.lines)


# ---------------------------------------------------------------------------
# transport: never blocking, never lying
# ---------------------------------------------------------------------------


async def test_a_writer_that_never_returns_does_not_block_the_action_or_a_paint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    started = threading.Event()
    release = threading.Event()

    def stuck(text: str) -> bool:
        started.set()
        release.wait(10)
        return True

    monkeypatch.setattr(noteapp_module, "_native_copy", stuck)
    app = NoteApp(tmp_path / "helm.md")
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        put(app, [today_marker(datetime.now()), "", "hello"], Pos(2, 0))
        app.buffer.select_line()
        before_paints = app.paints
        try:
            await pilot.press("ctrl+c")
            await until(lambda: started.is_set(), "the fallback worker never ran")
            await pilot.pause()
            # The action returned and a frame was composed while the native
            # writer is still blocked: nothing on the UI thread awaits it.
            assert not release.is_set()
            assert app.clipboard == "hello"
            assert COPIED in app.painted()
            assert app.paints > before_paints
        finally:
            release.set()
            await pilot.pause()


async def test_a_failing_writer_gives_the_exact_fallback_copy(
    tmp_path: Path,
) -> None:
    app = NoteApp(tmp_path / "helm.md")
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        put(app, [today_marker(datetime.now()), "", "hello"], Pos(2, 0))
        app._write_terminal = lambda data: False  # type: ignore[method-assign]
        await pilot.press("ctrl+c")
        await pilot.pause()

        assert CLIPBOARD_SKIPPED in app.painted()
        # Copied inside helm means exactly that: the slot still works.
        assert app.clipboard == "hello"
        assert app.painted().count("copied inside helm · terminal clipboard skipped") >= 1


def test_every_exit_of_the_writer_is_a_false(tmp_path: Path) -> None:
    class Broken:
        def write(self, data: str) -> None:
            raise OSError("pty gone")

    app = NoteApp(tmp_path / "helm.md")
    app._driver = None
    assert app._put_clipboard("x") is False
    assert app.clipboard == "x"

    app._driver = Broken()
    assert app._put_clipboard("y") is False
    assert app.clipboard == "y"


async def test_text_over_the_cap_skips_the_terminal(tmp_path: Path) -> None:
    big = "x" * (CLIPBOARD_MAX + 1)
    app = NoteApp(tmp_path / "helm.md")
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        put(app, [today_marker(datetime.now()), "", big], Pos(2, 0))
        writes = record(app)
        await pilot.press("ctrl+a")
        await pilot.press("ctrl+c")
        await pilot.pause()

        assert CLIPBOARD_SKIPPED in app.painted()
        assert osc_payloads(writes) == []
        assert app.clipboard == "\n".join(app.buffer.lines)


async def test_the_cap_counts_utf8_bytes_not_characters(tmp_path: Path) -> None:
    # Each CJK character is three UTF-8 bytes: under the char count, over the cap.
    text = "日" * (CLIPBOARD_MAX // 3 + 1)
    assert len(text) < CLIPBOARD_MAX
    assert len(text.encode("utf-8")) > CLIPBOARD_MAX
    app = NoteApp(tmp_path / "helm.md")
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        put(app, [today_marker(datetime.now()), "", text], Pos(2, 0))
        writes = record(app)
        await pilot.press("ctrl+c")
        await pilot.pause()

        assert CLIPBOARD_SKIPPED in app.painted()
        assert osc_payloads(writes) == []
        assert app.clipboard == text


async def test_the_osc52_payload_round_trips_cjk_and_emoji(tmp_path: Path) -> None:
    text = "日本語のテキスト 👨‍👩‍👧‍👦 café"
    app = NoteApp(tmp_path / "helm.md")
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        put(app, [today_marker(datetime.now()), "", text], Pos(2, 0))
        writes = record(app)
        await pilot.press("ctrl+c")
        await pilot.pause()

        payloads = osc_payloads(writes)
        assert len(payloads) == 1
        assert decode(payloads[0]) == text


# ---------------------------------------------------------------------------
# ctrl-c copies; it does not quit (and the resize notice still does)
# ---------------------------------------------------------------------------


async def test_ctrl_c_copies_and_does_not_quit(tmp_path: Path) -> None:
    app = NoteApp(tmp_path / "helm.md")
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await type_text(pilot, "keep this")
        await pilot.press("ctrl+c")
        await pilot.pause()

        assert app.return_code is None
        assert app.buffer.lines[1] == "keep this"
        assert app.clipboard == "keep this"


async def test_ctrl_c_still_quits_on_the_resize_notice(tmp_path: Path) -> None:
    app = NoteApp(tmp_path / "helm.md")
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await pilot.resize_terminal(50, 16)
        await pilot.pause()
        assert "needs 60x18" in app.painted()
        await pilot.press("ctrl+c")
        await pilot.pause()
        assert app.return_code == 0
