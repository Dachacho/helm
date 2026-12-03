"""The rail: a pure, read-only projection of the note, sorted by date and age.

The rail never writes, never owns state and never reads a clock: ``now`` is
handed in. Every row is a pointer to a line in the note, so ``ctrl-n`` can put
the cursor on the source instead of on a copy.

Order is fixed by the design brief: overdue (oldest first) -> today (timed
before all-day) -> next (the coming 14 days, soonest first) -> later -> stale
(undated open tasks under a day marker older than 7 days, oldest first).

Only lines that can ask something of the reader enter the rail: open tasks and
dated reminders. Prose dims in place when it grows old (``stale_age``) but is
not a rail row; a plain bullet is prose until ``ctrl-d`` promotes it.

``when`` is words, never punctuation: ``14:00``, ``fri 10:00``, ``12 dec``,
``jan``, ``all day``, ``3d late``, ``9d``. The middot belongs to the note body,
where it separates a line from its tag or its age; a rail row has no room for a
sentence and no need for one.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime

from helm.note import ARCHIVE_MARKER, LineInfo, marker_above, parse_line, stale_age

_SECTION_ORDER = ("overdue", "today", "next", "later", "stale")
_SECTION_LABELS = {
    "overdue": "OVERDUE",
    "today": "TODAY",
    "next": "NEXT",
    "later": "LATER",
    "stale": "STALE",
}
_NEXT_DAYS = 14
_STALE_DAYS = 7

# ``empty_message`` only inspects the *shape* of the note (is there prose? a
# task? a date?), never the real clock. A fixed reference keeps it deterministic
# across midnight; whether a line carries a date does not depend on the date.
_STRUCTURE_NOW = datetime(2000, 1, 1, 9, 0)


@dataclass(frozen=True)
class RailRow:
    """One line, projected for the rail. A pointer, never a copy of the note."""

    section: str  # overdue | today | next | later | stale
    line: int
    title: str
    when: str  # "14:00" | "fri 10:00" | "12 dec" | "jan" | "all day" | "9d" | "3d late"
    due: datetime | None
    all_day: bool
    age_days: int
    overdue: bool
    repeating: bool


@dataclass(frozen=True)
class RailSection:
    """A labelled group. Empty sections are never constructed."""

    label: str  # OVERDUE | TODAY | NEXT | LATER | STALE
    rows: tuple[RailRow, ...]


@dataclass(frozen=True)
class Rail:
    """The whole projection, in reading order.

    ``message`` is the designed empty state, filled by :func:`build_rail` during
    the projection pass so a renderer never has to re-parse the note to paint an
    empty rail. It is ``""`` whenever the rail has rows.

    ``positions`` maps a note line to its index in the flattened rail, so a
    strip can window to the caret's row in O(1) instead of scanning a
    4,000-row projection on every keystroke. It is empty on a bare rail built
    by hand; callers fall back to a scan then.
    """

    sections: tuple[RailSection, ...]
    message: str = ""
    positions: Mapping[int, int] = field(default_factory=dict)

    @property
    def rows(self) -> tuple[RailRow, ...]:
        """Every row, section order preserved."""
        return tuple(row for section in self.sections for row in section.rows)

    def by_line(self, line: int) -> RailRow | None:
        """The row pointing at ``line``, if any."""
        for row in self.rows:
            if row.line == line:
                return row
        return None

    def next_after(self, line: int) -> RailRow | None:
        """The next rail row in rail order, wrapping at the end.

        ``ctrl-n`` walks the projection top-down: overdue, today, next, later,
        stale. Walking the note's line numbers instead made a timed row come
        before an overdue one and made the strip's window jump backwards. A
        caret that is not on a rail row starts at the first row in rail order
        that is below it, or at the top when there is none.
        """
        rows = self.rows
        if not rows:
            return None
        if self.positions and line in self.positions:
            return rows[(self.positions[line] + 1) % len(rows)]
        below = [row for row in rows if row.line > line]
        if below:
            if self.positions:
                return min(below, key=lambda row: self.positions.get(row.line, 0))
            return min(below, key=lambda row: row.line)
        return rows[0]

    def is_empty(self) -> bool:
        return not self.sections


def build_rail(lines: Sequence[str], now: datetime) -> Rail:
    """Project ``lines`` into the rail. Pure: no I/O, no writes, no clock reads.

    The empty-state facts are accumulated in the same pass as the rows, so an
    empty rail carries its message and no caller needs a second parse to paint
    it.
    """
    today = now.date()
    buckets: dict[str, list[RailRow]] = {key: [] for key in _SECTION_ORDER}
    stale_ages: dict[date, int | None] = {}
    marker: date | None = None
    has_prose = False
    has_content = False
    has_open = False
    has_date = False

    for index, text in enumerate(lines):
        if _is_archive_heading(text):
            break

        info = parse_line(text, now, marker=marker)
        if info.kind == "marker":
            marker = info.marker
            continue
        if _is_heading(text) or info.kind == "blank":
            continue
        if info.kind == "prose":
            has_prose = True
            continue

        has_content = True
        if info.kind in {"task", "reminder"} or (
            info.kind == "task-done" and info.repeat is not None
        ):
            has_open = True
        if info.due is not None or info.repeat is not None:
            has_date = True
        if info.kind == "task-done" and info.repeat is None:
            continue
        if info.kind not in {"task", "reminder", "task-done"}:
            continue

        due = info.due
        if due is None:
            row = _stale_row(lines, index, info, marker, today, now, stale_ages)
            if row is not None:
                buckets["stale"].append(row)
            continue

        day = due.date()
        delta = (day - today).days
        if delta < 0:
            age = -delta
            buckets["overdue"].append(
                _row("overdue", index, info, f"{age}d late", due, info.all_day, age, True)
            )
        elif delta == 0:
            when = "all day" if info.all_day else due.strftime("%H:%M")
            buckets["today"].append(_row("today", index, info, when, due, info.all_day, 0, False))
        elif delta <= _NEXT_DAYS:
            when = _future_when(due, info.all_day, today)
            buckets["next"].append(_row("next", index, info, when, due, info.all_day, 0, False))
        else:
            when = _future_when(due, info.all_day, today)
            buckets["later"].append(_row("later", index, info, when, due, info.all_day, 0, False))

    buckets["overdue"].sort(key=lambda row: (row.due, row.line))
    buckets["today"].sort(key=lambda row: (row.all_day, row.due, row.line))
    buckets["next"].sort(key=lambda row: (row.due, row.line))
    buckets["later"].sort(key=lambda row: (row.due, row.line))
    buckets["stale"].sort(key=lambda row: (-row.age_days, row.line))

    sections = tuple(
        RailSection(_SECTION_LABELS[key], tuple(buckets[key]))
        for key in _SECTION_ORDER
        if buckets[key]
    )
    positions: dict[int, int] = {}
    index = 0
    for key in _SECTION_ORDER:
        for row in buckets[key]:
            positions[row.line] = index
            index += 1
    message = "" if sections else _message_for(has_prose, has_content, has_open, has_date)
    return Rail(sections, message, positions)


def empty_message(lines: Sequence[str]) -> str:
    """The designed empty state for a note, standalone.

    ``build_rail`` fills :attr:`Rail.message` in its own pass; this helper keeps
    the same contract for callers and tests that only hold the raw lines.
    """
    has_prose = False
    has_content = False
    has_open = False
    has_date = False

    for text in lines:
        if _is_archive_heading(text):
            break
        stripped = text.strip()
        if not stripped or _is_heading(text):
            continue
        info = parse_line(text, _STRUCTURE_NOW)
        if info.kind in {"blank", "marker"}:
            continue
        if info.kind == "prose":
            has_prose = True
        else:
            has_content = True
            if info.kind in {"task", "reminder"} or (
                info.kind == "task-done" and info.repeat is not None
            ):
                has_open = True
        if info.due is not None or info.repeat is not None:
            has_date = True

    return _message_for(has_prose, has_content, has_open, has_date)


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _message_for(has_prose: bool, has_content: bool, has_open: bool, has_date: bool) -> str:
    """The one empty-state decision, shared by the projection and the helper.

    * a note of prose only -> offer the promotion key
    * every open line is done (or dated material has nothing left) -> the
      note is the record
    * an empty note, or undated open work -> no dates yet, add one
    """
    if has_prose and not has_content:
        return "no dates — ctrl-d makes a task"
    if has_date or (has_content and not has_open):
        return "nothing due today"
    return "no dates yet — add one to a line"


def _row(
    section: str,
    line: int,
    info: LineInfo,
    when: str,
    due: datetime | None,
    all_day: bool,
    age_days: int,
    overdue: bool,
) -> RailRow:
    return RailRow(
        section=section,
        line=line,
        title=info.title,
        when=when,
        due=due,
        all_day=all_day,
        age_days=age_days,
        overdue=overdue,
        repeating=info.repeat is not None,
    )


def _stale_row(
    lines: Sequence[str],
    index: int,
    info: LineInfo,
    marker: date | None,
    today: date,
    now: datetime,
    cache: dict[date, int | None],
) -> RailRow | None:
    """An undated open task under a day marker older than a week."""
    if marker is None or (today - marker).days <= _STALE_DAYS:
        return None
    if info.checked:
        return None
    if marker not in cache:
        above = marker_above(lines, index)
        cache[marker] = stale_age(lines, index, now) if above is not None else None
    age = cache[marker]
    if age is None:
        return None
    return _row("stale", index, info, f"{age}d", None, False, age, False)


def _future_when(due: datetime, all_day: bool, today: date) -> str:
    """`fri 10:00` inside the week, `12 dec` inside 14 days, `jan` beyond."""
    delta = (due.date() - today).days
    if delta <= 7:
        label = due.strftime("%a").lower()
    elif delta <= _NEXT_DAYS:
        label = f"{due.day} {due.strftime('%b').lower()}"
    else:
        label = due.strftime("%b").lower()
    if all_day:
        return label
    return f"{label} {due:%H:%M}"


def _is_archive_heading(text: str) -> bool:
    return text.strip().lower() == ARCHIVE_MARKER.lower()


def _is_heading(text: str) -> bool:
    """A heading is a boundary, never an item — including one that carries a date."""
    return text.lstrip().startswith("#")
