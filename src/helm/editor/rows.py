"""Items -> agenda rows. Pure; the renderer only ever sees rows."""

from __future__ import annotations

from datetime import datetime, timedelta

from .model import Item, Row
from .parse import format_when


def is_overdue(item: Item, now: datetime) -> bool:
    if item.due is None:
        return False
    if item.kind == "event":
        # A meeting you have already sat through is not a debt.
        return False
    if item.all_day:
        return item.due.date() < now.date()
    return item.due < now


def row_for(item: Item, now: datetime, section: str) -> Row:
    overdue = is_overdue(item, now)
    if overdue:
        meta = "overdue"
    elif item.kind == "event":
        meta = "appt"
    elif item.repeat:
        meta = f"↻ {item.repeat}"
    elif item.kind == "apply":
        meta = "daily"
    elif item.minutes:
        meta = f"{item.minutes}m"
    else:
        meta = ""
    return Row(
        item_id=item.id,
        title=item.title,
        state=item.state,
        kind=item.kind,
        due=item.due,
        all_day=item.all_day,
        repeat=item.repeat,
        tags=item.tags,
        when=format_when(item.due, item.all_day, now),
        meta=meta,
        section=section,
        overdue=overdue,
        minutes=item.minutes,
    )


def agenda_rows(
    items: list[Item], now: datetime, days: int | None = None
) -> tuple[Row, ...]:
    cutoff = now + timedelta(days=days) if days is not None else None
    keep = [
        item
        for item in items
        if item.due is not None
        and item.state != "DONE"
        and (cutoff is None or item.due <= cutoff)
        and not (item.kind == "event" and item.due.date() < now.date())
    ]
    keep.sort(key=lambda item: (item.due or now, item.title.lower()))
    return tuple(row_for(item, now, "agenda") for item in keep)


def open_rows(items: list[Item], now: datetime) -> tuple[Row, ...]:
    order = {"NEXT": 0, "TODO": 1, "WAIT": 2, "SOMEDAY": 3}
    keep = [item for item in items if item.due is None and item.state != "DONE"]
    keep.sort(key=lambda item: (order.get(item.state, 9), item.created_at or datetime.min))
    return tuple(row_for(item, now, "open") for item in keep)
