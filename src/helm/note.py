"""The v0.4 note: one plain-text file, and the only source of truth.

``~/helm.md`` is ordinary text. Day markers (``## thu 03 dec``) give every line
an age, ``- [ ]`` / ``- [x]`` are the only state machine, and a line containing
a date, a time or a repeat is a reminder. Everything else is prose. A repeating
line remembers its last occurrence with one metadata token, ``@done
YYYY-MM-DD``, because a checked box that silently returns is a lie.

Nothing here writes a second store. Every helper is pure and takes ``now``; the
only file I/O is :class:`Note.load` and :meth:`Note.save`, which writes a temp
file in the same directory and renames it over the note.

The date grammar is *not* reimplemented: this module imports the compiled
patterns and the helpers from :mod:`helm.editor.parse`, and only adds the note
layer on top (day markers, ``@done``, line kinds).
"""

from __future__ import annotations

import os
import re
import stat
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time
from pathlib import Path

from .editor.parse import (
    _DAY,
    _DAY_MONTH,
    _EDGE,
    _EVERY_DAYS,
    _ISO_DATE,
    _MONTH,
    _MONTH_DAY,
    _TODAY,
    _TOMORROW,
    _WEEKDAY,
    MONTHS,
    WEEKDAYS,
    next_due,
    parse_quick_add,
    parse_weekday,
)
from .textutil import sanitize_text

MARKER_PREFIX = "## "
ARCHIVE_MARKER = "## archive"

_MONTH_NAMES = tuple(MONTHS)

# `## thu 03 dec`: a weekday, a day, a month. Case is forgiven because the note
# is a file the user may edit by hand; helm itself always writes lowercase.
_MARKER = re.compile(r"(?i)^##\s+([a-z]+)\s+(\d{1,2})\s+([a-z]+)\s*$")

# A checkbox at the start of the line. `- [ ] ` / `- [x] ` are the written
# forms; the trailing space is optional only so a just-created empty task does
# not stop being a task.
_BOX = re.compile(r"^- \[([ xX])\](?: |$)")

_DONE = re.compile(r"(?i)@done\s+(\d{4})-(\d{2})-(\d{2})\b")
_DONE_TOKEN = re.compile(r"(?i)\s*@done\s+\d{4}-\d{2}-\d{2}\b")

# The full date grammar only matters for a line that can carry metadata. This
# one search is the gate: a word the parser reads as a date or a repeat, a clock
# time, or an ISO date. Bare digits (`v0.4`, `line 000123`) are not hints, which
# is what keeps a prose-heavy 50k-line note cheap to project. The pattern is
# matched against the lowercased line: case-insensitive matching costs twice as
# much as one `str.lower()`.
_HINT = re.compile(
    rf"(?:"
    rf"\b(?:today|tomorrow|daily|weekly|monthly|every)\b"
    rf"|\b{_DAY}\b"
    rf"|\b{_MONTH}\b"
    rf"|\b\d{{1,2}}:\d{{2}}\b"
    rf"|\b\d{{1,2}}\s*(?:am|pm|a\.m\.|p\.m\.)"
    rf"|\b\d{{4}}-\d{{2}}-\d{{2}}\b"
    rf")"
)

SEARCH_MIN = 3


@dataclass(frozen=True)
class LineInfo:
    """One line, parsed. ``text`` is always the raw line, unchanged."""

    kind: str  # "blank" | "marker" | "task" | "task-done" | "reminder" | "prose"
    text: str
    title: str
    due: datetime | None
    all_day: bool
    repeat: str | None
    tags: tuple[str, ...]
    minutes: int | None
    done: date | None
    marker: date | None
    has_box: bool
    checked: bool


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------


def _strip_done(text: str) -> str:
    return _DONE_TOKEN.sub("", text).rstrip()


def _set_box(text: str, checked: bool) -> str:
    """Rewrite the checkbox in place, keeping everything after it byte for byte."""
    match = _BOX.match(text)
    if match is None:
        return text
    mark = "x" if checked else " "
    return f"- [{mark}]" + text[5:]


def _toggle_box(text: str) -> str:
    match = _BOX.match(text)
    if match is None:
        return text
    return _set_box(text, match.group(1) not in "xX")


def _anchor(now: datetime, marker: date | None) -> datetime:
    """The clock a line's relative words are read against.

    A line belongs to its day marker, so ``tomorrow`` under ``## wed 02 dec``
    means 3 December even when the note is opened a week later. Only lines with
    no marker above them fall back to the real clock.
    """
    if marker is None:
        return now
    return datetime.combine(marker, time.min)


