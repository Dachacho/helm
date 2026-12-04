"""The app shell, driven through Textual's pilot.

Every test uses a note under ``tmp_path``; none of them touch ``~/helm.md``.
Workers that touch the disk are awaited by polling for the effect, never by
sleeping a fixed time, so the tests assert real behaviour rather than timing.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import pytest
from rich.cells import cell_len
from textual.pilot import Pilot
from textual.widgets import Static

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
    """A real note file on disk, with whatever lines the test needs."""
    path = tmp_path / "helm.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def today_note(tmp_path: Path, *body: str) -> Path:
    """Today's marker, then ``body``; ensure_capture appends the capture line."""
    return seeded(tmp_path, today_marker(datetime.now()), "", *body)


async def type_text(pilot: Pilot[None], text: str) -> None:
    for char in text:
        await pilot.press("space" if char == " " else char)
    await pilot.pause()


async def until[T](check: Callable[[], T], message: str, timeout: float = 2.0) -> T:
    """Poll until ``check`` is truthy; fail with ``message`` instead of hanging."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while loop.time() < deadline:
        value = check()
        if value:
            return value
        await asyncio.sleep(0.01)
    raise AssertionError(message)


def screen(app: NoteApp) -> str:
    return app.painted()


def assert_exact(app: NoteApp, width: int, height: int) -> None:
    lines = screen(app).split("\n")
    assert len(lines) == height, f"{len(lines)} rows painted into {height}"
    over = [(index, line) for index, line in enumerate(lines) if cell_len(line) != width]
    assert not over, f"row {over[0][0]} is {cell_len(over[0][1])} cells, want {width}: {over[0][1]!r}"


def text_of(path: Path) -> str:
    """The note on disk, or "" while the first save is still in flight."""
    return path.read_text(encoding="utf-8") if path.exists() else ""


def widget(app: NoteApp) -> str:
    art = app.query_one("#screen", Static).content
    # Static stores what ``_paint`` handed it: exactly the frame, joined by \n.
    return art.plain if hasattr(art, "plain") else str(art)


# ---------------------------------------------------------------------------
# mount and the frame
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("width", "height"), [(60, 18), (80, 24), (120, 40)])
async def test_mounts_an_exact_frame_at_every_reference_size(
    tmp_path: Path, width: int, height: int
) -> None:
    app = NoteApp(tmp_path / "helm.md")
    async with app.run_test(size=(width, height)) as pilot:
        await pilot.pause()
        assert_exact(app, width, height)
        assert widget(app) == screen(app)
        frame = screen(app)
        assert "helm" in frame.split("\n")[0]
        assert today_marker(datetime.now()) in frame
        # No v0.3 surface survived the pivot.
        assert "NOW" not in frame
        assert "receipt" not in frame.lower()
        assert "weather" not in frame.lower()
        assert "timer" not in frame.lower()


async def test_the_first_frame_does_not_guess_the_rail(tmp_path: Path) -> None:
    """A first frame must not say "no dates yet" about a note it has not read."""
    path = today_note(tmp_path, "- [ ] dentist today 14:00")
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        app.rail_ready = False
        app._paint_now()
        assert "no dates" not in screen(app)
        assert "nothing due" not in screen(app)


async def test_cursor_starts_on_todays_capture_line(tmp_path: Path) -> None:
    app = NoteApp(tmp_path / "helm.md")
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        assert app.capture == 1
        assert app.buffer.cursor == Pos(app.capture, 0)
        assert app._capture_row() == app.capture
        assert app.buffer.lines[0] == today_marker(datetime.now())
        assert app.buffer.lines[app.capture] == ""


async def test_existing_note_opens_at_todays_capture_line(tmp_path: Path) -> None:
    path = seeded(tmp_path, "## wed 02 dec", "- [ ] draft the brief", "read the paper")
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        assert app.buffer.lines[-2] == today_marker(datetime.now())
        assert app.buffer.lines[-1] == ""
        assert app.buffer.cursor == Pos(len(app.buffer.lines) - 1, 0)
        assert "- [ ] draft the brief" in app.buffer.lines
        assert "## wed 02 dec" in app.buffer.lines


# ---------------------------------------------------------------------------
# typing, capture and persistence
# ---------------------------------------------------------------------------


async def test_typing_and_enter_leaves_the_line_above_and_saves(
    tmp_path: Path,
) -> None:
    path = tmp_path / "helm.md"
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await type_text(pilot, "apply to one job")
        assert app.buffer.lines[1] == "apply to one job"
        await pilot.press("enter")
        await pilot.pause()

        # Written downward: the typed line stays above, the blank capture line
        # is now the last line of today's block.
        assert app.buffer.lines[0] == today_marker(datetime.now())
        assert app.buffer.lines[1] == "apply to one job"
        assert app.buffer.lines[2] == ""
        assert app.buffer.cursor == Pos(2, 0)
        assert app._capture_row() == 2

        await until(
            lambda: "apply to one job" in text_of(path),
            "autosave did not write the committed line",
        )


async def test_typing_on_the_capture_line_is_painted_at_once(tmp_path: Path) -> None:
    """The ghost is a placeholder for an empty line, never a cover for text."""
    app = NoteApp(tmp_path / "helm.md")
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await type_text(pilot, "hello")
        painted = screen(app)
        assert "▌ hello" in painted
        assert "type here" not in painted


async def test_enter_away_from_capture_is_an_ordinary_newline(tmp_path: Path) -> None:
    path = today_note(tmp_path, "- [ ] one", "- [ ] two")
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await pilot.press("up", "up")
        await pilot.press("end")
        await pilot.press("enter")
        await pilot.pause()
        assert app.buffer.lines[1] == ""
        assert app.buffer.lines[2] == "- [ ] one"
        assert app.buffer.lines[3] == ""
        assert app.buffer.lines[4] == "- [ ] two"
        assert app.buffer.lines[5] == ""


# ---------------------------------------------------------------------------
# ctrl-d: promote, complete, reopen, @done
# ---------------------------------------------------------------------------


async def test_ctrl_d_promotes_then_completes_then_reopens(tmp_path: Path) -> None:
    app = NoteApp(tmp_path / "helm.md")
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await type_text(pilot, "read the attention paper")
        await pilot.press("ctrl+d")
        await pilot.pause()
        assert app.buffer.lines[1] == "- [ ] read the attention paper"

        await pilot.press("ctrl+d")
        await pilot.pause()
        assert app.buffer.lines[1] == "- [x] read the attention paper"

        await pilot.press("ctrl+d")
        await pilot.pause()
        assert app.buffer.lines[1] == "- [ ] read the attention paper"


async def test_ctrl_d_on_a_repeating_line_writes_todays_done_stamp(tmp_path: Path) -> None:
    path = today_note(tmp_path, "- [ ] gym every mon,wed 18:00")
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await pilot.press("up")
        await pilot.press("ctrl+d")
        await pilot.pause()
        stamped = app.buffer.lines[2]
        assert stamped.startswith("- [ ] gym every mon,wed 18:00")
        assert stamped.endswith("@done " + datetime.now().date().isoformat())
        # A repeating line keeps its open box; the stamp is the memory.
        assert "[x]" not in stamped

        await pilot.press("ctrl+d")
        await pilot.pause()
        assert app.buffer.lines[2] == "- [ ] gym every mon,wed 18:00"


# ---------------------------------------------------------------------------
# ctrl-r rescue, alt-r archive
# ---------------------------------------------------------------------------


async def test_ctrl_r_redates_a_line_to_today(tmp_path: Path) -> None:
    path = today_note(tmp_path, "- [ ] dentist 2027-03-01", "call nika about the referral")
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await pilot.press("up", "up")
        await pilot.press("ctrl+r")
        await pilot.pause()
        assert app.buffer.lines[2] == "- [ ] dentist today"
        assert "re-dated to today · ctrl-z undoes" in screen(app)

        # A plain line under today's marker is neither stale nor dated: rescue
        # does not type a word into the sentence, and says there was nothing.
        await pilot.press("down")
        await pilot.press("ctrl+r")
        await pilot.pause()
        assert app.buffer.lines[3] == "call nika about the referral"
        assert "nothing to rescue" in screen(app)


async def test_ctrl_r_rescues_a_stale_line_and_reports_it(tmp_path: Path) -> None:
    path = seeded(
        tmp_path,
        "## tue 24 nov",
        "- [ ] read CSAPP",
        "",
        today_marker(datetime.now()),
        "",
    )
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await pilot.press("ctrl+home", "down")
        await pilot.press("ctrl+r")
        await pilot.pause()
        assert app.buffer.lines[1] == "- [ ] read CSAPP today"
        assert "re-dated to today · ctrl-z undoes" in screen(app)

        await pilot.press("ctrl+z")
        await pilot.pause()
        assert app.buffer.lines[1] == "- [ ] read CSAPP"


async def test_ctrl_r_leaves_a_repeating_line_alone(tmp_path: Path) -> None:
    path = today_note(tmp_path, "- [ ] gym every mon,wed 18:00")
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await pilot.press("up")
        await pilot.press("ctrl+r")
        await pilot.pause()
        assert app.buffer.lines[2] == "- [ ] gym every mon,wed 18:00"
        assert "nothing to rescue" in screen(app)


async def test_alt_r_archives_and_undo_brings_the_line_back(tmp_path: Path) -> None:
    path = today_note(tmp_path, "keep this one", "archive me")
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await pilot.press("up")
        assert app.buffer.cursor.line == 3
        await pilot.press("alt+r")
        await pilot.pause()

        assert "## archive" in app.buffer.lines
        archive = app.buffer.lines.index("## archive")
        assert app.buffer.lines[archive + 1] == "archive me"
        # The reader keeps their place: the caret stays at the vacated line's
        # neighbour, not at the archive section at the bottom.
        assert app.buffer.cursor.line == 3
        assert "archive me" not in app.buffer.lines[:archive]
        assert "moved to archive · ctrl-z undoes" in screen(app)

        await pilot.press("ctrl+z")
        await pilot.pause()
        assert app.buffer.lines[3] == "archive me"
        assert "## archive" not in app.buffer.lines
        assert app.buffer.cursor.line == 3
        assert "undone · ctrl-y redoes" in screen(app)


async def test_archive_and_undo_keep_the_viewport_and_the_caret(tmp_path: Path) -> None:
    body = tuple(f"- [ ] visible line {index:02d}" for index in range(40))
    path = today_note(tmp_path, *body)
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await pilot.press("ctrl+home")
        await pilot.press("pagedown", "pagedown")
        await pilot.pause()
        line = app.buffer.cursor.line
        assert 15 < line < len(app.buffer.lines) - 1, line
        before_scroll = app.scroll
        assert before_scroll > 0, "the note never scrolled, so there is nothing to keep"
        title = app.buffer.lines[line]

        await pilot.press("ctrl+g")
        await pilot.pause()
        assert "moved to archive · ctrl-z undoes" in screen(app)
        assert app.scroll == before_scroll
        assert app.buffer.cursor.line == line
        assert app.buffer.lines[line] != title, "a neighbour did not take the row"
        assert "## archive" in app.buffer.lines

        await pilot.press("ctrl+z")
        await pilot.pause()
        assert "undone · ctrl-y redoes" in screen(app)
        assert app.scroll == before_scroll
        assert app.buffer.cursor.line == line
        assert app.buffer.lines[line] == title
        assert "## archive" not in app.buffer.lines


async def test_alt_r_on_an_archived_line_brings_it_back_to_today(tmp_path: Path) -> None:
    path = today_note(tmp_path, "keep this one", "bring me back")
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await pilot.press("up")
        await pilot.press("alt+r")
        await pilot.pause()
        assert "## archive" in app.buffer.lines

        # The caret stayed on the vacated row's neighbour; walk to the archived
        # line before pressing archive again.
        await pilot.press("ctrl+end")
        await pilot.pause()
        await pilot.press("alt+r")
        await pilot.pause()
        assert app.buffer.lines.count("bring me back") == 1
        # Restored above the capture line, the last content line of today.
        assert app.buffer.lines[3] == "bring me back"
        assert app.buffer.lines[4] == ""
        # The viewport stays where the reader was standing: the vacated archive
        # row is gone, so the caret lands on the capture line above it.
        assert app.buffer.cursor.line == 4
        # The empty section is dropped, not left as a stub: one writer, one note.
        assert "## archive" not in app.buffer.lines
        assert "moved back to today · ctrl-z undoes" in screen(app)


# ---------------------------------------------------------------------------
# ctrl-f search
# ---------------------------------------------------------------------------


async def test_ctrl_f_finds_and_escape_selects_the_hit(tmp_path: Path) -> None:
    path = today_note(
        tmp_path,
        "- [ ] dentist today 14:00",
        "read the attention paper",
        "- [ ] dentist follow-up 12 dec",
    )
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await pilot.press("ctrl+f")
        await pilot.pause()
        assert app.search_open
        await type_text(pilot, "dentist")

        assert app.hits == [2, 4]
        assert app.hit_index == 0
        assert "find dentist" in screen(app)
        assert "1/2" in screen(app)

        await pilot.press("shift+enter")
        await pilot.pause()
        assert app.hit_index == 1
        assert app.buffer.cursor.line == 4
        assert "2/2" in screen(app)

        await pilot.press("ctrl+f")
        await pilot.pause()
        assert app.hit_index == 0
        assert app.buffer.cursor.line == 2

        await pilot.press("enter")
        await pilot.pause()
        assert app.hit_index == 1
        assert app.buffer.cursor.line == 4

        await pilot.press("escape")
        await pilot.pause()
        assert not app.search_open
        assert app.buffer.cursor.line == 4
        selected = app.buffer.selection()
        assert selected is not None
        assert app.buffer.selected_text() == "- [ ] dentist follow-up 12 dec"

        # Search ends in an edit: the next keystroke replaces the hit.
        await pilot.press("x")
        await pilot.pause()
        assert app.buffer.lines[4] == "x"


async def test_ctrl_f_with_no_match_returns_the_caret(tmp_path: Path) -> None:
    path = today_note(tmp_path, "read the attention paper", "- [ ] call nika")
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await pilot.press("up", "up")
        origin = app.buffer.cursor
        assert origin.line == 2

        await pilot.press("ctrl+f")
        await type_text(pilot, "zzzz")
        assert app.hits == []
        assert "no match · esc" in screen(app)

        await pilot.press("escape")
        await pilot.pause()
        assert not app.search_open
        assert app.buffer.cursor == origin


async def test_search_typing_never_edits_the_note(tmp_path: Path) -> None:
    path = today_note(tmp_path, "read the attention paper")
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        before = list(app.buffer.lines)
        await pilot.press("ctrl+f")
        await type_text(pilot, "attention")
        assert app.buffer.lines == before
        assert app.query == "attention"


# ---------------------------------------------------------------------------
# jumps and the rail
# ---------------------------------------------------------------------------


async def test_ctrl_t_returns_to_the_capture_line(tmp_path: Path) -> None:
    path = today_note(tmp_path, "- [ ] one", "- [ ] two", "- [ ] three")
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await pilot.press("ctrl+home")
        assert app.buffer.cursor.line == 0
        await pilot.press("ctrl+t")
        await pilot.pause()
        assert app.buffer.cursor.line == len(app.buffer.lines) - 1
        assert app.buffer.lines[-1] == ""


async def test_ctrl_n_jumps_to_the_next_rail_line(tmp_path: Path) -> None:
    path = today_note(tmp_path, "- [ ] dentist today 14:00", "read the attention paper")
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        rows = await until(lambda: app.rail.rows, "the rail never built")
        target = rows[0].line
        assert target == 2

        await pilot.press("ctrl+t")
        await pilot.pause()
        assert app.buffer.cursor.line == len(app.buffer.lines) - 1
        await pilot.press("ctrl+n")
        await pilot.pause()
        assert app.buffer.cursor.line == target


async def test_ctrl_n_reaches_stale_rows_and_the_strip_follows(tmp_path: Path) -> None:
    """At 80x24 the strip is a window, not the first three rail rows."""
    path = seeded(
        tmp_path,
        "## tue 24 nov",
        "- [ ] read CSAPP",
        "- [ ] clean desk",
        "",
        today_marker(datetime.now()),
        "- [ ] dentist today 14:00",
        "- [ ] apply today",
        "- [ ] standup fri 10:00",
        "- [ ] passport 13 dec",
        "",
    )
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await until(lambda: app.rail.rows, "the rail never built")
        stale = [row for row in app.rail.rows if row.section == "stale"]
        assert len(stale) == 2

        seen: set[int] = set()
        for _ in range(len(app.rail.rows)):
            await pilot.press("ctrl+n")
            await pilot.pause()
            row = app.rail.by_line(app.buffer.cursor.line)
            assert row is not None, "ctrl-n landed off the rail"
            seen.add(row.line)
            rows = screen(app).splitlines()
            rule = max(
                index
                for index, line in enumerate(rows)
                if line.strip() and set(line.strip()) == {"─"}
            )
            strip = "\n".join(rows[rule - 3 : rule])
            assert row.title in strip, "the strip does not show the caret's row"
        assert {row.line for row in stale} <= seen


# ---------------------------------------------------------------------------
# undo, save, quit
# ---------------------------------------------------------------------------


async def test_ctrl_n_walks_the_rail_in_rail_order(tmp_path: Path) -> None:
    """Overdue comes first, even when its note line is lower than today's."""
    path = seeded(
        tmp_path,
        "## tue 24 nov",
        "- [ ] read CSAPP",
        "- [ ] renew passport 2026-11-30",
        "",
        today_marker(datetime.now()),
        "- [ ] dentist today 14:00",
        "- [ ] apply today",
        "",
    )
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        rows = await until(lambda: app.rail.rows, "the rail never built")
        assert rows[0].section == "overdue"

        await pilot.press("ctrl+n")
        await pilot.pause()
        assert app.buffer.cursor.line == rows[0].line
        assert rows[0].line == app.buffer.lines.index("- [ ] renew passport 2026-11-30")


