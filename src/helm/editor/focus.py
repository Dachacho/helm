"""What to do now, the timer that starts it, and the receipt it leaves.

All pure: no store, no clock beyond the one passed in. The app owns time and I/O.

Scoring is deterministic and explainable. The highest score wins, ties break by
key ascending (``item:`` < ``lesson:`` < ``prep:``), so the same inputs always
produce the same move:

    score  signal
    -----  ---------------------------------------------------------------
       90  overdue — the due date (or time) is already in the past
       80  prep — a quiz/exam/interview/test/midterm/final due in 0-2 days
       60  daily apply nudge — an apply item due today, not done yet
       55  due today — timed (``due 14:00``) or all-day
       50  next in line — an item in the NEXT state
       40  next lesson — the next TinyGPT row in PROGRESS.md
       30  any other open TODO
    -----  ---------------------------------------------------------------

Keys are ``item:<id>``, ``prep:<id>`` and ``lesson:<id>``; a key appears at most
once. An item can therefore appear twice at most, once as itself and once as
prep for it, and never once it is done. Events are appointments, not moves:
they stay on the agenda and only ever surface as a prep candidate. WAIT and
SOMEDAY items are not moves for right now, so they are never candidates.

Minutes are the item's own estimate, else a per-kind default: apply 20, lesson
25, prep 25, everything else 20. Reasons are short, human, and never repeat the
minutes — the renderer prints ``25 min · <reason>``.

The receipt is seven days ending today, oldest first, zero-filled, counting only
moves inside the window. The timer is a plain counter: the app ticks it, helm
never sleeps. ``elapsed_minutes`` is what a finished timer logs, at least one
minute and never more than the block it was given.
"""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import date, datetime, timedelta

from ..flow import Progress
from .model import DayCell, Focus, Item, Move, Receipt, ReceiptDay, TimerState, Tracker
from .rows import is_overdue

#: Words that turn an item into "prepare for X" work.
PREP_RE = re.compile(r"\b(quiz|exam|interview|test|midterm|final)s?\b", re.IGNORECASE)

#: Minutes to assume when an item carries no estimate of its own.
KIND_MINUTES = {"apply": 20, "lesson": 25, "prep": 25, "task": 20, "event": 20}
FALLBACK_MINUTES = 20

#: A timer with no length anywhere still gets a usable block.
DEFAULT_TIMER_MINUTES = 25

RECEIPT_DAYS = 7
BLOCKS = "▁▂▃▄▅▆▇█"


# ---------------------------------------------------------------------------
# focus
# ---------------------------------------------------------------------------


def _minutes(estimate: int | None, kind: str) -> int:
    return max(1, estimate or KIND_MINUTES.get(kind, FALLBACK_MINUTES))


def _overdue_reason(item: Item, now: datetime) -> str:
    """`3d overdue`, `yesterday`, or `overdue · 09:00` for a time that has passed."""
    assert item.due is not None
    days = (now.date() - item.due.date()).days
    if days >= 2:
        return f"{days}d overdue"
    if days == 1:
        return "yesterday"
    return "overdue · today" if item.all_day else f"overdue · {item.due:%H:%M}"


def _due_today_reason(item: Item) -> str:
    return "due today" if item.all_day else f"due {item.due:%H:%M}"


def _prep_when(item: Item, now: datetime) -> str:
    """`today`, `today 14:00`, `tomorrow`, or a weekday name like `thursday`."""
    assert item.due is not None
    days = (item.due.date() - now.date()).days
    if days == 0:
        return "today" if item.all_day else f"today {item.due:%H:%M}"
    if days == 1:
        return "tomorrow"
    return item.due.strftime("%A").lower()


def _prep_focus(item: Item, now: datetime) -> Focus | None:
    """Prep work for an exam, interview or other high-stakes appointment."""
    if item.due is None or item.state == "DONE":
        return None
    if not PREP_RE.search(item.title):
        return None
    if is_overdue(item, now):
        return None
    if not 0 <= (item.due.date() - now.date()).days <= 2:
        return None
    return Focus(
        key=f"prep:{item.id}",
        title=f"Prepare for {item.title}",
        reason=f"prepare for {item.title} · {_prep_when(item, now)}",
        kind="prep",
        minutes=_minutes(item.minutes, "prep"),
        item_id=item.id,
        source_title=item.title,
        score=80,
    )


