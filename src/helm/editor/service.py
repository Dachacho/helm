"""The one place that mutates the agenda. Every change is undoable.

The app and the CLI both talk to `Agenda`; neither talks to SQLite directly.
Reads are cheap and pure: `Agenda.view()` returns everything the renderer needs.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from ..config import Config
from ..store import Store
from .focus import build_receipt
from .model import Focus, Item, View
from .parse import parse_quick_add
from .plan import (
    Completion,
    build_view,
    complete_focus,
    complete_item,
    ensure_seeded,
    lessons_for,
    undo_completion,
)


@dataclass
class UndoRecord:
    label: str
    kind: str  # completion | item | delete | state
    item: Item | None = None
    completion: Completion | None = None
    move_id: int | None = None


def merge_edit(item: Item, text: str, now: datetime) -> Item:
    """Keep a schedule the user did not retype. Title edits stay cheap."""
    parsed = parse_quick_add(text, now)
    title = parsed.title if parsed.title and parsed.title != "Untitled" else item.title
    return replace(
        item,
        title=title,
        due=parsed.due if parsed.due is not None else item.due,
        all_day=parsed.all_day if parsed.due is not None else item.all_day,
        repeat=parsed.repeat if parsed.repeat is not None else item.repeat,
        tags=parsed.tags or item.tags,
        minutes=parsed.minutes if parsed.minutes is not None else item.minutes,
    )


class Agenda:
    def __init__(self, store: Store, cfg: Config) -> None:
        self.store = store
        self.cfg = cfg
        self.undo_stack: list[UndoRecord] = []
        ensure_seeded(store, cfg)

    # ------------------------------------------------------------------ read
    def items(self) -> list[Item]:
        return self.store.list_items()

    def get(self, item_id: str) -> Item | None:
        return self.store.get_item(item_id)

    def view(
        self,
        now: datetime | None = None,
        focus_index: int = 0,
        weather: str | None = None,
        weather_detail: str | None = None,
    ) -> View:
        now = now or datetime.now()
        items = self.store.list_items()
        moves = self.store.moves_since(now.date() - timedelta(days=6))
        current = self.store.cache_get("weather.current") or "—"
        detail = self.store.cache_get("weather.detail") or "run helm weather"
        return build_view(
            items,
            moves,
            lessons_for(self.cfg),
            now,
            focus_index=focus_index,
            weather=current if weather is None else weather,
            weather_detail=detail if weather_detail is None else weather_detail,
            weather_age=self.store.cache_age_seconds("weather.current"),
        )

    def receipt(self, now: datetime | None = None):
        now = now or datetime.now()
        return build_receipt(
            self.store.moves_since(now.date() - timedelta(days=6)),
            now,
        )

    # ------------------------------------------------------------------ write
    def add(self, text: str, now: datetime | None = None) -> Item | None:
        parsed = parse_quick_add(text, now or datetime.now())
        if not parsed.title or parsed.title == "Untitled":
            return None
        item_id = self.store.add_item(
            parsed.title,
            due=parsed.due,
            repeat=parsed.repeat,
            tags=",".join(parsed.tags),
            minutes=parsed.minutes,
            all_day=parsed.all_day,
        )
        item = self.store.get_item(item_id)
        if item is not None:
            self.undo_stack.append(UndoRecord(f"added {item.title}", "add", item=item))
        return item

    def add_event(
        self, title: str, start: datetime, minutes: int = 30
    ) -> Item | None:
        """An appointment with an exact clock time, not a parsed line."""
        title = title.strip()
        if not title:
            return None
        item_id = self.store.add_item(
            title, kind="event", due=start, minutes=max(1, minutes), all_day=False
        )
        item = self.store.get_item(item_id)
        if item is not None:
            self.undo_stack.append(UndoRecord(f"added {item.title}", "add", item=item))
        return item

    def update(self, item_id: str, text: str, now: datetime | None = None) -> Item | None:
        item = self.store.get_item(item_id)
        if item is None:
            return None
        if not text.strip():
            return item
        updated = merge_edit(item, text, now or datetime.now())
        before = item
        self.store.update_item(
            item_id,
            title=updated.title,
            due=updated.due,
            all_day=updated.all_day,
            repeat=updated.repeat,
            tags=updated.tags,
            minutes=updated.minutes,
        )
        self.undo_stack.append(UndoRecord(f"edited {updated.title}", "edit", item=before))
        return self.store.get_item(item_id)

    def set_state(self, item_id: str, state: str) -> bool:
        item = self.store.get_item(item_id)
        if item is None:
            return False
        self.undo_stack.append(UndoRecord(f"{item.title} -> {state}", "state", item=item))
        self.store.update_item(
            item_id,
            state=state,
            done_at=(item.done_at or datetime.now()) if state == "DONE" else None,
        )
        return True

    def clear_due(self, item_id: str) -> bool:
        item = self.store.get_item(item_id)
        if item is None:
            return False
        self.undo_stack.append(UndoRecord(f"cleared date on {item.title}", "state", item=item))
        self.store.update_item(item_id, due=None, all_day=True, repeat=None)
        return True

    def schedule(self, item_id: str, due: datetime, *, all_day: bool = True) -> bool:
        item = self.store.get_item(item_id)
        if item is None:
            return False
        self.undo_stack.append(UndoRecord(f"scheduled {item.title}", "state", item=item))
        self.store.update_item(item_id, due=due, all_day=all_day)
        return True

    def delete(self, item_id: str) -> bool:
        item = self.store.get_item(item_id)
        if item is None:
            return False
        self.store.delete_item(item_id)
        self.undo_stack.append(UndoRecord(f"deleted {item.title}", "delete", item=item))
        return True

    def complete(
        self, item_id: str, minutes: int | None = None, now: datetime | None = None
    ) -> Completion | None:
        now = now or datetime.now()
        item = self.store.get_item(item_id)
        if item is None:
            return None
        if item.state == "DONE" and not item.repeat:
            return None
        if item.repeat and any(
            move.item_id == item.id for move in self.store.moves_for_day(now.date())
        ):
            return None
        spent = item.minutes if minutes is None else minutes
        completion = complete_item(self.store, item, max(0, spent or 0), now)
        self.undo_stack.append(
            UndoRecord(f"finished {item.title}", "completion", item=item, completion=completion)
        )
        return completion

    def toggle(self, item_id: str, now: datetime | None = None) -> str:
        item = self.store.get_item(item_id)
        if item is None:
            return "not found"
        if item.state == "DONE":
            self.set_state(item_id, "TODO")
            return "reopened"
        self.complete(item_id, minutes=item.minutes or 0, now=now)
        return "done"

    def complete_focus(
        self, focus: Focus, minutes: int | None = None, now: datetime | None = None
    ) -> Completion:
        now = now or datetime.now()
        completion = complete_focus(
            self.store, self.cfg, focus, max(0, minutes or focus.minutes), now
        )
        self.undo_stack.append(
            UndoRecord(f"finished {focus.title}", "completion", completion=completion)
        )
        return completion

    def log(
        self, title: str, minutes: int, kind: str = "task", now: datetime | None = None
    ) -> int:
        now = now or datetime.now()
        move_id = self.store.add_move(
            item_id=None, kind=kind, title=title, minutes=max(0, minutes), at=now
        )
        self.undo_stack.append(
            UndoRecord(f"logged {minutes}m · {title}", "completion", move_id=move_id)
        )
        return move_id

    # ------------------------------------------------------------------ undo
    def undo(self) -> str | None:
        if not self.undo_stack:
            return None
        record = self.undo_stack.pop()
        if record.kind == "completion" and record.completion is not None:
            undo_completion(self.store, self.cfg, record.completion)
        elif record.kind == "completion" and record.move_id is not None:
            self.store.delete_move(record.move_id)
        elif record.kind == "add" and record.item is not None:
            self.store.delete_item(record.item.id)
        elif record.kind in {"edit", "delete", "state"} and record.item is not None:
            self.store.restore_item(record.item)
        return record.label

    # ------------------------------------------------------------------ health
    def open_count(self) -> int:
        return sum(1 for item in self.items() if item.state != "DONE")
