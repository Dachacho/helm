"""Plain language -> structured item. No org syntax to learn.

The parser is deliberately forgiving: the user types the way they talk and helm
lifts out a date, a time, a repeat, tags and an estimate. What remains is the
title. Every function here is pure: no clock reads, no files, no network, no
print. ``now`` is always handed in.
"""

from __future__ import annotations

import re
from calendar import monthrange
from datetime import date, datetime, time, timedelta

from .model import Parsed

WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
MONTHS = {
    "jan": 1,
    "feb": 2,
    "mar": 3,
    "apr": 4,
    "may": 5,
    "jun": 6,
    "jul": 7,
    "aug": 8,
    "sep": 9,
    "oct": 10,
    "nov": 11,
    "dec": 12,
}

# Full and abbreviated weekday names: mon, monday, tue, tues, wednesday, ...
_DAY = (
    r"(?:mon(?:day)?|tue(?:s(?:day)?)?|wed(?:nesday)?|thu(?:rs(?:day)?)?"
    r"|fri(?:day)?|sat(?:urday)?|sun(?:day)?)"
)
# Full and abbreviated month names: dec, december, sept, ...
_MONTH = (
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?"
    r"|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
)

_ISO_DATE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_TODAY = re.compile(r"(?i)\btoday\b")
_TOMORROW = re.compile(r"(?i)\btomorrow\b")
_MONTH_DAY = re.compile(rf"(?i)\b({_MONTH})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?\b")
_DAY_MONTH = re.compile(rf"(?i)\b(\d{{1,2}})(?:st|nd|rd|th)?\s+({_MONTH})\b")
_WEEKDAY = re.compile(rf"(?i)\b(?:(next)\s+)?({_DAY})\b")
_DATE_HINT = re.compile(rf"(?i)\b(?:today|tomorrow|{_DAY})\b")

_EVERY_DAYS = re.compile(rf"(?i)\bevery\s+({_DAY}(?:\s*(?:,|\band\b)\s*{_DAY})*)\b")
_DAY_SEPARATOR = re.compile(r"(?i)\s*(?:,|\band\b)\s*")
_EVERY_UNIT = re.compile(r"(?i)\bevery\s+(day|week|month)\b")
_BARE_REPEAT = re.compile(r"(?i)\b(daily|weekly|monthly)\b")

_TAG = re.compile(r"(?<!\w)#([\w-]+)")

# A clock time: `14:00`, `2pm`, `at 6`, `tomorrow 9`. Group 1 is a leading
# `at`, 2 the hour, 3 the minutes, 4 the meridiem.
_TIME = re.compile(
    r"(?i)(?<!\w)(?:(at)\s+)?(\d{1,2})(?::([0-5]\d))?\s*(am|pm|a\.m\.|p\.m\.)?(?![\w:])"
)
# The tail of a time range: `9:00-10:30`, `14:00 to 15:00`. Only the start is
# used as the due time; the range is eaten so it stays out of the title.
_RANGE_TAIL = re.compile(
    r"\s*(?:-|–|—|\bto)\s*"
    r"\d{1,2}(?::[0-5]\d)?\s*(?:am|pm|a\.m\.|p\.m\.)?\b"
)

# Durations: `45m`, `~2h`, `1h30`, `3 hours`, `20 min`.
_HOURS = re.compile(
    r"(?i)(?:~\s*|about\s+|approx(?:imately)?\s*)?"
    r"\b(\d{1,3})\s*h(?:(?:ou)?rs?)?(?:\s*(\d{1,2}))?\s*(?:m(?:in(?:ute)?s?)?)?\b"
)
_MINUTES = re.compile(
    r"(?i)(?:~\s*|about\s+|approx(?:imately)?\s*)?\b(\d{1,3})\s*m(?:in(?:ute)?s?)?\b"
)

_EDGE = " \t-–—·,.;:"
_CONNECTOR = r"(?:on|at|by|due|for|from)"
_TRAILING_CONNECTOR = re.compile(rf"(?i)\s+{_CONNECTOR}\s*$")
_LEADING_CONNECTOR = re.compile(rf"(?i)^{_CONNECTOR}\s+")


# ---------------------------------------------------------------------------
# small pure helpers
# ---------------------------------------------------------------------------


def add_months(value: datetime, months: int) -> datetime:
    month = value.month - 1 + months
    year = value.year + month // 12
    month = month % 12 + 1
    day = min(value.day, monthrange(year, month)[1])
    return value.replace(year=year, month=month, day=day)


def next_weekday(base: date, weekday: int) -> date:
    """The next ``weekday`` strictly after ``base``."""
    delta = (weekday - base.weekday()) % 7
    if delta == 0:
        delta = 7
    return base + timedelta(days=delta)


def parse_weekday(word: str) -> int | None:
    key = word.strip().lower()[:3]
    return WEEKDAYS.index(key) if key in WEEKDAYS else None


def _cut(text: str, start: int, end: int) -> str:
    """Drop a matched span, leaving a space so neighbouring words do not fuse."""
    return f"{text[:start]} {text[end:]}"


