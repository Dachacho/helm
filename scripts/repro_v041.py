"""The four v0.4.1 boundary repros, in a real pty, as bytes and files.

    PYTHONPATH=src .venv/bin/python scripts/repro_v041.py
    PYTHONPATH=src .venv/bin/python scripts/repro_v041.py alt sigterm evil unreadable

Each case names one defect a reviewer reproduced on the shipped v0.4 build and
proves the fix where it actually lives: the file on disk (not the screen) for
the chords, the raw pty stream for the signal, the bytes for the sanitizer, and
both for an unreadable note.

a. ``alt`` — ``ESC r`` archives and ``ESC z`` redoes without typing ``r``/``z``;
   ``ctrl-g`` (0x07) and ``ctrl-y`` (0x19) do the same without typing ``g``/``y``.
b. ``sigterm`` — three seconds of typing with no 400 ms gap, then ``SIGTERM``:
   the last typed line is on disk, the process exits 0, and the raw stream ends
   with the alt screen off and the cursor shown.
c. ``evil`` — a note holding ``ESC[2J``, ``ESC[?1049l``, a tab, a ZWJ family and
   U+2028: no ESC in any preview frame, every frame exactly 60x18 / 80x24 /
   120x40, the header survives, and the file round-trips without silent loss.
d. ``unreadable`` — ``chmod 000``: type ``x`` and ``ctrl-s``, then ``ctrl-q``;
   the bytes never change, the body is ``note unavailable · ctrl-l retry`` with
   the ``~``-shortened path, and a failed ``ctrl-l`` keeps the reason.

Exit 0 only when every case passes. Raw captures land in ``lab/runs/repro/``
(gitignored). No third-party dependency: the pty and the VT screen emulator come
from ``scripts/tty_check.py``.
"""

from __future__ import annotations

import fcntl
import os
import pty
import select
import signal
import struct
import subprocess
import sys
import tempfile
import termios
import time
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
OUT = ROOT / "lab" / "runs" / "repro"

sys.path.insert(0, str(Path(__file__).resolve().parent))

from tty_check import ALT_SCREEN_OFF, CURSOR_SHOW, Screen

ALT_SCREEN_ON = "\x1b[?1049h"
CURSOR_HIDE = "\x1b[?25l"

GHOST = "type here"
UNAVAILABLE = "note unavailable · ctrl-l retry"

FAMILY = "👨‍👩‍👧‍👦"
SEPARATOR = "\u2028"

EVIL_BODY = (
    "## thu 03 dec\n"
    "\n"
    "wipe\x1b[2Jthe header\n"
    "leave\x1b[?1049lthe alt screen\n"
    "tab\there\n"
    f"family {FAMILY} and U+2028: before{SEPARATOR}after\n"
)


# ---------------------------------------------------------------------------
# the pty harness
# ---------------------------------------------------------------------------


class Pty:
    """One ``python -m helm`` in a pty, with a VT screen and the raw bytes."""

    def __init__(self, note: Path, width: int, height: int, name: str) -> None:
        self.width = width
        self.height = height
        self.name = name
        self.status = 0
        env = {
            **os.environ,
            "HOME": str(note.parent),
            "HELM_NOTE": str(note),
            "PYTHONPATH": str(SRC),
            "TERM": "xterm-256color",
            "COLUMNS": str(width),
            "LINES": str(height),
        }
        for key in ("HELM_CONFIG", "XDG_CONFIG_HOME"):
            env.pop(key, None)

        pid, fd = pty.fork()
        if pid == 0:  # pragma: no cover - the child is a separate process
            fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack("HHHH", height, width, 0, 0))
            os.chdir(ROOT)
            os.execvpe(sys.executable, [sys.executable, "-m", "helm"], env)
        self.pid, self.fd = pid, fd
        self.screen = Screen(width, height)
        self.raw: list[bytes] = []
        self.closed = False

    def pump(self) -> None:
        """Read what is ready and nothing more: a real terminal always drains."""
        while True:
            ready, _, _ = select.select([self.fd], [], [], 0)
            if not ready:
                return
            try:
                data = os.read(self.fd, 65536)
            except OSError:
                return
            if not data:
                return
            self.raw.append(data)
            self.screen.feed(self.screen.decoder.decode(data))

    def drain(self, idle: float = 0.6, limit: float = 10.0) -> None:
        """Read until the app has been quiet for ``idle`` seconds."""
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

    def send(self, data: bytes | str, delay: float = 0.03) -> None:
        payload = data.encode("utf-8") if isinstance(data, str) else data
        os.write(self.fd, payload)
        time.sleep(delay)

    def text(self) -> str:
        return self.screen.text()

    def raw_text(self) -> str:
        return b"".join(self.raw).decode("utf-8", "replace")

    def close(self) -> int:
        """Wait for a clean exit; kill only a process that refuses to die.

        The output is drained while waiting: an app that cannot flush its last
        frame because the pty buffer is full can never finish exiting, and
        "stuck" would be a harness bug, not a product one.
        """
        if self.closed:
            return self.status
        self.closed = True
        deadline = time.time() + 5.0
        status: int | None = None
        while time.time() < deadline:
            done, code = os.waitpid(self.pid, os.WNOHANG)
            if done:
                status = code
                break
            self.pump()
            time.sleep(0.02)
        if status is None:
            try:
                os.kill(self.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            _, status = os.waitpid(self.pid, 0)
        self.drain(idle=0.2, limit=1.0)
        try:
            os.close(self.fd)
        except OSError:
            pass
        self.status = os.waitstatus_to_exitcode(status)
        return self.status

    def capture(self) -> None:
        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / f"{self.name}-{self.width}x{self.height}.txt").write_text(
            self.text() + "\n", encoding="utf-8"
        )
        (OUT / f"{self.name}-{self.width}x{self.height}.raw.txt").write_text(
            self.raw_text(), encoding="utf-8"
        )


