"""P2: the mouse is a shortcut, never the only way.

The map is :func:`helm.noteapp.mouse_caret`: one :class:`~helm.noteui.FrameRow`,
one cell walk from ``row.x``, no second wrap. Every action here names the key
that does the same thing, and the last test proves the two paths agree.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import pytest
from rich.cells import cell_len
from textual import events
from textual.pilot import Pilot

from helm.note import today_marker
from helm.noteapp import NoteApp, mouse_caret
from helm.notebuf import Pos, _cluster_end, pos_to_visual
from helm.noteui import GUTTER, PAD

pytestmark = pytest.mark.anyio

SIZES = ((60, 18), (80, 24), (120, 40))

PROSE = "the quick brown fox jumps over the lazy dog. " * 3
INDENTED = "    - [ ] indented task that wraps onto a second row for the hanging indent"
WIDE = "日本語のテキスト 👨‍👩‍👧‍👦 café"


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


def map_note(tmp_path: Path) -> Path:
    """A note with wrapped prose, an indented task, CJK/emoji and a last line."""
    return seeded(
        tmp_path,
        today_marker(datetime.now()),
        "",
        PROSE,
        INDENTED,
        WIDE,
        "last line",
        "",
    )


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


def mapped(app: NoteApp, x: int, y: int) -> Pos | None:
    return mouse_caret(app.frame, app.buffer.lines, app._text_width(), x, y)


def row_for(app: NoteApp, line: int, col: int) -> object:
    """The FrameRow whose span holds ``col`` on ``line``."""
    for row in app.frame.rows:
        if row.line == line and row.start <= col < row.end:
            return row
    for row in app.frame.rows:
        if row.line == line and row.end == col:
            return row
    raise AssertionError(f"line {line} col {col} is not on screen")


def cell_for(app: NoteApp, line: int, col: int) -> tuple[int, int]:
    """The screen cell of code point ``(line, col)``, from the frame's own map."""
    row = row_for(app, line, col)
    assert row.line == line
    x = row.x + cell_len(app.buffer.lines[line][row.start : col])
    return x, row.screen_row


def cluster_starts(text: str, start: int, end: int) -> list[int]:
    starts: list[int] = []
    index = start
    while index < end:
        starts.append(index)
        index = _cluster_end(text, index)
    return starts


# ---------------------------------------------------------------------------
# the map: every visible row, first and last cell, at every size
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("width", "height"), SIZES)
async def test_the_map_round_trips_every_visible_row(
    tmp_path: Path, width: int, height: int
) -> None:
    app = NoteApp(map_note(tmp_path))
    async with app.run_test(size=(width, height)) as pilot:
        await pilot.pause()
        await pilot.press("ctrl+home")
        await pilot.pause()
        assert app.frame is not None
        assert app.frame.rows

        for row in app.frame.rows:
            text = app.buffer.lines[row.line]
            assert mapped(app, row.x, row.screen_row) == Pos(row.line, row.start)
            starts = cluster_starts(text, row.start, row.end)
            if not starts:
                continue
            last = starts[-1]
            last_x = row.x + cell_len(text[row.start : row.end]) - 1
            assert mapped(app, last_x, row.screen_row) == Pos(row.line, last)

        # Left of the text column (margin/gutter), right of it (padding, the
        # rail at 120) and any non-body row are not the note.
        row = app.frame.rows[0]
        left = PAD + GUTTER
        right = left + app._text_width()
        assert mapped(app, left - 1, row.screen_row) is None
        assert mapped(app, right, row.screen_row) is None
        assert mapped(app, left, 0) is None  # header
        assert mapped(app, left, height - 1) is None  # footer


