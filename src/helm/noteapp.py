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

I/O rules: the initial load happens on mount (``Note.load``, then a one-time
in-memory reorder of a v0.4 newest-first note, then ``ensure_capture``) because
the note must be on screen before anything else runs; the migration write and
every later read and write go through ``asyncio.to_thread`` so typing never
waits on a disk. Saving is debounced 0.4 s, flushed at least every 1 s while the
note stays dirty, and also happens on quit and on a fatal signal. The rail (and,
when the renderer offers one, its cache) is rebuilt 0.25 s after the last edit,
in a worker.

A note whose load failed is never editable: ``read_only`` is set from
``Note.load_error``, the error is the body of the screen, and only ``ctrl-l``
can clear it — by succeeding. ``Note`` is the only writer and it refuses to
write over a file that changed on disk; that refusal is shown, not retried
blindly.

Demo mode (:class:`NoteApp` with ``demo=True``) builds the sample note from the
clock and never touches its own path; the file is never read and never written.
"""

from __future__ import annotations

import asyncio
import base64
import inspect
import os
import shutil
import signal
import stat
import subprocess
import sys
import time
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from types import FrameType
from typing import ClassVar

from rich.cells import cell_len
from rich.text import Text
from textual import events, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.css.query import NoMatches
from textual.geometry import Offset
from textual.widgets import Static

from . import note as note_module
from . import noteui as noteui_module
from .note import (
    ARCHIVE_MARKER,
    SEARCH_MIN,
    Note,
    archive_lines,
    complete_text,
    ensure_capture,
    needs_reorder,
    parse_line,
    parse_marker,
    reorder_lines,
    rescue_text,
    search_lines,
    stale_age,
    unarchive_lines,
)
from .notebuf import Buffer, Pos, _cluster_end
from .noterail import Rail, build_rail
from .noteui import (
    DIVIDER,
    GUTTER,
    GUTTER_BEFORE_DIVIDER,
    MIN_HEIGHT,
    MIN_WIDTH,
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
#: The longest a dirty note may go unsaved while typing continues, in seconds.
AUTOSAVE_MAX = 1.0
#: How often the max-interval check runs; the check itself owns the deadline.
AUTOSAVE_TICK = 0.5
#: The rail is rebuilt after the note has been idle this long.
RAIL_SECONDS = 0.25
#: Rebuild on the next turn of the loop (a zero-delay Textual timer divides by zero).
RAIL_NOW = 0.01
#: The header clock is repainted twice a minute.
CLOCK_SECONDS = 30
#: Six visual lines for ``alt``-arrow, as the interaction note specifies.
JUMP_LINES = 6
#: The scroll margin: rows of context kept between the caret and the body edge.
#: A ten-row body (60x18) holds two; a taller one holds three.
MARGIN_ROWS_TIGHT = 2
MARGIN_ROWS_WIDE = 3
#: Bodies at or under this height get the tight margin.
MARGIN_TIGHT_MAX_ROWS = 12
#: How many rows one wheel notch moves the caret (and so the viewport).
WHEEL_ROWS = 3
#: ``tab`` inserts spaces; it never moves focus.
TAB_SPACES = "  "

#: DECSCUSR: a steady bar as the terminal caret, and the default shape back.
#: Best effort — a terminal that ignores the sequence loses nothing, and the
#: painted ``▌`` cell is still what shows which line the caret is on.
CARET_SHAPE = "\x1b[5 q"
CARET_RESTORE = "\x1b[0 q"

#: Show / hide the terminal's own caret. The driver hides it when it starts and
#: only writes ``?25h`` again on exit, so a DECSCUSR bar on that hidden caret is
#: no caret at all: the only marker left would be ``▌`` in the gutter, which
#: marks the line but not the cell where backspace and delete act. helm shows
#: the bar with the first frame and hides it again in every state that has no
#: note caret (read-only, the keys card, the search band, the resize notice).
CURSOR_SHOW = "\x1b[?25h"
CURSOR_HIDE = "\x1b[?25l"

#: Every spelling a terminal may use for the keys card.
CARD_KEYS = frozenset({"ctrl+/", "ctrl+underscore", "f1"})

#: The message shown when the file on disk is newer than an unsaved buffer.
#: It is a choice, never a loss: reload theirs, write yours over theirs, or keep
#: editing with autosave off until one of the first two is chosen.
CONFLICT_MESSAGE = (
    "changed on disk — ctrl-l reloads · ctrl-o overwrites · esc keeps editing"
)
#: The same prompt at 60 columns, where 71 cells cannot fit one footer row.
CONFLICT_MESSAGE_NARROW = (
    "changed on disk — ctrl-l reloads\nctrl-o overwrites · esc keeps editing"
)
#: A footer answer to an action lives 1.5 s and never stacks.
NOTICE_SECONDS = 1.5
#: The first v0.5 open of a newest-first note rewrites it once, in a worker.
REORDER_MESSAGE = "note reordered to read top-down"
#: That rewrite failed: the buffer is chronological, the file is not.
REORDER_FAILED = "note reordered in memory · not saved"
#: ``ctrl-l`` with unsaved edits is not a reload: it is a way to lose a line.
UNSAVED_RELOAD = "unsaved changes · ctrl-s saves first"

#: The clipboard: one internal slot, OSC 52 and a best-effort native fallback.
CLIPBOARD_MAX = 100 * 1024
COPIED = "copied · ctrl-v pastes"
CUT = "cut · ctrl-z undoes"
CLIPBOARD_SKIPPED = "copied inside helm · terminal clipboard skipped"
CLIPBOARD_EMPTY = "clipboard is empty"
#: OSC 52: the terminal's own clipboard, base64 text, terminated by BEL.
OSC52_WRAP = "\x1b]52;c;{}\a"
#: Native clipboard writers, tried in order; the first that exists is used.
NATIVE_CLIPBOARD = (
    ("pbcopy",),
    ("wl-copy",),
    ("xclip", "-selection", "clipboard"),
)

#: Always ``alt+r``; the other two spellings are only encoded by some terminals.
ARCHIVE_CHORDS = frozenset({"alt+r", "ctrl+shift+r", "ctrl+g"})
#: Always ``alt+z``; the other two spellings are only encoded by some terminals.
REDO_CHORDS = frozenset({"alt+z", "ctrl+shift+z", "ctrl+y"})

#: The first line of the read-only body; the shortened path is the second.
READ_ONLY_MESSAGE = "note unavailable · ctrl-l retry"

# ---------------------------------------------------------------------------
# feature detection, so the app runs before and after the v0.4.1 merges
# ---------------------------------------------------------------------------

#: ``Note.save`` raises this once the single-writer guard lands.
_NOTE_CHANGED: type[BaseException] | None = getattr(note_module, "NoteChangedOnDisk", None)
#: The renderer's prefix cache arrives with the frame stream.
_RENDER_CACHE: type | None = getattr(noteui_module, "RenderCache", None)
#: ``render_frame`` gains ``cache`` and ``read_only`` with the frame stream.
_FRAME_PARAMS = frozenset(inspect.signature(render_frame).parameters)
#: ``Buffer.replace_line`` arrives with the core stream.
_HAS_REPLACE_LINE = hasattr(Buffer, "replace_line")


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


def _load_error(note: Note) -> str | None:
    """Why ``note`` could not be read, or None when the load was honest.

    ``Note.load_error`` is the v0.4.1 source of truth. The stat-based check is
    the fallback for a build whose note layer does not record the reason yet.
    """
    if hasattr(note, "load_error"):
        return note.load_error
    return _unavailable(note.path)


def _tilde(path: Path) -> str:
    """``/Users/me/helm.md`` -> ``~/helm.md``; anything else stays absolute."""
    try:
        relative = Path(path).expanduser().relative_to(Path.home())
    except (ValueError, RuntimeError, OSError):
        return str(path)
    return f"~/{relative.as_posix()}" if relative.parts else "~"


def _one_line(text: object) -> str:
    """One short human line: a save refusal never grows rows."""
    words = " ".join(str(text or "").split())
    return words[:48]


def _save_reason(exc: OSError) -> str:
    """Why a save was refused, in words a footer and a stderr line can carry."""
    if _NOTE_CHANGED is not None and isinstance(exc, _NOTE_CHANGED):
        return "file changed on disk"
    return f"could not save · {_one_line(exc.strerror or exc) or 'unknown error'}"


def _not_saved(reason: str) -> None:
    """The one honest line stderr gets when a dying process could not save."""
    try:
        sys.stderr.write(f"helm: not saved — {reason}\n")
        sys.stderr.flush()
    except Exception:  # noqa: BLE001 - a dying process still dies
        return


def _read_only_error(path: Path) -> str:
    """The two-row body of an unreadable note: what happened, then where."""
    return f"{READ_ONLY_MESSAGE}\n{_tilde(path)}"


def _typeable(character: str | None) -> bool:
    """True when a key event carries text the note should accept.

    ``event.is_printable`` is False for the zero-width joiners (U+200B..U+200E,
    U+200D in a family emoji) because Unicode files them as format characters;
    they are text the note must keep. Only one control-free character passes.
    """
    if not character or len(character) != 1:
        return False
    point = ord(character)
    # C0 and C1 controls are not text; everything above them is, including the
    # zero-width joiners Textual reports as non-printable.
    return not (point < 0x20 or 0x7F <= point <= 0x9F)


def _is_alt_letter(key: str) -> bool:
    """True for ``alt`` plus one letter, the chord form a raw terminal sends."""
    return len(key) == len("alt+x") and key.startswith("alt+") and key[4:].isalpha()


def _without_empty_archive(lines: Sequence[str], target: int) -> list[str]:
    """Drop the ``## archive`` section once its last line has left.

    Unarchiving is a move, not a stub: an empty archive is noise at the bottom
    of the note. ``target`` (the restored line) always sits above the section,
    so its index survives the trim. The line before the marker is the capture
    blank and is kept: the capture line stays the last line of today's block.
    """
    body = list(lines)
    archive = next(
        (index for index, line in enumerate(body) if line.strip().lower() == ARCHIVE_MARKER),
        None,
    )
    if archive is None or archive < target:
        return body
    if any(line.strip() for line in body[archive + 1 :]):
        return body
    return body[:archive]


def _project(
    lines: Sequence[str],
    now: datetime,
    width: int,
) -> tuple[Rail, object | None]:
    """Everything the text implies, built off the UI thread: rail and cache."""
    rail = build_rail(lines, now)
    cache = None if _RENDER_CACHE is None else _RENDER_CACHE.build(lines, now, width)
    return rail, cache


def _osc52(text: str) -> str:
    """The OSC 52 sequence that puts ``text`` on the terminal's clipboard."""
    payload = base64.b64encode(text.encode("utf-8")).decode("ascii")
    return OSC52_WRAP.format(payload)


