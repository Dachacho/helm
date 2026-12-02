from __future__ import annotations

from datetime import datetime
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Event:
    title: str
    start: datetime
    duration_min: int = 30


@dataclass(frozen=True)
class Action:
    title: str
    reason: str
    minutes: int | None = None


@dataclass(frozen=True)
class Momentum:
    lessons_done: int
    lessons_total: int
    commits_week: int
    tasks_done: int
    days_active: int


@dataclass
class State:
    now: datetime
    events: list[Event] = field(default_factory=list)
    do_now: Action | None = None
    then: list[Action] = field(default_factory=list)
    rotting: list[str] = field(default_factory=list)
    momentum: Momentum = field(default_factory=lambda: Momentum(0, 0, 0, 0, 0))
    weather: str = "—"
    weather_detail: str = ""
    age: str = "fresh"


def fake_state() -> State:
    """Fake data for the first screen. Replaced by real adapters."""
    now = datetime.now().replace(hour=10, minute=4, second=0, microsecond=0)
    return State(
        now=now,
        events=[
            Event("Standup", now.replace(hour=9, minute=0), 30),
            Event("Dentist", now.replace(hour=14, minute=0), 60),
        ],
        do_now=Action(
            "Check jobs — LinkedIn, jobs.ge",
            "15 min · you apply daily · not done today",
            15,
        ),
        then=[
            Action("Lesson 3.3 — scaled dot-product attention", "next TinyGPT lesson", 40),
            Action("Wire the weather pane", "helm · next action"),
        ],
        rotting=["tinygpt idle 4d", "3 inbox items > 9 days"],
        momentum=Momentum(
            lessons_done=8,
            lessons_total=32,
            commits_week=14,
            tasks_done=6,
            days_active=12,
        ),
        weather="12° clear",
        weather_detail="rain 16:00 · open until 14:00 · 2h",
    )
