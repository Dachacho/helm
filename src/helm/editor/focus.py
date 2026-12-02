"""What to do now, the timer that starts it, and the receipt it leaves.

All pure: no store, no clock beyond the one passed in. The app owns time and I/O.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from ..flow import Progress
from .model import DayCell, Focus, Item, Move, Receipt, ReceiptDay, TimerState, Tracker
from .parse import format_when
from .rows import is_overdue, open_rows

PREP_WORDS = ("quiz", "exam", "interview", "test", "midterm", "final")
APPLY_WORDS = ("apply", "application", "job")


# ---------------------------------------------------------------------------
# focus
# ---------------------------------------------------------------------------


def item_focus(item: Item, now: datetime) -> Focus:
    score = 10
    if item.kind == "apply":
        reason = "daily nudge · not done today"
        score = 60
    elif is_overdue(item, now):
        reason = f"overdue · {format_when(item.due, item.all_day, now).lower()}"
        score = 90
    elif item.state == "NEXT":
        reason = "next in line"
        score = 50
    elif item.repeat:
        reason = f"↻ {item.repeat}"
        score = 30
    else:
        reason = "next in line"
        score = 50
    return Focus(
        key=f"item:{item.id}",
        title=item.title,
        reason=reason,
        kind="apply" if item.kind == "apply" else "task",
        minutes=item.minutes or 20,
        item_id=item.id,
        score=score,
    )


def focus_candidates(items: list[Item], lessons: Progress, now: datetime) -> tuple[Focus, ...]:
    candidates: list[Focus] = []
    seen: set[str] = set()

    def add(focus: Focus) -> None:
        if focus.key not in seen:
            seen.add(focus.key)
            candidates.append(focus)

    overdue = [item for item in items if is_overdue(item, now)]
    for item in sorted(overdue, key=lambda item: item.due or now):
        add(item_focus(item, now))

    for item in items:
        if item.due is None or item.state == "DONE":
            continue
        title = item.title.lower()
        if any(word in title for word in PREP_WORDS):
            delta = (item.due.date() - now.date()).days
            if 0 <= delta <= 2:
                add(
                    Focus(
                        key=f"prep:{item.id}",
                        title=f"Prepare for {item.title}",
                        reason=f"{item.title} is {format_when(item.due, item.all_day, now).lower()}",
                        kind="prep",
                        minutes=25,
                        item_id=item.id,
                        source_title=item.title,
                        score=80,
                    )
                )

    for item in items:
        if item.state == "DONE" or item.due is None:
            continue
        if item.due.date() == now.date() and (
            item.kind == "apply"
            or any(word in item.title.lower() for word in APPLY_WORDS)
            or not is_overdue(item, now)
        ):
            add(item_focus(item, now))

    if lessons.next_id and lessons.next_title:
        add(
            Focus(
                key=f"lesson:{lessons.next_id}",
                title=f"TinyGPT lesson {lessons.next_id} — {lessons.next_title}",
                reason="next lesson",
                kind="lesson",
                minutes=25,
                lesson_id=lessons.next_id,
                score=40,
            )
        )

    for row in open_rows(items, now):
        item = next((entry for entry in items if entry.id == row.item_id), None)
        if item is not None:
            add(item_focus(item, now))

    candidates.sort(key=lambda focus: (-focus.score, focus.key))
    return tuple(candidates)


# ---------------------------------------------------------------------------
# receipt
# ---------------------------------------------------------------------------


def build_receipt(moves: list[Move], now: datetime, days: int = 7) -> Receipt:
    by_day: dict[str, list[Move]] = {}
    for move in moves:
        by_day.setdefault(move.day, []).append(move)
    cells: list[ReceiptDay] = []
    for offset in range(days - 1, -1, -1):
        day = now.date() - timedelta(days=offset)
        day_moves = by_day.get(day.isoformat(), [])
        cells.append(
            ReceiptDay(
                label=day.strftime("%a").lower(),
                iso=day.isoformat(),
                moves=len(day_moves),
                minutes=sum(move.minutes for move in day_moves),
            )
        )
    todays = next((cell for cell in cells if cell.iso == now.date().isoformat()), None)
    best = max(cells, key=lambda cell: cell.minutes, default=None)
    if best is not None and best.minutes == 0:
        best = None
    return Receipt(
        days=tuple(cells),
        moves=sum(cell.moves for cell in cells),
        minutes=sum(cell.minutes for cell in cells),
        today_moves=todays.moves if todays else 0,
        today_minutes=todays.minutes if todays else 0,
        best=best,
    )


def build_tracker(moves: list[Move], now: datetime) -> Tracker:
    today = now.date()
    by_day: dict[str, list[Move]] = {}
    for move in moves:
        by_day.setdefault(move.day, []).append(move)
    cells: list[DayCell] = []
    for offset in range(6, -1, -1):
        day = today - timedelta(days=offset)
        day_moves = by_day.get(day.isoformat(), [])
        cells.append(
            DayCell(
                label=day.strftime("%a"),
                iso=day.isoformat(),
                active=bool(day_moves),
                moves=len(day_moves),
            )
        )
    todays = by_day.get(today.isoformat(), [])
    return Tracker(
        days=tuple(cells),
        done_today=len(todays),
        minutes_today=sum(move.minutes for move in todays),
        week_moves=sum(len(day_moves) for day_moves in by_day.values()),
    )


def sparkline(receipt: Receipt) -> str:
    """Seven cells, one per day. Minutes, not moves, so a deep day shows."""
    blocks = "▁▂▃▄▅▆▇█"
    peak = max((cell.minutes for cell in receipt.days), default=0)
    if peak <= 0:
        return "▁" * len(receipt.days)
    out = []
    for cell in receipt.days:
        if cell.minutes <= 0:
            out.append("·")
        else:
            index = min(len(blocks) - 1, round((cell.minutes / peak) * (len(blocks) - 1)))
            out.append(blocks[index])
    return "".join(out)


# ---------------------------------------------------------------------------
# timer
# ---------------------------------------------------------------------------


def start_timer(focus: Focus, minutes: int | None = None) -> TimerState:
    total = max(1, minutes or focus.minutes or 25) * 60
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
    if not timer.running or timer.done:
        return timer
    remaining = max(0, timer.remaining - seconds)
    return TimerState(
        title=timer.title,
        total=timer.total,
        remaining=remaining,
        kind=timer.kind,
        item_id=timer.item_id,
        lesson_id=timer.lesson_id,
        running=remaining > 0,
        done=remaining == 0,
    )


def pause_timer(timer: TimerState) -> TimerState:
    return TimerState(
        title=timer.title,
        total=timer.total,
        remaining=timer.remaining,
        kind=timer.kind,
        item_id=timer.item_id,
        lesson_id=timer.lesson_id,
        running=False,
        done=timer.done,
    )


def resume_timer(timer: TimerState) -> TimerState:
    return TimerState(
        title=timer.title,
        total=timer.total,
        remaining=timer.remaining,
        kind=timer.kind,
        item_id=timer.item_id,
        lesson_id=timer.lesson_id,
        running=True,
        done=timer.done,
    )


def timer_label(seconds: int) -> str:
    minutes, secs = divmod(max(0, seconds), 60)
    return f"{minutes}:{secs:02d}"


def elapsed_minutes(timer: TimerState) -> int:
    return max(1, round((timer.total - timer.remaining) / 60))