def _item_focus(item: Item, now: datetime) -> Focus | None:
    """The one move an item earns, or None when the item is not a move."""
    if item.state in {"DONE", "WAIT", "SOMEDAY"} or item.kind == "event":
        return None
    # Something due later is not "now" unless the user marked it NEXT.
    if item.due is not None and item.due.date() > now.date() and item.state != "NEXT":
        return None
    # Only the apply kind routes to the daily-nudge completion path; a lesson
    # item still completes like a task, its minutes come from the kind.
    focus_kind = "apply" if item.kind == "apply" else "task"
    if is_overdue(item, now):
        score, reason = 90, _overdue_reason(item, now)
    elif item.kind == "apply" and (item.due is None or item.due.date() == now.date()):
        score, reason = 60, "daily nudge · not done today"
    elif item.due is not None and item.due.date() == now.date():
        score, reason = 55, _due_today_reason(item)
    elif item.state == "NEXT":
        score, reason = 50, "next in line"
    else:
        score, reason = 30, "open"
    return Focus(
        key=f"item:{item.id}",
        title=item.title,
        reason=reason,
        kind=focus_kind,
        minutes=_minutes(item.minutes, item.kind),
        item_id=item.id,
        score=score,
    )


def _lesson_focus(lessons: Progress) -> Focus | None:
    if not lessons.next_id or not lessons.next_title:
        return None
    return Focus(
        key=f"lesson:{lessons.next_id}",
        title=f"TinyGPT lesson {lessons.next_id} — {lessons.next_title}",
        reason="next lesson",
        kind="lesson",
        minutes=KIND_MINUTES["lesson"],
        lesson_id=lessons.next_id,
        score=40,
    )


def focus_candidates(items: list[Item], lessons: Progress, now: datetime) -> tuple[Focus, ...]:
    """Every move worth considering, best first, one per key."""
    by_key: dict[str, Focus] = {}
    for item in items:
        for focus in (_item_focus(item, now), _prep_focus(item, now)):
            if focus is not None and focus.key not in by_key:
                by_key[focus.key] = focus
    lesson = _lesson_focus(lessons)
    if lesson is not None and lesson.key not in by_key:
        by_key[lesson.key] = lesson
    return tuple(sorted(by_key.values(), key=lambda focus: (-focus.score, focus.key)))


# ---------------------------------------------------------------------------
# receipt
# ---------------------------------------------------------------------------


def _window(now: datetime, days: int) -> tuple[date, date]:
    today = now.date()
    start = today - timedelta(days=max(1, days) - 1)
    return start, today


def _moves_by_day(
    moves: list[Move], now: datetime, days: int
) -> tuple[dict[str, list[Move]], date, date]:
    """Bucket moves by day, dropping anything the store passed from outside."""
    start, today = _window(now, days)
    buckets: dict[str, list[Move]] = {}
    for move in moves:
        try:
            day = date.fromisoformat(move.day)
        except (TypeError, ValueError):
            continue
        if start <= day <= today:
            buckets.setdefault(day.isoformat(), []).append(move)
    return buckets, start, today


def build_receipt(moves: list[Move], now: datetime, days: int = RECEIPT_DAYS) -> Receipt:
    """Seven days ending today, oldest first, zero-filled."""
    days = max(1, days)
    buckets, _, today = _moves_by_day(moves, now, days)
    cells: list[ReceiptDay] = []
    for offset in range(days - 1, -1, -1):
        day = today - timedelta(days=offset)
        iso = day.isoformat()
        day_moves = buckets.get(iso, [])
        cells.append(
            ReceiptDay(
                label=day.strftime("%a").lower(),
                iso=iso,
                moves=len(day_moves),
                minutes=sum(move.minutes for move in day_moves),
            )
        )
    todays = next((cell for cell in cells if cell.iso == today.isoformat()), None)
    best: ReceiptDay | None = None
    for cell in cells:
        if cell.minutes > 0 and (best is None or cell.minutes > best.minutes):
            best = cell
    return Receipt(
        days=tuple(cells),
        moves=sum(cell.moves for cell in cells),
        minutes=sum(cell.minutes for cell in cells),
        today_moves=todays.moves if todays else 0,
        today_minutes=todays.minutes if todays else 0,
        best=best,
    )


