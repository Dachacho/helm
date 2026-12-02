from __future__ import annotations

from datetime import datetime, timedelta
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Event:
    id: str
    title: str
    start: datetime
    duration_min: int = 30


@dataclass(frozen=True)
class Action:
    id: str
    title: str
    reason: str
    kind: str  # job | task | lesson | project
    minutes: int | None = None
    project: str | None = None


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
    """Used by tests and `--demo`. Real data comes from `flow.build_state`."""
    now = datetime.now().replace(hour=10, minute=4, second=0, microsecond=0)
    return State(
        now=now,
        events=[
            Event("e1", "Standup", now.replace(hour=9, minute=0), 30),
            Event("e2", "Dentist", now.replace(hour=14, minute=0), 60),
        ],
        do_now=Action(
            "job",
            "Check jobs — LinkedIn, jobs.ge",
            "you apply daily · not done today",
            "job",
            15,
        ),
        then=[
            Action("l1", "Lesson 3.3 — scaled dot-product attention", "next TinyGPT lesson", "lesson", 40),
            Action("t1", "Wire the weather pane", "task · next in line", "task"),
        ],
        rotting=["tinygpt idle 4d", "3 inbox items > 7 days"],
        momentum=Momentum(
            lessons_done=8,
            lessons_total=32,
            commits_week=14,
            tasks_done=6,
            days_active=12,
        ),
        weather="12° clear",
        weather_detail="open until 14:00 · 2h",
    )