def saved_lines(note: Path) -> list[str]:
    return note.read_text(encoding="utf-8").splitlines() if note.exists() else []


def wait_for_file(
    note: Path,
    predicate: Callable[[list[str]], bool],
    timeout: float = 3.0,
) -> list[str]:
    """Poll the file until ``predicate(lines)``; return whatever is there."""
    deadline = time.time() + timeout
    lines = saved_lines(note)
    while time.time() < deadline:
        lines = saved_lines(note)
        if predicate(lines):
            return lines
        time.sleep(0.02)
    return lines


def wait_for_lines(note: Path, expected: list[str], timeout: float = 3.0) -> list[str]:
    """Poll the file until it holds ``expected``; return whatever is there."""
    return wait_for_file(note, lambda lines: lines == expected, timeout)


def is_root() -> bool:
    return hasattr(os, "geteuid") and os.geteuid() == 0


# ---------------------------------------------------------------------------
# a. alt chords act and never type
# ---------------------------------------------------------------------------


def case_alt() -> list[str]:
    """``ESC r``/``ESC z`` and ``ctrl-g``/``ctrl-y``: act, do not insert."""
    failures: list[str] = []
    work = Path(tempfile.mkdtemp(prefix="helm-repro-alt-"))
    note = work / "helm.md"
    session = Pty(note, 80, 24, "alt")
    typed = "ship the note"
    try:
        session.drain(idle=1.0)
        session.send(typed)
        session.send(b"\r")
        session.send(b"\x1b[B")  # down onto the committed line
        session.send(b"\x13")  # ctrl+s: the baseline the chords act on
        session.drain(idle=0.4)
        if f"▌ {typed}" not in session.text():
            failures.append(f"the caret is not on the committed line: {session.text()!r}")
        baseline = wait_for_file(note, lambda lines: len(lines) >= 3 and lines[2] == typed)
        if len(baseline) < 3 or not baseline[0].startswith("## "):
            failures.append(f"the baseline was not saved: {baseline!r}")
            return failures
        marker = baseline[0]
        archived = [marker, "", "## archive", typed]
        restored = [marker, "", typed]

        # 1. alt+r archives.
        session.send(b"\x1br")
        session.send(b"\x13")
        actual = wait_for_lines(note, archived)
        if actual != archived:
            failures.append(f"alt+r did not archive: {actual!r}")
        if any(line.startswith("r") for line in actual):
            failures.append(f"alt+r typed an `r`: {actual!r}")

        # 2. ctrl+z undoes, alt+z redoes.
        session.send(b"\x1a")
        session.drain(idle=0.2)
        session.send(b"\x1bz")
        session.send(b"\x13")
        actual = wait_for_lines(note, archived)
        if actual != archived:
            failures.append(f"ctrl+z / alt+z did not redo the archive: {actual!r}")
        if any(line.startswith("z") for line in actual):
            failures.append(f"alt+z typed a `z`: {actual!r}")

        # 3. ctrl+g (0x07) unarchives the archived line. Archiving kept the
        # caret on the vacated row, so walk down onto the archived line first.
        # Drain first: this harness is the terminal, and a real terminal never
        # lets 40 KB of frames sit unread between keystrokes.
        session.drain(idle=0.2)
        session.send(b"\x1b[B")
        session.send(b"\x07")
        session.send(b"\x13")
        actual = wait_for_lines(note, restored)
        if actual != restored:
            failures.append(f"ctrl+g did not unarchive: {actual!r}")
        if any(line.startswith("g") for line in actual):
            failures.append(f"ctrl+g typed a `g`: {actual!r}")

        # 4. ctrl+z undoes that, ctrl+y (0x19) redoes it.
        session.send(b"\x1a")
        session.drain(idle=0.2)
        session.send(b"\x19")
        session.send(b"\x13")
        actual = wait_for_lines(note, restored)
        if actual != restored:
            failures.append(f"ctrl+z / ctrl+y did not redo the unarchive: {actual!r}")
        if any(line.startswith("y") for line in actual):
            failures.append(f"ctrl+y typed a `y`: {actual!r}")

        if not failures:
            print(f"  · the file after alt+r / alt+z / ctrl+g / ctrl+y matched: {actual!r}")
        session.send(b"\x11")
    finally:
        status = session.close()
        session.capture()
    if status != 0:
        failures.append(f"helm exited with status {status}")
    raw = session.raw_text()
    if ALT_SCREEN_OFF not in raw or CURSOR_SHOW not in raw:
        failures.append("the terminal was not restored on quit")
    for noise in ("Traceback (most recent call last)", "ModuleNotFoundError"):
        if noise in raw:
            failures.append(f"the raw output contains {noise!r}")
    return failures