def _is_archive(text: str) -> bool:
    return text.strip().lower() == ARCHIVE_MARKER


def _is_heading(text: str) -> bool:
    return text.lstrip().startswith(MARKER_PREFIX)


# ---------------------------------------------------------------------------
# markers and @done
# ---------------------------------------------------------------------------


def parse_marker(text: str, today: date) -> date | None:
    """``## thu 03 dec`` -> a real date, using the nearest non-future year.

    The weekday and month must be words the parser knows, so ``## archive`` and
    arbitrary headings are not day markers. The weekday is a label, not a
    checksum: a note with a mistyped weekday still gets a stable date instead of
    sliding back a year to find a matching weekday.
    """
    match = _MARKER.match(text.strip())
    if match is None:
        return None
    if parse_weekday(match.group(1)) is None:
        return None
    month = MONTHS.get(match.group(3).lower()[:3])
    if month is None:
        return None
    day = int(match.group(2))
    for year in range(today.year, today.year - 8, -1):
        try:
            candidate = date(year, month, day)
        except ValueError:  # e.g. 29 feb outside a leap year
            continue
        if candidate <= today:
            return candidate
    return None


def today_marker(now: datetime) -> str:
    """``## thu 03 dec`` — lowercase weekday and month, two-digit day."""
    return f"{MARKER_PREFIX}{WEEKDAYS[now.weekday()]} {now.day:02d} {_MONTH_NAMES[now.month - 1]}"


def parse_done(text: str) -> date | None:
    """The ``@done`` stamp as a date, or None when absent or malformed."""
    match = _DONE.search(text)
    if match is None:
        return None
    try:
        return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# a line
# ---------------------------------------------------------------------------


def parse_line(text: str, now: datetime, *, marker: date | None = None) -> LineInfo:
    """Parse one raw line.

    ``marker`` is the day above the line; it anchors relative dates and bare
    clock times. A repeating line with an ``@done`` stamp is due at the next
    occurrence after that stamp, never at the stamp itself.

    A line with no checkbox and no date, time, repeat or ``#`` in it cannot
    carry note metadata, so it skips the grammar and is prose with a trimmed
    title. That fast path is what keeps a 50k-line prose-heavy note cheap to
    project; it changes no classification.
    """
    today = now.date()
    stripped = text.strip()
    if not stripped:
        return LineInfo(
            kind="blank",
            text=text,
            title="",
            due=None,
            all_day=False,
            repeat=None,
            tags=(),
            minutes=None,
            done=None,
            marker=None,
            has_box=False,
            checked=False,
        )

    if stripped.startswith("##"):
        marker_date = None if _is_archive(text) else parse_marker(text, today)
        if _is_archive(text) or marker_date is not None:
            return LineInfo(
                kind="marker",
                text=text,
                title=stripped,
                due=None,
                all_day=False,
                repeat=None,
                tags=(),
                minutes=None,
                done=None,
                marker=marker_date,
                has_box=False,
                checked=False,
            )

    if _BOX.match(text) is None and "#" not in text and _HINT.search(text.lower()) is None:
        return LineInfo(
            kind="prose",
            text=text,
            title=stripped.strip(_EDGE),
            due=None,
            all_day=False,
            repeat=None,
            tags=(),
            minutes=None,
            done=None,
            marker=None,
            has_box=False,
            checked=False,
        )

    done = parse_done(text)
    without_done = _strip_done(text)
    box = _BOX.match(without_done)
    has_box = box is not None
    checked = has_box and box.group(1) in "xX"
    body = without_done[box.end() :] if box is not None else without_done

    parsed = parse_quick_add(body, _anchor(now, marker)) if body.strip() else None
    due = parsed.due if parsed is not None else None
    all_day = parsed.all_day if parsed is not None else False
    repeat = parsed.repeat if parsed is not None else None

    if repeat is not None and done is not None and due is not None:
        stamp = datetime.combine(done, due.time())
        advanced = next_due(stamp, repeat, stamp)
        if advanced is not None:
            due = advanced

    if checked:
        kind = "task-done"
    elif has_box:
        kind = "task"
    elif due is not None or repeat is not None:
        kind = "reminder"
    else:
        kind = "prose"

    return LineInfo(
        kind=kind,
        text=text,
        title=parsed.title if parsed is not None else "",
        due=due,
        all_day=all_day,
        repeat=repeat,
        tags=parsed.tags if parsed is not None else (),
        minutes=parsed.minutes if parsed is not None else None,
        done=done,
        marker=None,
        has_box=has_box,
        checked=checked,
    )