async def test_ctrl_d_says_when_it_only_promoted(tmp_path: Path) -> None:
    app = NoteApp(tmp_path / "helm.md")
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await type_text(pilot, "read the attention paper")
        await pilot.press("ctrl+d")
        await pilot.pause()
        assert app.buffer.lines[1] == "- [ ] read the attention paper"
        assert "promoted · ctrl-d completes" in screen(app)


async def test_undo_and_redo_round_trip(tmp_path: Path) -> None:
    app = NoteApp(tmp_path / "helm.md")
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await type_text(pilot, "read the paper")
        await pilot.press("ctrl+d")
        await pilot.pause()
        assert app.buffer.lines[1] == "- [ ] read the paper"

        await pilot.press("ctrl+z")
        await pilot.pause()
        assert app.buffer.lines[1] == "read the paper"

        await pilot.press("alt+z")
        await pilot.pause()
        assert app.buffer.lines[1] == "- [ ] read the paper"


async def test_undo_steps_back_through_a_typed_word(tmp_path: Path) -> None:
    app = NoteApp(tmp_path / "helm.md")
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await type_text(pilot, "abc")
        # v0.5: a word is one undo step, not one character (P0.3).
        await pilot.press("ctrl+z")
        await pilot.pause()
        assert app.buffer.lines[1] == ""
        await pilot.press("ctrl+y")
        await pilot.pause()
        assert app.buffer.lines[1] == "abc"

        # The next word is its own step: the space after "abc" closes the run,
        # so one ctrl-z takes "def" and leaves the rest of the line.
        await type_text(pilot, " def")
        assert app.buffer.lines[1] == "abc def"
        await pilot.press("ctrl+z")
        await pilot.pause()
        assert app.buffer.lines[1] == "abc "