def _weekday_start(
    now: datetime,
    weekdays: list[int],
    due_time: time | None,
    include_today: bool = True,
) -> date | None:
    """The first matching weekday that is still ahead (or today, if it fits)."""
    if not weekdays:
        return None
    first_step = 0 if include_today else 1
    for step in range(first_step, first_step + 8):
        candidate = now.date() + timedelta(days=step)
        if candidate.weekday() not in weekdays:
            continue
        if due_time is None or datetime.combine(candidate, due_time) > now:
            return candidate
    return next_weekday(now.date(), weekdays[0])


def _is_after(value: datetime, now: datetime, all_day: bool) -> bool:
    return value.date() > now.date() if all_day else value > now


# ---------------------------------------------------------------------------
# extraction
# ---------------------------------------------------------------------------


def _extract_repeat(text: str) -> tuple[str | None, str]:
    """Lift `every mon,wed`, `every day`, `daily`, `weekly`, `monthly`."""
    match = _EVERY_DAYS.search(text)
    if match is not None:
        days: list[str] = []
        for part in _DAY_SEPARATOR.split(match.group(1)):
            index = parse_weekday(part)
            if index is not None and WEEKDAYS[index] not in days:
                days.append(WEEKDAYS[index])
        if days:
            return ",".join(days), _cut(text, match.start(), match.end())
    match = _EVERY_UNIT.search(text)
    if match is not None:
        repeat = {"day": "daily", "week": "weekly", "month": "monthly"}[match.group(1).lower()]
        return repeat, _cut(text, match.start(), match.end())
    match = _BARE_REPEAT.search(text)
    if match is not None:
        return match.group(1).lower(), _cut(text, match.start(), match.end())
    return None, text


def _find_time(text: str, date_hint: bool) -> tuple[time, str] | None:
    """The first real clock time, and the text without it.

    A bare number only counts when it trails the text and either follows `at`
    or sits next to a date word. That keeps `Lesson 3.3` and `ship v0.3` whole.
    """
    end_of_text = len(text.rstrip())
    for match in _TIME.finditer(text):
        explicit = match.group(3) is not None or match.group(4) is not None
        trailing = match.end() == end_of_text
        if not explicit and not trailing:
            continue
        if not explicit and not (match.group(1) or date_hint):
            continue
        hour = int(match.group(2))
        minute = int(match.group(3) or 0)
        meridiem = (match.group(4) or "").lower().replace(".", "")
        if meridiem == "pm" and hour < 12:
            hour += 12
        elif meridiem == "am" and hour == 12:
            hour = 0
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            continue
        end = match.end()
        tail = _RANGE_TAIL.match(text, end)
        if tail is not None:
            end = tail.end()
        return time(hour, minute), _cut(text, match.start(), end)
    return None


def _month_date(now: datetime, month: int, day: int) -> date | None:
    for year in (now.year, now.year + 1):
        try:
            candidate = date(year, month, day)
        except ValueError:
            continue
        if candidate >= now.date():
            return candidate
    return None


def _month_and_day(text: str) -> tuple[int, int, re.Match[str]] | None:
    match = _MONTH_DAY.search(text)
    if match is not None:
        return MONTHS[match.group(1).lower()[:3]], int(match.group(2)), match
    match = _DAY_MONTH.search(text)
    if match is not None:
        return MONTHS[match.group(2).lower()[:3]], int(match.group(1)), match
    return None


def _extract_date(text: str, now: datetime, due_time: time | None) -> tuple[date | None, str]:
    """Lift an explicit date, a month/day, or a weekday."""
    match = _ISO_DATE.search(text)
    if match is not None:
        try:
            found = date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
        except ValueError:
            found = None
        if found is not None:
            return found, _cut(text, match.start(), match.end())

    match = _TODAY.search(text)
    if match is not None:
        return now.date(), _cut(text, match.start(), match.end())

    match = _TOMORROW.search(text)
    if match is not None:
        return now.date() + timedelta(days=1), _cut(text, match.start(), match.end())

    month_day = _month_and_day(text)
    if month_day is not None:
        month, day, match = month_day
        found = _month_date(now, month, day)
        if found is not None:
            return found, _cut(text, match.start(), match.end())

    match = _WEEKDAY.search(text)
    if match is not None:
        weekday = parse_weekday(match.group(2))
        if weekday is not None:
            found = _weekday_start(now, [weekday], due_time, include_today=match.group(1) is None)
            if found is not None:
                return found, _cut(text, match.start(), match.end())

    return None, text


def _clean_title(raw: str, changed: bool) -> str:
    title = re.sub(r"\s+", " ", raw).strip(_EDGE)
    if changed:
        title = _trim_connectors(title)
    return title.strip(_EDGE)


def _trim_connectors(title: str) -> str:
    """`Dentist on 12 dec` -> `Dentist`. Only ever trims a dangling connector."""
    while True:
        trimmed = _LEADING_CONNECTOR.sub("", _TRAILING_CONNECTOR.sub("", title)).strip(_EDGE)
        if not trimmed:
            return title
        if trimmed == title:
            return trimmed
        title = trimmed


