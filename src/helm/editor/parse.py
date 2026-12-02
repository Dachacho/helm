"""Plain language -> structured item. No org syntax to learn.

The parser is deliberately forgiving: the user types the way they talk and
helm lifts out a date, a time, a repeat, tags and an estimate. What remains is
the title. Nothing here does I/O.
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


def add_months(value: datetime, months: int) -> datetime:
    month = value.month - 1 + months
    year = value.year + month // 12
    month = month % 12 + 1
    day = min(value.day, monthrange(year, month)[1])
    return value.replace(year=year, month=month, day=day)


def next_weekday(base: date, weekday: int) -> date:
    delta = (weekday - base.weekday()) % 7
    if delta == 0:
        delta = 7
    return base + timedelta(days=delta)


def parse_weekday(word: str) -> int | None:
    word = word.lower()[:3]
    return WEEKDAYS.index(word) if word in WEEKDAYS else None


def parse_when(text: str, now: datetime) -> tuple[datetime | None, bool, str | None, str]:
    """Pull a date, time, repeat and tags out of plain language.

    Returns (due, all_day, repeat, remaining_title).
    """
    raw = text.strip()
    raw = re.sub(r"(?<!\w)#[\w-]+", "", raw)

    repeat: str | None = None
    every = re.search(
        r"(?i)\bevery\s+((?:mon|tue|wed|thu|fri|sat|sun)"
        r"(?:\s*,\s*(?:mon|tue|wed|thu|fri|sat|sun))*)\b",
        raw,
    )
    if every:
        days = ",".join(part.strip().lower()[:3] for part in every.group(1).split(","))
        repeat = days
        raw = raw[: every.start()] + " " + raw[every.end() :]
    else:
        word = re.search(r"(?i)\b(daily|weekly|monthly)\s*$", raw)
        if word:
            repeat = word.group(1).lower()
            raw = raw[: word.start()]

    # A trailing time. A bare number is only a time when a date word is present,
    # so "Lesson 3.3" does not become 03:00.
    due_time: time | None = None
    date_hint = bool(
        re.search(
            r"(?i)\b(today|tomorrow|mon|tue|wed|thu|fri|sat|sun|monday|tuesday|wednesday|"
            r"thursday|friday|saturday|sunday)\b",
            raw,
        )
    ) or bool(re.search(r"\b\d{4}-\d{2}-\d{2}\b", raw))
    time_match = re.search(r"(?i)(?:\bat\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\s*$", raw)
    if time_match and (
        time_match.group(2)
        or time_match.group(3)
        or (date_hint and 0 <= int(time_match.group(1)) <= 23)
    ):
        hour = int(time_match.group(1))
        minute = int(time_match.group(2) or 0)
        meridiem = (time_match.group(3) or "").lower()
        if meridiem == "pm" and hour < 12:
            hour += 12
        if meridiem == "am" and hour == 12:
            hour = 0
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            due_time = time(hour, minute)
            raw = raw[: time_match.start()]

    due_date: date | None = None
    lowered = raw.lower()
    if re.search(r"\btoday\b", lowered):
        due_date = now.date()
        raw = re.sub(r"(?i)\btoday\b", " ", raw)
    elif re.search(r"\btomorrow\b", lowered):
        due_date = now.date() + timedelta(days=1)
        raw = re.sub(r"(?i)\btomorrow\b", " ", raw)
    else:
        explicit = re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", raw)
        if explicit:
            try:
                due_date = date(
                    int(explicit.group(1)), int(explicit.group(2)), int(explicit.group(3))
                )
                raw = raw[: explicit.start()] + " " + raw[explicit.end() :]
            except ValueError:
                pass
        else:
            month_day = re.search(
                r"(?i)\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(\d{1,2})\b",
                raw,
            )
            day_month = re.search(
                r"(?i)\b(\d{1,2})\s+(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\b",
                raw,
            )
            chosen = month_day or day_month
            if chosen:
                if chosen is month_day:
                    month = MONTHS[chosen.group(1).lower()]
                    day = int(chosen.group(2))
                else:
                    day = int(chosen.group(1))
                    month = MONTHS[chosen.group(2).lower()]
                try:
                    candidate = date(now.year, month, day)
                    if candidate < now.date():
                        candidate = date(now.year + 1, month, day)
                    due_date = candidate
                    raw = raw[: chosen.start()] + " " + raw[chosen.end() :]
                except ValueError:
                    pass
            if due_date is None:
                day_word = re.search(
                    r"(?i)\b(?:next\s+)?(mon|tue|wed|thu|fri|sat|sun)(?:day)?\b", raw
                )
                if day_word:
                    weekday = parse_weekday(day_word.group(1))
                    if weekday is not None:
                        due_date = next_weekday(now.date(), weekday)
                        raw = raw[: day_word.start()] + " " + raw[day_word.end() :]

    if repeat and "," in repeat and due_date is None:
        first = parse_weekday(repeat.split(",")[0])
        if first is not None:
            due_date = next_weekday(now.date(), first)
    if repeat in {"daily", "weekly", "monthly"} and due_date is None:
        due_date = now.date()

    due: datetime | None = None
    all_day = True
    if due_date is not None:
        if due_time is not None:
            due = datetime.combine(due_date, due_time)
            all_day = False
        else:
            due = datetime.combine(due_date, time.min)
            all_day = True
    elif due_time is not None:
        candidate = datetime.combine(now.date(), due_time)
        if candidate < now:
            candidate += timedelta(days=1)
        due = candidate
        all_day = False

    title = re.sub(r"\s+", " ", raw).strip(" -—·,.")
    return due, all_day, repeat, title


def parse_estimate(text: str) -> tuple[int | None, str]:
    """Lift a duration like `45m`, `~1h`, `1h30` out of the text."""
    match = re.search(r"(?i)(?:~|about\s+)?\b(\d{1,2})\s*h(?:\s*(\d{2}))?\b", text)
    if match:
        minutes = int(match.group(1)) * 60 + int(match.group(2) or 0)
        return max(1, minutes), text[: match.start()] + " " + text[match.end() :]
    match = re.search(r"(?i)(?:~|about\s+)?\b(\d{1,3})\s*m(?:in)?\b", text)
    if match:
        return max(1, int(match.group(1))), text[: match.start()] + " " + text[match.end() :]
    return None, text


def parse_quick_add(text: str, now: datetime) -> Parsed:
    tags = tuple(dict.fromkeys(re.findall(r"(?<!\w)#([\w-]+)", text)))
    minutes, without_estimate = parse_estimate(text)
    due, all_day, repeat, title = parse_when(without_estimate, now)
    return Parsed(
        title=title or "Untitled",
        due=due,
        all_day=all_day,
        repeat=repeat,
        tags=tags,
        minutes=minutes,
    )


def format_when(due: datetime | None, all_day: bool, now: datetime) -> str:
    if due is None:
        return "someday"
    day = due.date()
    if day == now.date():
        prefix = "Today"
    elif day == now.date() + timedelta(days=1):
        prefix = "Tomorrow"
    elif day < now.date():
        days = (now.date() - day).days
        prefix = f"{days}d overdue" if days > 1 else "Yesterday"
    elif day < now.date() + timedelta(days=7):
        prefix = due.strftime("%a")
    else:
        prefix = f"{due.day} {due.strftime('%b')}"
    if all_day:
        return prefix
    return f"{prefix} {due:%H:%M}"


def next_due(due: datetime | None, repeat: str | None, now: datetime) -> datetime | None:
    if due is None or not repeat:
        return None
    base = max(due, now)
    if repeat == "daily":
        return base + timedelta(days=1)
    if repeat == "weekly":
        return base + timedelta(days=7)
    if repeat == "monthly":
        return add_months(base, 1)
    days = [parse_weekday(part) for part in repeat.split(",")]
    days = [day for day in days if day is not None]
    if not days:
        return None
    for step in range(1, 8):
        candidate = base + timedelta(days=step)
        if candidate.weekday() in days:
            return candidate.replace(hour=due.hour, minute=due.minute)
    return None