async def test_alt_a_selects_the_line_and_typing_replaces_it(tmp_path: Path) -> None:
    app = NoteApp(tmp_path / "helm.md")
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await type_text(pilot, "read the paper")
        # v0.5: ctrl-a is select all; alt-a is the line, as 0.4.2 had it (P1.3).
        await pilot.press("alt+a")
        await pilot.pause()
        assert app.buffer.selected_text() == "read the paper"
        assert not any(line.startswith("a") for line in app.buffer.lines)
        await pilot.press("x")
        await pilot.pause()
        assert app.buffer.lines[1] == "x"


async def test_the_ends_of_the_note_are_reachable(tmp_path: Path) -> None:
    path = today_note(tmp_path, "- [ ] one", "- [ ] two")
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await pilot.press("ctrl+end")
        await pilot.pause()
        assert app.buffer.cursor == Pos(len(app.buffer.lines) - 1, 0)
        await pilot.press("ctrl+home")
        await pilot.pause()
        assert app.buffer.cursor == Pos(0, 0)
        await pilot.press("pageup")
        await pilot.pause()
        assert app.buffer.cursor == Pos(0, 0)


async def test_paging_and_alt_arrows_move_the_caret(tmp_path: Path) -> None:
    body = tuple(f"- [ ] line {index}" for index in range(40))
    path = today_note(tmp_path, *body)
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await pilot.press("ctrl+home")
        await pilot.press("pagedown")
        await pilot.pause()
        paged = app.buffer.cursor.line
        assert paged > 10
        await pilot.press("alt+down")
        await pilot.pause()
        assert app.buffer.cursor.line == paged + 6
        await pilot.press("alt+up")
        await pilot.pause()
        assert app.buffer.cursor.line == paged


