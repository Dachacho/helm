from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import date, datetime, time, timedelta
from pathlib import Path

from .editor.model import Item, Move
from .state import Event

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    id           TEXT PRIMARY KEY,
    title        TEXT NOT NULL,
    start_local  TEXT NOT NULL,
    duration_min INTEGER NOT NULL DEFAULT 30,
    note         TEXT,
    created_at   TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS completions (
    day          TEXT NOT NULL,
    key          TEXT NOT NULL,
    completed_at TEXT NOT NULL,
    PRIMARY KEY (day, key)
);
CREATE TABLE IF NOT EXISTS opens (
    day       TEXT PRIMARY KEY,
    opened_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS cache (
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS items (
    id         TEXT PRIMARY KEY,
    title      TEXT NOT NULL,
    state      TEXT NOT NULL DEFAULT 'TODO',
    kind       TEXT NOT NULL DEFAULT 'task',
    due        TEXT,
    repeat     TEXT,
    tags       TEXT NOT NULL DEFAULT '',
    minutes    INTEGER,
    all_day    INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    done_at    TEXT
);
CREATE TABLE IF NOT EXISTS moves (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id    TEXT,
    day        TEXT NOT NULL,
    kind       TEXT NOT NULL,
    title      TEXT NOT NULL,
    minutes    INTEGER NOT NULL DEFAULT 0,
    at         TEXT NOT NULL
);
"""


class Store:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path, timeout=5)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    # events ---------------------------------------------------------------
    def add_event(
        self,
        title: str,
        start: datetime,
        duration_min: int = 30,
        note: str | None = None,
    ) -> str:
        event_id = uuid.uuid4().hex[:8]
        self.conn.execute(
            "INSERT INTO events (id, title, start_local, duration_min, note, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                event_id,
                title,
                start.replace(microsecond=0).isoformat(),
                duration_min,
                note,
                datetime.now().isoformat(timespec="seconds"),
            ),
        )
        self.conn.commit()
        return event_id

    def events_for_day(self, day: date) -> list[Event]:
        start = datetime.combine(day, time.min).isoformat()
        end = datetime.combine(day + timedelta(days=1), time.min).isoformat()
        rows = self.conn.execute(
            "SELECT id, title, start_local, duration_min FROM events "
            "WHERE start_local >= ? AND start_local < ? ORDER BY start_local",
            (start, end),
        ).fetchall()
        return [
            Event(
                id=row["id"],
                title=row["title"],
                start=datetime.fromisoformat(row["start_local"]),
                duration_min=row["duration_min"],
            )
            for row in rows
        ]

    def delete_event(self, event_id: str) -> bool:
        cur = self.conn.execute("DELETE FROM events WHERE id = ?", (event_id,))
        self.conn.commit()
        return cur.rowcount > 0

    # completions ----------------------------------------------------------
    def mark_done(self, day: date, key: str) -> None:
        self.conn.execute(
            "INSERT OR REPLACE INTO completions (day, key, completed_at) VALUES (?, ?, ?)",
            (day.isoformat(), key, datetime.now().isoformat(timespec="seconds")),
        )
        self.conn.commit()

    def unmark_done(self, day: date, key: str) -> None:
        self.conn.execute(
            "DELETE FROM completions WHERE day = ? AND key = ?",
            (day.isoformat(), key),
        )
        self.conn.commit()

    def is_done(self, day: date, key: str) -> bool:
        row = self.conn.execute(
            "SELECT 1 FROM completions WHERE day = ? AND key = ?",
            (day.isoformat(), key),
        ).fetchone()
        return row is not None

    # opens ----------------------------------------------------------------
    def record_open(self, day: date) -> None:
        self.conn.execute(
            "INSERT OR IGNORE INTO opens (day, opened_at) VALUES (?, ?)",
            (day.isoformat(), datetime.now().isoformat(timespec="seconds")),
        )
        self.conn.commit()

    def days_active(self) -> int:
        row = self.conn.execute("SELECT COUNT(*) AS n FROM opens").fetchone()
        return int(row["n"]) if row else 0

    # cache ----------------------------------------------------------------
    def cache_get(self, key: str) -> str | None:
        row = self.conn.execute("SELECT value FROM cache WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else None

    def cache_set(self, key: str, value: str) -> None:
        self.conn.execute(
            "INSERT OR REPLACE INTO cache (key, value, updated_at) VALUES (?, ?, ?)",
            (key, value, datetime.now().isoformat(timespec="seconds")),
        )
        self.conn.commit()

    def cache_age_seconds(self, key: str) -> int | None:
        row = self.conn.execute("SELECT updated_at FROM cache WHERE key = ?", (key,)).fetchone()
        if not row:
            return None
        try:
            updated = datetime.fromisoformat(row["updated_at"])
        except ValueError:
            return None
        return max(0, int((datetime.now() - updated).total_seconds()))

    def cache_json(self, key: str) -> dict | None:
        raw = self.cache_get(key)
        if not raw:
            return None
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return None

    # items ----------------------------------------------------------------
    def add_item(
        self,
        title: str,
        *,
        state: str = "TODO",
        kind: str = "task",
        due: datetime | None = None,
        repeat: str | None = None,
        tags: str = "",
        minutes: int | None = None,
        all_day: bool = False,
    ) -> str:
        item_id = uuid.uuid4().hex[:8]
        self.conn.execute(
            "INSERT INTO items "
            "(id, title, state, kind, due, repeat, tags, minutes, all_day, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                item_id,
                title.strip() or "Untitled",
                state,
                kind,
                due.replace(microsecond=0).isoformat() if due else None,
                repeat,
                tags,
                minutes,
                1 if all_day else 0,
                datetime.now().isoformat(timespec="seconds"),
            ),
        )
        self.conn.commit()
        return item_id

    def _item_from_row(self, row: sqlite3.Row) -> Item:
        return Item(
            id=row["id"],
            title=row["title"],
            state=row["state"],
            kind=row["kind"],
            due=datetime.fromisoformat(row["due"]) if row["due"] else None,
            repeat=row["repeat"],
            tags=tuple(t for t in (row["tags"] or "").split(",") if t),
            minutes=row["minutes"],
            all_day=bool(row["all_day"]),
            created_at=datetime.fromisoformat(row["created_at"]) if row["created_at"] else None,
            done_at=datetime.fromisoformat(row["done_at"]) if row["done_at"] else None,
        )

    def list_items(self, include_done: bool = False) -> list[Item]:
        sql = "SELECT * FROM items"
        if not include_done:
            sql += " WHERE state != 'DONE'"
        sql += " ORDER BY CASE state WHEN 'NEXT' THEN 0 WHEN 'TODO' THEN 1 WHEN 'WAIT' THEN 2 ELSE 3 END, created_at"
        return [self._item_from_row(row) for row in self.conn.execute(sql).fetchall()]

    def get_item(self, item_id: str) -> Item | None:
        row = self.conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
        return self._item_from_row(row) if row else None

    def update_item(self, item_id: str, **fields: object) -> None:
        allowed = {
            "title",
            "state",
            "kind",
            "due",
            "repeat",
            "tags",
            "minutes",
            "all_day",
            "done_at",
        }
        updates = {key: value for key, value in fields.items() if key in allowed}
        if not updates:
            return
        if "due" in updates and isinstance(updates["due"], datetime):
            updates["due"] = updates["due"].replace(microsecond=0).isoformat()
        if "done_at" in updates and isinstance(updates["done_at"], datetime):
            updates["done_at"] = updates["done_at"].replace(microsecond=0).isoformat()
        if "tags" in updates and isinstance(updates["tags"], (tuple, list)):
            updates["tags"] = ",".join(str(tag) for tag in updates["tags"])
        if "all_day" in updates:
            updates["all_day"] = 1 if updates["all_day"] else 0
        sets = ", ".join(f"{key} = ?" for key in updates)
        self.conn.execute(f"UPDATE items SET {sets} WHERE id = ?", (*updates.values(), item_id))
        self.conn.commit()

    def delete_item(self, item_id: str) -> bool:
        cur = self.conn.execute("DELETE FROM items WHERE id = ?", (item_id,))
        self.conn.commit()
        return cur.rowcount > 0

    def restore_item(self, item: Item) -> None:
        """Put an item back exactly as it was, for undo."""
        self.conn.execute(
            "INSERT OR REPLACE INTO items "
            "(id, title, state, kind, due, repeat, tags, minutes, all_day, created_at, done_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                item.id,
                item.title,
                item.state,
                item.kind,
                item.due.replace(microsecond=0).isoformat() if item.due else None,
                item.repeat,
                ",".join(item.tags),
                item.minutes,
                1 if item.all_day else 0,
                item.created_at.replace(microsecond=0).isoformat() if item.created_at else None,
                item.done_at.replace(microsecond=0).isoformat() if item.done_at else None,
            ),
        )
        self.conn.commit()

    def item_count(self) -> int:
        row = self.conn.execute("SELECT COUNT(*) AS n FROM items").fetchone()
        return int(row["n"]) if row else 0

    def all_events(self) -> list[Event]:
        rows = self.conn.execute(
            "SELECT id, title, start_local, duration_min FROM events ORDER BY start_local"
        ).fetchall()
        return [
            Event(
                id=row["id"],
                title=row["title"],
                start=datetime.fromisoformat(row["start_local"]),
                duration_min=row["duration_min"],
            )
            for row in rows
        ]

    # moves ----------------------------------------------------------------
    def add_move(
        self,
        *,
        item_id: str | None,
        kind: str,
        title: str,
        minutes: int,
        at: datetime | None = None,
    ) -> int:
        at = at or datetime.now()
        cur = self.conn.execute(
            "INSERT INTO moves (item_id, day, kind, title, minutes, at) VALUES (?, ?, ?, ?, ?, ?)",
            (
                item_id,
                at.date().isoformat(),
                kind,
                title,
                max(0, minutes),
                at.isoformat(timespec="seconds"),
            ),
        )
        self.conn.commit()
        return int(cur.lastrowid or 0)

    def _move_from_row(self, row: sqlite3.Row) -> Move:
        return Move(
            id=row["id"],
            item_id=row["item_id"],
            day=row["day"],
            kind=row["kind"],
            title=row["title"],
            minutes=row["minutes"],
            at=datetime.fromisoformat(row["at"]),
        )

    def moves_since(self, start: date) -> list[Move]:
        rows = self.conn.execute(
            "SELECT * FROM moves WHERE day >= ? ORDER BY at", (start.isoformat(),)
        ).fetchall()
        return [self._move_from_row(row) for row in rows]

    def moves_for_day(self, day: date) -> list[Move]:
        rows = self.conn.execute(
            "SELECT * FROM moves WHERE day = ? ORDER BY at", (day.isoformat(),)
        ).fetchall()
        return [self._move_from_row(row) for row in rows]

    def delete_move(self, move_id: int) -> None:
        self.conn.execute("DELETE FROM moves WHERE id = ?", (move_id,))
        self.conn.commit()

    def close(self) -> None:
        try:
            self.conn.close()
        except Exception:  # noqa: BLE001, S110  # pragma: no cover - defensive
            pass