@pytest.mark.parametrize(("width", "height"), SIZES)
async def test_a_wide_glyph_maps_to_its_leading_cell(
    tmp_path: Path, width: int, height: int
) -> None:
    app = NoteApp(map_note(tmp_path))
    async with app.run_test(size=(width, height)) as pilot:
        await pilot.pause()
        await pilot.press("ctrl+home")
        await pilot.pause()

        line = app.buffer.lines.index(WIDE)
        row = row_for(app, line, 0)
        # Each CJK character is two cells; both cells map before that glyph.
        assert mapped(app, row.x, row.screen_row) == Pos(line, 0)
        assert mapped(app, row.x + 1, row.screen_row) == Pos(line, 0)
        assert mapped(app, row.x + 2, row.screen_row) == Pos(line, 1)
        assert mapped(app, row.x + 4, row.screen_row) == Pos(line, 2)

        # A cell past the row's last glyph clamps to the span end.
        end_x = row.x + cell_len(app.buffer.lines[line][row.start : row.end])
        assert mapped(app, end_x + 5, row.screen_row) == Pos(line, row.end)


# ---------------------------------------------------------------------------
# click, drag, double-click, shift-click
# ---------------------------------------------------------------------------


async def test_a_click_places_the_caret_and_clears_the_selection(tmp_path: Path) -> None:
    app = NoteApp(map_note(tmp_path))
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await pilot.press("ctrl+home")
        await pilot.pause()
        await pilot.press("shift+right", "shift+right", "shift+right")
        assert app.buffer.selection() is not None

        x, y = cell_for(app, 5, 2)  # "last line", between "a" and "s"
        await pilot.click(offset=(x, y))
        await pilot.pause()
        assert app.buffer.cursor == Pos(5, 2)
        assert app.buffer.selection() is None


async def test_a_drag_selects_from_the_mouse_down_cell(tmp_path: Path) -> None:
    app = NoteApp(map_note(tmp_path))
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await pilot.press("ctrl+home")
        await pilot.pause()
        start_x, start_y = cell_for(app, 5, 0)
        end_x, end_y = cell_for(app, 5, 4)

        await pilot.mouse_down(offset=(start_x, start_y))
        await pilot.hover(offset=(end_x, end_y))
        await pilot.mouse_up(offset=(end_x, end_y))
        await pilot.pause()
        assert app.buffer.selection() == (Pos(5, 0), Pos(5, 4))
        assert app.buffer.selected_text() == "last"


async def test_a_double_click_selects_the_word_under_the_pointer(tmp_path: Path) -> None:
    app = NoteApp(map_note(tmp_path))
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await pilot.press("ctrl+home")
        await pilot.pause()
        x, y = cell_for(app, 5, 7)  # inside "line"

        await pilot.double_click(offset=(x, y))
        await pilot.pause()
        assert app.buffer.selected_text() == "line"


async def test_a_shift_click_extends_from_the_existing_anchor(tmp_path: Path) -> None:
    app = NoteApp(map_note(tmp_path))
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await pilot.press("ctrl+home")
        await pilot.pause()
        start_x, start_y = cell_for(app, 5, 0)
        await pilot.click(offset=(start_x, start_y))
        await pilot.pause()
        assert app.buffer.cursor == Pos(5, 0)

        end_x, end_y = cell_for(app, 5, 4)
        await pilot.click(offset=(end_x, end_y), shift=True)
        await pilot.pause()
        assert app.buffer.selection() == (Pos(5, 0), Pos(5, 4))
        assert app.buffer.selected_text() == "last"


async def test_a_shift_drag_leaves_the_terminal_its_selection(tmp_path: Path) -> None:
    app = NoteApp(map_note(tmp_path))
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await pilot.press("ctrl+home")
        await pilot.pause()
        # A keyboard selection that a shifted drag must not touch.
        x0, y0 = cell_for(app, 5, 0)
        await pilot.click(offset=(x0, y0))
        await pilot.press("shift+right", "shift+right", "shift+right")
        before = app.buffer.selection()
        assert before == (Pos(5, 0), Pos(5, 3))

        start_x, start_y = cell_for(app, 5, 5)
        end_x, end_y = cell_for(app, 5, 9)
        await pilot.mouse_down(offset=(start_x, start_y), shift=True)
        await pilot.hover(offset=(end_x, end_y))
        await pilot.mouse_up(offset=(end_x, end_y))
        await pilot.pause()

        # The trade-off: shift+drag is the terminal's own selection, so helm
        # neither moves the caret nor extends its slab.
        assert app.buffer.selection() == before
        assert app.buffer.cursor == Pos(5, 3)