def mouse_caret(
    frame: Frame | None,
    lines: Sequence[str],
    text_width: int,
    x: int,
    y: int,
) -> Pos | None:
    """The caret a mouse cell means, or None when the cell is not the note body.

    The rule, exactly: find the :class:`~helm.noteui.FrameRow` whose
    ``screen_row`` is ``y``. If there is none — the header, the sticky marker,
    the strip, the footer, a spacer — the click is outside the note and does
    nothing. The note's text column is ``PAD + GUTTER`` to
    ``PAD + GUTTER + text_width``; a cell left of it (the margin/gutter) or
    right of it (the padding before the divider, the rail) is not the note
    either.

    Inside the column, the cell is mapped through the row's own span, never a
    re-wrap: start at ``row.x`` (the cell of code point ``row.start``, with the
    hanging indent already folded in) and walk whole grapheme clusters,
    measuring each with :func:`rich.cells.cell_len`, until the cluster that
    covers ``x``; the caret lands before that cluster. A cell in the hanging
    indent maps to ``row.start`` and a cell past the row's last glyph maps to
    ``row.end`` — the clamp is the span, so a click can never land on another
    line or inside a wide glyph.
    """
    if frame is None:
        return None
    row = next((candidate for candidate in frame.rows if candidate.screen_row == y), None)
    if row is None or not (0 <= row.line < len(lines)):
        return None
    left = PAD + GUTTER
    if x < left or x >= left + max(1, text_width):
        return None
    text = lines[row.line]
    start = min(max(row.start, 0), len(text))
    end = min(max(row.end, start), len(text))
    cells = row.x
    index = start
    while index < end:
        following = _cluster_end(text, index)
        width = cell_len(text[index:following])
        if x < cells + width:
            break
        cells += width
        index = following
    return Pos(row.line, index)