async def test_ctrl_s_saves_now(tmp_path: Path) -> None:
    path = tmp_path / "helm.md"
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await type_text(pilot, "saved by ctrl-s")
        await pilot.press("ctrl+s")
        await pilot.pause()
        await until(
            lambda: "saved by ctrl-s" in text_of(path),
            "ctrl-s did not write the note",
        )
        assert not app.dirty


async def test_ctrl_q_exits_zero_and_saves(tmp_path: Path) -> None:
    path = tmp_path / "helm.md"
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await type_text(pilot, "survive the quit")
        await pilot.press("ctrl+q")
        await pilot.pause()

    assert app.return_code == 0
    assert "survive the quit" in text_of(path)


# ---------------------------------------------------------------------------
# the keys card and the resize notice
# ---------------------------------------------------------------------------


async def test_keys_card_opens_and_any_key_closes_it(tmp_path: Path) -> None:
    app = NoteApp(tmp_path / "helm.md")
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await pilot.press("ctrl+/")
        await pilot.pause()
        assert app.card
        assert "KEYS" in screen(app)

        await pilot.press("x")
        await pilot.pause()
        assert not app.card
        assert "KEYS" not in screen(app)
        # The key that closed the card is not typed into the note.
        assert app.buffer.lines[1] == ""


async def test_f1_opens_the_same_card(tmp_path: Path) -> None:
    app = NoteApp(tmp_path / "helm.md")
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await pilot.press("f1")
        await pilot.pause()
        assert "KEYS" in screen(app)