def build_tracker(moves: list[Move], now: datetime) -> Tracker:
    """The same seven days as the receipt, as active/inactive cells."""
    buckets, _, today = _moves_by_day(moves, now, RECEIPT_DAYS)
    cells: list[DayCell] = []
    for offset in range(RECEIPT_DAYS - 1, -1, -1):
        day = today - timedelta(days=offset)
        iso = day.isoformat()
        day_moves = buckets.get(iso, [])
        cells.append(
            DayCell(
                label=day.strftime("%a"),
                iso=iso,
                active=bool(day_moves),
                moves=len(day_moves),
            )
        )
    todays = buckets.get(today.isoformat(), [])
    return Tracker(
        days=tuple(cells),
        done_today=len(todays),
        minutes_today=sum(move.minutes for move in todays),
        week_moves=sum(len(day_moves) for day_moves in buckets.values()),
    )


def sparkline(receipt: Receipt) -> str:
    """One cell per day: `·` when nothing happened, a block when it did.

    Scaled by minutes so a deep day shows. The peak day is always `█`, and an
    all-zero week stays `·` instead of dividing by zero.
    """
    if not receipt.days:
        return ""
    peak = max((cell.minutes for cell in receipt.days), default=0)
    if peak <= 0:
        return "·" * len(receipt.days)
    out: list[str] = []
    for cell in receipt.days:
        if cell.minutes <= 0:
            out.append("·")
        else:
            index = round(cell.minutes / peak * (len(BLOCKS) - 1))
            out.append(BLOCKS[min(len(BLOCKS) - 1, max(0, index))])
    return "".join(out)


# ---------------------------------------------------------------------------
# timer
# ---------------------------------------------------------------------------


def start_timer(focus: Focus, minutes: int | None = None) -> TimerState:
    """A fresh, running timer. Minutes win, then the focus, then 25."""
    length = minutes if minutes else focus.minutes or DEFAULT_TIMER_MINUTES
    total = max(60, length * 60)
    return TimerState(
        title=focus.title,
        total=total,
        remaining=total,
        kind=focus.kind,
        item_id=focus.item_id,
        lesson_id=focus.lesson_id,
        running=True,
    )


def tick_timer(timer: TimerState, seconds: int = 1) -> TimerState:
    """Advance the clock. A paused or finished timer does not move."""
    if not timer.running or timer.done:
        return timer
    remaining = max(0, timer.remaining - max(0, seconds))
    if remaining == 0:
        return replace(timer, remaining=0, running=False, done=True)
    return replace(timer, remaining=remaining)


def pause_timer(timer: TimerState) -> TimerState:
    return replace(timer, running=False)


def resume_timer(timer: TimerState) -> TimerState:
    """Resume a paused timer; a finished timer stays finished."""
    if timer.done or timer.remaining <= 0:
        return replace(timer, remaining=0, running=False, done=True)
    return replace(timer, running=True, done=False)


def timer_label(seconds: int) -> str:
    """`25:00`, `24:59`, `0:07`. Never negative."""
    minutes, secs = divmod(max(0, int(seconds)), 60)
    return f"{minutes}:{secs:02d}"


def elapsed_minutes(timer: TimerState) -> int:
    """What a finished timer logs: at least one minute, never more than the block."""
    if timer.total <= 0:
        return 0
    spent = max(0, timer.total - timer.remaining)
    return min(max(1, round(spent / 60)), max(1, timer.total // 60))
