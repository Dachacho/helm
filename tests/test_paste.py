"""Paste: a block of lines is typing at the caret, in order, and it is saved.

Textual hands a bracketed paste to the app as ``events.Paste``; the note inserts
its text through the buffer so the paste is one undo step, keeps its shape, and
never becomes a second capture surface.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import pytest
from textual import events

from helm.note import today_marker
from helm.noteapp import NoteApp
from helm.notebuf import Pos

pytestmark = pytest.mark.anyio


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
# the paste itself
# ---------------------------------------------------------------------------


async def test_a_fifty_line_paste_keeps_its_order_and_reaches_the_disk(tmp_path: Path) -> None:
    path = tmp_path / "helm.md"
    pasted = [f"pasted line {index:02d}" for index in range(50)]
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        app.post_message(events.Paste("\n".join(pasted)))
        await until(
            lambda: len(app.buffer.lines) >= 51,
            "the paste never reached the buffer",
        )
        # A block pasted at the caret keeps its shape: the capture slot becomes
        # the first pasted line and the caret ends after the last one.
        assert app.buffer.lines[0].startswith("## ")
        assert app.buffer.lines[1:51] == pasted
        assert app.buffer.cursor == Pos(50, len(pasted[-1]))

        await pilot.press("ctrl+s")
        await until(lambda: "pasted line 49" in text_of(path), "the paste never reached the disk")
        assert path.read_text(encoding="utf-8").splitlines()[1:51] == pasted


async def test_a_paste_lands_at_the_caret_as_one_undo_step(tmp_path: Path) -> None:
    path = today_note(tmp_path, "- [ ] keep me")
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        before = list(app.buffer.lines)
        app.post_message(events.Paste("first\nsecond"))
        await until(lambda: "second" in app.buffer.lines, "the paste never reached the buffer")
        line = app.buffer.lines.index("first")
        assert app.buffer.lines[line : line + 2] == ["first", "second"]
        # The paste landed at the caret (the capture slot) and the caret ends
        # after the pasted block; enter would add the next line below it.
        assert app.buffer.cursor == Pos(line + 1, len("second"))
        assert app.buffer.lines[2] == "- [ ] keep me"

        await pilot.press("ctrl+z")
        await pilot.pause()
        assert app.buffer.lines == before


async def test_a_three_line_paste_keeps_its_shape_and_enter_adds_below(
    tmp_path: Path,
) -> None:
    app = NoteApp(tmp_path / "helm.md")
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        app.post_message(events.Paste("first\nsecond\nthird"))
        await until(lambda: "third" in app.buffer.lines, "the paste never reached the buffer")

        assert app.buffer.lines[0].startswith("## ")
        assert app.buffer.lines[1:4] == ["first", "second", "third"]
        assert app.buffer.cursor == Pos(3, len("third"))
        assert "type here" not in app.painted(), "the caret is not on a blank capture line"

        await pilot.press("enter")
        for char in "on top":
            await pilot.press("space" if char == " " else char)
        await pilot.pause()
        assert app.buffer.lines[1:4] == ["first", "second", "third"]
        assert app.buffer.lines[4] == "on top"


async def test_paste_while_read_only_is_swallowed(tmp_path: Path) -> None:
    path = tmp_path / "helm.md"
    path.mkdir()
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        assert app.read_only
        before = list(app.buffer.lines)
        app.post_message(events.Paste("must not land"))
        await pilot.pause()
        assert app.buffer.lines == before
        assert app.read_only


async def test_paste_while_searching_goes_to_the_query(tmp_path: Path) -> None:
    path = today_note(tmp_path, "- [ ] call mom friday")
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await pilot.press("ctrl+f")
        app.post_message(events.Paste("mom"))
        await until(lambda: app.query == "mom", "the paste never reached the search query")
        assert app.hits == [2]
        assert app.buffer.lines[2] == "- [ ] call mom friday"


async def test_paste_closes_the_keys_card_without_typing(tmp_path: Path) -> None:
    app = NoteApp(tmp_path / "helm.md")
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await pilot.press("ctrl+/")
        await pilot.pause()
        assert app.card
        before = list(app.buffer.lines)
        app.post_message(events.Paste("nope"))
        await until(lambda: not app.card, "the paste did not close the card")
        assert app.buffer.lines == before


async def test_a_paste_below_the_minimum_is_swallowed(tmp_path: Path) -> None:
    app = NoteApp(tmp_path / "helm.md")
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await pilot.resize_terminal(50, 16)
        await pilot.pause()
        before = list(app.buffer.lines)
        app.post_message(events.Paste("nope"))
        await pilot.pause()
        assert app.buffer.lines == before
