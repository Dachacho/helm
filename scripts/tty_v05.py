"""Drive the v0.5 editor feel in a real pty and judge what a person sees.

No third-party dependencies: ``pty``, ``select``, ``fcntl`` and a small VT
screen that remembers the SGR colour of every cell are enough. Raw captures
land in ``lab/runs/tty/v05-*.txt`` (gitignored).

    PYTHONPATH=src .venv/bin/python scripts/tty_v05.py 60x18 80x24 120x40

Per size it launches ``python -m helm`` with ``HELM_NOTE`` in a fresh temp
``HOME``, types a paragraph downward (eight lines, one a task, one CJK plus an
emoji, one long enough to soft-wrap), and then runs one scenario:

1. word motion (``ctrl-<-``/``->``) and paragraph motion (``ctrl-up``/``down``)
   land the caret where an editor puts it;
2. ``ctrl-shift-<-`` selects exactly two words, and the graphite slab
   ``#2E323A`` = (46, 50, 58) is painted behind them, including across a wrap;
3. ``ctrl-c``, move to today's capture line, ``ctrl-v``: the text lands and the
   copy footer says what happened;
4. ``ctrl-z`` three times: a typed run, the paste and another typed run, each
   one action, never one character;
5. typing over a selection replaces it;
6. ``esc`` clears the selection and destroys nothing;
7. quit, reopen: the file is byte-for-byte the typed lines, top-down, and no
   wrap boundary ever cuts a word.

Two harness moves keep the last check honest: one word is typed on the capture
line *before* the paste, so the third undo lands on a blank line instead of
eating a word of the paragraph, and the type-over of step 5 is undone once after
``esc`` (that extra ``ctrl-z`` is labelled in the capture names). The scenario
itself is unchanged; its edits are simply all undone, so the saved note can be
compared with what was typed.

The fresh temp ``HOME`` also gets a ``PATH`` with no native clipboard writer, so
``pbcopy``/``xclip`` never touch the verifier's real clipboard: OSC 52 is
written into the pty where nothing interprets it, which is exactly the "driver
accepted it" path the footer reports.

Exit 0 only when every size passes.
"""

from __future__ import annotations

import codecs
import fcntl
import itertools
import os
import pty
import re
import select
import struct
import sys
import tempfile
import termios
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "lab" / "runs" / "tty"

#: The selection slab, from ``theme.Palette.select``. Spelled out here on
#: purpose: the check asserts what a user sees, not what helm exports.
SLAB = (46, 50, 58)

#: Terminal sequences a clean exit must emit.
ALT_SCREEN_OFF = "\x1b[?1049l"
CURSOR_SHOW = "\x1b[?25h"
CARET_RESTORE = "\x1b[0 q"

#: Footer answers, spelled out for the same reason.
COPIED = "copied · ctrl-v pastes"
UNDONE = "undone · ctrl-y redoes"

#: The paragraph, in the order it is typed. Line 4 is 186 cells, so it wraps at
#: 60x18 (54 cells), 80x24 (74) and 120x40 (75). Line 3 is a task, line 6 has
#: CJK and two emoji. None of them contains a date word, so the rail stays quiet.
TYPED: tuple[str, ...] = (
    "alpha bravo charlie delta echo foxtrot golf",
    "hotel india juliet kilo lima mike november",
    "- [ ] buy milk and eggs for the weekend",
    (
        "the quick brown fox jumps over the lazy dog again and again while the long "
        "line keeps going past every column so it has to wrap somewhere sensible "
        "without splitting a single word in half"
    ),
    "oscar papa quebec romeo sierra tango uniform",
    "学習 日本語 ノート 📝 done ✅ two",
    "victor whiskey xray yankee zulu anchor bravo",
    "charlie delta echo foxtrot golf hotel india",
)

UP = "\x1b[A"
DOWN = "\x1b[B"
CTRL_RIGHT = "\x1b[1;5C"
CTRL_LEFT = "\x1b[1;5D"
CTRL_UP = "\x1b[1;5A"
CTRL_DOWN = "\x1b[1;5B"
CTRL_SHIFT_LEFT = "\x1b[1;6D"
CTRL_SHIFT_RIGHT = "\x1b[1;6C"
CTRL_HOME = "\x1b[1;5H"
CTRL_END = "\x1b[1;5F"
CTRL_C = "\x03"
CTRL_T = "\x14"
CTRL_V = "\x16"
CTRL_Z = "\x1a"
CTRL_Q = "\x11"
ESC = "\x1b"

Cell = tuple[str, object, object]


def cell_width(char: str) -> int:
    """Terminal cells one code point occupies, after combining marks."""
    if unicodedata.combining(char):
        return 0
    return 2 if unicodedata.east_asian_width(char) in {"W", "F"} else 1


def cell_len(text: str) -> int:
    return sum(cell_width(char) for char in text)