async def test_resize_below_the_minimum_shows_the_notice_and_comes_back(
    tmp_path: Path,
) -> None:
    app = NoteApp(tmp_path / "helm.md")
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        before = list(app.buffer.lines)
        await pilot.resize_terminal(50, 16)
        await pilot.pause()
        notice = screen(app)
        assert "needs 60x18" in notice
        assert len(notice.split("\n")) == 16
        # Below the minimum the notice owns the screen: keys never reach the note.
        await type_text(pilot, "x")
        assert app.buffer.lines == before
        assert screen(app) == notice

        await pilot.resize_terminal(80, 24)
        await pilot.pause()
        assert_exact(app, 80, 24)


async def test_resize_to_every_reference_size_stays_exact(tmp_path: Path) -> None:
    app = NoteApp(tmp_path / "helm.md")
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        for width, height in ((60, 18), (120, 40), (80, 24)):
            await pilot.resize_terminal(width, height)
            await pilot.pause()
            assert_exact(app, width, height)


# ---------------------------------------------------------------------------
# demo mode, ctrl-l
# ---------------------------------------------------------------------------


async def test_demo_mode_never_touches_the_real_path(tmp_path: Path) -> None:
    path = tmp_path / "helm.md"
    app = NoteApp(path, demo=True)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        assert_exact(app, 120, 40)
        assert "- [ ] dentist today 14:00 #health" in app.buffer.lines
        await pilot.press("ctrl+t")
        await type_text(pilot, "typed in the demo")
        await pilot.press("ctrl+s")
        await pilot.pause()
        assert app.demo
        assert not path.exists()