# ---------------------------------------------------------------------------
# capture: the empty line under today's marker
# ---------------------------------------------------------------------------


def _find_marker(lines: Sequence[str], day: date) -> int | None:
    for index, text in enumerate(lines):
        if _is_archive(text):
            continue
        if parse_marker(text, day) == day:
            return index
    return None


def ensure_capture(lines: Sequence[str], now: datetime) -> tuple[list[str], int]:
    """Put today's marker at the top and an empty capture line under it.

    Idempotent: when a blank line already sits directly under today's marker it
    is reused exactly where it is, so opening the note twice does not grow it.
    """
    body = list(lines)
    today = now.date()
    marker_index = _find_marker(body, today)
    if marker_index is None:
        body.insert(0, today_marker(now))
        body.insert(1, "")
        return body, 1
    capture = marker_index + 1
    if capture < len(body) and body[capture].strip() == "":
        return body, capture
    body.insert(capture, "")
    return body, capture


def capture_index(lines: Sequence[str], now: datetime) -> int:
    """The index the capture line has, or will have after :func:`ensure_capture`."""
    return ensure_capture(lines, now)[1]


# ---------------------------------------------------------------------------
# age
# ---------------------------------------------------------------------------


def _marker_index_above(lines: Sequence[str], index: int) -> int | None:
    """The closest day marker at or above ``index``; archives hide their lines."""
    if not lines:
        return None
    start = min(index, len(lines) - 1)
    for position in range(start, -1, -1):
        text = lines[position]
        if _is_archive(text):
            return None
        if parse_marker(text, date.today()) is not None:
            return position
    return None


def marker_above(lines: Sequence[str], index: int) -> tuple[int, date] | None:
    """``(index, date)`` of the day marker governing ``index``, or None.

    The contract for this helper has no clock, so the year comes from
    ``date.today()``. Callers that already hold ``now`` (``stale_age``) resolve
    the marker against it instead, which keeps them reproducible.
    """
    position = _marker_index_above(lines, index)
    if position is None:
        return None
    day = parse_marker(lines[position], date.today())
    if day is None:
        return None
    return position, day


def stale_age(lines: Sequence[str], index: int, now: datetime) -> int | None:
    """Days old for an undated open line under a marker more than 7 days old.

    Non-None only for prose or an open task with no date of its own. A dated
    reminder has its own clock; a done task is done; a blank, a marker, or
    anything under ``## archive`` is never stale.
    """
    if not (0 <= index < len(lines)):
        return None
    text = lines[index]
    if not text.strip() or _is_archive(text):
        return None
    position = _marker_index_above(lines, index)
    if position is None:
        return None
    day = parse_marker(lines[position], now.date())
    if day is None:
        return None
    info = parse_line(text, now, marker=day)
    if info.kind in {"blank", "marker", "task-done"}:
        return None
    if info.due is not None or info.repeat is not None:
        return None
    age = (now.date() - day).days
    return age if age > 7 else None


# ---------------------------------------------------------------------------
# actions on one line
# ---------------------------------------------------------------------------


def complete_text(text: str, now: datetime) -> str:
    """Complete, uncomplete, or promote one line. Returns the new raw text.

    * prose becomes ``- [ ] text`` (a plain ``- text`` bullet loses one dash,
      it does not gain a second one);
    * an open task becomes ``- [x]``, a done task becomes ``- [ ]``;
    * a repeating task keeps ``- [ ]`` and gains ``@done <today>`` — pressing
      complete again on today's stamp removes it;
    * a dated reminder has no checkbox to press, so it is unchanged.
    """
    if not text.strip() or _is_heading(text):
        return text

    info = parse_line(text, now)
    if info.has_box:
        if info.repeat is not None:
            today = now.date()
            bare = _strip_done(text)
            if info.done == today:
                return _set_box(bare, False)
            stamped = _set_box(bare, False)
            if stamped:
                return f"{stamped} @done {today.isoformat()}"
            return text
        return _toggle_box(text)

    if info.kind == "prose":
        if text.startswith("- "):
            return f"- [ ] {text[2:]}"
        return f"- [ ] {text}"
    return text


