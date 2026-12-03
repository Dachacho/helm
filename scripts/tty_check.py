"""Drive the v0.4 note in a real pty and assert the story works.

No third-party dependencies: ``pty``, ``select``, ``termios`` and a small ANSI
screen emulator are enough. Raw captures land in ``lab/runs/tty/`` (gitignored).

    PYTHONPATH=src .venv/bin/python scripts/tty_check.py 60x18 80x24 120x40

Per size it launches ``python -m helm`` with ``HELM_NOTE`` in a temp directory,
waits for the first frame, then types two real lines, completes one, undoes it,
searches, returns to today and quits. After exit it reads the note the app wrote
and checks the raw stream restored the terminal: alt-screen off, cursor shown,
no traceback. The first frame is checked against the v0.4.1 copy: the ghost is
``type here``, the chrome date is unpadded, the footer names the six
keys, and no cut v0.3 surface appears. It exits 0 only when every size passes.

The four boundary repros the reviews demanded (alt chords, SIGTERM mid-typing,
control bytes and a chmod-000 note) live in ``scripts/repro_v041.py``; this
script stays the everyday story.
"""

from __future__ import annotations

import codecs
import fcntl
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
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "lab" / "runs" / "tty"

#: The cut v0.3 surfaces: none of these words may appear in a v0.4 frame.
CUT_WORDS = ("receipt", "weather", "palette")

#: Terminal sequences a clean exit must emit.
ALT_SCREEN_OFF = "\x1b[?1049l"
CURSOR_SHOW = "\x1b[?25h"

#: v0.4.1 copy, spelled out here on purpose: the check asserts what a user sees,
#: not what ``helm.noteui`` happens to export.
GHOST = "type here"
FOOTER_KEYS = ("ctrl-d", "ctrl-f", "ctrl-r", "ctrl-n", "ctrl-/", "ctrl-q")

FIRST_LINE = "dentist tomorrow 14:00 #health"
SECOND_LINE = "- [ ] ship the note"


class Screen:
    """A minimal VT screen: enough for Textual's cursor moves and erases."""

    def __init__(self, width: int, height: int) -> None:
        self.width = width
        self.height = height
        self.grid = [[" "] * width for _ in range(height)]
        self.row = 0
        self.col = 0
        self.saved = (0, 0)
        self.pending = ""
        self.wrap = False
        self.decoder = codecs.getincrementaldecoder("utf-8")("replace")

    def clear(self) -> None:
        self.grid = [[" "] * self.width for _ in range(self.height)]

    def _put(self, char: str) -> None:
        width = 0 if unicodedata.combining(char) else (
            2 if unicodedata.east_asian_width(char) in {"W", "F"} else 1
        )
        if width == 0:
            return
        if self.wrap:
            self.wrap = False
            self.col = 0
            self._linefeed()
        if self.col + width > self.width:
            self.col = 0
            self._linefeed()
        self.grid[self.row][self.col] = char
        if width == 2 and self.col + 1 < self.width:
            self.grid[self.row][self.col + 1] = ""
        self.col += width
        if self.col >= self.width:
            self.col = self.width - 1
            self.wrap = True

    def _linefeed(self) -> None:
        self.row += 1
        if self.row >= self.height:
            self.grid.pop(0)
            self.grid.append([" "] * self.width)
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

        if final in {"H", "f"}:
            self.row = min(self.height - 1, max(0, param(0) - 1))
            self.col = min(self.width - 1, max(0, param(1) - 1))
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
                    self.grid[self.row][col] = " "
                for row in range(self.row + 1, self.height):
                    self.grid[row] = [" "] * self.width
            elif mode == 1:
                for row in range(self.row):
                    self.grid[row] = [" "] * self.width
                for col in range(self.col + 1):
                    self.grid[self.row][col] = " "
        elif final == "K":
            mode = params[0] if params else 0
            if mode == 0:
                for col in range(self.col, self.width):
                    self.grid[self.row][col] = " "
            elif mode == 1:
                for col in range(self.col + 1):
                    self.grid[self.row][col] = " "
            elif mode == 2:
                self.grid[self.row] = [" "] * self.width
        elif final == "s":
            self.saved = (self.row, self.col)
        elif final == "u":
            self.row, self.col = self.saved
        elif final == "X":
            count = param(0)
            for col in range(self.col, min(self.width, self.col + count)):
                self.grid[self.row][col] = " "
        elif final == "P":
            count = param(0)
            line = self.grid[self.row]
            del line[self.col : self.col + count]
            line.extend([" "] * (self.width - len(line)))
        elif final == "@":
            count = param(0)
            line = self.grid[self.row]
            for _ in range(count):
                line.insert(self.col, " ")
            del line[self.width :]
        elif final == "L":
            for _ in range(param(0)):
                self.grid.insert(self.row, [" "] * self.width)
                self.grid.pop()
        elif final == "M":
            for _ in range(param(0)):
                self.grid.pop(self.row)
                self.grid.append([" "] * self.width)
        elif private and final == "h" and 1049 in params:
            self.clear()

    def text(self) -> str:
        return "\n".join("".join(row).rstrip() for row in self.grid)


