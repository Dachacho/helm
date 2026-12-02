"""The org-mode-shaped data model, with no org syntax."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


@dataclass(frozen=True)
class Item:
    id: str
    title: str
    state: str = "TODO"  # TODO | NEXT | WAIT | SOMEDAY | DONE
    kind: str = "task"  # task | event | apply
    due: datetime | None = None
    repeat: str | None = None  # daily | weekly | monthly | mon,wed
    tags: tuple[str, ...] = ()
    minutes: int | None = None
    all_day: bool = False
    created_at: datetime | None = None
    done_at: datetime | None = None


@dataclass(frozen=True)
class Move:
    id: int
    item_id: str | None
    day: str
    kind: str
    title: str
    minutes: int
    at: datetime


@dataclass(frozen=True)
class Parsed:
    title: str
    due: datetime | None
    all_day: bool
    repeat: str | None
    tags: tuple[str, ...]
    minutes: int | None = None


@dataclass(frozen=True)
class Focus:
    key: str
    title: str
    reason: str
    kind: str  # task | apply | lesson | prep
    minutes: int
    item_id: str | None = None
    lesson_id: str | None = None
    source_title: str | None = None
    score: int = 0


@dataclass(frozen=True)
class Row:
    item_id: str
    title: str
    state: str
    kind: str
    due: datetime | None
    all_day: bool
    repeat: str | None
    tags: tuple[str, ...]
    when: str
    meta: str
    section: str  # agenda | open
    overdue: bool = False
    minutes: int | None = None


@dataclass(frozen=True)
class DayCell:
    label: str
    iso: str
    active: bool
    moves: int


@dataclass(frozen=True)
class ReceiptDay:
    label: str
    iso: str
    moves: int
    minutes: int

    @property
    def active(self) -> bool:
        return self.moves > 0


@dataclass(frozen=True)
class Receipt:
    days: tuple[ReceiptDay, ...] = ()
    moves: int = 0
    minutes: int = 0
    today_moves: int = 0
    today_minutes: int = 0
    best: ReceiptDay | None = None

    @property
    def average_minutes(self) -> int:
        return round(self.minutes / len(self.days)) if self.days else 0


@dataclass(frozen=True)
class Tracker:
    days: tuple[DayCell, ...] = ()
    done_today: int = 0
    minutes_today: int = 0
    week_moves: int = 0


@dataclass(frozen=True)
class EditState:
    item_id: str | None
    buffer: str
    cursor: int
    section: str = "open"


@dataclass(frozen=True)
class TimerState:
    title: str
    total: int  # seconds
    remaining: int  # seconds
    kind: str
    item_id: str | None = None
    lesson_id: str | None = None
    running: bool = True
    done: bool = False


@dataclass(frozen=True)
class View:
    now: datetime
    focus: Focus | None = None
    focus_candidates: tuple[Focus, ...] = ()
    agenda: tuple[Row, ...] = ()
    open_rows: tuple[Row, ...] = ()
    next_row: Row | None = None
    tracker: Tracker = field(default_factory=Tracker)
    receipt: Receipt = field(default_factory=Receipt)
    log: tuple[Move, ...] = ()
    weather: str = "—"
    weather_detail: str = ""
    weather_age: int | None = None

    @property
    def rows(self) -> tuple[Row, ...]:
        return (*self.agenda, *self.open_rows)