async def test_the_wheel_moves_the_caret_three_rows(tmp_path: Path) -> None:
    path = seeded(
        tmp_path,
        today_marker(datetime.now()),
        "",
        *(f"- [ ] line {index:02d}" for index in range(40)),
        "",
    )
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await pilot.press("ctrl+home")
        await pilot.pause()
        assert app.buffer.cursor.line == 0

        await pilot.pause()
        app.post_message(events.MouseScrollDown(None, 10, 10, 0, 1, 0, False, False, False))
        await pilot.pause()
        assert app.buffer.cursor.line == 3

        app.post_message(events.MouseScrollDown(None, 10, 10, 0, 1, 0, False, False, False))
        await pilot.pause()
        assert app.buffer.cursor.line == 6

        app.post_message(events.MouseScrollUp(None, 10, 10, 0, -1, 0, False, False, False))
        await pilot.pause()
        assert app.buffer.cursor.line == 3
        # The caret is always visible: the wheel scrolls by moving it.
        assert app.frame.caret is not None
        assert any(row.screen_row == app.frame.caret[0] for row in app.frame.rows)


# ---------------------------------------------------------------------------
# outside the note, and the states that own the keyboard
# ---------------------------------------------------------------------------


async def test_clicks_on_the_header_rail_and_footer_are_inert(tmp_path: Path) -> None:
    app = NoteApp(map_note(tmp_path))
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        await pilot.press("ctrl+home")
        await pilot.pause()
        row = app.frame.rows[0]
        before = (app.buffer.cursor, app.buffer.selection())

        await pilot.click(offset=(20, 0))  # header
        await pilot.click(offset=(20, 2))  # sticky marker
        await pilot.click(offset=(100, row.screen_row))  # the rail
        await pilot.click(offset=(20, 39))  # footer
        await pilot.pause()
        assert (app.buffer.cursor, app.buffer.selection()) == before


async def test_the_mouse_is_inert_in_read_only_card_and_search(tmp_path: Path) -> None:
    broken = tmp_path / "dir.md"
    broken.mkdir()
    app = NoteApp(broken)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        assert app.read_only
        before = (list(app.buffer.lines), app.buffer.cursor)
        await pilot.click(offset=(20, 6))
        await pilot.double_click(offset=(20, 6))
        app.post_message(events.MouseScrollDown(None, 20, 6, 0, 1, 0, False, False, False))
        await pilot.pause()
        assert (list(app.buffer.lines), app.buffer.cursor) == before

    app = NoteApp(tmp_path / "note.md")
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await pilot.press("ctrl+/")
        await pilot.pause()
        assert app.card
        before = app.buffer.cursor
        await pilot.click(offset=(20, 6))
        await pilot.pause()
        assert app.card
        assert app.buffer.cursor == before

    app = NoteApp(tmp_path / "other.md")
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await pilot.press("ctrl+f")
        await type_text(pilot, "abc")
        assert app.search_open
        before = app.buffer.cursor
        await pilot.click(offset=(20, 6))
        await pilot.pause()
        assert app.search_open
        assert app.buffer.cursor == before
        assert app.query == "abc"