class Screen:
    """A minimal VT screen: cursor moves, erases, and SGR foreground/background."""

    def __init__(self, width: int, height: int) -> None:
        self.width = width
        self.height = height
        self.grid: list[list[Cell]] = [
            [(" ", None, None) for _ in range(width)] for _ in range(height)
        ]
        self.row = 0
        self.col = 0
        self.cursor = (0, 0)
        self.saved = (0, 0)
        self.pending = ""
        self.wrap = False
        self.fg: object = None
        self.bg: object = None
        self.decoder = codecs.getincrementaldecoder("utf-8")("replace")

    def clear(self) -> None:
        self.grid = [
            [(" ", self.fg, self.bg) for _ in range(self.width)] for _ in range(self.height)
        ]

    def _put(self, char: str) -> None:
        width = cell_width(char)
        if width == 0:
            return
        if self.wrap:
            self.wrap = False
            self.col = 0
            self._linefeed()
        if self.col + width > self.width:
            self.col = 0
            self._linefeed()
        self.grid[self.row][self.col] = (char, self.fg, self.bg)
        if width == 2 and self.col + 1 < self.width:
            self.grid[self.row][self.col + 1] = ("", self.fg, self.bg)
        self.col += width
        if self.col >= self.width:
            self.col = self.width - 1
            self.wrap = True

    def _linefeed(self) -> None:
        self.row += 1
        if self.row >= self.height:
            self.grid.pop(0)
            self.grid.append([(" ", None, None) for _ in range(self.width)])
            self.row = self.height - 1

    def feed(self, data: str) -> None:
        data = self.pending + data
        self.pending = ""
        index = 0
        while index < len(data):
            char = data[index]
            if char == "\x1b":
                consumed = self._escape(data, index)
                if consumed is None:
                    self.pending = data[index:]
                    return
                index = consumed
                continue
            if char == "\r":
                self.col = 0
                self.wrap = False
            elif char == "\n":
                self._linefeed()
                self.wrap = False
            elif char == "\b":
                self.col = max(0, self.col - 1)
            elif char == "\t":
                self.col = min(self.width - 1, (self.col // 8 + 1) * 8)
            elif char >= " " and char != "\x7f":
                self._put(char)
            index += 1

    def _escape(self, data: str, index: int) -> int | None:
        if index + 1 >= len(data):
            return None
        nxt = data[index + 1]
        if nxt == "]":  # OSC ... BEL or ST
            end = data.find("\x07", index)
            if end == -1:
                end = data.find("\x1b\\", index)
                return None if end == -1 else end + 2
            return end + 1
        if nxt not in "[(":
            return index + 2
        if nxt == "(":
            return index + 3
        end = index + 2
        while end < len(data) and not ("@" <= data[end] <= "~"):
            end += 1
        if end >= len(data):
            return None
        self._csi(data[index + 2 : end], data[end])
        return end + 1

    def _sgr(self, body: str) -> None:
        parts = [part for part in body.split(";") if part != ""] or ["0"]
        index = 0
        while index < len(parts):
            try:
                code = int(parts[index].split(":")[0])
            except ValueError:
                index += 1
                continue
            if code == 0:
                self.fg = self.bg = None
            elif code in (38, 48):
                target = "fg" if code == 38 else "bg"
                mode = parts[index + 1] if index + 1 < len(parts) else ""
                if mode == "2" and index + 4 < len(parts):
                    setattr(self, target, tuple(int(part) for part in parts[index + 2 : index + 5]))
                    index += 4
                elif mode == "5" and index + 2 < len(parts):
                    setattr(self, target, ("256", int(parts[index + 2])))
                    index += 2
            elif code == 39:
                self.fg = None
            elif code == 49:
                self.bg = None
            elif 30 <= code <= 37 or 90 <= code <= 97:
                self.fg = ("ansi", code)
            elif 40 <= code <= 47 or 100 <= code <= 107:
                self.bg = ("ansi", code)
            index += 1

    def _csi(self, body: str, final: str) -> None:
        private = body.startswith("?")
        body = body.lstrip("?=>")
        parts = [part for part in body.split(";") if part != ""]
        try:
            params = [int(part.split(":")[0]) for part in parts]
        except ValueError:
            params = []

        def param(index: int, default: int = 1) -> int:
            return params[index] if index < len(params) and params[index] else default

        if final == "m":
            self._sgr(body)
        elif final in {"H", "f"}:
            self.row = min(self.height - 1, max(0, param(0) - 1))
            self.col = min(self.width - 1, max(0, param(1) - 1))
            self.cursor = (self.row, self.col)
        elif final == "A":
            self.row = max(0, self.row - param(0))
        elif final == "B":
            self.row = min(self.height - 1, self.row + param(0))
        elif final == "C":
            self.col = min(self.width - 1, self.col + param(0))
        elif final == "D":
            self.col = max(0, self.col - param(0))
        elif final == "E":
            self.row = min(self.height - 1, self.row + param(0))
            self.col = 0
        elif final == "F":
            self.row = max(0, self.row - param(0))
            self.col = 0
        elif final == "G":
            self.col = min(self.width - 1, max(0, param(0) - 1))
        elif final == "d":
            self.row = min(self.height - 1, max(0, param(0) - 1))
        elif final == "J":
            mode = params[0] if params else 0
            if mode in {2, 3}:
                self.clear()
            elif mode == 0:
                for col in range(self.col, self.width):
                    self.grid[self.row][col] = (" ", self.fg, self.bg)
                for row in range(self.row + 1, self.height):
                    self.grid[row] = [(" ", self.fg, self.bg) for _ in range(self.width)]
            elif mode == 1:
                for row in range(self.row):
                    self.grid[row] = [(" ", self.fg, self.bg) for _ in range(self.width)]
                for col in range(self.col + 1):
                    self.grid[self.row][col] = (" ", self.fg, self.bg)
        elif final == "K":
            mode = params[0] if params else 0
            if mode == 0:
                for col in range(self.col, self.width):
                    self.grid[self.row][col] = (" ", self.fg, self.bg)
            elif mode == 1:
                for col in range(self.col + 1):
                    self.grid[self.row][col] = (" ", self.fg, self.bg)
            elif mode == 2:
                self.grid[self.row] = [(" ", self.fg, self.bg) for _ in range(self.width)]
        elif final == "s":
            self.saved = (self.row, self.col)
        elif final == "u":
            self.row, self.col = self.saved
        elif final == "X":
            count = param(0)
            for col in range(self.col, min(self.width, self.col + count)):
                self.grid[self.row][col] = (" ", self.fg, self.bg)
        elif final == "P":
            count = param(0)
            line = self.grid[self.row]
            del line[self.col : self.col + count]
            line.extend([(" ", self.fg, self.bg)] * (self.width - len(line)))
        elif final == "@":
            count = param(0)
            line = self.grid[self.row]
            for _ in range(count):
                line.insert(self.col, (" ", self.fg, self.bg))
            del line[self.width :]
        elif final == "L":
            for _ in range(param(0)):
                self.grid.insert(self.row, [(" ", self.fg, self.bg) for _ in range(self.width)])
                self.grid.pop()
        elif final == "M":
            for _ in range(param(0)):
                self.grid.pop(self.row)
                self.grid.append([(" ", self.fg, self.bg) for _ in range(self.width)])
        elif private and final == "h" and 1049 in params:
            self.clear()

    def text(self) -> str:
        return "\n".join("".join(cell[0] for cell in row).rstrip() for row in self.grid)


@dataclass(frozen=True)
class Snap:
    """One captured frame: the grid, the terminal cursor, and the plain text."""

    name: str
    grid: tuple[tuple[Cell, ...], ...]
    cursor: tuple[int, int]

    @property
    def width(self) -> int:
        return len(self.grid[0]) if self.grid else 0

    @property
    def height(self) -> int:
        return len(self.grid)

    def raw(self, row: int) -> str:
        return "".join(cell[0] for cell in self.grid[row])

    def row(self, row: int) -> str:
        return self.raw(row).rstrip()

    def text(self) -> str:
        return "\n".join(self.row(index) for index in range(self.height))


# ---------------------------------------------------------------------------
# layout: where the note body and the footer sit at each shipped size
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Layout:
    width: int
    height: int
    body_start: int
    body_end: int
    text_start: int
    text_end: int
    text_width: int
    footer_start: int


def layout(width: int, height: int) -> Layout:
    """The v0.5 frame's regions, derived from the documented budget.

    60x18 keeps a two-row strip and a two-row footer; 80x24 keeps a three-row
    strip, a spacer and a one-row footer; 120x40 is the panel. The header, the
    rule and the sticky marker are always three rows.
    """
    panel = width >= 108
    strip = 0 if panel else (3 if width >= 80 else 2)
    spacer = 0 if panel or width < 80 else 1
    footer_rows = 1 if width >= 80 else 2
    fixed = 2 + 1 + strip + spacer + 1 + footer_rows
    body = height - fixed
    note_width = (width - 4) - (36 + 1 + 2) if panel else (width - 4)
    return Layout(
        width=width,
        height=height,
        body_start=3,
        body_end=3 + body,
        text_start=4,
        text_end=2 + note_width,
        text_width=note_width - 2,
        footer_start=height - footer_rows,
    )


def note_text(snap: Snap, lay: Layout, row: int) -> str:
    return "".join(cell[0] for cell in snap.grid[row][lay.text_start : lay.text_end]).rstrip()


def bar_rows(snap: Snap) -> list[int]:
    """Rows with the painted caret ``▌`` in the gutter, in screen order."""
    return [row for row in range(snap.height) if snap.raw(row)[2:3] == "▌"]


def footer_text(snap: Snap, lay: Layout) -> str:
    return " ".join(snap.row(row) for row in range(lay.footer_start, snap.height)).strip()


def find_row(snap: Snap, lay: Layout, line: str) -> int | None:
    """The body row showing all of ``line`` (an unwrapped line), or None."""
    for row in range(lay.body_start, lay.body_end):
        if note_text(snap, lay, row) == line:
            return row
    return None


# ---------------------------------------------------------------------------
# alignment: map the rendered rows onto the document, and catch a split word
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Span:
    """One rendered row: which doc line chunk it shows and where it starts."""

    line: int
    offset: int
    row: int
    x: int


def align(
    snap: Snap, lay: Layout, doc: tuple[str, ...] | list[str], first: int = 0
) -> tuple[list[Span] | None, list[str], int]:
    """Walk the visible body from ``doc[first]`` and return the spans.

    A row must be the next chunk of the doc line, in order; a row that ends
    before the line does must end at a space. That last rule is the word-split
    test: a row ending inside a word leaves a word character on both sides of
    the seam. ``consumed`` is the number of doc lines the window showed in full.
    """
    errors: list[str] = []
    rows = [(row, note_text(snap, lay, row)) for row in range(lay.body_start, lay.body_end)]
    probe = doc[first]
    start = None
    for index, (_, text) in enumerate(rows):
        if text and len(text) >= min(8, len(probe)) and probe.startswith(text):
            start = index
            break
    if start is None:
        return None, [f"the visible note never shows line {first} ({probe[:40]!r})"], 0

    spans: list[Span] = []
    line = first
    offset = 0
    for index in range(start, len(rows)):
        row, text = rows[index]
        if line >= len(doc):
            break
        target = doc[line]
        if not text:
            if target == "":
                line += 1
                offset = 0
                continue
            break
        if not target.startswith(text, offset):
            errors.append(
                f"row {row} shows {text!r}, not line {line} from char {offset}: "
                f"{target[offset:offset + 40]!r}"
            )
            break
        spans.append(Span(line, offset, row, lay.text_start))
        offset += len(text)
        if offset >= len(target):
            line += 1
            offset = 0
        elif target[offset] != " " and target[offset - 1] != " ":
            errors.append(
                f"WORD SPLIT at the wrap on row {row}: "
                f"...{target[max(0, offset - 14):offset]!r} | {target[offset:offset + 14]!r}..."
            )
            break
        else:
            # The row's trailing space was trimmed from the screen text; the
            # next row starts on the next word.
            while offset < len(target) and target[offset] == " ":
                offset += 1
            if offset >= len(target):
                line += 1
                offset = 0
    return spans, errors, line


def expect_caret(
    spans: list[Span], doc: tuple[str, ...] | list[str], line: int, col: int
) -> tuple[int, int] | None:
    """Where the caret should be drawn for ``(line, col)``: (row, cell) or None."""
    found = [span for span in spans if span.line == line and span.offset <= col]
    if not found:
        return None
    span = found[-1]
    return span.row, span.x + cell_len(doc[line][span.offset : col])


# ---------------------------------------------------------------------------
# the selection slab
# ---------------------------------------------------------------------------


def slab_cells(snap: Snap) -> set[tuple[int, int]]:
    return {
        (row, col)
        for row in range(snap.height)
        for col in range(snap.width)
        if snap.grid[row][col][2] == SLAB
    }


def slab_rows(cells_set: set[tuple[int, int]]) -> list[tuple[int, list[int]]]:
    """Rows with a slab, each with its columns in order."""
    rows: dict[int, list[int]] = {}
    for row, col in cells_set:
        rows.setdefault(row, []).append(col)
    return [(row, sorted(rows[row])) for row in sorted(rows)]


def slab_text(snap: Snap, cells_set: set[tuple[int, int]]) -> str:
    chunks: list[str] = []
    for row, cols in slab_rows(cells_set):
        chunks.append("".join(snap.grid[row][col][0] for col in cols))
    return "".join(chunks)


def contiguous(cols: list[int]) -> bool:
    """True when the columns are consecutive cells (a wide glyph is two cells)."""
    return all(second - first in (1, 2) for first, second in itertools.pairwise(cols))


# ---------------------------------------------------------------------------
# the pty session
# ---------------------------------------------------------------------------


class Pty:
    """One ``python -m helm`` in a pty, with frame captures and raw bytes."""

    def __init__(
        self, width: int, height: int, note: Path | None = None, tag: str = ""
    ) -> None:
        self.width = width
        self.height = height
        self.lay = layout(width, height)
        self.workdir = Path(tempfile.mkdtemp(prefix=f"helm-v05-{width}x{height}-"))
        self.note = Path(note) if note is not None else self.workdir / "helm.md"
        self.prefix = f"v05-{tag + '-' if tag else ''}{width}x{height}"
        self.env = {
            **os.environ,
            "HOME": str(self.workdir),
            "HELM_NOTE": str(self.note),
            "PYTHONPATH": str(ROOT / "src"),
            "TERM": "xterm-256color",
            # A truecolor terminal, so the slab is exactly #2E323A = (46,50,58)
            # and the check can name the colour. In a 256-colour terminal Rich
            # quantises the same slab to `48;5;N`; the selection is still
            # painted, it is just not the exact hex.
            "COLORTERM": "truecolor",
            "COLUMNS": str(width),
            "LINES": str(height),
            # No pbcopy/wl-copy/xclip: the verifier's clipboard is left alone.
            "PATH": str(self.workdir / "empty-path"),
        }
        for name in ("HELM_CONFIG", "XDG_CONFIG_HOME"):
            self.env.pop(name, None)
        (self.workdir / "empty-path").mkdir()
        self.screen = Screen(width, height)
        self.raw: list[bytes] = []
        self.snaps: dict[str, Snap] = {}
        self.pid = -1
        self.fd = -1
        self.status: int | None = None

    def start(self) -> None:
        pid, fd = pty.fork()
        if pid == 0:  # pragma: no cover - the child is a separate process
            fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack("HHHH", self.height, self.width, 0, 0))
            os.chdir(ROOT)
            os.execvpe(sys.executable, [sys.executable, "-m", "helm"], self.env)
        self.pid, self.fd = pid, fd

    def drain(self, idle: float = 0.5, limit: float = 15.0) -> None:
        deadline = time.time() + limit
        last = time.time()
        started = False
        while time.time() < deadline:
            ready, _, _ = select.select([self.fd], [], [], 0.02)
            if ready:
                try:
                    data = os.read(self.fd, 65536)
                except OSError:
                    return
                if not data:
                    return
                self.raw.append(data)
                self.screen.feed(self.screen.decoder.decode(data))
                started = True
                last = time.time()
            elif started and time.time() - last > idle:
                return

    def snap(self, name: str, idle: float = 0.5) -> Snap:
        self.drain(idle=idle)
        grid = tuple(tuple(cell for cell in row) for row in self.screen.grid)
        snap = Snap(name=name, grid=grid, cursor=self.screen.cursor)
        self.snaps[name] = snap
        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / f"{self.prefix}-{name}.txt").write_text(snap.text() + "\n", encoding="utf-8")
        return snap

    def text(self, value: str, delay: float = 0.012) -> None:
        for char in value:
            os.write(self.fd, char.encode("utf-8"))
            time.sleep(delay)

    def key(self, sequence: str, delay: float = 0.05) -> None:
        os.write(self.fd, sequence.encode("utf-8"))
        time.sleep(delay)

    def quit(self) -> str:
        try:
            self.key(CTRL_Q)
            self.drain(idle=0.4, limit=6.0)
        except OSError:
            pass
        deadline = time.time() + 6.0
        while time.time() < deadline:
            done, code = os.waitpid(self.pid, os.WNOHANG)
            if done:
                self.status = code
                break
            time.sleep(0.05)
        if self.status is None:
            try:
                os.kill(self.pid, 15)
            except ProcessLookupError:
                pass
            _, self.status = os.waitpid(self.pid, 0)
        self.drain(idle=0.2, limit=1.0)
        try:
            os.close(self.fd)
        except OSError:
            pass
        raw = b"".join(self.raw).decode("utf-8", "replace")
        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / f"{self.prefix}-raw.txt").write_text(raw, encoding="utf-8")
        (OUT / f"{self.prefix}-frames.txt").write_text(
            "\n\n".join(
                f"===== {snap.name} =====\n{snap.text()}" for snap in self.snaps.values()
            )
            + "\n",
            encoding="utf-8",
        )
        return raw


