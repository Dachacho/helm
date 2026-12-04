"""helm from the shell: open the note, print a frame, append one line.

The screen is the product. The CLI exists for three honest jobs:

* ``helm`` opens the app on ``~/helm.md``;
* ``helm --demo --preview 80x24`` prints a real frame without a TTY (tests,
  screenshots, the tty harness);
* ``helm add "dentist fri 14:00"`` appends the same line the app would write,
  at today's capture line, so the shell and the note can never disagree.

There is no second store and no v0.3 command. ``--dump-note`` prints the note
model as JSON for tests. Nothing here reads the network, and the Textual app is
imported only on the path that actually runs it: a preview or a dump needs
``rich`` and the note modules, not the terminal framework.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import asdict
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import NoReturn

from .config import note_path
from .editor.parse import WEEKDAYS
from .note import (
    ARCHIVE_MARKER,
    LineInfo,
    Note,
    ensure_capture,
    parse_line,
    reorder_lines,
    today_marker,
)

VERSION = "0.5.0"

#: The demo note is built relative to the clock, so it is honest on any day.
DEMO_STALE_DAYS = 9
DEMO_NEXT_DAYS = 10
DEMO_LATER_DAYS = 40


# ---------------------------------------------------------------------------
# small parsers and errors
# ---------------------------------------------------------------------------


def parse_size(value: str) -> tuple[int, int]:
    """``80x24`` -> ``(80, 24)``. A real frame or an error, never a guess."""
    try:
        width_text, height_text = value.lower().split("x", 1)
        width, height = int(width_text), int(height_text)
    except ValueError:
        _fail(f"bad size {value!r} · use WxH, e.g. 80x24")
    if width < 1 or height < 1:
        _fail(f"bad size {value!r} · width and height must be positive")
    return width, height


def _fail(message: str, code: int = 2) -> NoReturn:
    print(f"helm: {message}", file=sys.stderr)
    raise SystemExit(code)


# ---------------------------------------------------------------------------
# argparse: one parser, so a flag works before or after the command
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="helm",
        description="A terminal note that sorts itself.",
        usage='helm [flags] [add "line"]',
    )
    parser.add_argument("command", nargs="?", help='the one command: add "line"')
    parser.add_argument("text", nargs="*", help="the line to add")
    parser.add_argument("--version", action="version", version=f"helm {VERSION}")
    parser.add_argument(
        "--demo",
        action="store_true",
        help="a sample note; never reads or writes the real one",
    )
    parser.add_argument(
        "--preview",
        metavar="WxH",
        help="print the frame at a fixed size and exit",
    )
    parser.add_argument(
        "--dump-note",
        action="store_true",
        dest="dump_note",
        help="print the note model as JSON and exit",
    )
    parser.add_argument(
        "--no-color",
        action="store_true",
        dest="no_color",
        help="plain text (the plain preview is always plain)",
    )
    return parser


# ---------------------------------------------------------------------------
# the demo note
# ---------------------------------------------------------------------------


def demo_note(now: datetime) -> tuple[list[str], int]:
    """A note with every rail section, built from ``now`` rather than a date.

    The note is chronological: the stale block comes first, today's block is
    last above ``## archive``, and the capture line is the last line of today.
    The shape follows the brief's frame: an overdue stamp, a timed and an
    all-day row today, the next ten days, something later, a stale block under
    a marker nine days old, and an archive line that the rail must skip.
    """
    today = today_marker(now)
    stale_marker = today_marker(now - timedelta(days=DEMO_STALE_DAYS))
    tomorrow_word = WEEKDAYS[(now + timedelta(days=1)).weekday()]
    overdue_day = (now - timedelta(days=3)).date().isoformat()
    next_day = (now.date() + timedelta(days=DEMO_NEXT_DAYS)).isoformat()
    later_day = (now.date() + timedelta(days=DEMO_LATER_DAYS)).isoformat()

    lines = [
        stale_marker,
        "- [ ] read CSAPP ch 3",
        "- [ ] clean the desk",
        "- [x] reply to the recruiter",
        "",
        today,
        "- [ ] apply to one job today",
        "- [ ] dentist today 14:00 #health",
        "read the attention paper, take notes",
        f"- [ ] renew passport {overdue_day}",
        "- [x] ship the parser fix",
        "- [ ] gym every mon,wed 18:00",
        f"- [ ] standup {tomorrow_word} 10:00",
        f"- [ ] passport photo {next_day}",
        f"- [ ] taxes {later_day}",
        "",
        ARCHIVE_MARKER,
        "- [ ] an old thing, archived",
    ]
    return ensure_capture(lines, now)


# ---------------------------------------------------------------------------
# rendering
# ---------------------------------------------------------------------------


def _tilde(path: Path) -> str:
    """``/Users/me/helm.md`` -> ``~/helm.md``; anything else stays absolute."""
    try:
        relative = Path(path).expanduser().relative_to(Path.home())
    except (ValueError, RuntimeError, OSError):
        return str(path)
    return f"~/{relative.as_posix()}" if relative.parts else "~"


def render_text(
    lines: list[str],
    capture: int,
    now: datetime,
    width: int,
    height: int,
    *,
    demo: bool = False,
    error: str | None = None,
    read_only: bool = False,
) -> str:
    """One real frame, plain text: exactly ``height`` lines, no wider than ``width``."""
    from .notebuf import Buffer, Pos
    from .noterail import build_rail
    from .noteui import render_frame

    buffer = Buffer.from_lines(lines, Pos(capture, 0))
    rail = build_rail(buffer.lines, now)
    frame = render_frame(
        buffer.lines,
        buffer.cursor,
        buffer.anchor,
        rail,
        now,
        width,
        height,
        show_caret=False,
        demo=demo,
        error=error,
        read_only=read_only,
    )
    return "\n".join(line.plain for line in frame.lines)


def preview(path: Path, args: argparse.Namespace) -> None:
    width, height = parse_size(args.preview)
    now = datetime.now()
    if args.demo:
        lines, capture = demo_note(now)
        text = render_text(lines, capture, now, width, height, demo=True)
    else:
        note = Note.load(path)
        if note.load_error is not None:
            # The preview is a real frame: an unreadable note shows the same
            # body the app shows, never a clean new note that hides the error.
            message = f"note unavailable · ctrl-l retry\n{_tilde(path)}"
            text = render_text(
                [""],
                0,
                now,
                width,
                height,
                error=message,
                read_only=True,
            )
        else:
            loaded = note.lines()
            lines, capture = ensure_capture(reorder_lines(loaded, now), now)
            text = render_text(lines, capture, now, width, height)
    sys.stdout.write(text + "\n")


# ---------------------------------------------------------------------------
# dump
# ---------------------------------------------------------------------------


def _json_value(value: object) -> str:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


def dump_note(path: Path, now: datetime, *, demo: bool = False) -> None:
    """The note as JSON: the raw line plus every field the parser lifted out."""
    lines = demo_note(now)[0] if demo else Note.load(path).lines()
    marker: date | None = None
    parsed: list[dict[str, object]] = []
    for text in lines:
        info: LineInfo = parse_line(text, now, marker=marker)
        if info.kind == "marker":
            marker = info.marker
        parsed.append(asdict(info))
    payload = {"path": str(path), "lines": parsed}
    print(json.dumps(payload, indent=2, default=_json_value))


# ---------------------------------------------------------------------------
# add: the one write
# ---------------------------------------------------------------------------


def add_line(path: Path, text: str, now: datetime) -> None:
    """Put ``text`` on today's capture line, then save atomically.

    The note is chronological, so today's block is last. ``ensure_capture``
    finds (or appends) that block, and the capture index is its final blank
    line — directly above ``## archive`` when one exists. The text replaces
    that blank slot, so the line is written at the end of the day, the file
    never grows a blank line per write, and a newest-first note is reordered in
    the same atomic write. The next open adds the new capture blank.

    A note that could not be read is never written over, and any ``OSError`` —
    a directory, a permission, a note changed underneath — is one stderr line
    and exit 2. No traceback, no stdout, no half-written file.
    """
    note = Note.load(path)
    error = _load_error(note)
    if error:
        _fail(f"cannot write {path} · {error}")
    try:
        lines, capture = ensure_capture(reorder_lines(note.lines(), now), now)
        lines[capture] = text
        note.save(lines)
    except OSError as exc:
        _fail(f"cannot write {path} · {_reason(exc)}")
    print(f"added · {path}")


def _load_error(note: Note) -> str:
    """The reason ``Note.load`` recorded for a note it could not read.

    ``Note`` records ``load_error`` since v0.4.1; the attribute read keeps the
    CLI from asserting on a model that predates it, and never invents content.
    """
    return str(getattr(note, "load_error", "") or "").strip()


def _reason(exc: OSError) -> str:
    """One human line for an ``OSError``: ``Is a directory``, not the errno noise."""
    reason = " ".join(str(exc.strerror or exc).split())
    return reason or exc.__class__.__name__


# ---------------------------------------------------------------------------
# the app
# ---------------------------------------------------------------------------


def open_app(path: Path, *, demo: bool) -> None:
    """Run the Textual app. Imported here so preview and dump stay Textual-free.

    A non-TTY and a ``TERM=dumb`` terminal take the same door: one plain line
    naming the note and one hint, with no alt screen and no escape code. The
    Textual import happens after that check, so a terminal with no cursor
    addressing never pays for it.
    """
    if os.environ.get("TERM", "").strip().lower() == "dumb" or not (
        sys.stdin.isatty() and sys.stdout.isatty()
    ):
        print(f"helm · {path}")
        print("helm needs a terminal · try: helm --demo --preview 80x24")
        return
    from .noteapp import NoteApp

    NoteApp(path, demo=demo).run()


# ---------------------------------------------------------------------------
# entry
# ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    now = datetime.now()
    path = note_path()

    if args.dump_note:
        dump_note(path, now, demo=args.demo)
        return

    if args.command is not None and args.command != "add":
        _fail(f"unknown command {args.command!r} · helm has one: add")

    if args.command == "add":
        text = " ".join(args.text).strip()
        if not text:
            _fail('nothing to add · try: helm add "dentist fri 14:00"')
        add_line(path, text, now)
        return

    if args.preview:
        preview(path, args)
        return

    open_app(path, demo=args.demo)


if __name__ == "__main__":
    main()
