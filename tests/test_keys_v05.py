"""P1: the editing vocabulary, driven through the real pilot.

Every key here is a whole action, never a mode: word and paragraph motion,
logical Home/End, select all and select line, auto-indent, and undo that matches
the action. The buffer is read directly; the painted selection is the renderer's
contract, so this file asserts the state it is handed.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import pytest
from textual.pilot import Pilot

from helm.note import today_marker
from helm.noteapp import NoteApp
from helm.notebuf import Pos

pytestmark = pytest.mark.anyio

SIZES = ((60, 18), (80, 24))


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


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


def text_of(path: Path) -> str:
    """The note on disk, or "" while the first save is still in flight."""
    return path.read_text(encoding="utf-8") if path.exists() else ""


def put(app: NoteApp, lines: list[str], cursor: Pos) -> None:
    """Load a fixture straight into the buffer, as the key tests need it."""
    app.buffer.lines[:] = lines
    app.buffer.goto(cursor)
    app.buffer.clear_selection()


# ---------------------------------------------------------------------------
# undo matches the action (P0.3 through the shell)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("width", "height"), SIZES)
async def test_a_typed_word_is_one_undo_step(tmp_path: Path, width: int, height: int) -> None:
    app = NoteApp(tmp_path / "helm.md")
    async with app.run_test(size=(width, height)) as pilot:
        await pilot.pause()
        await type_text(pilot, "hello")
        assert app.buffer.lines[1] == "hello"
        await pilot.press("ctrl+z")
        await pilot.pause()
        assert app.buffer.lines[1] == ""
        await pilot.press("ctrl+y")
        await pilot.pause()
        assert app.buffer.lines[1] == "hello"


async def test_enter_continues_the_indent_and_undoes_as_one_step(tmp_path: Path) -> None:
    path = today_note(tmp_path, "    indented line")
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        app.buffer.goto(Pos(2, len(app.buffer.lines[2])))
        await pilot.press("enter")
        await pilot.pause()
        assert app.buffer.lines[2] == "    indented line"
        assert app.buffer.lines[3] == "    "
        assert app.buffer.cursor == Pos(3, 4)

        await pilot.press("ctrl+z")
        await pilot.pause()
        assert app.buffer.lines[2:] == ["    indented line", ""]


# ---------------------------------------------------------------------------
# word motion and word delete (P1.1)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("width", "height"), SIZES)
async def test_ctrl_arrows_move_by_word_and_extend_the_selection(
    tmp_path: Path, width: int, height: int
) -> None:
    app = NoteApp(tmp_path / "helm.md")
    async with app.run_test(size=(width, height)) as pilot:
        await pilot.pause()
        put(app, [today_marker(datetime.now()), "", "alpha beta #tag 12:00"], Pos(2, 0))
        await pilot.press("ctrl+right")
        await pilot.pause()
        assert app.buffer.cursor == Pos(2, 5)  # after "alpha"
        await pilot.press("ctrl+right")
        await pilot.pause()
        assert app.buffer.cursor == Pos(2, 10)  # after "beta"
        await pilot.press("ctrl+left")
        await pilot.pause()
        assert app.buffer.cursor == Pos(2, 6)  # "beta" starts here

        await pilot.press("ctrl+shift+right")
        await pilot.pause()
        assert app.buffer.selected_text() == "beta"
        assert app.buffer.cursor == Pos(2, 10)

        # A plain ctrl-arrow drops the selection and keeps moving.
        await pilot.press("ctrl+right")
        await pilot.pause()
        assert app.buffer.selection() is None


async def test_word_delete_is_one_undo_step_and_keeps_the_rest(
    tmp_path: Path,
) -> None:
    app = NoteApp(tmp_path / "helm.md")
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        put(app, [today_marker(datetime.now()), "", "alpha beta gamma"], Pos(2, 16))

        await pilot.press("ctrl+backspace")
        await pilot.pause()
        assert app.buffer.lines[2] == "alpha beta "
        assert app.buffer.cursor == Pos(2, 11)

        await pilot.press("alt+backspace")
        await pilot.pause()
        assert app.buffer.lines[2] == "alpha "
        assert app.buffer.cursor == Pos(2, 6)

        await pilot.press("ctrl+z")
        await pilot.pause()
        assert app.buffer.lines[2] == "alpha beta "

        put(app, [today_marker(datetime.now()), "", "alpha beta gamma"], Pos(2, 5))
        await pilot.press("ctrl+delete")
        await pilot.pause()
        assert app.buffer.lines[2] == "alpha gamma"
        await pilot.press("ctrl+z")
        await pilot.pause()
        assert app.buffer.lines[2] == "alpha beta gamma"


# ---------------------------------------------------------------------------
# paragraph movement (P1.6)
# ---------------------------------------------------------------------------


async def test_ctrl_up_down_move_by_paragraph_and_extend(tmp_path: Path) -> None:
    path = seeded(
        tmp_path,
        "## wed 25 nov",
        "- [ ] old thing",
        "",
        today_marker(datetime.now()),
        "- [ ] one",
        "- [ ] two",
        "",
    )
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        app.buffer.goto(Pos(1, 0))
        await pilot.press("ctrl+down")
        await pilot.pause()
        assert app.buffer.cursor == Pos(2, 0)  # the blank line
        await pilot.press("ctrl+down")
        await pilot.pause()
        assert app.buffer.cursor == Pos(3, 0)  # today's marker
        await pilot.press("ctrl+down")
        await pilot.pause()
        assert app.buffer.cursor == Pos(6, 0)  # the capture blank
        await pilot.press("ctrl+up")
        await pilot.pause()
        assert app.buffer.cursor == Pos(3, 0)

        app.buffer.goto(Pos(4, 0))
        await pilot.press("ctrl+shift+down")
        await pilot.pause()
        assert app.buffer.selection() == (Pos(4, 0), Pos(6, 0))


# ---------------------------------------------------------------------------
# logical Home/End and first-non-blank (P1.4)
# ---------------------------------------------------------------------------


async def test_home_goes_to_the_first_non_blank_then_to_column_zero(
    tmp_path: Path,
) -> None:
    path = today_note(tmp_path, "   indented line")
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        app.buffer.goto(Pos(2, len(app.buffer.lines[2])))
        await pilot.press("home")
        await pilot.pause()
        assert app.buffer.cursor == Pos(2, 3)
        await pilot.press("home")
        await pilot.pause()
        assert app.buffer.cursor == Pos(2, 0)
        await pilot.press("home")
        await pilot.pause()
        assert app.buffer.cursor == Pos(2, 3)

        # shift+home extends from the caret to the first non-blank cell.
        app.buffer.goto(Pos(2, len(app.buffer.lines[2])))
        await pilot.press("shift+home")
        await pilot.pause()
        assert app.buffer.selected_text() == "indented line"


async def test_end_is_the_logical_line_end_even_when_it_wraps(
    tmp_path: Path,
) -> None:
    long = " ".join(f"word{index:02d}" for index in range(30))
    assert len(long) > 120
    app = NoteApp(tmp_path / "helm.md")
    async with app.run_test(size=(60, 18)) as pilot:
        await pilot.pause()
        put(app, [today_marker(datetime.now()), "", long], Pos(2, 0))
        await pilot.press("end")
        await pilot.pause()
        assert app.buffer.cursor == Pos(2, len(long))

        put(app, [today_marker(datetime.now()), "", long], Pos(2, 0))
        await pilot.press("shift+end")
        await pilot.pause()
        assert app.buffer.selected_text() == long


# ---------------------------------------------------------------------------
# select all, select line, and typing over a selection (P1.3)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("width", "height"), SIZES)
async def test_ctrl_a_selects_all_and_alt_a_selects_the_line(
    tmp_path: Path, width: int, height: int
) -> None:
    path = today_note(tmp_path, "first line", "second line")
    app = NoteApp(path)
    async with app.run_test(size=(width, height)) as pilot:
        await pilot.pause()
        app.buffer.goto(Pos(2, 0))
        await pilot.press("alt+a")
        await pilot.pause()
        assert app.buffer.selected_text() == "first line"
        assert app.buffer.cursor == Pos(2, len("first line"))
        assert not any(line.startswith("a") for line in app.buffer.lines)

        await pilot.press("ctrl+a")
        await pilot.pause()
        assert app.buffer.selection() == (Pos(0, 0), Pos(4, 0))
        assert app.buffer.selected_text() == "\n".join(app.buffer.lines)

        await pilot.press("escape")
        await pilot.pause()
        assert app.buffer.selection() is None


@pytest.mark.parametrize(("width", "height"), SIZES)
async def test_shift_select_then_a_printable_replaces_it(
    tmp_path: Path, width: int, height: int
) -> None:
    app = NoteApp(tmp_path / "helm.md")
    async with app.run_test(size=(width, height)) as pilot:
        await pilot.pause()
        put(app, [today_marker(datetime.now()), "", "hello world"], Pos(2, 0))
        for _ in range(5):
            await pilot.press("shift+right")
        await pilot.pause()
        assert app.buffer.selected_text() == "hello"

        await type_text(pilot, "bye")
        assert app.buffer.lines[2] == "bye world"
        assert app.buffer.selection() is None

        # The replacement is one action, so one undo brings the line back.
        await pilot.press("ctrl+z")
        await pilot.pause()
        assert app.buffer.lines[2] == "hello world"


async def test_enter_at_the_capture_line_writes_downward(tmp_path: Path) -> None:
    app = NoteApp(tmp_path / "helm.md")
    async with app.run_test(size=(60, 18)) as pilot:
        await pilot.pause()
        await type_text(pilot, "one")
        await pilot.press("enter")
        await pilot.pause()
        await type_text(pilot, "two")
        await pilot.press("enter")
        await pilot.pause()
        assert app.buffer.lines[0] == today_marker(datetime.now())
        assert app.buffer.lines[1:4] == ["one", "two", ""]
        assert app.buffer.cursor == Pos(3, 0)
        assert app._capture_row() == 3

        await until(
            lambda: "two" in text_of(tmp_path / "helm.md"),
            "the downward lines never reached the file",
        )
