from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta


@dataclass(frozen=True)
class Event:
    id: str
    title: str
    start: datetime
    duration_min: int = 30

    @property
    def end(self) -> datetime:
        return self.start + timedelta(minutes=self.duration_min)

    def ongoing(self, now: datetime) -> bool:
        return self.start <= now < self.end


@dataclass(frozen=True)
class Action:
    id: str
    title: str
    reason: str
    kind: str  # job | task | lesson | project
    minutes: int | None = None
    project: str | None = None
    line: int | None = None  # for task actions: line index in tasks.md


@dataclass(frozen=True)
class Momentum:
    lessons_done: int
    lessons_total: int
    commits_week: int
    tasks_done: int
    days_active: int


@dataclass(frozen=True)
class Source:
    """One input to the cockpit, with its real age. Never fake freshness."""

    name: str
    ok: bool = True
    age_seconds: int | None = None
    error: str | None = None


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
    sources: dict[str, Source] = field(default_factory=dict)
    free_minutes: int | None = None
    current_event: Event | None = None
    next_event: Event | None = None
    open_tasks: int = 0
    inbox_count: int = 0
    inbox_oldest_days: int = 0
    learning_idle_days: int | None = None
    free_blocks: list[tuple[datetime, datetime]] = field(default_factory=list)

    @property
    def queue(self) -> list[Action]:
        """Everything actionable, in order: now then next."""
        items = [self.do_now] if self.do_now else []
        return [*items, *self.then]


def fake_state() -> State:
    """A rich, realistic State used by `helm --demo`, previews, and tests."""
    now = datetime(2026, 12, 2, 10, 4, 0)
    events = [
        Event("e1", "Standup", now.replace(hour=9, minute=0), 30),
        Event("e2", "Dentist", now.replace(hour=14, minute=0), 60),
        Event("e3", "Deep work block", now.replace(hour=19, minute=0), 90),
    ]
    return State(
        now=now,
        events=events,
        do_now=Action(
            "job",
            "Check jobs — LinkedIn, jobs.ge",
            "you apply daily · not done today",
            "job",
            15,
        ),
        then=[
            Action(
                "lesson",
                "Lesson 0.2 — matmul & broadcasting",
                "next TinyGPT lesson",
                "lesson",
                40,
            ),
            Action("task:2", "Wire the weather pane", "task · next in line", "task", line=2),
            Action("task:3", "Write the README demo", "task · next in line", "task", line=3),
        ],
        rotting=["tinygpt idle 4d", "1 inbox item > 7 days"],
        momentum=Momentum(
            lessons_done=8,
            lessons_total=32,
            commits_week=14,
            tasks_done=6,
            days_active=12,
        ),
        weather="3° overcast",
        weather_detail="no rain today",
        age="fresh",
        sources={
            "agenda": Source("agenda", age_seconds=0),
            "tasks": Source("tasks", age_seconds=120),
            "learning": Source("learning", age_seconds=3600),
            "inbox": Source("inbox", age_seconds=86_400),
            "commits": Source("commits", age_seconds=0),
            "weather": Source("weather", age_seconds=180),
        },
        free_minutes=236,
        current_event=events[0] if events[0].ongoing(now) else None,
        next_event=events[1],
        open_tasks=3,
        inbox_count=1,
        inbox_oldest_days=9,
        learning_idle_days=4,
        free_blocks=[
            (now.replace(hour=10, minute=4), now.replace(hour=14, minute=0)),
            (now.replace(hour=15, minute=0), now.replace(hour=19, minute=0)),
            (now.replace(hour=20, minute=30), now.replace(hour=22, minute=0)),
        ],
    )
