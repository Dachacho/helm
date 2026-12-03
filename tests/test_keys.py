"""Keys: alt chords, a whole-line ctrl-d, the resize notice and the search floor.

Every test drives the real app through Textual's pilot and reads the buffer (and
the file) rather than the frame, except where the frame is the behaviour under
test. A keyboard that types the wrong thing is the one bug this file exists to
catch.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import pytest
from textual import events
from textual.pilot import Pilot

from helm.note import complete_text, today_marker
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
# alt chords: act, never type the letter
# ---------------------------------------------------------------------------


async def test_alt_chords_archive_and_redo_without_typing(tmp_path: Path) -> None:
    path = today_note(tmp_path, "keep this one", "archive me")
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await pilot.press("down", "down")
        assert app.buffer.cursor.line == 3

        await pilot.press("alt+r")
        await pilot.pause()
        assert "## archive" in app.buffer.lines
        archive = app.buffer.lines.index("## archive")
        assert app.buffer.lines[archive + 1] == "archive me"

        await pilot.press("ctrl+z")
        await pilot.pause()
        assert "## archive" not in app.buffer.lines

        await pilot.press("alt+z")
        await pilot.pause()
        assert "## archive" in app.buffer.lines

        # The terminal-proof spellings do the same job: ctrl-g unarchives the
        # line the cursor is on and the empty section goes with it. Archiving no
        # longer drags the caret to the bottom, so walk to the archived line.
        await pilot.press("ctrl+end")
        await pilot.pause()
        await pilot.press("ctrl+g")
        await pilot.pause()
        assert "## archive" not in app.buffer.lines

        await pilot.press("ctrl+z")
        await pilot.pause()
        assert "## archive" in app.buffer.lines
        await pilot.press("ctrl+y")
        await pilot.pause()
        assert "## archive" not in app.buffer.lines

        # Not one chord letter became note text.
        for letter in "rzgy":
            assert not any(line.startswith(letter) for line in app.buffer.lines), letter


async def test_an_unhandled_alt_letter_is_swallowed(tmp_path: Path) -> None:
    path = today_note(tmp_path, "- [ ] keep me")
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        before = list(app.buffer.lines)
        await pilot.press("alt+q")
        await pilot.pause()
        assert app.buffer.lines == before
        # The raw form a terminal may send: the letter arrives as a character.
        app.post_message(events.Key("alt+q", "q"))
        await pilot.pause()
        assert app.buffer.lines == before


async def test_zero_width_joiners_are_typed_and_saved(tmp_path: Path) -> None:
    """U+200B..U+200E are format characters, not printable keys, but still text."""
    path = tmp_path / "helm.md"
    family = "👨\u200d👩\u200d👧\u200d👦"
    persian = "می\u200cخواهم"
    typed = f"{family} {persian}\u200b end"
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        for char in typed:
            # Exactly the event Grigor's terminal produced: character present,
            # ``is_printable`` False because the character is category Cf.
            app.post_message(events.Key(char, char))
        await until(lambda: app.buffer.lines[1] == typed, "a joiner was dropped while typing")

        await pilot.press("ctrl+s")
        await until(lambda: typed in text_of(path), "a joiner was dropped on save")
        assert typed in text_of(path)


# ---------------------------------------------------------------------------
# ctrl-d is atomic on the line and keeps the logical caret
# ---------------------------------------------------------------------------


async def test_ctrl_d_at_every_caret_column_is_the_whole_line(tmp_path: Path) -> None:
    line = "- [ ] read the paper"
    path = today_note(tmp_path, line)
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        expected = complete_text(line, app.now)
        marker = today_marker(datetime.now())
        for column in range(len(line) + 1):
            app.buffer.lines[:] = [marker, "", line]
            app.buffer.goto(Pos(2, column))
            app.buffer.clear_selection()
            await pilot.press("ctrl+d")
            await pilot.pause()
            assert app.buffer.lines[2] == expected, column
            caret = min(column + len(expected) - len(line), len(expected))
            assert app.buffer.cursor == Pos(2, caret), column


async def test_ctrl_d_promotion_shifts_the_caret_by_the_prefix(tmp_path: Path) -> None:
    line = "read the attention paper"
    app = NoteApp(tmp_path / "helm.md")
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        marker = today_marker(datetime.now())
        for column in range(len(line) + 1):
            app.buffer.lines[:] = [marker, "", line]
            app.buffer.goto(Pos(2, column))
            app.buffer.clear_selection()
            await pilot.press("ctrl+d")
            await pilot.pause()
            assert app.buffer.lines[2] == f"- [ ] {line}", column
            assert app.buffer.cursor == Pos(2, column + len("- [ ] ")), column


async def test_ctrl_d_mid_word_keeps_the_word_whole(tmp_path: Path) -> None:
    app = NoteApp(tmp_path / "helm.md")
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()

        # At the end of the line: after `par` comes `ser`.
        await type_text(pilot, "ship the par")
        await pilot.press("ctrl+d")
        await pilot.pause()
        assert app.buffer.lines[1] == "- [ ] ship the par"
        await type_text(pilot, "ser")
        assert app.buffer.lines[1] == "- [ ] ship the parser"

        # Mid-word: the caret keeps the same logical offset inside the line.
        marker = today_marker(datetime.now())
        app.buffer.lines[:] = [marker, "", "ship the par"]
        app.buffer.goto(Pos(2, 10))  # between `p` and `a`
        await pilot.press("ctrl+d")
        await pilot.pause()
        assert app.buffer.lines[2] == "- [ ] ship the par"
        assert app.buffer.cursor == Pos(2, 16)
        await pilot.press("x")
        await pilot.pause()
        assert app.buffer.lines[2] == "- [ ] ship the pxar"


async def test_ctrl_d_is_one_undo_step(tmp_path: Path) -> None:
    line = "ship the par"
    path = today_note(tmp_path, line)
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await pilot.press("down")
        await pilot.press("end")
        await pilot.press("ctrl+d")
        await pilot.pause()
        assert app.buffer.lines[2] == "- [ ] ship the par"
        await pilot.press("ctrl+z")
        await pilot.pause()
        assert app.buffer.lines[2] == line
        assert app.buffer.cursor == Pos(2, len(line))


# ---------------------------------------------------------------------------
# below the minimum, the notice owns the keyboard
# ---------------------------------------------------------------------------


async def test_resize_below_minimum_swallows_keys(tmp_path: Path) -> None:
    app = NoteApp(tmp_path / "helm.md")
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        before = list(app.buffer.lines)
        await pilot.resize_terminal(50, 16)
        await pilot.pause()
        notice = app.painted()
        assert "needs 60x18" in notice

        for key in ("q", "x", "enter", "space", "down", "escape", "ctrl+d", "ctrl+f", "ctrl+g"):
            await pilot.press(key)
            await pilot.pause()
            assert app.buffer.lines == before, key
            assert not app.search_open, key

        # `tab` is a Textual binding, not an on_key event: it is guarded too.
        await pilot.press("tab")
        await pilot.pause()
        assert app.buffer.lines == before
        assert app.painted() == notice

        await pilot.resize_terminal(80, 24)
        await pilot.pause()
        await type_text(pilot, "live again")
        assert app.buffer.lines[1] == "live again"


# ---------------------------------------------------------------------------
# the search floor
# ---------------------------------------------------------------------------


async def test_search_under_three_characters_is_silent(tmp_path: Path) -> None:
    path = today_note(tmp_path, "- [ ] call mom friday")
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await pilot.press("down")
        origin = app.buffer.cursor
        assert origin.line == 2

        await pilot.press("ctrl+f")
        await type_text(pilot, "mo")
        assert app.query == "mo"
        assert app.hits == []
        assert app.hit_index == -1
        assert app.buffer.cursor == origin  # the caret never moved

        await type_text(pilot, "m")
        assert app.query == "mom"
        assert app.hits == [2]
        assert app.hit_index == 0
        assert app.buffer.cursor.line == 2


# ---------------------------------------------------------------------------
# read-only: an unreadable note accepts recovery keys and nothing else
# ---------------------------------------------------------------------------


async def test_read_only_note_swallows_keys_and_keeps_the_reason(tmp_path: Path) -> None:
    path = tmp_path / "helm.md"
    path.mkdir()  # a directory is not a note
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        assert app.read_only
        reason = app.error
        assert reason is not None and reason.startswith("note unavailable · ctrl-l retry")
        assert str(path) in reason
        before = list(app.buffer.lines)

        for key in (
            "x",
            "enter",
            "tab",
            "ctrl+d",
            "ctrl+r",
            "alt+r",
            "ctrl+g",
            "ctrl+y",
            "f1",
            "ctrl+/",
            "pagedown",
        ):
            await pilot.press(key)
            await pilot.pause()
            assert app.buffer.lines == before, key
            assert not app.dirty, key
        assert app.read_only
        assert not app.card
        assert app.error == reason

        # A failed reload keeps the reason it exists for.
        await pilot.press("ctrl+l")
        await asyncio.sleep(0.15)
        assert app.read_only
        assert app.error == reason
        assert app.buffer.lines == before


async def test_ctrl_l_clears_read_only_only_after_a_successful_load(tmp_path: Path) -> None:
    path = tmp_path / "helm.md"
    path.mkdir()
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        assert app.read_only

        path.rmdir()
        restored = f"{today_marker(datetime.now())}\n\n- [ ] from the recovery\n"
        path.write_text(restored, encoding="utf-8")

        await pilot.press("ctrl+l")
        await until(lambda: not app.read_only, "a successful ctrl-l never cleared read-only")
        assert app.error is None
        assert "- [ ] from the recovery" in app.buffer.lines
        assert app.buffer.cursor.line == 1
