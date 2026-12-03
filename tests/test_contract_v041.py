"""The v0.4.1 contract: one test per defect the four reviewers reproduced.

These tests are written before the implementation, on purpose. They name the
behaviour in ``docs/V041-CONTRACT.md`` and are the only synchronisation point
between the data, core, app and frame streams. None of them may be deleted,
skipped or loosened.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import pytest
from rich.cells import cell_len
from textual import events
from textual.pilot import Pilot

from helm import note as note_mod
from helm import noteapp as noteapp_mod
from helm import noteui, textutil
from helm.note import Note, today_marker
from helm.noteapp import NoteApp
from helm.notebuf import Buffer, Pos
from helm.noterail import Rail, build_rail
from helm.noteui import GHOST, render_frame

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
NOW = datetime(2026, 12, 3, 9, 41)

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


# ---------------------------------------------------------------------------
# helpers, copied in spirit from the app tests: real files, real frames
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


def plain(frame) -> str:
    return "\n".join(line.plain for line in frame.lines)


def exact(frame, width: int, height: int) -> None:
    assert len(frame.lines) == height
    for index, line in enumerate(frame.lines):
        assert cell_len(line.plain) == width, (index, cell_len(line.plain), line.plain)


# ---------------------------------------------------------------------------
# 1. a failed load is read-only, not an empty note to overwrite
# ---------------------------------------------------------------------------


@pytest.mark.skipif(
    hasattr(os, "geteuid") and os.geteuid() == 0,
    reason="root can read a chmod 000 file; the guard cannot be reproduced",
)
async def test_a_chmod_000_note_is_read_only_and_unchanged(tmp_path: Path) -> None:
    path = seeded(tmp_path, "## thu 03 dec", "- [ ] keep this line")
    before = path.read_bytes()
    path.chmod(0o000)
    try:
        app = NoteApp(path)
        async with app.run_test(size=(60, 18)) as pilot:
            await pilot.pause()
            assert getattr(app, "read_only", False), "a failed load must set read_only"
            await pilot.press("x")
            await pilot.press("ctrl+s")
            await pilot.pause()
            frame = app.painted()
            assert "note unavailable" in frame
            assert GHOST not in frame
            assert "▌" not in frame
            await pilot.press("ctrl+q")
            await pilot.pause()
    finally:
        path.chmod(0o600)
    assert path.read_bytes() == before


def test_note_load_records_the_error_instead_of_inventing_content(tmp_path: Path) -> None:
    path = tmp_path / "helm.md"
    path.mkdir()
    note = Note.load(path)
    assert note.load_error, "a directory is not an empty note"
    assert note.lines() == []


# ---------------------------------------------------------------------------
# 2. one writer: refuse to save over a file that changed underneath
# ---------------------------------------------------------------------------


def test_save_refuses_a_file_changed_on_disk(tmp_path: Path) -> None:
    path = seeded(tmp_path, "one")
    note = Note.load(path)
    path.write_text("someone else wrote this\n", encoding="utf-8")
    with pytest.raises(note_mod.NoteChangedOnDisk):
        note.save(["clobber the other writer"])
    assert path.read_text(encoding="utf-8") == "someone else wrote this\n"


# ---------------------------------------------------------------------------
# 3. ctrl-d is atomic on the line, not a select-all dance
# ---------------------------------------------------------------------------


def test_replace_line_is_one_undo_step_and_restores_bytes() -> None:
    buffer = Buffer.from_lines(["ship the par"], Pos(0, 8))
    before = list(buffer.lines)
    buffer.replace_line(0, "- [ ] ship the par", 8)
    assert buffer.lines == ["- [ ] ship the par"]
    assert buffer.cursor == Pos(0, 8)
    buffer.undo()
    assert buffer.lines == before
    assert buffer.cursor == Pos(0, 8)


# ---------------------------------------------------------------------------
# 4. no control byte reaches a frame; width stays exact
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("width", "height"), [(60, 18), (80, 24), (120, 40)])
def test_control_bytes_never_reach_a_frame(width: int, height: int) -> None:
    lines = [
        "## thu 03 dec",
        "",
        "wipe\x1b[2Jthe header",
        "leave\x1b[?1049lthe alt screen",
        "tab\there",
        "bell\x07",
    ]
    rail = build_rail(lines, NOW)
    frame = render_frame(lines, Pos(1, 0), None, rail, NOW, width, height)
    text = plain(frame)
    assert "\x1b" not in text
    assert "\x07" not in text
    exact(frame, width, height)


# ---------------------------------------------------------------------------
# 5. joiners and separators survive a round trip
# ---------------------------------------------------------------------------


def test_unicode_round_trips_through_the_note_and_the_buffer(tmp_path: Path) -> None:
    family = "👨‍👩‍👧‍👦"
    persian = "می‌خواهم"
    separator = "before\u2028after"
    combining = "e\u0301"
    expected = family + "\n" + persian + "\n" + separator + "\n" + combining
    path = tmp_path / "helm.md"
    path.write_text(expected + "\n", encoding="utf-8")

    note = Note.load(path)
    assert note.lines() == [family, persian, separator, combining]
    note.save(note.lines())
    assert path.read_text(encoding="utf-8") == expected + "\n"

    buffer = Buffer.from_lines([""], Pos(0, 0))
    buffer.insert(expected)
    assert buffer.lines == [family, persian, separator, combining]


def test_the_sanitiser_keeps_joiners_and_drops_controls() -> None:
    sanitize = textutil.sanitize_text
    assert sanitize("a\u200db") == "a\u200db"
    assert sanitize("a\u200cb\u200b") == "a\u200cb\u200b"
    assert sanitize("a\u2028b") == "a\u2028b"
    assert sanitize("a\tb") == "a  b"
    assert sanitize("a\x1b[2Jb") == "a[2Jb"


# ---------------------------------------------------------------------------
# 6. alt chords must not type the letter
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
        assert not any(line.startswith("r") for line in app.buffer.lines)

        await pilot.press("ctrl+z")
        await pilot.pause()
        assert "## archive" not in app.buffer.lines

        await pilot.press("alt+z")
        await pilot.pause()
        assert "## archive" in app.buffer.lines
        assert not any(line.startswith("z") for line in app.buffer.lines)

        # Terminal-proof chords do the same job. The caret stayed on the
        # vacated row, so walk to the archived line first.
        await pilot.press("ctrl+end")
        await pilot.pause()
        await pilot.press("ctrl+g")
        await pilot.pause()
        assert "## archive" not in app.buffer.lines
        assert not any(line.startswith("g") for line in app.buffer.lines)

        await pilot.press("ctrl+z")
        await pilot.pause()
        await pilot.press("ctrl+y")
        await pilot.pause()
        assert "## archive" not in app.buffer.lines
        assert not any(line.startswith("y") for line in app.buffer.lines)


# ---------------------------------------------------------------------------
# 7. the resize notice must not eat keys
# ---------------------------------------------------------------------------


async def test_resize_below_minimum_swallows_keys_and_says_ctrl_q(tmp_path: Path) -> None:
    app = NoteApp(tmp_path / "helm.md")
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await pilot.resize_terminal(50, 16)
        await pilot.pause()
        before = list(app.buffer.lines)
        notice = app.painted()
        assert "ctrl-q" in notice
        assert "press q" not in notice

        await pilot.press("q", "x", "enter")
        await pilot.pause()
        assert app.buffer.lines == before
        assert app.painted() == notice

        await pilot.press("ctrl+q")
        await pilot.pause()
    assert app.return_code == 0


# ---------------------------------------------------------------------------
# 8. search under three characters is silent, not "no match"
# ---------------------------------------------------------------------------


async def test_search_floor_is_silent_until_three_characters(tmp_path: Path) -> None:
    path = today_note(tmp_path, "- [ ] call mom friday")
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await pilot.press("ctrl+f")
        await type_text(pilot, "mo")
        assert app.hits == []
        frame = app.painted()
        assert "find mo" in frame
        assert "no match" not in frame

        await type_text(pilot, "m")
        assert app.query == "mom"
        assert app.hits == [2]
        assert "1/1" in app.painted()


# ---------------------------------------------------------------------------
# 9. bracketed paste keeps its shape
# ---------------------------------------------------------------------------


async def test_a_fifty_line_paste_keeps_its_shape(tmp_path: Path) -> None:
    path = tmp_path / "helm.md"
    pasted = [f"pasted line {index:02d}" for index in range(50)]
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        app.post_message(events.Paste("\n".join(pasted)))
        await until(
            lambda: app.buffer.lines[1:] and len(app.buffer.lines) >= 52,
            "the paste never reached the buffer",
        )
        assert app.buffer.lines[1] == ""
        assert app.buffer.lines[2:52] == pasted
        await pilot.press("ctrl+s")
        await until(lambda: "pasted line 49" in path.read_text(encoding="utf-8"), "paste not saved")
        assert path.read_text(encoding="utf-8").splitlines()[2:52] == pasted


# ---------------------------------------------------------------------------
# 10. autosave is not a trailing debounce only
# ---------------------------------------------------------------------------


def test_autosave_max_interval_is_at_most_one_second() -> None:
    assert noteapp_mod.AUTOSAVE_MAX <= 1.0


async def test_continuous_typing_still_saves_inside_the_max_interval(tmp_path: Path) -> None:
    path = tmp_path / "helm.md"
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        typed = ""
        for char in "continuous typing never pauses":
            await pilot.press("space" if char == " " else char)
            typed += char
            await asyncio.sleep(0.05)
        await until(
            lambda: typed in (path.read_text(encoding="utf-8") if path.exists() else ""),
            "continuous typing was never flushed before the max interval",
            timeout=1.5,
        )


# ---------------------------------------------------------------------------
# 11. add on a bad path is a CLI error, not a traceback
# ---------------------------------------------------------------------------


def run_helm(*args: str, note: Path) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(SRC)
    env["HELM_NOTE"] = str(note)
    return subprocess.run(
        [sys.executable, "-m", "helm", *args],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


def test_add_on_a_directory_exits_2_with_one_line(tmp_path: Path) -> None:
    directory = tmp_path / "a-directory"
    directory.mkdir()
    result = run_helm("add", "one line", note=directory)
    assert result.returncode == 2
    assert "Traceback" not in result.stderr
    assert len([line for line in result.stderr.splitlines() if line.strip()]) == 1
    assert "cannot write" in result.stderr


# ---------------------------------------------------------------------------
# 12. search narrows the rail
# ---------------------------------------------------------------------------


def test_search_narrows_the_wide_rail_to_the_hits() -> None:
    lines = [
        "## thu 03 dec",
        "",
        "- [ ] dentist today 14:00",
        "- [ ] pay rent today",
    ]
    rail = build_rail(lines, NOW)
    frame = render_frame(
        lines,
        Pos(1, 0),
        None,
        rail,
        NOW,
        120,
        40,
        query="dentist",
        hits=[2],
        hit_index=0,
        search_open=True,
    )
    text = plain(frame)
    # The body still shows the non-match (dimmed in place); the rail is the
    # projection that narrows to the hit.
    assert "pay rent" in text
    panel_start = 2 + (120 - 4 - 37)
    panel = "\n".join(line.plain[panel_start:] for line in frame.lines[3:38])
    assert "dentist" in panel
    assert "pay rent" not in panel


# ---------------------------------------------------------------------------
# 13. typing never depends on the length of the note
# ---------------------------------------------------------------------------


def test_typing_at_the_last_line_and_the_first_is_under_budget() -> None:
    cache_type = noteui.RenderCache
    lines = ["## thu 03 dec", ""] + [
        f"line {index} of a very long note" for index in range(50_000)
    ]
    cache = cache_type.build(lines, NOW)
    rail = Rail(())

    for cursor in (Pos(len(lines) - 1, 0), Pos(1, 0)):
        samples: list[float] = []
        for _ in range(80):
            started = time.perf_counter()
            frame = render_frame(
                lines,
                cursor,
                None,
                rail,
                NOW,
                80,
                24,
                cache=cache,
            )
            samples.append((time.perf_counter() - started) * 1000.0)
        samples.sort()
        p95 = samples[int(len(samples) * 0.95) - 1]
        assert len(frame.lines) == 24
        assert p95 < 16.7, f"p95 {p95:.2f} ms at line {cursor.line}"