# ---------------------------------------------------------------------------
# b. SIGTERM after three seconds of unbroken typing
# ---------------------------------------------------------------------------


def case_sigterm() -> list[str]:
    """Continuous typing, then SIGTERM: the line is saved and the tty is restored."""
    failures: list[str] = []
    work = Path(tempfile.mkdtemp(prefix="helm-repro-term-"))
    note = work / "helm.md"
    session = Pty(note, 80, 24, "sigterm")
    typed = ""
    status = -1
    try:
        session.drain(idle=1.0)
        phrase = "continuous typing through the signal "
        started = time.time()
        while time.time() - started < 3.0:
            char = phrase[len(typed) % len(phrase)]
            session.send(char.encode("utf-8"), delay=0.03)
            typed += char
            session.pump()  # a real terminal drains while the user types
        os.kill(session.pid, signal.SIGTERM)
        time.sleep(0.6)
        session.drain(idle=0.3, limit=4.0)
    finally:
        status = session.close()
        session.capture()

    if len(typed) < 60:
        failures.append(f"the harness typed only {len(typed)} characters")
    if status != 0:
        failures.append(f"helm exited with status {status} after SIGTERM")

    lines = saved_lines(note)
    if not lines:
        failures.append("nothing was saved on SIGTERM")
    else:
        if not lines[0].startswith("## "):
            failures.append(f"the saved note has no day marker: {lines!r}")
        last = lines[-1]
        if not last.strip():
            failures.append(f"the last saved line is blank: {lines!r}")
        elif not typed.startswith(last.rstrip()):
            failures.append(f"the saved line is not what was typed: {last!r} vs {typed!r}")
        elif len(last.rstrip()) < 40:
            failures.append(f"only {len(last.rstrip())} characters reached the disk: {last!r}")
        if "continuous typing" not in "\n".join(lines):
            failures.append(f"the typed text never reached the note: {lines!r}")
        if not failures:
            print(
                f"  · typed {len(typed)} characters in 3 s · {len(last.rstrip())} on disk · "
                f"exit {status}"
            )

    raw = session.raw_text()
    tail = raw[raw.rfind(ALT_SCREEN_OFF) :] if ALT_SCREEN_OFF in raw else ""
    if not tail:
        failures.append("the raw stream has no alt-screen-off (terminal left behind)")
    else:
        if CURSOR_SHOW not in tail:
            failures.append("the cursor was not shown again after SIGTERM")
        if ALT_SCREEN_ON in tail:
            failures.append("the alt screen came back on after the restore")
        if CURSOR_HIDE in tail:
            failures.append("the cursor was hidden again after the restore")
    for noise in ("Traceback (most recent call last)", "ModuleNotFoundError"):
        if noise in raw:
            failures.append(f"the raw output contains {noise!r}")
    return failures


