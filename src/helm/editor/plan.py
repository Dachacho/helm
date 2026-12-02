"""Turn items into an agenda, a focus, and a receipt. No I/O beyond the sources."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from ..config import Config
from ..flow import Progress, complete_lesson, parse_progress, parse_tasks
from ..store import Store
from .focus import build_receipt, build_tracker, focus_candidates
from .model import Focus, Item, Move, View
from .parse import format_when, next_due
from .rows import agenda_rows, is_overdue, open_rows, row_for

__all__ = [
    "Completion",
    "agenda_rows",
    "build_view",
    "complete_focus",
    "complete_item",
    "ensure_seeded",
    "format_when",
    "is_overdue",
    "lessons_for",
    "open_rows",
    "row_for",
    "undo_completion",
]


# ---------------------------------------------------------------------------
# view
# ---------------------------------------------------------------------------


def build_view(
    items: list[Item],
    moves: list[Move],
    lessons: Progress,
    now: datetime,
    focus_index: int = 0,
    weather: str = "—",
    weather_detail: str = "",
    weather_age: int | None = None,
) -> View:
    candidates = focus_candidates(items, lessons, now)
    focus = candidates[focus_index % len(candidates)] if candidates else None
    agenda = agenda_rows(items, now)
    open_items = open_rows(items, now)
    next_row = agenda[0] if agenda else None
    return View(
        now=now,
        focus=focus,
        focus_candidates=candidates,
        agenda=agenda,
        open_rows=open_items,
        next_row=next_row,
        tracker=build_tracker(moves, now),
        receipt=build_receipt(moves, now),
        log=tuple(
            sorted(
                (move for move in moves if move.day == now.date().isoformat()),
                key=lambda move: move.at,
                reverse=True,
            )
        ),
        weather=weather,
        weather_detail=weather_detail,
        weather_age=weather_age,
    )


# ---------------------------------------------------------------------------
# actions
# ---------------------------------------------------------------------------


@dataclass
class Completion:
    move_id: int
    item_id: str | None
    previous_state: str | None = None
    previous_due: datetime | None = None
    previous_done_at: datetime | None = None
    lesson_id: str | None = None


def complete_item(
    store: Store, item: Item, minutes: int, now: datetime, kind: str | None = None
) -> Completion:
    move_id = store.add_move(
        item_id=item.id,
        kind=kind or item.kind,
        title=item.title,
        minutes=minutes,
        at=now,
    )
    if item.repeat:
        following = next_due(item.due, item.repeat, now)
        store.update_item(
            item.id,
            due=following or item.due,
            state="TODO",
            done_at=None,
        )
    else:
        store.update_item(item.id, state="DONE", done_at=now)
    return Completion(
        move_id=move_id,
        item_id=item.id,
        previous_state=item.state,
        previous_due=item.due,
        previous_done_at=item.done_at,
    )


def complete_lesson_focus(
    store: Store, cfg: Config, focus: Focus, minutes: int, now: datetime
) -> Completion:
    move_id = store.add_move(
        item_id=None,
        kind="lesson",
        title=focus.title,
        minutes=minutes,
        at=now,
    )
    lesson_id = focus.lesson_id or ""
    complete_lesson(cfg.progress_path, lesson_id)
    return Completion(move_id=move_id, item_id=None, lesson_id=lesson_id)


def complete_focus(
    store: Store, cfg: Config, focus: Focus, minutes: int, now: datetime
) -> Completion:
    if focus.kind == "lesson":
        return complete_lesson_focus(store, cfg, focus, minutes, now)
    if focus.item_id:
        item = store.get_item(focus.item_id)
        if item is not None:
            return complete_item(store, item, minutes, now, kind=focus.kind)
    move_id = store.add_move(
        item_id=None,
        kind=focus.kind,
        title=focus.title,
        minutes=minutes,
        at=now,
    )
    return Completion(move_id=move_id, item_id=None)


def undo_completion(store: Store, cfg: Config, completion: Completion) -> None:
    store.delete_move(completion.move_id)
    if completion.item_id:
        store.update_item(
            completion.item_id,
            state=completion.previous_state or "TODO",
            due=completion.previous_due,
            done_at=completion.previous_done_at,
        )
    if completion.lesson_id:
        from ..flow import uncomplete_lesson

        uncomplete_lesson(cfg.progress_path, completion.lesson_id)


# ---------------------------------------------------------------------------
# seeding
# ---------------------------------------------------------------------------


def ensure_seeded(store: Store, cfg: Config, now: datetime | None = None) -> None:
    if store.cache_get("items_seeded"):
        return
    now = now or datetime.now()
    existing = store.list_items(include_done=True)
    seen = {(item.title.strip().lower(), item.due) for item in existing}
    titles = {item.title.strip().lower() for item in existing}
    for event in store.all_events():
        if event.start.date() < now.date():
            continue
        key = (event.title.strip().lower(), event.start)
        if key in seen:
            continue
        store.add_item(
            event.title,
            kind="event",
            due=event.start,
            minutes=event.duration_min,
            all_day=False,
        )
        seen.add(key)
    for task in parse_tasks(cfg.tasks_path):
        if task.done:
            continue
        title = task.title.strip().lower()
        if title in titles:
            continue
        store.add_item(task.title)
        titles.add(title)
    has_apply = any("apply" in item.title.lower() for item in existing)
    if not has_apply:
        store.add_item(
            "Apply to one job",
            kind="apply",
            due=now.replace(hour=0, minute=0, second=0, microsecond=0),
            repeat="daily",
            minutes=20,
            all_day=True,
        )
    store.cache_set("items_seeded", "1")


def lessons_for(cfg: Config) -> Progress:
    return parse_progress(cfg.progress_path)