def _date_span(text: str) -> tuple[int, int] | None:
    """The first date expression the parser would read, as a character span.

    Mirrors ``parse_when``'s precedence (ISO, today, tomorrow, month/day,
    weekday) and protects weekday names inside an ``every mon,wed`` repeat.
    """
    for pattern in (_ISO_DATE, _TODAY, _TOMORROW):
        match = pattern.search(text)
        if match is not None:
            return match.start(), match.end()
    month_day = [match for match in (_MONTH_DAY.search(text), _DAY_MONTH.search(text)) if match]
    if month_day:
        first = min(month_day, key=lambda match: match.start())
        return first.start(), first.end()
    protected = [(match.start(), match.end()) for match in _EVERY_DAYS.finditer(text)]
    for match in _WEEKDAY.finditer(text):
        if any(start <= match.start() < end for start, end in protected):
            continue
        return match.start(), match.end()
    return None


def rescue_text(text: str, now: datetime) -> str:
    """Re-date a line to today, keeping its clock time and everything else.

    An existing date expression is replaced; an undated line gets `` today``
    appended. A weekday inside a repeat phrase is not a date to replace.
    """
    if not text.strip():
        return text
    span = _date_span(text)
    if span is None:
        stripped = text.rstrip()
        return f"{stripped} today" if stripped else "today"
    start, end = span
    return f"{text[:start]}today{text[end:]}"


# ---------------------------------------------------------------------------
# archive
# ---------------------------------------------------------------------------


def archive_lines(lines: Sequence[str], index: int) -> tuple[list[str], int]:
    """Move one line under ``## archive`` at the bottom, creating it if needed.

    The newest archived line goes directly under the marker. Markers, headings
    and blank lines are not archivable; the note comes back unchanged.
    """
    body = list(lines)
    if not (0 <= index < len(body)):
        return body, index
    text = body[index]
    if not text.strip() or _is_heading(text):
        return body, index

    body.pop(index)
    archive = next(
        (position for position, line in enumerate(body) if _is_archive(line)),
        None,
    )
    if archive is None:
        if body and body[-1].strip():
            body.append("")
        body.append(ARCHIVE_MARKER)
        archive = len(body) - 1
    target = archive + 1
    body.insert(target, text)
    return body, target


def unarchive_lines(
    lines: Sequence[str],
    index: int,
    now: datetime,
) -> tuple[list[str], int]:
    """Restore a line to today's section, under the capture line.

    The capture line stays directly under today's marker (inserting above it
    would hide the place to type), so the restored line lands one row lower and
    that index is returned.
    """
    body = list(lines)
    if not (0 <= index < len(body)):
        return body, index
    text = body[index]
    if not text.strip() or _is_heading(text):
        return body, index

    body.pop(index)
    body, capture = ensure_capture(body, now)
    target = capture + 1
    body.insert(target, text)
    return body, target


# ---------------------------------------------------------------------------
# search
# ---------------------------------------------------------------------------


def search_lines(lines: Sequence[str], query: str) -> list[int]:
    """Indices of lines containing ``query``, case-insensitive and literal.

    Queries shorter than three characters match nothing: one or two letters hit
    almost every line and dimming the whole note is noise.
    """
    needle = query.strip()
    if len(needle) < SEARCH_MIN:
        return []
    folded = needle.casefold()
    return [index for index, text in enumerate(lines) if folded in text.casefold()]


# ---------------------------------------------------------------------------
# the file
# ---------------------------------------------------------------------------


class NoteChangedOnDisk(OSError):
    """The file changed since load/last save; the save must not clobber it."""


def _stamp(info: os.stat_result) -> tuple[int, int]:
    """The identity of a file version: its mtime in ns plus its size."""
    return (info.st_mtime_ns, info.st_size)


def _stamp_of(path: Path) -> tuple[int, int] | None:
    """``(st_mtime_ns, st_size)`` of a regular file, ``None`` when there is none."""
    try:
        info = path.stat()
    except OSError:
        return None
    if not stat.S_ISREG(info.st_mode):
        return None
    return _stamp(info)


def _is_broken_link(path: Path) -> bool:
    """True for a symlink whose target does not exist (a link cannot be a note)."""
    try:
        return path.is_symlink() and not path.exists()
    except OSError:
        return False


def _one_line(text: str) -> str:
    """The first non-empty line of ``text``, so a reason can never grow rows."""
    for line in text.splitlines():
        stripped = line.strip()
        if stripped:
            return stripped
    return "unknown error"


def _load_error(error: OSError, path: Path) -> str:
    """One human line for a failed read: the reason, never a traceback."""
    if _is_broken_link(path):
        return "broken symlink"
    return _one_line(error.strerror or str(error) or type(error).__name__)


def _not_regular(info: os.stat_result) -> str:
    """The reason a path that exists is still not a note."""
    if stat.S_ISDIR(info.st_mode):
        return "is a directory"
    return "not a regular file"