# ---------------------------------------------------------------------------
# c. control bytes, a tab, a ZWJ family and U+2028
# ---------------------------------------------------------------------------


def preview_env(note: Path) -> dict[str, str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(SRC)
    env["HELM_NOTE"] = str(note)
    return env


def case_evil() -> list[str]:
    """No ESC in a frame, exact widths, and a lossless round trip."""
    from rich.cells import cell_len

    failures: list[str] = []
    work = Path(tempfile.mkdtemp(prefix="helm-repro-evil-"))
    note = work / "helm.md"
    note.write_text(EVIL_BODY, encoding="utf-8")
    before = note.read_bytes()

    for size, width, height in (("60x18", 60, 18), ("80x24", 80, 24), ("120x40", 120, 40)):
        result = subprocess.run(
            [sys.executable, "-m", "helm", "--preview", size],
            cwd=str(ROOT),
            env=preview_env(note),
            capture_output=True,
            timeout=120,
            check=False,
        )
        if result.returncode != 0:
            failures.append(f"{size}: preview exited {result.returncode}: {result.stderr!r}")
            continue
        if b"\x1b" in result.stdout:
            failures.append(f"{size}: an ESC byte reached the preview")
        lines = result.stdout.decode("utf-8").split("\n")[:-1]
        if len(lines) != height:
            failures.append(f"{size}: printed {len(lines)} lines, not {height}")
        for number, line in enumerate(lines, start=1):
            if cell_len(line) != width:
                failures.append(f"{size} line {number}: {cell_len(line)} cells, not {width}")
        frame = "\n".join(lines)
        for expected in ("wipe[2Jthe header", "leave[?1049lthe alt screen", "tab  here", FAMILY):
            if expected not in frame:
                failures.append(f"{size}: the frame lost {expected!r}")

    # The same note in a real pty: the header rule must survive ESC[2J.
    session = Pty(note, 80, 24, "evil")
    try:
        session.drain(idle=1.0)
        text = session.text()
        session.capture()
        if "helm" not in text:
            failures.append("the pty frame has no header after ESC[2J")
        if "────" not in text:
            failures.append("the header rule did not survive ESC[2J")
        if "wipe[2Jthe header" not in text:
            failures.append("the pty frame lost the literal ESC[2J line")
        if "leave[?1049lthe alt screen" not in text:
            failures.append("the pty frame lost the literal ESC[?1049l line")
        if FAMILY not in text:
            failures.append("the pty frame split or dropped the ZWJ family")
        if "unavailable" in text:
            failures.append("the note opened read-only")
        session.send(b"\x11")
        status = session.close()
        session.capture()
        if status != 0:
            failures.append(f"the pty exited with status {status}")
        if note.read_bytes() != before:
            failures.append("opening the note rewrote its bytes")
    finally:
        session.close()

    # The round trip. ESC and a tab are sanitised once, by design (contract §1);
    # after that the file is stable and the joiners, the family and U+2028 are
    # byte-identical, and a second load/save changes nothing at all.
    try:
        from helm.note import Note
    except ImportError as exc:  # pragma: no cover - PYTHONPATH=src is the gate
        failures.append(f"cannot import helm.note to prove the round trip: {exc}")
        return failures

    loaded = Note.load(note)
    if loaded.load_error is not None:
        failures.append(f"Note.load refused the evil note: {loaded.load_error!r}")
        return failures
    lines = loaded.lines()
    if len(lines) != 6:
        failures.append(f"U+2028 split a line: {len(lines)} lines, not 6: {lines!r}")
    if any("\x1b" in line or "\t" in line for line in lines):
        failures.append(f"a control byte or tab survived the load: {lines!r}")
    if lines[2] != "wipe[2Jthe header":
        failures.append(f"the ESC[2J line was mangled: {lines[2]!r}")
    if lines[3] != "leave[?1049lthe alt screen":
        failures.append(f"the ESC[?1049l line was mangled: {lines[3]!r}")
    if lines[4] != "tab  here":
        failures.append(f"the tab was not expanded to two spaces: {lines[4]!r}")
    if FAMILY not in lines[5] or SEPARATOR not in lines[5]:
        failures.append(f"the family or U+2028 was lost: {lines[5]!r}")

    loaded.save(lines)
    first = note.read_bytes()
    if b"\x1b" in first or b"\t" in first:
        failures.append("the saved note still holds a control byte or a tab")
    if FAMILY.encode("utf-8") not in first:
        failures.append("the saved note lost the ZWJ family bytes")
    if SEPARATOR.encode("utf-8") not in first:
        failures.append("the saved note lost the U+2028 bytes")
    again = Note.load(note)
    again.save(again.lines())
    if note.read_bytes() != first:
        failures.append("a second load/save is not a no-op: the note is still drifting")
    if not failures:
        print(f"  · previews 60x18/80x24/120x40 clean · round trip stable at {len(first)} bytes")
    return failures


# ---------------------------------------------------------------------------
# d. a chmod-000 note is read-only and is never written
# ---------------------------------------------------------------------------


def case_unreadable() -> list[str]:
    """Open a note nobody can read: show why, accept no text, never write it."""
    if is_root():
        print("SKIP unreadable: root can read a chmod 000 file")
        return []

    failures: list[str] = []
    work = Path(tempfile.mkdtemp(prefix="helm-repro-readonly-"))
    note = work / "helm.md"
    note.write_text("## thu 03 dec\n- [ ] keep this line\n", encoding="utf-8")
    before = note.read_bytes()
    note.chmod(0o000)
    session: Pty | None = None
    status = -1
    try:
        session = Pty(note, 80, 24, "unreadable")
        session.drain(idle=1.0)
        text = session.text()
        if UNAVAILABLE not in text:
            failures.append(f"the body does not say {UNAVAILABLE!r}: {text!r}")
        if "~/helm.md" not in text:
            failures.append(f"the body does not show the shortened path: {text!r}")
        if GHOST in text:
            failures.append("the unreadable note still shows the capture ghost")
        if "▌" in text:
            failures.append("the unreadable note still shows a caret")
        if "keep this line" in text:
            failures.append("the unreadable note invented content")

        # Only ctrl-l and ctrl-q respond: a printable and ctrl-s change nothing
        # but the header clock.
        snapshot = text.splitlines()[1:]
        session.send(b"x")
        session.send(b"\x13")  # ctrl+s
        session.drain(idle=0.4)
        after = session.text().splitlines()[1:]
        if after != snapshot:
            failures.append(f"a key changed a read-only frame: {after!r} vs {snapshot!r}")

        # A retry that fails keeps the reason it exists for.
        session.send(b"\x0c")  # ctrl+l
        session.drain(idle=0.5)
        retried = session.text()
        if UNAVAILABLE not in retried:
            failures.append(f"a failed ctrl-l erased the reason: {retried!r}")
        if GHOST in retried:
            failures.append("a failed ctrl-l made the note editable")

        session.send(b"\x11")  # ctrl+q
    finally:
        if session is not None:
            status = session.close()
            session.capture()
        note.chmod(0o600)

    if status != 0:
        failures.append(f"helm exited with status {status}")
    if session is not None:
        raw = session.raw_text()
        for noise in ("Traceback (most recent call last)", "ModuleNotFoundError"):
            if noise in raw:
                failures.append(f"the raw output contains {noise!r}")
    if note.read_bytes() != before:
        failures.append("the unreadable note was replaced")
    else:
        print(f"  · read-only frame, {len(before)} bytes unchanged, exit {status}")
    return failures


CASES = {
    "alt": case_alt,
    "sigterm": case_sigterm,
    "evil": case_evil,
    "unreadable": case_unreadable,
}


def main(argv: list[str] | None = None) -> int:
    wanted = list(sys.argv[1:] if argv is None else argv)
    if not wanted:
        wanted = list(CASES)
    unknown = [name for name in wanted if name not in CASES]
    if unknown:
        print(f"unknown case(s): {', '.join(unknown)} · use {', '.join(CASES)}", file=sys.stderr)
        return 2

    failed: list[str] = []
    for name in wanted:
        print(f"\n== {name}")
        failures = CASES[name]()
        if failures:
            failed.append(name)
            for item in failures:
                print(f"  FAIL {item}")
        else:
            print(f"  PASS {name}")
    print()
    if failed:
        print(f"FAILED: {', '.join(failed)}", file=sys.stderr)
        return 1
    print(f"PASS {len(wanted)} case(s): {', '.join(wanted)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