def _unique_tags(text: str) -> tuple[str, ...]:
    seen: dict[str, str] = {}
    for tag in _TAG.findall(text):
        seen.setdefault(tag.lower(), tag)
    return tuple(seen.values())


# ---------------------------------------------------------------------------
# public API
# ---------------------------------------------------------------------------


def parse_when(text: str, now: datetime) -> tuple[datetime | None, bool, str | None, str]:
    """Pull a date, time, repeat and tags out of plain language.

    Returns ``(due, all_day, repeat, remaining_title)``. ``due`` is midnight
    when ``all_day`` is true; a time without a date lands on the next moment
    that time is still reachable.
    """
    raw = _TAG.sub(" ", text.strip())
    date_hint = bool(_DATE_HINT.search(raw))
    repeat, raw = _extract_repeat(raw)

    changed = repeat is not None
    due_time: time | None = None
    found_time = _find_time(raw, date_hint)
    if found_time is not None:
        due_time, raw = found_time
        changed = True

    due_date, raw = _extract_date(raw, now, due_time)
    changed = changed or due_date is not None

    if repeat is not None and due_date is None:
        if "," in repeat:
            days = [
                day
                for day in (parse_weekday(part) for part in repeat.split(","))
                if day is not None
            ]
            due_date = _weekday_start(now, days, due_time)
        else:
            due_date = now.date()

    all_day = False
    due: datetime | None = None
    if due_date is not None:
        all_day = due_time is None
        due = datetime.combine(due_date, due_time or time.min)
    elif due_time is not None:
        due = datetime.combine(now.date(), due_time)
        if due < now:
            due += timedelta(days=1)

    # A repeating item never starts in the past: `standup daily 09:30` typed at
    # 15:00 means tomorrow morning, not an overdue row.
    if repeat is not None and due is not None and not all_day and due < now:
        due = next_due(due, repeat, now) or due

    title = _clean_title(raw, changed)
    return due, all_day, repeat, title


def parse_estimate(text: str) -> tuple[int | None, str]:
    """Lift a duration like `45m`, `~1h`, `1h30`, `3 hours` out of the text.

    A clock time is never an estimate: `call mom at 6pm` keeps 18:00.
    """
    match = _HOURS.search(text)
    if match is not None and not _is_clock_tail(text, match.end()):
        minutes = int(match.group(1)) * 60 + int(match.group(2) or 0)
        return max(1, minutes), _cut(text, match.start(), match.end())
    match = _MINUTES.search(text)
    if match is not None and not _is_clock_tail(text, match.end()):
        return max(1, int(match.group(1))), _cut(text, match.start(), match.end())
    return None, text


def _is_clock_tail(text: str, end: int) -> bool:
    tail = text[end : end + 4].lstrip().lower()
    return tail.startswith(("am", "pm", "a.m", "p.m"))


def parse_quick_add(text: str, now: datetime) -> Parsed:
    tags = _unique_tags(text)
    minutes, without_estimate = parse_estimate(text)
    due, all_day, repeat, title = parse_when(without_estimate, now)
    if minutes is not None:
        title = _trim_connectors(title)
    return Parsed(
        title=title or "Untitled",
        due=due,
        all_day=all_day,
        repeat=repeat,
        tags=tags,
        minutes=minutes,
    )


def format_when(due: datetime | None, all_day: bool, now: datetime) -> str:
    """`Today 14:00`, `Tomorrow`, `Yesterday`, `5d overdue`, `Sat`, `12 Dec`."""
    if due is None:
        return "someday"
    day = due.date()
    today = now.date()
    if day == today:
        label = "Today"
    elif day == today + timedelta(days=1):
        label = "Tomorrow"
    elif day == today - timedelta(days=1):
        label = "Yesterday"
    elif day < today:
        label = f"{(today - day).days}d overdue"
    elif day < today + timedelta(days=7):
        label = due.strftime("%a")
    else:
        label = f"{due.day} {due.strftime('%b')}"
    if all_day:
        return label
    return f"{label} {due:%H:%M}"


def next_due(due: datetime | None, repeat: str | None, now: datetime) -> datetime | None:
    """The next occurrence after ``due``, skipping anything already gone.

    A midnight due is all-day, so a daily all-day item rolls to tomorrow at
    00:00 instead of keeping the clock time it was completed at. Timed repeats
    keep their hour and minute (`mon,wed 18:30` stays 18:30).
    """
    if due is None or not repeat:
        return None
    all_day = due.time() == time.min
    if repeat in {"daily", "weekly"}:
        step = timedelta(days=1 if repeat == "daily" else 7)
        candidate = due
        for _ in range(400):
            candidate = candidate + step
            if _is_after(candidate, now, all_day):
                return candidate
        return None
    if repeat == "monthly":
        candidate = due
        for _ in range(400):
            candidate = add_months(candidate, 1)
            if _is_after(candidate, now, all_day):
                return candidate
        return None
    weekdays = {
        day for day in (parse_weekday(part) for part in repeat.split(",")) if day is not None
    }
    if not weekdays:
        return None
    candidate = due
    for _ in range(15):
        candidate = candidate + timedelta(days=1)
        if candidate.weekday() in weekdays and _is_after(candidate, now, all_day):
            return candidate
    return None