def build_doc(replaced: str) -> tuple[str, ...]:
    """The paragraph with line 2 replaced (the step-5 edit), for alignment."""
    return (TYPED[0], replaced) + TYPED[2:]


# ---------------------------------------------------------------------------
# one size, the whole scenario
# ---------------------------------------------------------------------------


def run(width: int, height: int) -> list[str]:
    failures: list[str] = []
    session = Pty(width, height)
    session.start()
    lay = session.lay

    def fail(message: str) -> None:
        failures.append(message)

    def spans_for(snap: Snap, doc: tuple[str, ...] = TYPED, label: str = "") -> list[Span]:
        spans, errors, _consumed = align(snap, lay, doc)
        for error in errors:
            fail(f"{label or snap.name}: {error}")
        return spans or []

    def caret_is(snap: Snap, spans: list[Span], doc: tuple[str, ...], line: int, col: int, label: str) -> None:
        expected = expect_caret(spans, doc, line, col)
        if expected is None:
            fail(f"{label}: no rendered row holds line {line} col {col}")
            return
        row, cell = expected
        if snap.cursor != (row, cell):
            fail(f"{label}: caret drawn at {snap.cursor}, expected {(row, cell)}")
        bars = bar_rows(snap)
        if bars != [row]:
            fail(f"{label}: caret bar on rows {bars}, expected only {row}")

    def select_two_words() -> Snap:
        session.key(CTRL_HOME)
        session.key(DOWN)
        session.key(DOWN)
        session.key(CTRL_RIGHT)
        session.key(CTRL_RIGHT)
        session.key(CTRL_SHIFT_LEFT)
        session.key(CTRL_SHIFT_LEFT)
        return session.snap("two-words")

    pasted = ""
    try:
        start = session.snap("start", idle=1.2)
        if "helm" not in start.row(0):
            fail("the first frame has no helm header")
        if "type here" not in start.text():
            fail("the fresh note has no capture ghost line")
        # The sticky marker names the day when the note has scrolled past its
        # marker; when the whole note fits, the marker line is in the body
        # instead and the sticky row is blank on purpose.
        marker_in_body = any(
            note_text(start, lay, row).startswith("## ")
            for row in range(lay.body_start, lay.body_end)
        )
        if not marker_in_body and not re.search(r"[a-z]{3} \d{1,2} [a-z]{3}", start.row(2)):
            fail(f"neither the sticky marker nor the body names a day: {start.row(2)!r}")

        # 1. the paragraph, typed downward, one line at a time.
        for line in TYPED:
            session.text(line)
            session.key("\r")
        typed = session.snap("typed", idle=0.9)
        bars = bar_rows(typed)
        if len(bars) != 1 or note_text(typed, lay, bars[0]) != "type here":
            fail("after the paragraph the caret is not on a fresh capture line")

        # The viewport opens at the end; go to the top so the whole wrap is visible.
        session.key(CTRL_HOME)
        top = session.snap("typed-top")
        spans = spans_for(top)
        wrapped = len({span.row for span in spans if span.line == 3})
        if wrapped < 2:
            fail(f"the long line did not soft-wrap on screen ({wrapped} row(s))")
        if not note_text(top, lay, lay.body_start).startswith("## "):
            fail(f"ctrl-home did not scroll to the day marker: {note_text(top, lay, lay.body_start)!r}")
        if top.cursor != (lay.body_start, 4) or bar_rows(top) != [lay.body_start]:
            fail(f"ctrl-home put the caret at {top.cursor}, expected the marker's row, column 4")

        # 1. word motion: word by word and across the line end. ``TYPED`` index
        #    1 is the second typed line; the buffer line index is one higher
        #    because today's marker is line 0.
        session.key(DOWN)
        session.key(DOWN)
        word_zero = session.snap("word-0")
        spans = spans_for(word_zero)
        caret_is(word_zero, spans, TYPED, 1, 0, "line 2 column 0")
        session.key(CTRL_RIGHT)
        word_one = session.snap("word-1")
        caret_is(word_one, spans, TYPED, 1, TYPED[1].index(" "), "ctrl-right")
        session.key(CTRL_RIGHT)
        word_two = session.snap("word-2")
        caret_is(word_two, spans, TYPED, 1, TYPED[1].index(" juliet"), "ctrl-right twice")
        session.key(CTRL_LEFT)
        word_back = session.snap("word-back")
        caret_is(word_back, spans, TYPED, 1, TYPED[1].index("india"), "ctrl-left")
        session.key(CTRL_LEFT)
        session.key(CTRL_LEFT)
        word_across = session.snap("word-across")
        caret_is(
            word_across,
            spans,
            TYPED,
            0,
            TYPED[0].rindex(" ") + 1,
            "ctrl-left across the line end",
        )

        # 1. paragraph motion: the previous break (today's marker), then the blank
        #    capture line at the end of today's block.
        session.key(CTRL_UP)
        para_up = session.snap("para-up")
        bars = bar_rows(para_up)
        marker_row = next(
            (row for row in range(lay.body_start, lay.body_end)
             if note_text(para_up, lay, row).startswith("## ")),
            None,
        )
        if marker_row is None:
            fail("ctrl-up: no day marker in the visible note")
        elif bars != [marker_row] or para_up.cursor != (marker_row, 4):
            fail(
                f"ctrl-up did not land on the day marker: caret {para_up.cursor}, "
                f"bar {bars}, marker row {marker_row}"
            )
        session.key(CTRL_DOWN)
        para_down = session.snap("para-down")
        bars = bar_rows(para_down)
        if len(bars) != 1 or note_text(para_down, lay, bars[0]) != "type here":
            fail(f"ctrl-down did not land on the blank capture line: caret {para_down.cursor}")
        if para_down.cursor != (bars[0] if bars else -1, 4):
            fail(f"ctrl-down put the caret at {para_down.cursor}, expected column 4")
        session.key(CTRL_DOWN)
        para_again = session.snap("para-down-again")
        if para_again.cursor != para_down.cursor:
            fail("ctrl-down moved past the end of the note")
        session.key(CTRL_UP)
        para_back = session.snap("para-back")
        if para_back.cursor != para_up.cursor:
            fail("ctrl-up from the end did not return to the day marker")

        # 2. two words selected: the graphite slab behind them, not just a caret.
        two_words = select_two_words()
        slab = slab_cells(two_words)
        runs = slab_rows(slab)
        if not slab:
            fail("selecting two words painted no slab (no (46,50,58) background)")
        else:
            if len(runs) != 1:
                fail(f"two words painted {len(runs)} slab rows, expected 1")
            row, cols = runs[0]
            if not contiguous(cols):
                fail(f"the selection slab is not contiguous: {cols}")
            expected_cols = list(range(4, 4 + cell_len("hotel india")))
            if cols != expected_cols:
                fail(f"the slab covers columns {cols}, expected {expected_cols}")
            text = slab_text(two_words, slab)
            if text != "hotel india":
                fail(f"the slab text is {text!r}, expected 'hotel india'")
            if len(text.split()) != 2:
                fail(f"the slab reads {text!r}, not exactly two words")
        spans = spans_for(two_words, TYPED, "two-words")
        caret_is(two_words, spans, TYPED, 1, 0, "selection start")

        # 2. the same, across a soft wrap: the last word of one row and the first
        #    of the next, selected with two ctrl-shift-left presses.
        session.key(ESC, delay=0.4)
        session.key(CTRL_HOME)
        for _ in range(4):
            session.key(DOWN)
        row_one = session.snap("wrap-row-1")
        spans = spans_for(row_one, TYPED, "wrap-row-1")
        caret_is(row_one, spans, TYPED, 3, 0, "start of the long line")
        line4 = [span for span in spans if span.line == 3]
        if len(line4) < 2:
            fail("the long line has no second row to select across")
        else:
            first_row, second_row = line4[0], line4[1]
            doc4 = TYPED[3]
            word = doc4[second_row.offset :].split(" ")[0]
            session.key(DOWN)
            row_two = session.snap("wrap-row-2")
            caret_is(row_two, spans, TYPED, 3, second_row.offset, "down to the wrap")
            session.key(CTRL_RIGHT)
            row_end = session.snap("wrap-word-end")
            caret_is(
                row_end,
                spans,
                TYPED,
                3,
                second_row.offset + len(word),
                "ctrl-right on the second row",
            )
            session.key(CTRL_SHIFT_LEFT)
            session.key(CTRL_SHIFT_LEFT)
            across = session.snap("wrap-selection")
            prev_word_start = doc4[: second_row.offset].rstrip(" ").rfind(" ") + 1
            caret_is(across, spans, TYPED, 3, prev_word_start, "two words across the wrap")
            slab = slab_cells(across)
            runs = slab_rows(slab)
            if len(runs) != 2:
                fail(f"the wrap selection paints {len(runs)} rows, expected 2")
            else:
                (upper, upper_cols), (lower, lower_cols) = runs
                if not contiguous(upper_cols) or not contiguous(lower_cols):
                    fail("the wrap selection slab is not contiguous on both rows")
                expected_upper = list(
                    range(
                        first_row.x + cell_len(doc4[first_row.offset : prev_word_start]),
                        first_row.x + cell_len(doc4[first_row.offset : second_row.offset]),
                    )
                )
                expected_lower = list(range(first_row.x, first_row.x + cell_len(word)))
                if upper_cols != expected_upper:
                    fail(f"the upper slab covers {upper_cols}, expected {expected_upper}")
                if lower_cols != expected_lower:
                    fail(f"the lower slab covers {lower_cols}, expected {expected_lower}")
                text = slab_text(across, slab)
                if len(text.split()) != 2:
                    fail(f"the wrap slab reads {text!r}, not exactly two words")
                if lower != upper + 1:
                    fail(f"the wrap slab rows are {upper} and {lower}, not adjacent")
                pasted = text

        # 3. copy, move to today's capture line, paste.
        session.key(CTRL_C)
        copy = session.snap("copy")
        if COPIED not in footer_text(copy, lay):
            fail(f"ctrl-c did not answer {COPIED!r}: footer {footer_text(copy, lay)!r}")
        clipboard = slab_text(copy, slab_cells(copy))
        if clipboard != pasted or not clipboard:
            fail(f"the copied text is {clipboard!r}, expected {pasted!r}")

        session.key(CTRL_T)
        capture = session.snap("capture-line")
        bars = bar_rows(capture)
        if len(bars) != 1 or capture.cursor != (bars[0], 4):
            fail(f"ctrl-t did not put the caret on the capture line: {capture.cursor}")
        if bars and note_text(capture, lay, bars[0]) != "type here":
            fail("ctrl-t did not land on the ghost capture line")

        session.text("temp")
        before_paste = session.snap("word-on-capture")
        row = before_paste.cursor[0]
        if note_text(before_paste, lay, row) != "temp":
            fail(f"typing on the capture line shows {note_text(before_paste, lay, row)!r}")
        if before_paste.cursor != (row, 4 + cell_len("temp")):
            fail(f"the capture caret is {before_paste.cursor}, expected the end of the word")

        session.key(CTRL_V)
        pasted_snap = session.snap("pasted")
        row = pasted_snap.cursor[0]
        landed = "temp" + clipboard
        if note_text(pasted_snap, lay, row) != landed:
            fail(f"paste landed as {note_text(pasted_snap, lay, row)!r}, expected {landed!r}")
        if pasted_snap.cursor != (row, 4 + cell_len(landed)):
            fail(f"after the paste the caret is {pasted_snap.cursor}, expected the text end")
        footer = footer_text(pasted_snap, lay)
        if COPIED in footer or "clipboard" in footer:
            fail(f"the paste footer still talks about the copy: {footer!r}")

        session.text("abc")
        after_typing = session.snap("typed-after-paste")
        if note_text(after_typing, lay, after_typing.cursor[0]) != landed + "abc":
            fail("the typed word after the paste did not land at the caret")

        # 4. three undos, each one action.
        session.key(CTRL_Z)
        undo_one = session.snap("undo-1")
        if note_text(undo_one, lay, undo_one.cursor[0]) != landed:
            fail(
                "the first undo did not remove the whole typed word 'abc': "
                f"{note_text(undo_one, lay, undo_one.cursor[0])!r}"
            )
        if UNDONE not in footer_text(undo_one, lay):
            fail(f"the undo footer lost {UNDONE!r}: {footer_text(undo_one, lay)!r}")
        session.key(CTRL_Z)
        undo_two = session.snap("undo-2")
        if note_text(undo_two, lay, undo_two.cursor[0]) != "temp":
            fail(
                "the second undo did not remove the whole paste: "
                f"{note_text(undo_two, lay, undo_two.cursor[0])!r}"
            )
        session.key(CTRL_Z)
        undo_three = session.snap("undo-3")
        bars = bar_rows(undo_three)
        if len(bars) != 1 or note_text(undo_three, lay, bars[0]) != "type here":
            fail(
                "the third undo did not restore the blank capture line: "
                f"{note_text(undo_three, lay, undo_three.cursor[0])!r}"
            )

        # 4. nothing else disappeared: the paragraph is intact from both ends.
        session.key(CTRL_HOME)
        intact_top = session.snap("intact-top")
        spans, errors, consumed = align(intact_top, lay, TYPED)
        for error in errors:
            fail(f"after three undos: {error}")
        if consumed < 6:
            fail(f"after three undos the top window showed only {consumed} typed lines")
        session.key(CTRL_END)
        for step in range(4):
            session.key(UP)
            walk = session.snap(f"intact-up-{step}")
            bars = bar_rows(walk)
            row = bars[0] if len(bars) == 1 else walk.cursor[0]
            shown = note_text(walk, lay, row)
            expected = TYPED[-1 - step]
            if shown != expected:
                fail(f"after three undos line {8 - step} reads {shown!r}, expected {expected!r}")

        # 5. typing over a selection replaces it.
        replaced = "z juliet kilo lima mike november"
        replaced_doc = build_doc(replaced)
        two = select_two_words()
        if slab_text(two, slab_cells(two)) != "hotel india":
            fail("the second two-word selection does not read 'hotel india'")
        session.text("z")
        typed_over = session.snap("typed-over")
        spans = spans_for(typed_over, replaced_doc, "typed-over")
        if find_row(typed_over, lay, replaced) is None:
            fail(f"typing over the selection did not replace it with {replaced!r}")
        if slab_cells(typed_over):
            fail("the slab survived the replacement")
        caret_is(typed_over, spans, replaced_doc, 1, 1, "after the replacement")

        # 6. esc clears a selection and destroys nothing.
        session.key(CTRL_SHIFT_RIGHT)
        session.key(CTRL_SHIFT_RIGHT)
        chosen = session.snap("select-before-esc")
        chosen_slab = slab_cells(chosen)
        if not chosen_slab:
            fail("the selection before esc painted no slab")
        elif len(slab_text(chosen, chosen_slab).split()) != 2:
            fail(f"the esc selection reads {slab_text(chosen, chosen_slab)!r}, not two words")
        session.key(ESC, delay=0.4)
        escaped = session.snap("escaped")
        if slab_cells(escaped):
            fail("esc did not clear the selection slab")
        if find_row(escaped, lay, replaced) is None:
            fail("esc destroyed or changed the line the selection was on")
        if escaped.cursor != chosen.cursor:
            fail(f"esc moved the caret from {chosen.cursor} to {escaped.cursor}")

        # The type-over of step 5 is put back, so the file can be compared with
        # what was typed. Undo restores the anchor too: the words come back
        # selected, and the esc after it is the one that leaves them plain.
        session.key(CTRL_Z)
        restored = session.snap("restored")
        slab = slab_cells(restored)
        if slab_text(restored, slab) != "hotel india":
            fail(
                "the undo after the type-over did not restore the two words "
                f"(slab {slab_text(restored, slab)!r})"
            )
        session.key(ESC, delay=0.4)
        final = session.snap("final")
        if slab_cells(final):
            fail("the final frame still has a selection slab")
        spans_for(final, TYPED, "final")
        if find_row(final, lay, TYPED[1]) is None:
            fail("the final frame does not show the original second line")

        raw = session.quit()
        if session.status != 0:
            fail(f"helm exited with status {session.status}")
        for sequence, label in (
            (ALT_SCREEN_OFF, "alt screen off"),
            (CURSOR_SHOW, "cursor shown"),
            (CARET_RESTORE, "caret shape restored"),
        ):
            if sequence not in raw:
                fail(f"the terminal was not restored: no {label}")
        for noise in ("Traceback (most recent call last)", "ModuleNotFoundError"):
            if noise in raw:
                fail(f"the raw output contains {noise!r}")
    finally:
        if session.status is None:
            try:
                os.close(session.fd)
            except OSError:
                pass

    # 7. the note on disk: byte for byte the typed lines, top-down.
    note = session.note
    saved = note.read_text(encoding="utf-8") if note.exists() else ""
    if not saved:
        fail(f"no note was written at {note}")
    else:
        if "\r" in saved:
            fail("the saved note contains a carriage return")
        lines = saved.splitlines()
        if not lines or not re.match(r"^## [a-z]{3} \d{2} [a-z]{3}$", lines[0]):
            fail(f"the saved note does not start with today's marker: {lines[:1]!r}")
        if lines[1:9] != list(TYPED):
            fail(f"the saved lines are not byte-for-byte what was typed: {lines[1:9]!r}")
        if any(line.strip() for line in lines[9:]):
            fail(f"the saved note has extra content after the paragraph: {lines[9:]!r}")
        if not saved.endswith("\n"):
            fail("the saved note does not end with a newline")

    # 7. reopen: the same bytes, top-down, and no rewrite.
    before = note.stat() if note.exists() else None
    second = Pty(width, height, note=session.note, tag="reopen")
    second.start()
    try:
        reopened = second.snap("reopen-end", idle=1.2)
        if "reordered" in reopened.text():
            fail("a second open reordered the note")
        if "type here" not in reopened.text():
            fail("the reopened note does not end on a blank capture line")
        second.key(CTRL_HOME)
        reopened_top = second.snap("reopen-top")
        spans, errors, consumed = align(reopened_top, lay, TYPED)
        for error in errors:
            fail(f"reopened: {error}")
        if consumed < 6:
            fail(f"the reopened top window showed only {consumed} typed lines")
        wrapped = 0 if spans is None else len({span.row for span in spans if span.line == 3})
        if wrapped < 2:
            fail(f"the long line did not wrap after reopening ({wrapped} row(s))")
        raw = second.quit()
        if second.status != 0:
            fail(f"the second helm exited with status {second.status}")
        if ALT_SCREEN_OFF not in raw:
            fail("the second open did not restore the terminal")
    finally:
        if second.status is None:
            try:
                os.close(second.fd)
            except OSError:
                pass
    after = note.stat() if note.exists() else None
    if (
        before is not None
        and after is not None
        and (before.st_mtime_ns, before.st_size) != (after.st_mtime_ns, after.st_size)
    ):
        fail("opening the note a second time rewrote the file")
    if note.exists() and note.read_text(encoding="utf-8") != saved:
        fail("the note bytes changed across the second open")

    if failures:
        print(f"\nFAIL {width}x{height}", file=sys.stderr)
        for item in failures:
            print(f"  - {item}", file=sys.stderr)
    else:
        print(
            f"PASS {width}x{height}: word/paragraph motion, slab across a wrap, "
            "copy/paste, three single-action undos, type-over, esc, file bytes"
        )
    return failures


def main(argv: list[str] | None = None) -> int:
    sizes = list(sys.argv[1:] if argv is None else argv) or ["60x18", "80x24", "120x40"]
    failed: list[str] = []
    for size in sizes:
        try:
            width, height = (int(part) for part in size.lower().split("x", 1))
        except ValueError:
            print(f"bad size {size!r} · use WxH, e.g. 80x24", file=sys.stderr)
            return 2
        if run(width, height):
            failed.append(size)
    if failed:
        print(f"\nFAILED: {', '.join(failed)}", file=sys.stderr)
        return 1
    print(f"\nPASS {len(sizes)} size(s): {', '.join(sizes)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