async def test_missing_note_is_a_new_note_not_an_error(tmp_path: Path) -> None:
    app = NoteApp(tmp_path / "helm.md")
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        assert app.error is None
        assert app.buffer.lines == [today_marker(datetime.now()), ""]
        assert "note unavailable" not in screen(app)


async def test_unreadable_note_shows_the_designed_error(tmp_path: Path) -> None:
    path = tmp_path / "helm.md"
    path.mkdir()  # a directory is not a note
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        assert app.read_only
        assert app.error is not None
        assert app.error.splitlines()[0] == "note unavailable · ctrl-l retry"
        assert str(path) in app.error
        assert "note unavailable" in screen(app)
        # Read-only, not a live editor: no key reaches the buffer, no save runs.
        assert_exact(app, 80, 24)
        before = list(app.buffer.lines)
        await type_text(pilot, "still typeable")
        assert app.buffer.lines == before
        await pilot.press("ctrl+s")
        await pilot.pause()
        assert app.read_only
        assert "note unavailable" in (app.error or "")
        assert not app.dirty


async def test_ctrl_l_with_unsaved_edits_refuses_to_discard_them(tmp_path: Path) -> None:
    path = today_note(tmp_path, "- [ ] one")
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await type_text(pilot, "unsaved")
        await pilot.press("ctrl+l")
        await pilot.pause()
        assert app.message == "unsaved changes · ctrl-s saves first"
        assert "unsaved changes · ctrl-s saves first" in screen(app)
        assert app.buffer.lines[-1] == "unsaved"


