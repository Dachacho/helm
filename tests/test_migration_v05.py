"""The v0.5 model pivot: chronological order, capture at the end, one rewrite.

A v0.4 note was newest-first. The first v0.5 open reverses its day blocks and
each day's lines in memory, paints that note immediately, and writes the same
non-blank lines back once from a worker. These tests prove the rewrite is
honest (nothing is lost, the archive stays last), idempotent (a chronological
note is never touched again), and safe (an unreadable note is never written).
"""

from __future__ import annotations

import asyncio
import os
from collections import Counter
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import pytest
from textual.pilot import Pilot

from helm.__main__ import add_line
from helm.note import Note, needs_reorder, reorder_lines, today_marker
from helm.noteapp import REORDER_FAILED, REORDER_MESSAGE, NoteApp
from helm.notebuf import Pos

pytestmark = pytest.mark.anyio

NOW = datetime(2026, 12, 3, 9, 41)


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


#: A v0.4 note: today's block first, an older block below, archive at the
#: bottom. Inside a day the v0.4 rule put the newest line first.
NEWEST_FIRST = [
    today_marker(NOW),
    "",
    "- [ ] today one",
    "- [ ] today two",
    "",
    "## tue 24 nov",
    "- [ ] old one",
    "read the old paper",
    "",
    "## archive",
    "- [ ] archived",
]


def nonblank(lines: list[str]) -> list[str]:
    return [line for line in lines if line.strip()]


async def until[T](check: Callable[[], T], message: str, timeout: float = 3.0) -> T:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while loop.time() < deadline:
        value = check()
        if value:
            return value
        await asyncio.sleep(0.01)
    raise AssertionError(message)


async def type_text(pilot: Pilot[None], text: str) -> None:
    for char in text:
        await pilot.press("space" if char == " " else char)
    await pilot.pause()


def seeded(tmp_path: Path, *lines: str) -> Path:
    path = tmp_path / "helm.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# the pure helpers
# ---------------------------------------------------------------------------


def test_detection_reads_a_newest_first_note_and_ignores_its_reordered_result() -> None:
    assert needs_reorder(NEWEST_FIRST, NOW)
    chronological = reorder_lines(NEWEST_FIRST, NOW)
    assert needs_reorder(chronological, NOW) is False, "the check is not idempotent"


def test_reorder_is_chronological_and_keeps_the_archive_last() -> None:
    body = reorder_lines(NEWEST_FIRST, NOW)
    assert nonblank(body) == [
        "## tue 24 nov",
        "read the old paper",
        "- [ ] old one",
        today_marker(NOW),
        "- [ ] today two",
        "- [ ] today one",
        "## archive",
        "- [ ] archived",
    ]
    assert body[-1] == "- [ ] archived"
    assert body.index("## archive") > body.index(today_marker(NOW))


def test_reorder_preserves_every_non_blank_line() -> None:
    body = reorder_lines(NEWEST_FIRST, NOW)
    assert Counter(nonblank(body)) == Counter(nonblank(NEWEST_FIRST))


def test_add_writes_in_the_last_same_date_block(tmp_path: Path) -> None:
    """``helm add`` uses the same last-marker rule as the app's capture line."""
    path = seeded(
        tmp_path,
        "## thu 03 dec",
        "- [ ] old",
        "",
        "## wed 03 dec",
        "- [ ] today",
    )
    add_line(path, "- [ ] x", NOW)
    lines = path.read_text(encoding="utf-8").splitlines()
    assert lines[-1] == "- [ ] x"
    assert lines.index("- [ ] old") < lines.index("- [ ] today") < lines.index("- [ ] x")


def test_a_chronological_note_is_untouched() -> None:
    chronological = [
        "## tue 24 nov",
        "- [ ] old one",
        "",
        today_marker(NOW),
        "- [ ] today one",
        "",
    ]
    assert needs_reorder(chronological, NOW) is False
    assert reorder_lines(chronological, NOW) == chronological


def test_a_single_day_note_is_untouched() -> None:
    single = [today_marker(NOW), "- [ ] one", "- [ ] two", ""]
    assert needs_reorder(single, NOW) is False
    assert reorder_lines(single, NOW) == single


def test_a_note_with_no_markers_is_untouched() -> None:
    prose = ["read the paper", "- [ ] one", ""]
    assert needs_reorder(prose, NOW) is False
    assert reorder_lines(prose, NOW) == prose