def send(fd: int, text: str, delay: float = 0.03, *, chunk: bool = False) -> None:
    """Type ``text`` into the pty. ``chunk`` writes an escape sequence at once."""
    if chunk:
        os.write(fd, text.encode("utf-8"))
        time.sleep(delay)
        return
    for char in text:
        os.write(fd, char.encode("utf-8"))
        time.sleep(delay)


def run(width: int, height: int) -> list[str]:
    """One size, the whole story. Returns the failures (empty means PASS)."""
    OUT.mkdir(parents=True, exist_ok=True)
    workdir = Path(tempfile.mkdtemp(prefix=f"helm-tty-{width}x{height}-"))
    note = workdir / "helm.md"
    env = {
        **os.environ,
        "HOME": str(workdir),
        "HELM_NOTE": str(note),
        "PYTHONPATH": str(ROOT / "src"),
        "TERM": "xterm-256color",
        "COLUMNS": str(width),
        "LINES": str(height),
    }
    for name in ("HELM_CONFIG", "XDG_CONFIG_HOME"):
        env.pop(name, None)

    pid, fd = pty.fork()
    if pid == 0:  # pragma: no cover - the child is a separate process
        fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack("HHHH", height, width, 0, 0))
        os.chdir(ROOT)
        os.execvpe(sys.executable, [sys.executable, "-m", "helm"], env)

    screen = Screen(width, height)
    raw: list[bytes] = []
    captures: dict[str, str] = {}

    def drain(idle: float = 0.6, limit: float = 10.0) -> None:
        """Feed the screen and keep the raw bytes for the restore check."""
        deadline = time.time() + limit
        last = time.time()
        started = False
        while time.time() < deadline:
            ready, _, _ = select.select([fd], [], [], 0.02)
            if ready:
                try:
                    data = os.read(fd, 65536)
                except OSError:
                    return
                if not data:
                    return
                raw.append(data)
                screen.feed(screen.decoder.decode(data))
                started = True
                last = time.time()
            elif started and time.time() - last > idle:
                return

    def snap(name: str, idle: float = 0.6) -> None:
        drain(idle=idle)
        captures[name] = screen.text()
        (OUT / f"{name}-{width}x{height}.txt").write_text(
            captures[name] + "\n", encoding="utf-8"
        )

    try:
        # 1. the first frame: the note, the ghost line, nothing cut.
        snap("start", idle=1.0)

        # 2. two real lines, written downward from the capture line.
        send(fd, FIRST_LINE)
        send(fd, "\r")
        send(fd, SECOND_LINE)
        send(fd, "\r")
        snap("committed")

        # 3. up from the capture line onto the task just written, complete it.
        send(fd, "\x1b[A", chunk=True)
        send(fd, "\x04")
        snap("done")

        # 4. ctrl-z puts the box back.
        send(fd, "\x1a")
        snap("undone")

        # 5. find: the band opens, the query shows, esc lands on the hit.
        send(fd, "\x06")
        send(fd, "dentist")
        snap("find")
        send(fd, "\x1b", delay=0.4, chunk=True)
        snap("search-closed")

        # 6. back to today's capture line, then quit.
        send(fd, "\x14")
        snap("today")
        send(fd, "\x11")
        drain(idle=0.4, limit=5.0)

        status: int | None = None
        deadline = time.time() + 5.0
        while time.time() < deadline:
            done, code = os.waitpid(pid, os.WNOHANG)
            if done:
                status = code
                break
            time.sleep(0.05)
        if status is None:
            try:
                os.kill(pid, 15)
            except ProcessLookupError:
                pass
            _, status = os.waitpid(pid, 0)
        drain(idle=0.2, limit=1.0)
    finally:
        try:
            os.close(fd)
        except OSError:
            pass

    raw_text = b"".join(raw).decode("utf-8", "replace")
    captures["raw"] = raw_text
    (OUT / f"all-{width}x{height}.txt").write_text(
        "\n\n".join(f"===== {name} =====\n{text}" for name, text in captures.items()) + "\n",
        encoding="utf-8",
    )

    failures: list[str] = []
    start = captures.get("start", "")
    if "helm" not in start:
        failures.append("first frame has no `helm` header")
    if GHOST not in start:
        failures.append(f"first frame has no capture ghost line ({GHOST!r})")
    if "type a line" in start:
        failures.append("first frame still shows the old ghost copy")
    if "NOW" in start:
        failures.append("first frame still shows the v0.3 NOW hero")
    lowered = start.lower()
    for word in CUT_WORDS:
        if word in lowered:
            failures.append(f"first frame still shows the cut v0.3 word {word!r}")
    if "note unavailable" in lowered:
        failures.append("a fresh note opened read-only")
    if "ctrl-t today" not in start:
        failures.append("first frame has no `ctrl-t today` hint")

    # The chrome clock is unpadded (`thu 3 dec · 16:49`); the note's own marker
    # keeps `## thu 03 dec`. Both are on the first frame, one above the other.
    head = start.splitlines()[0] if start else ""
    clock = re.search(r"\b([a-z]{3}) (\d{1,2}) ([a-z]{3}) · (\d{2}:\d{2})", head)
    if clock is None:
        failures.append(f"first frame header has no unpadded clock: {head!r}")
    elif clock.group(2) != str(int(clock.group(2))):
        failures.append(f"the chrome day is zero-padded: {head!r}")
    if not any(line.strip().startswith("## ") for line in start.splitlines()):
        failures.append("first frame has no day marker in the note")

    for key in FOOTER_KEYS:
        if key not in start:
            failures.append(f"first frame footer lost {key!r}")

    committed = captures.get("committed", "")
    if FIRST_LINE not in committed:
        failures.append("the typed reminder is not in the note")
    if SECOND_LINE not in committed:
        failures.append("the typed task is not in the note")

    if "[x] ship the note" not in captures.get("done", ""):
        failures.append("ctrl-d did not complete the task")
    if "[ ] ship the note" not in captures.get("undone", ""):
        failures.append("ctrl-z did not restore the task")

    find = captures.get("find", "")
    if "find dentist" not in find:
        failures.append("ctrl-f did not open the search band with the query")

    today = captures.get("today", "")
    if "## " not in today:
        failures.append("ctrl-t did not return to a day marker")
    if GHOST not in today:
        failures.append("ctrl-t did not land on today's capture line")

    if status != 0:
        failures.append(f"helm exited with status {status}")

    saved = note.read_text(encoding="utf-8") if note.exists() else ""
    if FIRST_LINE not in saved:
        failures.append(f"the note at {note} does not contain the typed reminder")
    if "## " not in saved:
        failures.append(f"the note at {note} has no day marker")
    saved_lines = saved.splitlines()
    marker = next((index for index, line in enumerate(saved_lines) if line.startswith("## ")), None)
    first = saved_lines.index(FIRST_LINE) if FIRST_LINE in saved_lines else None
    second = saved_lines.index(SECOND_LINE) if SECOND_LINE in saved_lines else None
    if marker is None or first is None or second is None or not (marker < first < second):
        failures.append(
            "the saved note is not chronological: today's marker must come first, "
            f"then the typed lines in order (marker={marker}, first={first}, second={second})"
        )

    if ALT_SCREEN_OFF not in raw_text:
        failures.append("the terminal was not restored (no alt-screen off)")
    if CURSOR_SHOW not in raw_text:
        failures.append("the cursor was not shown again on exit")
    for noise in ("Traceback (most recent call last)", "ModuleNotFoundError"):
        if noise in raw_text:
            failures.append(f"the raw output contains {noise!r}")

    if failures:
        print(f"\nFAIL {width}x{height}", file=sys.stderr)
        for item in failures:
            print(f"  - {item}", file=sys.stderr)
    else:
        print(f"PASS {width}x{height}: typed, done, undo, find, today, clean exit")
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