async def test_ctrl_l_reloads_a_clean_buffer(tmp_path: Path) -> None:
    path = today_note(tmp_path, "- [ ] one")
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        path.write_text(
            "\n".join([today_marker(datetime.now()), "", "- [ ] from another editor"]) + "\n",
            encoding="utf-8",
        )
        await pilot.press("ctrl+l")
        await until(
            lambda: "- [ ] from another editor" in app.buffer.lines,
            "ctrl-l did not reload the file",
        )
        assert app.buffer.cursor.line == app.capture
        assert not app.dirty


async def test_the_app_geometry_matches_the_frame_at_every_size(tmp_path: Path) -> None:
    """The buffer must wrap at the same cell the renderer does."""
    expected = {60: (54, 10), 80: (74, 15), 120: (75, 35)}
    app = NoteApp(tmp_path / "helm.md")
    async with app.run_test(size=(60, 18)) as pilot:
        await pilot.pause()
        for width, height in ((60, 18), (80, 24), (120, 40)):
            await pilot.resize_terminal(width, height)
            await pilot.pause()
            assert (app._text_width(), app._viewport_rows()) == expected[width]
            assert_exact(app, width, height)


# ---------------------------------------------------------------------------
# the scroll margin (P0.4): context at the edge, collapsed at the ends
# ---------------------------------------------------------------------------


def long_note(tmp_path: Path, count: int = 60) -> Path:
    """Today's marker, a blank, then enough one-row lines to scroll."""
    return today_note(tmp_path, *(f"- [ ] line {index:02d}" for index in range(count)))


