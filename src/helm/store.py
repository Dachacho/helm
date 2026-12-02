from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import date, datetime, time, timedelta
from pathlib import Path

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
"""


class Store:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path)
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

    def close(self) -> None:
        try:
            self.conn.close()
        except Exception:  # noqa: BLE001, S110  # pragma: no cover - defensive
            pass