def test_an_unordered_note_is_left_alone() -> None:
    mixed = ["## tue 24 nov", "- [ ] a", "## thu 03 dec", "- [ ] b", "## wed 02 dec", "- [ ] c"]
    assert needs_reorder(mixed, NOW) is False


def test_a_failed_load_is_never_reordered(tmp_path: Path) -> None:
    directory = tmp_path / "not-a-note"
    directory.mkdir()
    note = Note.load(directory)
    assert note.load_error
    assert needs_reorder(note.lines(), NOW) is False
    assert reorder_lines(note.lines(), NOW) == []
    assert list(directory.iterdir()) == []


@pytest.mark.skipif(
    hasattr(os, "geteuid") and os.geteuid() == 0,
    reason="root can read a chmod 000 file; the guard cannot be reproduced",
)
async def test_an_unreadable_newest_first_note_is_never_rewritten(tmp_path: Path) -> None:
    path = seeded(tmp_path, *NEWEST_FIRST)
    before = path.read_bytes()
    path.chmod(0o000)
    try:
        app = NoteApp(path)
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            assert app.read_only
            assert app._reorder_pending is False
            await asyncio.sleep(0.1)
    finally:
        path.chmod(0o600)
    assert path.read_bytes() == before, "an unreadable note was rewritten"


# ---------------------------------------------------------------------------
# the app: reorder in memory first, write once in a worker
# ---------------------------------------------------------------------------


async def test_open_reorders_in_memory_and_rewrites_the_file_once(tmp_path: Path) -> None:
    path = seeded(tmp_path, *NEWEST_FIRST)
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        assert app.buffer.lines.index("## tue 24 nov") < app.buffer.lines.index(
            today_marker(datetime.now())
        )
        assert app.buffer.lines[app.capture] == ""
        assert app.buffer.lines[-2:] == ["## archive", "- [ ] archived"]
        assert app.message == REORDER_MESSAGE
        assert "note reordered to read top-down" in app.painted()

        await until(
            lambda: path.read_text(encoding="utf-8").splitlines()[0] == "## tue 24 nov",
            "the reordered note never reached the disk",
        )
        assert path.read_text(encoding="utf-8").splitlines() == app.buffer.lines

    stamp = path.stat().st_mtime_ns
    # A second open finds a chronological note: no message, no worker, no write.
    again = NoteApp(path)
    async with again.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        assert again._reorder_pending is False
        assert again.message is None
        await asyncio.sleep(0.1)
        assert path.stat().st_mtime_ns == stamp, "a second open rewrote the note"


async def test_a_failed_rewrite_keeps_the_chronological_buffer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = seeded(tmp_path, *NEWEST_FIRST)
    before = path.read_bytes()

    def boom(self: Note, lines: object, *, force: bool = False) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(Note, "save", boom)
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await until(lambda: app.message == REORDER_FAILED, "the failure was not reported")
        assert "note reordered in memory · not saved" in app.painted()
        assert app.buffer.lines[0] == "## tue 24 nov"
        assert path.read_bytes() == before, "a failed rewrite changed the file"


# ---------------------------------------------------------------------------
# capture: the last line of today's block, above the archive
# ---------------------------------------------------------------------------


async def test_typing_at_capture_leaves_it_last_and_reopens_there(tmp_path: Path) -> None:
    path = seeded(
        tmp_path,
        "## tue 24 nov",
        "- [ ] old one",
        "",
        today_marker(datetime.now()),
        "",
        "## archive",
        "- [ ] archived",
    )
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        assert app.capture == 4

        await type_text(pilot, "first")
        await pilot.press("enter")
        await type_text(pilot, "second")
        await pilot.press("enter")
        await pilot.pause()

        lines = app.buffer.lines
        assert lines[4:6] == ["first", "second"]
        assert lines[6] == ""
        assert lines[7] == "## archive"
        assert lines[8] == "- [ ] archived"
        assert app.buffer.cursor == Pos(6, 0)

        await pilot.press("ctrl+s")
        await until(
            lambda: "second" in path.read_text(encoding="utf-8"),
            "the typed lines never reached the disk",
        )

    reopened = NoteApp(path)
    async with reopened.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        lines = reopened.buffer.lines
        assert lines.index("first") < lines.index("second")
        assert reopened.capture == lines.index("## archive") - 1
        assert lines[reopened.capture] == ""
        assert reopened.buffer.cursor == Pos(reopened.capture, 0)
        assert reopened.capture == len(lines) - 3
        assert lines[-2:] == ["## archive", "- [ ] archived"]