async def test_the_shell_hands_the_margin_to_the_frame(
    tmp_path: Path,
) -> None:
    """Drive the caret down with real keys; the shell must scroll, not the test.

    ``_paint_now`` passes ``_scroll_margin()`` into ``render_frame``; forcing
    that handoff to zero leaves the caret on the bottom edge and fails here.
    """
    path = long_note(tmp_path)
    app = NoteApp(path)
    async with app.run_test(size=(60, 18)) as pilot:
        await pilot.pause()
        for width, height, margin in ((60, 18, 2), (80, 24, 3), (120, 40, 3)):
            await pilot.resize_terminal(width, height)
            await pilot.pause()
            body_rows = app._viewport_rows()
            assert app._scroll_margin() == margin
            top = app.frame.rows[0].screen_row

            await pilot.press("ctrl+home")
            await pilot.pause()
            assert app.frame.scroll == 0

            # Enough real down presses to leave the top and reach the band.
            await pilot.press(*["down"] * (body_rows + 10))
            await pilot.pause()
            assert app.frame.scroll > 0, (width, height)
            assert app.frame.caret is not None
            assert app.frame.caret[0] == top + body_rows - 1 - margin, (width, height)
            assert app.frame.caret[0] < top + body_rows - 1

            # Typing in that band keeps the same margin: the frame, not the
            # test, decided where the caret sits.
            await pilot.press("x")
            await pilot.pause()
            assert app.frame.caret is not None
            assert app.frame.caret[0] == top + body_rows - 1 - margin, (width, height)
            assert_exact(app, width, height)


async def test_the_first_and_last_line_still_sit_on_the_edge(tmp_path: Path) -> None:
    path = long_note(tmp_path)
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        body_rows = app._viewport_rows()
        top = app.frame.rows[0].screen_row

        await pilot.press("ctrl+home")
        await pilot.pause()
        assert app.frame.scroll == 0
        assert app.frame.caret is not None and app.frame.caret[0] == top

        await pilot.press("ctrl+end")
        await pilot.pause()
        assert app.frame.caret is not None
        assert app.frame.caret[0] == top + body_rows - 1
        assert app.frame.scroll == len(app.buffer.lines) - body_rows
        assert_exact(app, 80, 24)


async def test_a_read_only_note_and_the_card_have_no_margin(tmp_path: Path) -> None:
    path = tmp_path / "helm.md"
    path.mkdir()
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        assert app.read_only
        assert app._scroll_margin() == 0
        assert_exact(app, 80, 24)

    app = NoteApp(tmp_path / "note.md")
    async with app.run_test(size=(60, 18)) as pilot:
        await pilot.pause()
        await pilot.press("ctrl+/")
        await pilot.pause()
        assert app.card
        assert app._scroll_margin() == 0
        assert_exact(app, 60, 18)


# ---------------------------------------------------------------------------
# today is the last matching marker, not the first
# ---------------------------------------------------------------------------


async def test_today_is_the_last_matching_marker_not_the_first(tmp_path: Path) -> None:
    """A note spanning a year repeats `## fri 04 dec`; the later block is today."""
    marker = today_marker(datetime.now())
    path = seeded(
        tmp_path,
        marker,
        "- [ ] old thing",
        "",
        marker,
        "- [ ] today one",
        "",
    )
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        last = len(app.buffer.lines) - 1
        assert app.buffer.lines[0] == marker and app.buffer.lines[3] == marker
        assert app.capture == last
        assert app.buffer.cursor.line == last
        assert app._capture_row() == last

        await pilot.press("ctrl+home")
        await pilot.press("ctrl+t")
        await pilot.pause()
        assert app.buffer.cursor.line == last

        await type_text(pilot, "new thought")
        await pilot.press("enter")
        await pilot.pause()
        assert app.buffer.lines[last] == "new thought"
        assert app.buffer.lines[last + 1] == ""
        assert app.buffer.cursor.line == last + 1
        # The older block is untouched: the line went to the end of today's.
        assert app.buffer.lines[:4] == [marker, "- [ ] old thing", "", marker]
