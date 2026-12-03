"""The Textual shell: one note, its rail, and nothing else.

The note is the product. This module is the thin skin that turns key events into
:class:`helm.notebuf.Buffer` mutations and paints :func:`helm.noteui.render_frame`
into a single full-screen widget. There is no mode: printable keys type, actions
are ``ctrl``/``alt`` chords, and the editor is always live.

Three pieces of state, in order of authority:

* ``self.buffer`` — the lines being edited. Every mutation goes through the
  buffer, so every mutation is undoable and the caret is always clamped.
* ``self.rail`` — a read-only projection of those lines. It is built off the UI
  thread and patched in; the widget never waits for it.
* ``self.frame`` — the last composed screen, exactly the terminal's size.

I/O rules: the initial load happens on mount (``Note.load`` then
``ensure_capture``) because the note must be on screen before anything else
runs; every later read and write goes through ``asyncio.to_thread`` so typing
never waits on a disk. Saving is debounced 0.4 s and also happens on quit; the
rail is rebuilt 0.25 s after the last edit, in a worker.

Demo mode (:class:`NoteApp` with ``demo=True``) builds the sample note from the
clock and never touches its own path; the file is never read and never written.
"""

from __future__ import annotations

import asyncio
import os
import stat
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import ClassVar

from rich.text import Text
from textual import events, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.css.query import NoMatches
from textual.geometry import Offset
from textual.widgets import Static

from .note import (
    ARCHIVE_MARKER,
    Note,
    archive_lines,
    complete_text,
    ensure_capture,
    parse_marker,
    rescue_text,
    search_lines,
    unarchive_lines,
)
from .notebuf import Buffer, Pos
from .noterail import Rail, build_rail
from .noteui import (
    PAD,
    PANEL_MIN_WIDTH,
    PANEL_WIDTH,
    STRIP_MIN_WIDTH,
    STRIP_ROWS,
    STRIP_ROWS_SMALL,
    Frame,
    render_frame,
)

#: Autosave delay after the last keystroke. The brief's 400 ms.
AUTOSAVE_SECONDS = 0.4
#: The rail is rebuilt after the note has been idle this long.
RAIL_SECONDS = 0.25
#: Rebuild on the next turn of the loop (a zero-delay Textual timer divides by zero).
RAIL_NOW = 0.01
#: The header clock is repainted twice a minute.
CLOCK_SECONDS = 30
#: Six visual lines for ``alt``-arrow, as the interaction note specifies.
JUMP_LINES = 6
#: ``tab`` inserts spaces; it never moves focus.
TAB_SPACES = "  "

#: Every spelling a terminal may use for the keys card.
CARD_KEYS = frozenset({"ctrl+/", "ctrl+underscore", "f1"})

#: The message shown when the file on disk is newer than an unsaved buffer.
FILE_CHANGED = "file changed · ctrl-l reload"


def _unavailable(path: Path) -> str | None:
    """The designed error line for a note that exists but cannot be read.

    A missing note is not an error: it is a new note. A directory, an
    unreadable file or a broken symlink is, and says so without a traceback.
    """
    try:
        info = path.stat()
    except FileNotFoundError:
        return None
    except OSError as exc:
        return f"note unavailable · {path} · {exc.strerror or 'unreadable'}"
    if not stat.S_ISREG(info.st_mode):
        return f"note unavailable · {path} · ctrl-l retry"
    if not os.access(path, os.R_OK):
        return f"note unavailable · {path} · ctrl-l retry"
    return None