def _native_copy(text: str) -> bool:
    """Put ``text`` on the OS clipboard with whichever writer exists.

    Best effort, and deliberately run in a worker thread: a missing tool, a
    hung helper or a refusal all mean "the terminal copy is all there is". No
    new dependency and no import-time probe.
    """
    for command in NATIVE_CLIPBOARD:
        if shutil.which(command[0]) is None:
            continue
        try:
            subprocess.run(
                command,
                input=text.encode("utf-8"),
                check=True,
                timeout=2,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except (OSError, subprocess.SubprocessError):
            continue
        return True
    return False


class NoteApp(App[None]):
    """One note, one caret, one rail. ``NoteApp(path)`` is the whole product."""

    CSS_PATH = "theme.tcss"
    TITLE = "helm"
    ENABLE_COMMAND_PALETTE = False
    # Textual's own selectable-text layer would paint its own blue slab under
    # helm's graphite one and claim the same drags; the note paints and maps
    # its own selection, so the framework's is off. ``shift+drag`` still
    # reaches the terminal's selection because the terminal, not Textual, owns
    # that escape hatch.
    ALLOW_SELECT = False

    # ``ctrl+q`` and ``tab`` are claimed by Textual's App/Screen bindings. A
    # priority binding replaces them per key, so quit still saves and tab still
    # types two spaces; no other key in the app is a binding, they all arrive in
    # ``on_key`` as modeless input.
    BINDINGS: ClassVar[list[Binding]] = [
        Binding("ctrl+q", "quit_note", "quit", priority=True),
        Binding("tab", "indent", "indent", priority=True),
        # Priority, because Textual's Screen binds ctrl+c to its own
        # copy-text action: outside the resize notice ctrl+c copies and never
        # quits, and only the notice still exits on it.
        Binding("ctrl+c", "copy", "copy", priority=True, show=False),
    ]

    def __init__(self, path: Path, demo: bool = False) -> None:
        super().__init__()
        self.path = Path(path)
        self.demo = demo
        self.now = datetime.now()
        self.note = Note(path=self.path)
        self.buffer = Buffer.from_lines([""], Pos(0, 0))
        self.rail = Rail(())
        #: False until the worker has projected this note: a first frame must
        #: not claim "no dates yet" about a note it has not read yet.
        self.rail_ready = False
        #: The renderer's prefix cache; None until the rail worker builds one.
        self.render_cache: object | None = None
        self.frame: Frame | None = None
        self.scroll = 0
        self.capture = 0
        self.dirty = False
        #: ``monotonic()`` of the first unsaved edit; None once saved.
        self._dirty_since: float | None = None
        #: True until a successful ``ctrl-l`` after a failed load.
        self.read_only = False
        self.error: str | None = None
        #: True while an unsaved buffer and a changed file need a decision.
        self.conflict = False
        #: The one footer answer, transient or a prompt; never stacks.
        self.message: str | None = None
        #: The internal clipboard slot: what the last copy or cut took. Textual
        #: already backs its read-only ``clipboard`` property with ``_clipboard``,
        #: so ``app.clipboard`` is this one slot and nothing else.
        self._clipboard = ""
        #: The mouse: where a drag started, and whether it belongs to the
        #: terminal (a shift+drag) rather than to helm's selection.
        self._mouse_origin: Pos | None = None
        self._mouse_shift = False
        self._mouse_bypass = False
        #: True once a fatal signal has saved (or reported) and asked to exit.
        self._signal_exit = False
        #: True when this open reordered a newest-first note and owes one write.
        self._reorder_pending = False
        #: A paint is already scheduled for the next event-loop turn.
        self._paint_pending = False
        #: True once helm has shown the terminal's caret; the driver starts hidden.
        self._cursor_visible = False
        #: Completed paints; the burst test counts frames, not keystrokes.
        self.paints = 0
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
        self._rail_delay: float | None = None
        #: The rail projection is single-flight: at most one runs, and at most
        #: one is remembered while it does. ``asyncio.to_thread`` cannot be
        #: cancelled, so cancelling the worker is not enough to stop the work.
        self._projecting = False
        self._project_pending = False
        self._project_revision = -1
        self._project_width = -1
        self._tick_timer = None
        self._message_timer = None
        #: Previous signal handlers, restored on unmount.
        self._signals: dict[int, object] = {}
        self._save_lock = asyncio.Lock()

    # ------------------------------------------------------------------ lifecycle

    def compose(self) -> ComposeResult:
        yield Static("", id="screen")

    def on_mount(self) -> None:
        self._set_caret_shape()
        self._open_note()
        self._install_signal_handlers()
        self._paint()
        self.set_interval(CLOCK_SECONDS, self._tick_clock)
        self._tick_timer = self.set_interval(AUTOSAVE_TICK, self._autosave_tick)
        # The first frame is already on screen; the rail arrives when it is built.
        if not self.read_only:
            self._build_rail()
        if self._reorder_pending:
            # The buffer is already chronological; the one rewrite lands in a
            # worker so the first frame never waits on the disk.
            self._write_reorder()

    def on_unmount(self) -> None:
        # Last resort: a normal quit flushes in ``action_quit_note``. If the app
        # is torn down some other way, never leave a completed line unsaved
        # silently: a refusal on the way out says so on stderr.
        self._restore_caret_shape()
        for timer in (
            self._autosave_timer,
            self._rail_timer,
            self._tick_timer,
            self._message_timer,
        ):
            if timer is not None:
                timer.stop()
        self._restore_signal_handlers()
        if self.read_only or self._signal_exit:
            # A note that could not be read is never written, not even here;
            # and a signal that already saved or reported must not repeat it.
            return
        if (self.dirty or self._reorder_pending) and not self.demo:
            try:
                self.note.save(list(self.buffer.lines))
            except OSError as exc:
                _not_saved(_save_reason(exc))
                return
            self.dirty = False
            self._dirty_since = None
            self._reorder_pending = False

    def on_resize(self, event: events.Resize) -> None:
        self._paint(event.size.width, event.size.height)
        # The cached row prefix was measured at the old text width.
        if not self.read_only:
            self._schedule_rail(RAIL_NOW)

    # ------------------------------------------------------------------ signals

    def _install_signal_handlers(self) -> None:
        """Save and restore the terminal when the process is asked to die.

        ``SIGTERM`` (a closed window), ``SIGHUP`` (a lost terminal) and
        ``SIGINT`` would otherwise kill the process mid-edit with the alt screen
        still on and the cursor hidden.
        """
        self._restore_signal_handlers()
        for name in ("SIGINT", "SIGTERM", "SIGHUP"):
            number = getattr(signal, name, None)
            if number is None:
                continue
            try:
                previous = signal.getsignal(number)
                signal.signal(number, self._on_signal)
            except (ValueError, OSError):
                # Not the main thread, or a platform without this signal.
                continue
            self._signals[number] = previous

    def _restore_signal_handlers(self) -> None:
        for number, previous in self._signals.items():
            try:
                signal.signal(number, previous)  # type: ignore[arg-type]
            except (ValueError, OSError, TypeError):
                pass
        self._signals.clear()

    def _on_signal(self, signum: int, frame: FrameType | None) -> None:
        """Never swallow a fatal signal into a live app: save, restore, exit.

        A save that is refused is not a clean exit: the terminal comes back,
        stderr carries the one line, and the status is 1. A signal that arrives
        after the line reached the disk is still a zero.
        """
        reason = self._save_on_signal()
        self._restore_terminal()
        self._signal_exit = True
        if reason is not None:
            _not_saved(reason)
            try:
                self.exit(return_code=1)
            except Exception:  # noqa: BLE001 - a dying process must still die
                return
            return
        try:
            self.exit(return_code=0)
        except Exception:  # noqa: BLE001 - a dying process must still die
            return

    def _save_on_signal(self) -> str | None:
        """The synchronous save a signal needs: no debounce, no worker.

        Returns the reason the line could not be written, or None when the note
        is on disk (or there was nothing to write).
        """
        if self.read_only:
            return None
        if self.dirty or self._reorder_pending:
            if self.demo:
                return None
            try:
                self.note.save(list(self.buffer.lines))
            except OSError as exc:
                # ``NoteChangedOnDisk`` included: the other writer keeps their file.
                return _save_reason(exc)
            self.dirty = False
            self._dirty_since = None
            self._reorder_pending = False
        return None

    def _restore_terminal(self) -> None:
        """Leave the alt screen, restore the caret and show it, if there is a driver."""
        self._restore_caret_shape()
        driver = getattr(self, "_driver", None)
        stop = getattr(driver, "stop_application_mode", None)
        if callable(stop):
            try:
                stop()
            except Exception:  # noqa: BLE001 - best effort on the way out
                return

    def _write_terminal(self, data: str) -> bool:
        """Write a raw terminal sequence through the driver; never raises.

        Returns True when a driver accepted the bytes. A headless driver, a
        driver with no ``write`` and a full pty are all just "best effort": the
        app's own painting never depends on any of this.
        """
        driver = getattr(self, "_driver", None)
        write = getattr(driver, "write", None)
        if not callable(write):
            return False
        try:
            write(data)
        except Exception:  # noqa: BLE001 - a terminal that refuses loses nothing
            return False
        return True

    def _set_caret_shape(self) -> None:
        """Ask the terminal for a steady bar caret: once, on mount, no timer."""
        self._write_terminal(CARET_SHAPE)

    def _restore_caret_shape(self) -> None:
        """Put the terminal's own caret shape back: every exit path calls this."""
        self._write_terminal(CARET_RESTORE)

    # ------------------------------------------------------------------ opening

    def _open_note(self) -> None:
        """Load the note, make it chronological, and open on today's capture.

        A v0.4 note whose day markers run newest to oldest is reordered in
        memory before the first paint; one worker write then makes the file
        match, and the footer says so for a moment. A note that could not be
        read is entered read-only: its reason is the body, no capture line is
        invented, and nothing is ever reordered or saved over it.
        """
        self.now = datetime.now()
        self.read_only = False
        self.render_cache = None
        self.rail = Rail(())
        self.rail_ready = False
        self._dirty_since = None
        self._reorder_pending = False
        if self.demo:
            from .__main__ import demo_note

            lines, capture = demo_note(self.now)
            self.error = None
        else:
            self.note = Note.load(self.path)
            if _load_error(self.note) is not None:
                self._enter_read_only()
                return
            loaded = self.note.lines()
            reordered = needs_reorder(loaded, self.now)
            lines, capture = ensure_capture(reorder_lines(loaded, self.now), self.now)
            self._reorder_pending = reordered
            self.error = None
        self.buffer = Buffer.from_lines(lines, Pos(capture, 0))
        self.capture = capture
        self.dirty = False
        self._revision = 0
        self.search_open = False
        self.query = ""
        self.hits = []
        self.hit_index = -1
        self.card = False
        self.scroll = 0
        self.conflict = False
        self.message = None
        if self._reorder_pending:
            self._show_message(REORDER_MESSAGE, seconds=NOTICE_SECONDS)

    def _enter_read_only(self) -> None:
        """Show why the note could not be read; it is not an editor any more."""
        self.read_only = True
        self.error = _read_only_error(self.path)
        self.buffer = Buffer.from_lines(self.note.lines(), Pos(0, 0))
        self.rail = Rail(())
        self.rail_ready = False
        self.render_cache = None
        self.capture = 0
        self.dirty = False
        self._dirty_since = None
        self._revision += 1
        self.search_open = False
        self.query = ""
        self.hits = []
        self.hit_index = -1
        self.card = False
        self.scroll = 0
        self.conflict = False
        self.message = None

    # ------------------------------------------------------------------ painting

    def painted(self) -> str:
        """The current frame as plain text: exactly ``height`` lines."""
        if self.frame is None:
            return ""
        return "\n".join(line.plain for line in self.frame.lines)

    def _paint(self, width: int | None = None, height: int | None = None) -> None:
        """Ask for one paint of the latest state; a burst of edits gets one frame.

        Composing on every keystroke is what leaves the terminal parked on an
        old row while a queue of frames waits behind it. The request is
        coalesced: the first mutation schedules a paint for the next event-loop
        turn, later ones in the same turn only mark it dirty, and the frame that
        is finally composed reads the caret and the scroll at paint time. No
        intermediate frame can win, so the caret's row is always current.
        """
        if not self.is_mounted or self._paint_pending:
            return
        self._paint_pending = True
        try:
            asyncio.get_running_loop().call_soon(self._paint_frame)
        except RuntimeError:  # no running loop (a plain unit test): paint now
            self._paint_frame()

    def _paint_frame(self) -> None:
        self._paint_pending = False
        self._paint_now()

    def _scroll_margin(self) -> int:
        """Rows of context to keep around the caret, in the current state.

        Only the note body has a caret to keep off the edge: the read-only body
        and the keys card have no note on screen, so they get no margin.
        """
        if self.read_only or self.card:
            return 0
        if self._viewport_rows() <= MARGIN_TIGHT_MAX_ROWS:
            return MARGIN_ROWS_TIGHT
        return MARGIN_ROWS_WIDE

    def _paint_now(self, width: int | None = None, height: int | None = None) -> None:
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

        error = self.error
        if error and "\n" in error and "read_only" not in _FRAME_PARAMS:
            # A renderer without the read-only body paints one danger row.
            error = error.split("\n", 1)[0]
        extra: dict[str, object] = {}
        if "cache" in _FRAME_PARAMS:
            extra["cache"] = self.render_cache
        if "read_only" in _FRAME_PARAMS:
            extra["read_only"] = self.read_only
        if "rail_ready" in _FRAME_PARAMS:
            extra["rail_ready"] = self.rail_ready
        if "margin" in _FRAME_PARAMS:
            extra["margin"] = self._scroll_margin()

        self.frame = render_frame(
            self.buffer.lines,
            self.buffer.cursor,
            self.buffer.anchor,
            self.rail,
            self.now,
            paint_width,
            paint_height,
            scroll=self.scroll,
            show_caret=not self.read_only,
            query=self.query if self.search_open else "",
            hits=tuple(self.hits) if self.search_open else (),
            hit_index=self.hit_index if self.search_open else -1,
            card=self.card,
            error=error,
            demo=self.demo,
            search_open=self.search_open,
            message=self.message,
            **extra,
        )
        self.scroll = self.frame.scroll
        screen.update(Text("\n").join(self.frame.lines), layout=False)
        self.paints += 1
        self._place_cursor()

    def _place_cursor(self) -> None:
        """Put the terminal caret where the frame drew it, and make it visible.

        The driver hides the terminal's caret at start and only shows it again
        on exit, so placing it is not enough: the bar has to be asked for. It is
        hidden again wherever the screen has no note caret to point at, and
        shown once more when the note returns.
        """
        caret = None
        if self.frame is not None and not (self.card or self.read_only or self.search_open):
            caret = self.frame.caret
        if caret is None:
            self._set_cursor_visible(False)
            return
        row, column = caret
        try:
            self.cursor_position = Offset(column, row)
        except Exception:  # noqa: BLE001 - not every driver has a cursor to move
            return
        self._set_cursor_visible(True)

    def _set_cursor_visible(self, visible: bool) -> None:
        """Write ``?25h`` / ``?25l`` only when the state changes, never per frame."""
        if visible == self._cursor_visible:
            return
        self._cursor_visible = visible
        self._write_terminal(CURSOR_SHOW if visible else CURSOR_HIDE)

    # ------------------------------------------------------------------ the answer

    def _show_message(self, message: str, *, seconds: float | None = None) -> None:
        """One footer line answers an action; a newer answer replaces it."""
        if self._message_timer is not None:
            self._message_timer.stop()
            self._message_timer = None
        self.message = message
        if seconds is not None:
            self._message_timer = self.set_timer(seconds, self._clear_message)
        self._paint()

    def _clear_message(self) -> None:
        self._message_timer = None
        if self.message is None:
            return
        self.message = None
        self._paint()

    def _conflict_text(self) -> str:
        """The prompt in the widest form that still fits one footer row."""
        try:
            width = self.screen.size.width
        except Exception:  # noqa: BLE001 - no screen yet, no prompt to fit
            return CONFLICT_MESSAGE
        return CONFLICT_MESSAGE if width >= STRIP_MIN_WIDTH else CONFLICT_MESSAGE_NARROW

    def _stop_autosave(self) -> None:
        if self._autosave_timer is not None:
            self._autosave_timer.stop()
            self._autosave_timer = None

    def _enter_conflict(self) -> None:
        """Another writer owns the file: ask, do not write, do not exit."""
        self.conflict = True
        self._stop_autosave()
        self.message = self._conflict_text()
        if self._message_timer is not None:
            self._message_timer.stop()
            self._message_timer = None
        self._paint()

    def _save_failed(self, exc: OSError) -> None:
        """A save that is not a changed file: say why, stop, wait for ctrl-s."""
        self._stop_autosave()
        self._show_message(f"{_save_reason(exc)} · ctrl-s retries")

    # ------------------------------------------------------------------ layout

    def _text_width(self) -> int:
        """The note column in cells, mirroring ``render_frame``'s budget."""
        width = self.screen.size.width
        content = max(4, width - 2 * PAD)
        panel = width >= PANEL_MIN_WIDTH and not self.read_only
        note_width = (
            content - (PANEL_WIDTH + DIVIDER + GUTTER_BEFORE_DIVIDER) if panel else content
        )
        return max(1, max(8, note_width) - GUTTER)

    def _viewport_rows(self) -> int:
        """Visible note rows, so ``pgup``/``pgdn`` move one screen."""
        width, height = self.screen.size
        panel = width >= PANEL_MIN_WIDTH and not self.read_only
        show_card = self.card and not self.read_only
        strip = (
            0
            if panel or show_card or self.read_only
            else (STRIP_ROWS if width >= STRIP_MIN_WIDTH else STRIP_ROWS_SMALL)
        )
        spacer = 0 if panel or show_card or self.read_only or width < STRIP_MIN_WIDTH else 1
        footer_rows = 1 if width >= STRIP_MIN_WIDTH else 2
        footer_rule = 1  # one bottom at every size
        fixed = 2  # header + rule
        fixed += 1 if self.error and not self.read_only else 0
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
        """The last line of today's block, or None when it cannot hold a line.

        A note that spans a year can repeat ``## fri 04 dec``: the block is the
        LAST marker above ``## archive`` that resolves to today, because the
        earlier one is history and the later one is the block being written.
        """
        lines = self.buffer.lines
        today = self.now.date()
        archive_at = len(lines)
        for index, text in enumerate(lines):
            if text.strip().lower() == ARCHIVE_MARKER:
                archive_at = index
                break
        marker_index: int | None = None
        for index in range(archive_at):
            if parse_marker(lines[index], today) == today:
                marker_index = index
        if marker_index is None:
            return None
        end = archive_at
        for index in range(marker_index + 1, archive_at):
            if parse_marker(lines[index], today) is not None:
                end = index
                break
        last = end - 1
        return last if last > marker_index else None

    def _changed(self) -> None:
        """Every buffer mutation lands here: revision, autosave, rail, repaint."""
        self._revision += 1
        self.dirty = True
        if self._dirty_since is None:
            self._dirty_since = time.monotonic()
        if not self.conflict:
            # While a save conflict is open autosave is off: an unanswered
            # question is not retried behind the reader's back.
            self._schedule_autosave()
        self._schedule_rail()
        self._paint()

    def _set_line(self, index: int, text: str) -> None:
        """Replace one line, undoably, keeping the caret's logical offset."""
        lines = self.buffer.lines
        if not (0 <= index < len(lines)) or lines[index] == text:
            return
        old = lines[index]
        anchored = self.buffer.cursor.line == index
        column = self.buffer.cursor.col if anchored else len(text)
        # A replacement anchored at the line start shifts the caret by exactly
        # the length it added or removed; ctrl-d mid-word must not move it into
        # the middle of the next word.
        caret = min(max(0, column + len(text) - len(old)), len(text)) if anchored else len(text)
        if _HAS_REPLACE_LINE:
            self.buffer.replace_line(index, text, caret)
        else:
            buffer = self.buffer
            buffer.anchor = Pos(index, 0)
            buffer.cursor = Pos(index, len(old))
            if text:
                buffer.insert(text)
            else:
                buffer.delete()
            buffer.anchor = None
            buffer.cursor = Pos(index, caret)
        self._changed()

    def _replace_lines(self, lines: Sequence[str], cursor: Pos, *, touch: bool = True) -> None:
        """Swap the whole buffer for ``lines`` in one undo step."""
        self.buffer.replace_all(lines, cursor)
        # A whole-buffer move invalidates the prefix cache: the rail worker
        # rebuilds it, so the next paint after a reload or archive is honest.
        self.render_cache = None
        if touch:
            self._changed()
        else:
            self._paint()

    # ------------------------------------------------------------------ the keys

    def action_indent(self) -> None:
        """``tab`` types two spaces; it never moves focus or edits a transient."""
        if self.read_only or self._below_minimum():
            # An unreadable note and the resize notice accept no text.
            return
        if self.card:
            self.card = False
            self._paint()
            return
        if self.search_open:
            return
        self.buffer.insert(TAB_SPACES)
        self._changed()

    # ------------------------------------------------------------------ clipboard

    def action_copy(self) -> None:
        """``ctrl+c``: copy the selection, or the whole logical line.

        A priority binding, so Textual's own ``ctrl+c`` copy-text action never
        runs: outside the resize notice this key copies, and only the notice
        still quits on it.
        """
        if self._below_minimum():
            self.exit(0)
            return
        if self.read_only or self.search_open:
            # An unreadable note is not an editor; the search band owns the keys.
            return
        if self.card:
            self.card = False
            self._paint()
            return
        self._copy()

    def _copy(self) -> None:
        """Copy the selection, or the logical line without its newline."""
        text = self.buffer.selected_text()
        if not text:
            text = self.buffer.lines[self.buffer.cursor.line]
        sent = self._put_clipboard(text)
        self._show_message(COPIED if sent else CLIPBOARD_SKIPPED, seconds=NOTICE_SECONDS)

    def _cut(self) -> None:
        """``ctrl-x``: cut the selection, or the whole line when none is set.

        With no selection the logical line leaves the note — text and the
        newline after it — in one undo step, the way a line cut works in every
        editor. The blank line at today's capture point is the one exception:
        it is the place to write, not content, so there is nothing to take and
        the insertion point is never deleted out from under the reader.
        """
        buffer = self.buffer
        selected = buffer.selected_text()
        if selected:
            text = selected
            buffer.backspace()  # deletes the selection
        else:
            line = buffer.lines[buffer.cursor.line]
            if not line and (
                len(buffer.lines) == 1 or self._capture_row() == buffer.cursor.line
            ):
                return
            text = line
            buffer.delete_line()
        self.render_cache = None
        self._changed()
        sent = self._put_clipboard(text)
        self._show_message(CUT if sent else CLIPBOARD_SKIPPED, seconds=NOTICE_SECONDS)

    def _paste(self) -> None:
        """``ctrl+v``: insert the internal slot, replacing a selection."""
        if not self.clipboard:
            self._show_message(CLIPBOARD_EMPTY, seconds=NOTICE_SECONDS)
            return
        self.buffer.insert(self.clipboard)
        self.render_cache = None
        # A paste that works says nothing: the transient from the copy that fed
        # it is dismissed, never repeated. A save-conflict prompt has no timer
        # and is not a transient, so it stays.
        if self._message_timer is not None:
            self._clear_message()
        self._changed()

    def _put_clipboard(self, text: str) -> bool:
        """Set the slot and ask the terminal; False when it stayed inside helm.

        The slot is always set first, so ``ctrl-v`` works even when the terminal
        or the OS has no clipboard. OSC 52 goes through the driver; the native
        fallback runs in a worker and is never awaited by a paint.
        """
        self._clipboard = text
        if len(text.encode("utf-8")) > CLIPBOARD_MAX:
            return False
        if not self._write_terminal(_osc52(text)):
            return False
        self._native_copy_worker(text)
        return True

    @work(exclusive=True, group="clipboard")
    async def _native_copy_worker(self, text: str) -> None:
        """The OS clipboard, best effort, off the UI thread and never awaited."""
        await asyncio.to_thread(_native_copy, text)

    async def action_quit_note(self) -> None:
        """Save the note and leave; a refused save never exits clean."""
        if self.conflict:
            # The prompt is the answer: quitting would drop the buffer silently.
            self._enter_conflict()
            return
        saved = await self._flush()
        if not saved or self.conflict:
            if self.conflict:
                self._enter_conflict()
            return
        self.exit(0)

    def _below_minimum(self) -> bool:
        """True while the screen is too small for the layout (the notice is up)."""
        try:
            size = self.screen.size
        except Exception:  # noqa: BLE001 - no screen yet, so no notice yet
            return False
        return size.width < MIN_WIDTH or size.height < MIN_HEIGHT

    def on_key(self, event: events.Key) -> None:
        key = event.key

        if self._below_minimum():
            # The resize notice owns the screen: `q` must not type a `q` line.
            # ``ctrl+c`` quits here through its priority binding (action_copy),
            # which is the one place it still means quit.
            event.stop()
            return

        if self.read_only:
            # An unreadable note is not an editor: retry and quit are the only
            # keys that do anything (ctrl-q is a priority binding).
            if key == "ctrl+l":
                self._reload()
            event.stop()
            return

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
            # Never destroys text: it dismisses the one footer answer and the
            # selection. A dismissed save conflict stays unresolved, so quit
            # still refuses and ctrl-s asks the same question again.
            self.buffer.clear_selection()
            if self.message is not None:
                self._clear_message()
            else:
                self._paint()
            event.stop()
            return

        # Alt chords are dispatched before the printable branch: a terminal that
        # sends `alt+r` as a printable `r` must archive, never type. An alt
        # letter with no action is swallowed for the same reason.
        if key in ARCHIVE_CHORDS:
            self._archive()
            event.stop()
            return
        if key in REDO_CHORDS:
            self._redo()
            event.stop()
            return
        if key == "alt+a":
            # `alt+a` selects the line; `ctrl+a` is select all (P1.3).
            self.buffer.select_line()
            self._paint()
            event.stop()
            return
        if _is_alt_letter(key):
            event.stop()
            return

        if _typeable(event.character):
            self.buffer.insert(event.character, run=True)
            self._changed()
            event.stop()
            return

        if key in {"enter", "return"}:
            self._enter()
        elif key == "backspace":
            lines_before = len(self.buffer.lines)
            self.buffer.backspace(run=True)
            if len(self.buffer.lines) != lines_before:
                # Joining two lines is a move, not an edit inside one line.
                self.render_cache = None
            self._changed()
        elif key == "delete":
            lines_before = len(self.buffer.lines)
            self.buffer.delete(run=True)
            if len(self.buffer.lines) != lines_before:
                self.render_cache = None
            self._changed()
        elif key in {"ctrl+backspace", "alt+backspace"}:
            self.buffer.delete_word_left()
            self._changed()
        elif key == "ctrl+delete":
            self.buffer.delete_word_right()
            self._changed()
        elif key in {"up", "down", "left", "right"}:
            self._move(key, extend=False)
        elif key in {"shift+up", "shift+down", "shift+left", "shift+right"}:
            self._move(key[len("shift+") :], extend=True)
        elif key in {"ctrl+left", "ctrl+right"}:
            self._word(key[len("ctrl+") :], extend=False)
        elif key in {"ctrl+shift+left", "ctrl+shift+right"}:
            self._word(key[len("ctrl+shift+") :], extend=True)
        elif key in {"ctrl+up", "ctrl+down"}:
            self._paragraph(key[len("ctrl+") :], extend=False)
        elif key in {"ctrl+shift+up", "ctrl+shift+down"}:
            self._paragraph(key[len("ctrl+shift+") :], extend=True)
        elif key in {"alt+up", "alt+down"}:
            self._jump(key[len("alt+") :])
        elif key == "pageup":
            self.buffer.page(-1, self._text_width(), self._viewport_rows())
            self._paint()
        elif key == "pagedown":
            self.buffer.page(1, self._text_width(), self._viewport_rows())
            self._paint()
        elif key == "home":
            self._line_home(extend=False)
        elif key == "end":
            self._line_end(extend=False)
        elif key == "shift+home":
            self._line_home(extend=True)
        elif key == "shift+end":
            self._line_end(extend=True)
        elif key == "ctrl+home":
            self.buffer.note_home()
            self._paint()
        elif key == "ctrl+end":
            self.buffer.note_end()
            self._paint()
        elif key == "ctrl+a":
            self.buffer.select_all()
            self._paint()
        elif key == "ctrl+d":
            self._complete()
        elif key == "ctrl+r":
            self._rescue()
        elif key == "ctrl+f":
            self._open_search()
        elif key == "ctrl+t":
            self._goto_today()
        elif key == "ctrl+n":
            self._next_row()
        elif key == "ctrl+z":
            self._undo()
        elif key == "ctrl+x":
            self._cut()
        elif key == "ctrl+v":
            self._paste()
        elif key == "ctrl+s":
            self._save_now()
        elif key == "ctrl+o":
            self._overwrite()
        elif key == "ctrl+l":
            self._reload(force=self.conflict)
        elif key in CARD_KEYS:
            self.card = True
            self._paint()
        else:
            return
        event.stop()

    def on_paste(self, event: events.Paste) -> None:
        """Bracketed paste is typing at the caret: same lines, same order.

        While the note is read-only or the notice is up, a paste is swallowed
        like any other key. In search the text lands in the query, and the keys
        card closes on it, exactly as typing would.
        """
        if self.read_only or self._below_minimum():
            event.stop()
            return
        if self.card:
            self.card = False
            self._paint()
            event.stop()
            return
        if self.search_open:
            typed = "".join(char for char in event.text if _typeable(char))
            if typed:
                self.query += typed
                self._update_hits()
            event.stop()
            return
        if not event.text:
            event.stop()
            return
        # A paste is typing at the caret: the block keeps its shape, the caret
        # ends after it, and enter adds the next line below. One action, one undo.
        self.buffer.insert(event.text)
        self.render_cache = None
        self._changed()
        event.stop()

    # ------------------------------------------------------------------ the mouse

    def _mouse_live(self) -> bool:
        """True when the note is on screen and accepts a pointer action."""
        return not (self.read_only or self.card or self.search_open or self._below_minimum())

    def _mouse_pos(self, x: int, y: int) -> Pos | None:
        """The caret cell under the pointer, or None outside the note body."""
        if not self._mouse_live():
            return None
        return mouse_caret(self.frame, self.buffer.lines, self._text_width(), x, y)

    def on_mouse_down(self, event: events.MouseDown) -> None:
        """Press: a plain click places the caret; shift waits for the release.

        Nothing here is mouse-only — the same place is reachable with the
        arrows, and a drag selects what ``shift+arrow`` selects.
        """
        if event.button != 1:
            return
        self._mouse_origin = None
        self._mouse_bypass = False
        self._mouse_shift = event.shift
        pos = self._mouse_pos(event.x, event.y)
        if pos is None:
            return
        self._mouse_origin = pos
        if event.shift:
            # ``shift+click`` extends on release; ``shift+drag`` is the
            # terminal's own selection and must not touch helm's.
            return
        self.buffer.goto(pos)
        self._paint()
        event.stop()

    def on_mouse_move(self, event: events.MouseMove) -> None:
        """Drag: select from the mouse-down cell, as ``shift+arrow`` would.

        A drag that began with shift held is the escape hatch for the
        terminal's own selection: helm never extends, so the terminal keeps the
        drag it drew. The trade-off is that a shifted drag does nothing inside
        helm — by design, and ``shift+click`` still extends without moving.
        """
        if self._mouse_origin is None:
            return
        if self._mouse_shift:
            self._mouse_bypass = True
            return
        pos = self._mouse_pos(event.x, event.y)
        if pos is None:
            return
        origin = self._mouse_origin
        self.buffer.anchor = origin
        self.buffer.goto(pos, extend=True)
        self._paint()
        event.stop()

    def on_mouse_up(self, event: events.MouseUp) -> None:
        """Release: the drag is over; a following Click owns the decision."""
        self._mouse_origin = None

    def on_click(self, event: events.Click) -> None:
        """A click on the note: shift extends, a double-click selects a word."""
        bypass = self._mouse_bypass
        self._mouse_bypass = False
        if bypass or event.button != 1:
            return
        pos = self._mouse_pos(event.x, event.y)
        if pos is None:
            return
        if event.chain >= 2:
            self._select_word_at(pos)
            self._paint()
            event.stop()
            return
        if event.shift:
            self.buffer.goto(pos, extend=True)
            self._paint()
            event.stop()

    def on_mouse_scroll_up(self, event: events.MouseScrollUp) -> None:
        """Wheel up: the caret moves three visual rows, as ``alt+↑`` six do."""
        self._wheel(-1)
        event.stop()

    def on_mouse_scroll_down(self, event: events.MouseScrollDown) -> None:
        """Wheel down: the caret moves three visual rows, so the view follows."""
        self._wheel(1)
        event.stop()

    def _wheel(self, direction: int) -> None:
        """Move the caret (and with it the viewport) by one wheel notch."""
        if not self._mouse_live():
            return
        width = self._text_width()
        for _ in range(WHEEL_ROWS):
            if direction < 0:
                self.buffer.up(width)
            else:
                self.buffer.down(width)
        self._paint()

    def _select_word_at(self, pos: Pos) -> None:
        """Double-click: select the word under the pointer, caret at its end."""
        self.buffer.select_word(pos)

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

    def _word(self, direction: str, *, extend: bool) -> None:
        """``ctrl+←/→``: word motion, extending the selection when shifted."""
        if direction == "left":
            self.buffer.word_left(extend=extend)
        else:
            self.buffer.word_right(extend=extend)
        self._paint()

    def _paragraph(self, direction: str, *, extend: bool) -> None:
        """``ctrl+↑/↓``: the previous/next blank line or day marker."""
        if direction == "up":
            self.buffer.paragraph_up(extend=extend)
        else:
            self.buffer.paragraph_down(extend=extend)
        self._paint()

    def _line_home(self, *, extend: bool) -> None:
        """``home``: the first non-blank cell of the logical line, then column 0."""
        self.buffer.line_home(extend)
        self._paint()

    def _line_end(self, *, extend: bool) -> None:
        """``end``: the logical line end, even when the line wraps."""
        self.buffer.line_end(extend)
        self._paint()

    def _jump(self, direction: str) -> None:
        width = self._text_width()
        for _ in range(JUMP_LINES):
            if direction == "up":
                self.buffer.up(width)
            else:
                self.buffer.down(width)
        self._paint()

    def _enter(self) -> None:
        """A plain newline below the caret, everywhere, keeping an indent.

        On the capture line the typed text stays above the caret and the new
        blank line becomes the capture line: the note is written downward. An
        indented line continues its leading spaces; the split and the indent are
        one undo step.
        """
        self.buffer.newline(indent=True)
        self.render_cache = None
        self._changed()

    # ------------------------------------------------------------------ actions

    def _complete(self) -> None:
        line = self.buffer.cursor.line
        before = self.buffer.lines[line]
        text = complete_text(before, self.now)
        self._set_line(line, text)
        if text == before:
            return
        if not parse_line(before, self.now).has_box:
            # The first press only promotes; say so, because the footer's
            # `done` label otherwise reads as a press that did nothing.
            self._show_message("promoted · ctrl-d completes", seconds=NOTICE_SECONDS)

    def _rescue(self) -> None:
        """``ctrl-r``: re-date a stale or future line to today, and say so.

        A plain line under today's marker is neither stale nor dated: rescue
        refuses to type a word into someone's sentence and says there was
        nothing to rescue. A repeating line computes its own next date, so it is
        not re-dated either.
        """
        index = self.buffer.cursor.line
        text = self.buffer.lines[index]
        info = parse_line(text, self.now)
        stale = stale_age(self.buffer.lines, index, self.now) is not None
        dated = info.due is not None or info.repeat is not None
        new = rescue_text(text, self.now) if dated or stale else text
        if new == text or info.repeat is not None:
            self._show_message("nothing to rescue", seconds=NOTICE_SECONDS)
            return
        self._set_line(index, new)
        self._show_message("re-dated to today · ctrl-z undoes", seconds=NOTICE_SECONDS)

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
        """Archive to ``## archive``, or bring an archived line back to today.

        The reader keeps their place: the caret stays on the vacated line's
        neighbour and the scroll does not jump to the archive at the bottom. One
        footer line says what happened.
        """
        index = self.buffer.cursor.line
        if self._in_archive(index):
            lines, target = unarchive_lines(self.buffer.lines, index, self.now)
            lines = _without_empty_archive(lines, target)
            message = "moved back to today · ctrl-z undoes"
        else:
            lines, _target = archive_lines(self.buffer.lines, index)
            message = "moved to archive · ctrl-z undoes"
        if lines == self.buffer.lines:
            self._paint()
            return
        caret = min(index, len(lines) - 1)
        self._replace_lines(lines, Pos(caret, 0))
        self._show_message(message, seconds=NOTICE_SECONDS)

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
        # Undo is a whole-buffer move: the prefix cache cannot be trusted.
        self.render_cache = None
        self._changed()
        self._show_message("undone · ctrl-y redoes", seconds=NOTICE_SECONDS)

    def _redo(self) -> None:
        before = (tuple(self.buffer.lines), self.buffer.cursor, self.buffer.anchor)
        self.buffer.redo()
        after = (tuple(self.buffer.lines), self.buffer.cursor, self.buffer.anchor)
        if before == after:
            self._paint()
            return
        self.render_cache = None
        self._changed()
        self._show_message("redone · ctrl-z undoes", seconds=NOTICE_SECONDS)

    def _reload(self, *, force: bool = False) -> None:
        """``ctrl-l``: re-read the file.

        With no unsaved work it is an ordinary reload. In an open save conflict
        it is the documented choice to take theirs and drop yours. With unsaved
        work and no conflict it refuses, because a key that discards a line
        without being asked is the bug this release exists to remove.
        """
        if self.dirty and not force:
            self._show_message(UNSAVED_RELOAD, seconds=NOTICE_SECONDS)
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
        """Search under three characters is a no-op, not a failed search."""
        if len(self.query) < SEARCH_MIN:
            self.hits = []
            self.hit_index = -1
            self._paint()
            return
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
            # One timer, reset in place: a keystroke must not allocate two
            # timers, which on a 50k note is most of the echo's cost.
            self._autosave_timer.reset()
            return
        self._autosave_timer = self.set_timer(AUTOSAVE_SECONDS, self._autosave)

    def _autosave(self) -> None:
        self._autosave_timer = None
        self._save()

    def _autosave_tick(self) -> None:
        """The max interval: typing without a pause still reaches the disk.

        A trailing debounce alone never fires while a key lands every 50 ms, so
        the note is flushed at least once a second while it stays dirty. A save
        conflict pauses this clock; ctrl-s is the way to ask again.
        """
        if self.conflict or self._dirty_since is None or not self.dirty:
            return
        if time.monotonic() - self._dirty_since >= AUTOSAVE_MAX:
            self._save_now()

    def _save_now(self) -> None:
        self._stop_autosave()
        # ctrl-s during a conflict is the reader asking the same question again;
        # the stamp check decides whether the answer changed.
        self._save(retry=self.conflict)

    def _write_reorder(self) -> None:
        """Queue the one migration write; the first frame is already painted."""
        self._reorder_worker()

    @work(exclusive=True, group="reorder")
    async def _reorder_worker(self) -> None:
        """Persist a chronological buffer after a newest-first open.

        The buffer, not the lines captured at open, is what lands on disk: a
        key typed before this worker ran must not be overwritten. A refused or
        failed write keeps the in-memory note and says so; no line is lost.
        """
        try:
            async with self._save_lock:
                await asyncio.to_thread(self.note.save, list(self.buffer.lines))
        except OSError:
            self._reorder_pending = False
            self._show_message(REORDER_FAILED, seconds=NOTICE_SECONDS)
            return
        self._reorder_pending = False

    def _save(self, *, retry: bool = False) -> None:
        if self.read_only:
            return
        if self.conflict and not retry:
            return
        if not self.dirty:
            return
        if self.demo:
            # A demo note is not a file: nothing is ever written.
            self.dirty = False
            self._dirty_since = None
            self._schedule_rail()
            return
        self._save_worker(self._revision, list(self.buffer.lines), False)

    def _overwrite(self) -> None:
        """``ctrl-o``: write this buffer over the changed file, once, explicitly."""
        if not self.conflict:
            return
        self._stop_autosave()
        self._save_worker(self._revision, list(self.buffer.lines), True)

    def _file_changed(self) -> None:
        """Another writer owns the file: ask, do not write, stay dirty."""
        self._enter_conflict()

    @work(group="save")
    async def _save_worker(self, revision: int, lines: list[str], force: bool = False) -> None:
        """Write off the UI thread, one save at a time so the newest wins."""
        error: OSError | None = None
        changed = False
        try:
            async with self._save_lock:
                await asyncio.to_thread(self.note.save, lines, force=force)
        except OSError as exc:
            if _NOTE_CHANGED is not None and isinstance(exc, _NOTE_CHANGED):
                changed = True
            else:
                error = exc
        if changed:
            self._file_changed()
            return
        if error is not None:
            self._save_failed(error)
            return
        if self.conflict:
            # The explicit overwrite (or a retried ctrl-s) made the file ours.
            self.conflict = False
            self._clear_message()
            self._show_message("saved over the file on disk", seconds=NOTICE_SECONDS)
        if revision == self._revision:
            self.dirty = False
            self._dirty_since = None
        self._reorder_pending = False
        self._schedule_rail()

    async def _flush(self) -> bool:
        """Save before exit, off the UI thread but awaited to completion.

        Returns True when the note is on disk (or there was nothing to write);
        False when the save was refused, so the caller must not exit clean.
        """
        self._stop_autosave()
        if self.read_only:
            return True
        if not (self.dirty or self._reorder_pending):
            return True
        if self.demo:
            self.dirty = False
            self._dirty_since = None
            self._reorder_pending = False
            return True
        try:
            async with self._save_lock:
                await asyncio.to_thread(self.note.save, list(self.buffer.lines))
        except OSError as exc:
            if _NOTE_CHANGED is not None and isinstance(exc, _NOTE_CHANGED):
                self._file_changed()
                return False
            self._save_failed(exc)
            return False
        self.dirty = False
        self._dirty_since = None
        self._reorder_pending = False
        return True

    # ------------------------------------------------------------------ the rail

    def _schedule_rail(self, delay: float = RAIL_SECONDS) -> None:
        if not self.is_mounted or self.read_only:
            return
        if self._rail_timer is not None:
            if self._rail_delay == delay:
                self._rail_timer.reset()
                return
            self._rail_timer.stop()
        self._rail_delay = delay
        self._rail_timer = self.set_timer(delay, self._build_rail)

    def _build_rail(self) -> None:
        """Start the rail projection unless one is already running.

        ``asyncio.to_thread`` keeps running when its coroutine is cancelled, so
        starting a second projection does not replace the first — it stacks on
        top of it. Instead one projection runs at a time; a request that arrives
        meanwhile is remembered only when it is for newer text or a different
        text width, and the finished worker starts exactly one follow-up.
        """
        self._rail_timer = None
        self._rail_delay = None
        if self.read_only:
            return
        revision = self._revision
        width = self._text_width()
        if self._projecting:
            if revision != self._project_revision or width != self._project_width:
                self._project_pending = True
            return
        self._projecting = True
        self._project_revision = revision
        self._project_width = width
        self._rail_worker(revision, list(self.buffer.lines), width)

    @work(exclusive=True, group="rail")
    async def _rail_worker(self, revision: int, lines: list[str], width: int) -> None:
        """Project the note off the UI thread; discard the result if it went stale."""
        now = self.now
        try:
            rail, cache = await asyncio.to_thread(_project, lines, now, width)
            if revision != self._revision:
                return
            self.rail = rail
            self.render_cache = cache
            self.rail_ready = True
            self._paint()
        finally:
            self._projecting = False
            if self._project_pending:
                self._project_pending = False
                self._schedule_rail(RAIL_NOW)

    # ------------------------------------------------------------------ reload

    @work(exclusive=True, group="load")
    async def _reload_worker(self) -> None:
        note = await asyncio.to_thread(Note.load, self.path)
        if _load_error(note) is not None:
            # The reason it is read-only survives a failed retry.
            self.note = note
            self._enter_read_only()
            self._paint()
            return
        fresh, capture = ensure_capture(reorder_lines(note.lines(), self.now), self.now)
        self.note = note
        self.capture = capture
        self._revision += 1
        self.dirty = False
        self._dirty_since = None
        self.render_cache = None
        # Only a successful load clears the read-only state and its reason, and
        # with it any save conflict: the buffer is now exactly what is on disk.
        self.read_only = False
        self.error = None
        self.conflict = False
        reordered = needs_reorder(note.lines(), self.now)
        self._reorder_pending = reordered
        if fresh != self.buffer.lines:
            self._replace_lines(fresh, Pos(capture, 0), touch=False)
        else:
            self.buffer.goto(Pos(capture, 0))
            self._paint()
        self._show_message("reloaded from disk", seconds=NOTICE_SECONDS)
        self._schedule_rail(RAIL_NOW)
        if reordered:
            self._write_reorder()
