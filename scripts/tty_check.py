"""Drive helm in a real pty, snapshot the screen, and assert the story works.

No third-party test dependencies: `pty`, `select`, `fcntl` and a small ANSI
screen emulator are enough. Raw output and snapshots land in `lab/runs/tty/`.

    PYTHONPATH=src .venv/bin/python scripts/tty_check.py [80x24] [120x40]
"""

from __future__ import annotations

import codecs
import fcntl
import os
import pty
import select
import struct
import sys
import termios
import time
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "lab" / "runs" / "tty"


class Screen:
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
        body = body.lstrip("?=>")
        private = body.startswith("?")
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
        elif private:
            if final == "h" and 1049 in params:
                self.clear()
            return

    def text(self) -> str:
        return "\n".join("".join(row).rstrip() for row in self.grid)


def wait_quiet(fd: int, screen: Screen, idle: float = 0.5, limit: float = 8.0) -> None:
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
            screen.feed(screen.decoder.decode(data))
            started = True
            last = time.time()
        elif started and time.time() - last > idle:
            return


def send(fd: int, text: str, delay: float = 0.03) -> None:
    for char in text:
        os.write(fd, char.encode("utf-8"))
        time.sleep(delay)


def run(width: int, height: int) -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    home = Path(os.environ.get("TMPDIR", "/tmp")) / f"helm-tty-{width}x{height}"
    home.mkdir(parents=True, exist_ok=True)
    env = {
        **os.environ,
        "HOME": str(home),
        "PYTHONPATH": str(ROOT / "src"),
        "TERM": "xterm-256color",
        "COLUMNS": str(width),
        "LINES": str(height),
    }
    pid, fd = pty.fork()
    if pid == 0:
        fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack("HHHH", height, width, 0, 0))
        os.chdir(ROOT)
        os.execvpe(sys.executable, [sys.executable, "-m", "helm"], env)

    screen = Screen(width, height)
    captures: dict[str, str] = {}

    def snap(name: str) -> None:
        wait_quiet(fd, screen)
        captures[name] = screen.text()
        (OUT / f"{name}-{width}x{height}.txt").write_text(captures[name] + "\n", encoding="utf-8")

    snap("start")
    send(fd, "?")
    snap("help")
    send(fd, "x")
    send(fd, ":")
    snap("palette")
    send(fd, "\x1b")
    time.sleep(0.35)
    send(fd, "a")
    send(fd, "Dentist tomorrow 14:00 #health")
    snap("edit")
    send(fd, "\r")
    snap("added")
    send(fd, "j")
    send(fd, "f")
    snap("focus")
    time.sleep(1.1)
    send(fd, "d")
    snap("done")
    send(fd, "u")
    snap("undo")
    send(fd, "q")
    deadline = time.time() + 3.0
    status = None
    while time.time() < deadline:
        done, status = os.waitpid(pid, os.WNOHANG)
        if done:
            break
        time.sleep(0.05)
    else:
        try:
            os.kill(pid, 15)
        except ProcessLookupError:
            pass
        _, status = os.waitpid(pid, 0)
    raw = "\n\n".join(f"===== {name} =====\n{text}" for name, text in captures.items())
    (OUT / f"all-{width}x{height}.txt").write_text(raw + "\n", encoding="utf-8")
    print(raw)

    failures: list[str] = []
    if "helm" not in captures["start"] or "NOW" not in captures["start"]:
        failures.append("start frame is missing helm/NOW")
    if "esc cancel" not in captures["edit"]:
        failures.append("edit frame is missing esc cancel")
    if "Dentist" not in captures["added"]:
        failures.append("added item is not on the agenda")
    if "in focus" not in captures["focus"] and "remaining" not in captures["focus"]:
        failures.append("timer is not visible")
    if "logged" not in captures["done"]:
        failures.append("done did not log a move")
    if status != 0:
        failures.append(f"helm exited with status {status}")
    if failures:
        print("\n".join(f"FAIL: {item}" for item in failures), file=sys.stderr)
        return 1
    print(f"\nPASS {width}x{height}: {len(captures)} frames, clean exit")
    return 0


def main() -> None:
    sizes = sys.argv[1:] or ["80x24", "120x40"]
    status = 0
    for size in sizes:
        width, height = (int(part) for part in size.lower().split("x", 1))
        status |= run(width, height)
    raise SystemExit(status)


if __name__ == "__main__":
    main()