def _split_lines(text: str) -> list[str]:
    """Normalise CRLF/CR, split on LF only, sanitise every line.

    ``str.splitlines`` also breaks on U+2028/U+2029 and the C1 separators, so a
    line that legitimately holds one would come back as two lines and the whole
    note would be rewritten on the next save. A single trailing newline is the
    file ending, not an empty last line.
    """
    body = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if body and body[-1] == "":
        body.pop()
    return [sanitize_text(line, keep_newlines=False) for line in body]


@dataclass
class Note:
    """``helm.md``: UTF-8, LF on disk, missing files read as empty.

    ``load_error`` is the one-line reason a load failed and is ``None`` when the
    load was honest. A note carrying one is never written: an unreadable file
    must not be replaced by the empty buffer a failed read leaves behind.
    ``stamp`` is the ``(st_mtime_ns, st_size)`` this object last saw, so a
    whole-file save can tell "the same file" from "someone else wrote it".
    """

    path: Path
    _lines: list[str] = field(default_factory=list, repr=False)
    load_error: str | None = None
    stamp: tuple[int, int] | None = None

    def __post_init__(self) -> None:
        self.path = Path(self.path)
        if self.stamp is None:
            # A note built without a load still remembers the file it was built
            # beside: a file that appears later is a change, a new file is not.
            self.stamp = _stamp_of(self.path)

    @classmethod
    def load(cls, path: Path) -> Note:
        """Read the note; a missing file is a new note, a bad one is an error."""
        target = Path(path)
        try:
            info = target.stat()
        except OSError as error:
            if isinstance(error, FileNotFoundError) and not _is_broken_link(target):
                # No file yet: that is a new note, not a failed load.
                return cls(path=target, _lines=[], stamp=None)
            return cls(path=target, _lines=[], load_error=_load_error(error, target))
        if not stat.S_ISREG(info.st_mode):
            # A directory, a FIFO, a socket or a device is never a note. Stat is
            # the only call made, so a FIFO with no writer cannot block forever.
            return cls(path=target, _lines=[], load_error=_not_regular(info))
        try:
            data = target.read_bytes()
        except OSError as error:
            return cls(path=target, _lines=[], load_error=_load_error(error, target))
        # A note with one bad byte still opens; the byte becomes U+FFFD rather
        # than taking the whole file down. ``utf-8-sig`` drops the one leading
        # BOM a Windows editor writes, so ``## thu 03 dec`` is still a marker.
        text = data.decode("utf-8-sig", errors="replace")
        return cls(path=target, _lines=_split_lines(text), stamp=_stamp(info))

    def lines(self) -> list[str]:
        return list(self._lines)

    def save(self, lines: Sequence[str], *, force: bool = False) -> None:
        """Write atomically: a temp file in the same directory, then rename.

        The old note is either fully replaced or untouched. No CRLF and no
        stray temporary file is left behind. A note that failed to load, or a
        file that changed since this object last saw it, is refused before a
        byte is written: the other writer's bytes survive and the caller decides
        what to do.

        ``force`` is that decision, made explicitly by the reader: it writes
        this buffer over the changed file once and adopts the new version, so
        the next save is checked against the file this one wrote. It never
        bypasses a failed load or a permission lock.
        """
        if self.load_error is not None:
            raise OSError(f"note unavailable · {self.path} · {self.load_error}")
        if _stamp_of(self.path) is not None and not os.access(self.path, os.W_OK):
            # A read-only file is a lock the user set on purpose. ``os.replace``
            # would ignore it because only the directory must be writable, so
            # the refusal has to happen here, before the temp file exists.
            raise OSError(f"permission denied · {self.path}")
        if not force and _stamp_of(self.path) != self.stamp:
            raise NoteChangedOnDisk(
                f"note changed on disk · {self.path} · reload before saving",
            )
        body = [sanitize_text(line, keep_newlines=False) for line in lines]
        parent = self.path.parent
        parent.mkdir(parents=True, exist_ok=True)
        text = "\n".join(body)
        if body:
            text += "\n"

        handle_fd, tmp_name = tempfile.mkstemp(
            prefix=f".{self.path.name}.",
            suffix=".tmp",
            dir=parent,
        )
        tmp = Path(tmp_name)
        try:
            with os.fdopen(handle_fd, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(text)
                handle.flush()
                os.fsync(handle.fileno())
            try:
                os.chmod(tmp, self.path.stat().st_mode & 0o777)
            except OSError:
                pass
            os.replace(tmp, self.path)
        except BaseException:
            try:
                tmp.unlink()
            except OSError:
                pass
            raise
        self._lines = body
        self.stamp = _stamp_of(self.path)
