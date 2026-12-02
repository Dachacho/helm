"""A rich, fixed view for `helm --demo`, previews and design work.

It is built through the real `Agenda` against an in-memory database, so the
demo exercises the same code path as a live day.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

from ..config import Config
from ..store import Store
from .model import View
from .service import Agenda

DEMO_NOW = datetime(2026, 12, 3, 9, 41)


def demo_view(now: datetime | None = None) -> View:
    now = now or DEMO_NOW
    cfg = Config(
        tasks_path=Path("/nonexistent/tasks.md"),
        progress_path=Path("/nonexistent/PROGRESS.md"),
        inbox_path=Path("/nonexistent/inbox"),
        db_path=Path(":memory:"),
    )
    store = Store(Path(":memory:"))
    agenda = Agenda(store, cfg)
    seeds = [
        ("Standup", "event", now.replace(hour=10, minute=0), None, 30),
        ("Read CSAPP chapter 3", "task", now.replace(hour=11, minute=0), None, 45),
        ("Dentist #health", "event", now.replace(hour=14, minute=0), None, 60),
        ("Ship helm v0.3", "task", now.replace(hour=16, minute=0), None, 90),
        ("Coffee with Nika", "event", (now + timedelta(days=1)).replace(hour=10, minute=0), None, 60),
        ("Draft the README", "task", (now + timedelta(days=1)).replace(hour=15, minute=0), None, 45),
        ("Review the parser tests", "task", (now + timedelta(days=3)).replace(hour=9, minute=0), None, 30),
        ("Renew passport", "task", (now + timedelta(days=9)).replace(hour=0, minute=0), None, None),
        ("Book a dentist follow-up", "task", (now + timedelta(days=14)).replace(hour=0, minute=0), None, None),
    ]
    open_items = [
        ("Read Deep Learning ch. 5", "SOMEDAY"),
        ("Inbox zero", "WAIT"),
        ("Learn vim macros", "SOMEDAY"),
    ]
    for title, state in open_items:
        store.add_item(title, state=state)
    for index, (title, kind, due, repeat, minutes) in enumerate(seeds):
        item_id = store.add_item(
            title.split(" #")[0],
            kind=kind,
            due=due,
            repeat=repeat,
            tags="job" if "#job" in title else ("health" if "#health" in title else ""),
            minutes=minutes,
            all_day=due.hour == 0 and due.minute == 0,
        )
        if kind == "event" and index == 1:
            # A finished event never shows on the agenda; keep the demo upcoming.
            store.update_item(item_id, state="TODO")
    for title, minutes in [
        ("Read CSAPP chapter 3", 45),
        ("Apply to one job", 20),
        ("Wire the weather pane", 35),
    ]:
        store.add_move(item_id=None, kind="task", title=title, minutes=minutes, at=now)
    for offset, minutes in [(1, 160), (2, 50), (3, 90), (4, 0), (5, 25), (6, 110)]:
        day = now - timedelta(days=offset)
        for chunk in range(0, minutes, 30):
            store.add_move(
                item_id=None,
                kind="task",
                title="demo",
                minutes=min(30, minutes - chunk),
                at=day.replace(hour=10, minute=0) + timedelta(minutes=chunk),
            )
    return agenda.view(now=now, weather="7° clear", weather_detail="no rain today")