async def test_the_mouse_is_inert_on_the_resize_notice(tmp_path: Path) -> None:
    """The notice is the fourth state that owns the screen: no pointer action."""
    app = NoteApp(map_note(tmp_path))
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await pilot.press("ctrl+home")
        await pilot.pause()
        before = (list(app.buffer.lines), app.buffer.cursor, app.buffer.selection())

        await pilot.resize_terminal(50, 14)
        await pilot.pause()
        assert "needs 60x18" in app.painted()
        assert not app._mouse_live()

        await pilot.click(offset=(20, 6))
        await pilot.double_click(offset=(20, 6))
        await pilot.mouse_down(offset=(20, 6))
        await pilot.hover(offset=(25, 8))
        await pilot.mouse_up(offset=(25, 8))
        app.post_message(events.MouseScrollDown(None, 20, 6, 0, 1, 0, False, False, False))
        await pilot.pause()

        assert (list(app.buffer.lines), app.buffer.cursor, app.buffer.selection()) == before


async def test_textual_own_selectable_text_layer_is_off() -> None:
    """One slab on screen: helm paints the selection, Textual does not."""
    assert NoteApp.ALLOW_SELECT is False


# ---------------------------------------------------------------------------
# every mouse action has a keyboard twin
# ---------------------------------------------------------------------------


async def test_every_mouse_action_has_a_keyboard_twin(tmp_path: Path) -> None:
    """Click = arrows, drag = shift+arrow, word = ctrl+arrow, wheel = ↓ ×3."""
    app = NoteApp(map_note(tmp_path))
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await pilot.press("ctrl+home")
        await pilot.pause()

        # click at (5, 2) == ctrl+home, down × rows, right ×2
        x, y = cell_for(app, 5, 2)
        await pilot.click(offset=(x, y))
        await pilot.pause()
        clicked = app.buffer.cursor
        visual_row, _ = pos_to_visual(app.buffer.lines, app._text_width(), Pos(5, 2))
        await pilot.press("ctrl+home")
        await pilot.press(*["down"] * visual_row)
        await pilot.press("right", "right")
        await pilot.pause()
        assert app.buffer.cursor == clicked == Pos(5, 2)

        # drag from (5, 0) to (5, 4) == click, then shift+right ×4
        start_x, start_y = cell_for(app, 5, 0)
        end_x, end_y = cell_for(app, 5, 4)
        await pilot.click(offset=(start_x, start_y))
        await pilot.mouse_down(offset=(start_x, start_y))
        await pilot.hover(offset=(end_x, end_y))
        await pilot.mouse_up(offset=(end_x, end_y))
        await pilot.pause()
        dragged = app.buffer.selection()
        await pilot.click(offset=(start_x, start_y))
        await pilot.press("shift+right", "shift+right", "shift+right", "shift+right")
        await pilot.pause()
        assert app.buffer.selection() == dragged == (Pos(5, 0), Pos(5, 4))

        # double-click "line" == ctrl+right twice then ctrl+shift+left
        await pilot.click(offset=(start_x, start_y))
        x, y = cell_for(app, 5, 7)
        await pilot.double_click(offset=(x, y))
        await pilot.pause()
        word = app.buffer.selection()
        await pilot.click(offset=(start_x, start_y))
        await pilot.press("ctrl+right", "ctrl+right", "ctrl+shift+left")
        await pilot.pause()
        assert app.buffer.selection() == word
        assert app.buffer.selected_text() == "line"

        # wheel down one notch == three ↓ (the wheel is three rows)
        await pilot.press("ctrl+home")
        await pilot.pause()
        app.post_message(events.MouseScrollDown(None, 10, 10, 0, 1, 0, False, False, False))
        await pilot.pause()
        wheeled = app.buffer.cursor
        await pilot.press("ctrl+home")
        await pilot.press("down", "down", "down")
        await pilot.pause()
        assert app.buffer.cursor == wheeled

        # shift+click == shift+arrow, both from the same anchor
        await pilot.click(offset=(start_x, start_y))
        await pilot.click(offset=(end_x, end_y), shift=True)
        await pilot.pause()
        shift_clicked = app.buffer.selection()
        await pilot.click(offset=(start_x, start_y))
        await pilot.press("shift+right", "shift+right", "shift+right", "shift+right")
        await pilot.pause()
        assert app.buffer.selection() == shift_clicked == (Pos(5, 0), Pos(5, 4))