class NoteApp(App[None]):
    """One note, one caret, one rail. ``NoteApp(path)`` is the whole product."""

    CSS_PATH = "theme.tcss"
    TITLE = "helm"
    ENABLE_COMMAND_PALETTE = False

    # ``ctrl+q`` and ``tab`` are claimed by Textual's App/Screen bindings. A
    # priority binding replaces them per key, so quit still saves and tab still
    # types two spaces; no other key in the app is a binding, they all arrive in
    # ``on_key`` as modeless input.
    BINDINGS: ClassVar[list[Binding]] = [
        Binding("ctrl+q", "quit_note", "quit", priority=True),
        Binding("tab", "indent", "indent", priority=True),
    ]

    def __init__(self, path: Path, demo: bool = False) -> None:
        super().__init__()
        self.path = Path(path)
        self.demo = demo
        self.now = datetime.now()
        self.note = Note(path=self.path)
        self.buffer = Buffer.from_lines([""], Pos(0, 0))
        self.rail = Rail(())
        self.frame: Frame | None = None
        self.scroll = 0
        self.capture = 0
        self.dirty = False
        self.error: str | None = None
        # Search is the one transient that changes what typing means.
        self.search_open = False
        self.query = ""
        self.hits: list[int] = []
        self.hit_index = -1
        # The keys card replaces the body; any key closes it.
        self.card = False
        # A buffer revision invalidates stale worker results.
        self._revision = 0
        self._search_origin = Pos(0, 0)
        self._autosave_timer = None
        self._rail_timer = None
        self._save_lock = asyncio.Lock()

    # ------------------------------------------------------------------ lifecycle

    def compose(self) -> ComposeResult:
        yield Static("", id="screen")

    def on_mount(self) -> None:
        self._open_note()
        self._paint()
        self.set_interval(CLOCK_SECONDS, self._tick_clock)
        # The first frame is already on screen; the rail arrives when it is built.
        self._build_rail()

    def on_unmount(self) -> None:
        # Last resort: a normal quit flushes in ``action_quit_note``. If the app
        # is torn down some other way, never leave a completed line unsaved.
        for timer in (self._autosave_timer, self._rail_timer):
            if timer is not None:
                timer.stop()
        if self.dirty and not self.demo:
            try:
                self.note.save(list(self.buffer.lines))
            except OSError:
                pass
            self.dirty = False

    def on_resize(self, event: events.Resize) -> None:
        self._paint(event.size.width, event.size.height)

    # ------------------------------------------------------------------ opening

    def _open_note(self) -> None:
        """Load the note and put the caret on today's capture line."""
        self.now = datetime.now()
        if self.demo:
            from .__main__ import demo_note

            lines, capture = demo_note(self.now)
        else:
            self.note = Note.load(self.path)
            lines, capture = ensure_capture(self.note.lines(), self.now)
        self.buffer = Buffer.from_lines(lines, Pos(capture, 0))
        self.capture = capture
        self.dirty = False
        self._revision = 0
        self.error = None if self.demo else _unavailable(self.path)
        self.search_open = False
        self.query = ""
        self.hits = []
        self.hit_index = -1
        self.card = False
        self.scroll = 0

    # ------------------------------------------------------------------ painting

    def painted(self) -> str:
        """The current frame as plain text: exactly ``height`` lines."""
        if self.frame is None:
            return ""
        return "\n".join(line.plain for line in self.frame.lines)

    def _paint(self, width: int | None = None, height: int | None = None) -> None:
        if not self.is_mounted:
            return
        try:
            screen = self.query_one("#screen", Static)
        except NoMatches:
            return
        size = self.screen.size
        paint_width = width or size.width
        paint_height = height or size.height
        if paint_width <= 0 or paint_height <= 0:
            return

        self.frame = render_frame(
            self.buffer.lines,
            self.buffer.cursor,
            self.buffer.anchor,
            self.rail,
            self.now,
            paint_width,
            paint_height,
            scroll=self.scroll,
            show_caret=True,
            query=self.query if self.search_open else "",
            hits=tuple(self.hits) if self.search_open else (),
            hit_index=self.hit_index if self.search_open else -1,
            card=self.card,
            error=self.error,
            demo=self.demo,
            search_open=self.search_open,
        )
        self.scroll = self.frame.scroll
        screen.update(Text("\n").join(self.frame.lines))
        self._place_cursor()

    def _place_cursor(self) -> None:
        """Put the terminal caret where the frame drew it; headless ignores it."""
        if self.frame is None or self.frame.caret is None or self.card:
            return
        row, column = self.frame.caret
        try:
            self.cursor_position = Offset(column, row)
        except Exception:  # noqa: BLE001 - not every driver has a cursor to move
            return

    # ------------------------------------------------------------------ layout

    def _text_width(self) -> int:
        """The note column in cells, mirroring ``render_frame``'s budget."""
        width = self.screen.size.width
        content = max(4, width - 2 * PAD)
        panel = width >= PANEL_MIN_WIDTH and not self.card
        note_width = content - (PANEL_WIDTH + 1) if panel else content
        return max(1, max(8, note_width) - 2)

    def _viewport_rows(self) -> int:
        """Visible note rows, so ``pgup``/``pgdn`` move one screen."""
        width, height = self.screen.size
        panel = width >= PANEL_MIN_WIDTH and not self.card
        strip = 0 if panel or self.card else (STRIP_ROWS if width >= STRIP_MIN_WIDTH else STRIP_ROWS_SMALL)
        spacer = 0 if panel or self.card else 1
        footer_rows = 1 if width >= STRIP_MIN_WIDTH else 2
        footer_rule = 1 if width >= STRIP_MIN_WIDTH else 0
        fixed = 2  # header + rule
        fixed += 1 if self.error else 0
        fixed += 1 if self.search_open else 0
        fixed += 1  # sticky marker
        fixed += strip + spacer + footer_rule + footer_rows
        return max(1, height - fixed)

    # ------------------------------------------------------------------ clock

    def _tick_clock(self) -> None:
        before = self.now.date()
        self.now = datetime.now()
        self._paint()
        if self.now.date() != before:
            self._schedule_rail()

    # ------------------------------------------------------------------ edits

    def _capture_row(self) -> int | None:
        """The line directly under today's marker, if it can hold a new line."""
        today = self.now.date()
        for index, text in enumerate(self.buffer.lines):
            stripped = text.strip().lower()
            if stripped == ARCHIVE_MARKER:
                return None
            if not stripped.startswith("#"):
                continue
            if parse_marker(text, today) != today:
                continue
            following = index + 1
            if following >= len(self.buffer.lines):
                return None
            if self.buffer.lines[following].lstrip().startswith("#"):
                return None
            return following
        return None

    def _changed(self) -> None:
        """Every buffer mutation lands here: revision, autosave, rail, repaint."""
        self._revision += 1
        self.dirty = True
        self._schedule_autosave()
        self._schedule_rail()
        self._paint()

    def _set_line(self, index: int, text: str) -> None:
        """Replace one line, undoably, leaving the caret in the same column."""
        lines = self.buffer.lines
        if not (0 <= index < len(lines)) or lines[index] == text:
            return
        column = self.buffer.cursor.col if self.buffer.cursor.line == index else len(text)
        buffer = self.buffer
        buffer.anchor = Pos(index, 0)
        buffer.cursor = Pos(index, len(lines[index]))
        if text:
            buffer.insert(text)
        else:
            buffer.delete()
        buffer.anchor = None
        buffer.cursor = Pos(index, min(column, len(text)))
        self._changed()

    def _replace_lines(self, lines: Sequence[str], cursor: Pos, *, touch: bool = True) -> None:
        """Swap the whole buffer for ``lines`` through the undoable insert path."""
        buffer = self.buffer
        buffer.select_all()
        text = "\n".join(lines)
        if text:
            buffer.insert(text)
        else:
            buffer.delete()
        buffer.goto(cursor)
        buffer.clear_selection()
        if touch:
            self._changed()
        else:
            self._paint()

    # ------------------------------------------------------------------ the keys

    def action_indent(self) -> None:
        """``tab`` types two spaces; it never moves focus or edits a transient."""
        if self.card:
            self.card = False
            self._paint()
            return
        if self.search_open:
            return
        self.buffer.insert(TAB_SPACES)
        self._changed()

    async def action_quit_note(self) -> None:
        """Save the note and leave; the terminal is restored by Textual."""
        await self._flush()
        self.exit(0)

    def on_key(self, event: events.Key) -> None:
        key = event.key

        if self.card:
            # A static card, not a mode: any key closes it and does nothing else.
            self.card = False
            self._paint()
            event.stop()
            return

        if self.search_open:
            if self._search_key(key, event):
                event.stop()
            return

        if key == "escape":
            self.buffer.clear_selection()
            self._paint()
            event.stop()
            return

        if event.is_printable and event.character:
            self.buffer.insert(event.character)
            self._changed()
            event.stop()
            return

        if key in {"enter", "return"}:
            self._enter()
        elif key == "backspace":
            self.buffer.backspace()
            self._changed()
        elif key == "delete":
            self.buffer.delete()
            self._changed()
        elif key in {"up", "down", "left", "right"}:
            self._move(key, extend=False)
        elif key in {"shift+up", "shift+down", "shift+left", "shift+right"}:
            self._move(key[len("shift+") :], extend=True)
        elif key in {"alt+up", "alt+down"}:
            self._jump(key[len("alt+") :])
        elif key == "pageup":
            self.buffer.page(-1, self._text_width(), self._viewport_rows())
            self._paint()
        elif key == "pagedown":
            self.buffer.page(1, self._text_width(), self._viewport_rows())
            self._paint()
        elif key == "home":
            self.buffer.home(width=self._text_width())
            self._paint()
        elif key == "end":
            self.buffer.end(width=self._text_width())
            self._paint()
        elif key == "shift+home":
            self.buffer.home(extend=True, width=self._text_width())
            self._paint()
        elif key == "shift+end":
            self.buffer.end(extend=True, width=self._text_width())
            self._paint()
        elif key == "ctrl+home":
            self.buffer.note_home()
            self._paint()
        elif key == "ctrl+end":
            self.buffer.note_end()
            self._paint()
        elif key == "ctrl+a":
            self.buffer.select_line()
            self._paint()
        elif key == "ctrl+d":
            self._complete()
        elif key == "ctrl+r":
            self._rescue()
        elif key in {"ctrl+shift+r", "alt+r"}:
            self._archive()
        elif key == "ctrl+f":
            self._open_search()
        elif key == "ctrl+t":
            self._goto_today()
        elif key == "ctrl+n":
            self._next_row()
        elif key == "ctrl+z":
            self._undo()
        elif key in {"ctrl+shift+z", "alt+z"}:
            self._redo()
        elif key == "ctrl+s":
            self._save_now()
        elif key == "ctrl+l":
            self._reload()
        elif key in CARD_KEYS:
            self.card = True
            self._paint()
        else:
            return
        event.stop()

    def _move(self, direction: str, *, extend: bool) -> None:
        width = self._text_width()
        buffer = self.buffer
        if direction == "up":
            buffer.up(width, extend=extend)
        elif direction == "down":
            buffer.down(width, extend=extend)
        elif direction == "left":
            if extend:
                self._extend_left()
            else:
                buffer.left()
        else:
            if extend:
                self._extend_right()
            else:
                buffer.right()
        self._paint()

    def _extend_left(self) -> None:
        """``shift+left``: move one code point and keep the anchor."""
        buffer = self.buffer
        if buffer.anchor is None:
            buffer.anchor = buffer.cursor
        line, column = buffer.cursor.line, buffer.cursor.col
        if column > 0:
            buffer.cursor = Pos(line, column - 1)
        elif line > 0:
            buffer.cursor = Pos(line - 1, len(buffer.lines[line - 1]))

    def _extend_right(self) -> None:
        """``shift+right``: move one code point and keep the anchor."""
        buffer = self.buffer
        if buffer.anchor is None:
            buffer.anchor = buffer.cursor
        line, column = buffer.cursor.line, buffer.cursor.col
        if column < len(buffer.lines[line]):
            buffer.cursor = Pos(line, column + 1)
        elif line < len(buffer.lines) - 1:
            buffer.cursor = Pos(line + 1, 0)

    def _jump(self, direction: str) -> None:
        width = self._text_width()
        for _ in range(JUMP_LINES):
            if direction == "up":
                self.buffer.up(width)
            else:
                self.buffer.down(width)
        self._paint()

    def _enter(self) -> None:
        """A newline — or, on today's capture line, commit and open a fresh one.

        The newest line lives directly under today's marker, so committing means
        inserting an empty line above it and keeping the caret there.
        """
        capture = self._capture_row()
        if capture is not None and self.buffer.cursor.line == capture:
            if not self.buffer.lines[capture].strip():
                self._paint()
                return
            self.buffer.goto(Pos(capture, 0))
            self.buffer.insert("\n")
            self.buffer.goto(Pos(capture, 0))
            self.capture = capture
            self._changed()
            return
        self.buffer.newline()
        self._changed()

    # ------------------------------------------------------------------ actions

    def _complete(self) -> None:
        line = self.buffer.cursor.line
        text = complete_text(self.buffer.lines[line], self.now)
        self._set_line(line, text)

    def _rescue(self) -> None:
        line = self.buffer.cursor.line
        text = rescue_text(self.buffer.lines[line], self.now)
        self._set_line(line, text)

    def _in_archive(self, index: int) -> bool:
        """True when the line at ``index`` sits under ``## archive``."""
        for position in range(min(index, len(self.buffer.lines) - 1), -1, -1):
            stripped = self.buffer.lines[position].strip().lower()
            if stripped == ARCHIVE_MARKER:
                return True
            if stripped.startswith("#"):
                return False
        return False

    def _archive(self) -> None:
        """Archive to ``## archive``, or bring an archived line back to today."""
        index = self.buffer.cursor.line
        if self._in_archive(index):
            lines, target = unarchive_lines(self.buffer.lines, index, self.now)
        else:
            lines, target = archive_lines(self.buffer.lines, index)
        if lines == self.buffer.lines:
            self._paint()
            return
        self._replace_lines(lines, Pos(target, 0))

    def _goto_today(self) -> None:
        """``ctrl-t``: today's marker, with a fresh line to type on."""
        lines, capture = ensure_capture(self.buffer.lines, self.now)
        self.capture = capture
        if lines != self.buffer.lines:
            self._replace_lines(lines, Pos(capture, 0))
            return
        self.buffer.goto(Pos(capture, 0))
        self._paint()

    def _next_row(self) -> None:
        """``ctrl-n``: the next rail row below the caret, wrapping."""
        row = self.rail.next_after(self.buffer.cursor.line)
        if row is None:
            self._paint()
            return
        self.buffer.goto(Pos(row.line, 0))
        self._paint()

    def _undo(self) -> None:
        before = (tuple(self.buffer.lines), self.buffer.cursor, self.buffer.anchor)
        self.buffer.undo()
        after = (tuple(self.buffer.lines), self.buffer.cursor, self.buffer.anchor)
        if before == after:
            self._paint()
            return
        self._changed()

    def _redo(self) -> None:
        before = (tuple(self.buffer.lines), self.buffer.cursor, self.buffer.anchor)
        self.buffer.redo()
        after = (tuple(self.buffer.lines), self.buffer.cursor, self.buffer.anchor)
        if before == after:
            self._paint()
            return
        self._changed()

    def _reload(self) -> None:
        """``ctrl-l``: re-read the file only when nothing unsaved would be lost."""
        if self.dirty:
            self.error = FILE_CHANGED
            self._paint()
            return
        self._reload_worker()

    # ------------------------------------------------------------------ search

    def _open_search(self) -> None:
        self.search_open = True
        self.query = ""
        self.hits = []
        self.hit_index = -1
        self._search_origin = self.buffer.cursor
        self._paint()

    def _search_key(self, key: str, event: events.Key) -> bool:
        """While the band is open the note is read-only; characters go to it."""
        if key == "escape":
            self._close_search()
            return True
        if key in {"enter", "return", "ctrl+f"}:
            self._step_search(1)
            return True
        if key == "shift+enter":
            self._step_search(-1)
            return True
        if key == "backspace":
            self.query = self.query[:-1]
            self._update_hits()
            return True
        if event.is_printable and event.character:
            self.query += event.character
            self._update_hits()
            return True
        return False

    def _update_hits(self) -> None:
        self.hits = search_lines(self.buffer.lines, self.query)
        self.hit_index = 0 if self.hits else -1
        if self.hits:
            self.buffer.goto(Pos(self.hits[0], 0))
        self._paint()

    def _step_search(self, step: int) -> None:
        if not self.hits:
            self._paint()
            return
        self.hit_index = (self.hit_index + step) % len(self.hits)
        self.buffer.goto(Pos(self.hits[self.hit_index], 0))
        self._paint()

    def _close_search(self) -> None:
        """Search ends in an edit: land on the hit with its text selected."""
        if self.hits and 0 <= self.hit_index < len(self.hits):
            self.buffer.goto(Pos(self.hits[self.hit_index], 0))
            self.buffer.select_line()
        else:
            self.buffer.goto(self._search_origin)
        self.search_open = False
        self.query = ""
        self.hits = []
        self.hit_index = -1
        self._paint()

    # ------------------------------------------------------------------ saving

    def _schedule_autosave(self) -> None:
        if self._autosave_timer is not None:
            self._autosave_timer.stop()
        self._autosave_timer = self.set_timer(AUTOSAVE_SECONDS, self._autosave)

    def _autosave(self) -> None:
        self._autosave_timer = None
        self._save()

    def _save_now(self) -> None:
        if self._autosave_timer is not None:
            self._autosave_timer.stop()
            self._autosave_timer = None
        self._save()

    def _save(self) -> None:
        if not self.dirty:
            return
        if self.demo:
            # A demo note is not a file: nothing is ever written.
            self.dirty = False
            self._schedule_rail()
            return
        self._save_worker(self._revision, list(self.buffer.lines))

    @work(group="save")
    async def _save_worker(self, revision: int, lines: list[str]) -> None:
        """Write off the UI thread, one save at a time so the newest wins."""
        error: str | None = None
        try:
            async with self._save_lock:
                await asyncio.to_thread(self.note.save, lines)
        except OSError as exc:
            error = f"could not save · {exc}"
        if error is not None:
            self.error = error
            self._paint()
            return
        self.error = None
        if revision == self._revision:
            self.dirty = False
        self._schedule_rail()

    async def _flush(self) -> None:
        """Save before exit, off the UI thread but awaited to completion."""
        if self._autosave_timer is not None:
            self._autosave_timer.stop()
            self._autosave_timer = None
        if not self.dirty:
            return
        if self.demo:
            self.dirty = False
            return
        try:
            async with self._save_lock:
                await asyncio.to_thread(self.note.save, list(self.buffer.lines))
        except OSError as exc:
            self.error = f"could not save · {exc}"
            self._paint()
            return
        self.dirty = False

    # ------------------------------------------------------------------ the rail

    def _schedule_rail(self, delay: float = RAIL_SECONDS) -> None:
        if not self.is_mounted:
            return
        if self._rail_timer is not None:
            self._rail_timer.stop()
        self._rail_timer = self.set_timer(delay, self._build_rail)

    def _build_rail(self) -> None:
        self._rail_timer = None
        self._rail_worker(self._revision, list(self.buffer.lines), self.now)

    @work(exclusive=True, group="rail")
    async def _rail_worker(self, revision: int, lines: list[str], now: datetime) -> None:
        """Project the note off the UI thread; discard the result if it went stale."""
        rail = await asyncio.to_thread(build_rail, lines, now)
        if revision != self._revision:
            return
        self.rail = rail
        self._paint()

    # ------------------------------------------------------------------ reload

    @work(exclusive=True, group="load")
    async def _reload_worker(self) -> None:
        lines = await asyncio.to_thread(lambda: Note.load(self.path).lines())
        fresh, capture = ensure_capture(lines, self.now)
        self.capture = capture
        self._revision += 1
        self.dirty = False
        self.error = None
        if fresh != self.buffer.lines:
            self._replace_lines(fresh, Pos(capture, 0), touch=False)
        else:
            self.buffer.goto(Pos(capture, 0))
            self._paint()
        self._schedule_rail(RAIL_NOW)
