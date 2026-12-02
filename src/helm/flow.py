from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from datetime import date, datetime
from datetime import time as dtime
from pathlib import Path

from .config import Config
from .state import Action, Event, Momentum, Source, State
from .store import Store

TASK_RE = re.compile(r"^\s*-\s*\[( |x|X)\]\s*(.+?)\s*$")
PROGRESS_RE = re.compile(r"^\|\s*\[( |x|X)\]\s*\|\s*([0-9.]+)\s*\|\s*([^|]+?)\s*\|")

WMO = {
    0: "clear",
    1: "mostly clear",
    2: "partly cloudy",
    3: "overcast",
    45: "fog",
    48: "fog",
    51: "drizzle",
    53: "drizzle",
    55: "drizzle",
    61: "rain",
    63: "rain",
    65: "rain",
    71: "snow",
    73: "snow",
    75: "snow",
    80: "showers",
    81: "showers",
    82: "showers",
    95: "storm",
    96: "storm",
    99: "storm",
}

JOB_TITLE = "Check jobs — LinkedIn, jobs.ge"
JOB_REASON = "daily nudge · not done today"


@dataclass(frozen=True)
class Task:
    line: int
    title: str
    done: bool


@dataclass(frozen=True)
class Progress:
    done: int
    total: int
    next_id: str | None
    next_title: str | None
    mtime: datetime | None


@dataclass(frozen=True)
class InboxStats:
    count: int
    oldest_days: int
    newest_age_seconds: int | None
    oldest_age_seconds: int | None = None


@dataclass
class Candidate:
    action: Action
    score: int


# ---------------------------------------------------------------------------
# sources
# ---------------------------------------------------------------------------


def parse_tasks(path: Path) -> list[Task]:
    if not path.exists():
        return []
    tasks: list[Task] = []
    for index, line in enumerate(path.read_text(encoding="utf-8").splitlines()):
        match = TASK_RE.match(line)
        if match:
            title = match.group(2).strip()
            if title:
                tasks.append(Task(index, title, match.group(1).lower() == "x"))
    return tasks


def complete_task(path: Path, title: str, line: int | None = None) -> bool:
    """Mark one task done in the source file. Line wins, title is the fallback."""
    if not path.exists():
        return False
    lines = path.read_text(encoding="utf-8").splitlines()
    candidates = range(len(lines))
    if line is not None and 0 <= line < len(lines):
        candidates = [line, *[i for i in range(len(lines)) if i != line]]
    for index in candidates:
        match = TASK_RE.match(lines[index])
        if match and match.group(1) == " " and match.group(2).strip() == title.strip():
            lines[index] = re.sub(r"\[ \]", "[x]", lines[index], count=1)
            path.write_text("\n".join(lines) + "\n", encoding="utf-8")
            return True
    return False


def uncomplete_task(path: Path, title: str, line: int | None = None) -> bool:
    """Put one completed task back in the queue."""
    if not path.exists():
        return False
    lines = path.read_text(encoding="utf-8").splitlines()
    candidates = range(len(lines))
    if line is not None and 0 <= line < len(lines):
        candidates = [line, *[i for i in range(len(lines)) if i != line]]
    for index in candidates:
        match = TASK_RE.match(lines[index])
        if match and match.group(1).lower() == "x" and match.group(2).strip() == title.strip():
            lines[index] = re.sub(r"\[[xX]\]", "[ ]", lines[index], count=1)
            path.write_text("\n".join(lines) + "\n", encoding="utf-8")
            return True
    return False


def add_task(path: Path, title: str) -> None:
    title = title.strip()
    if not title:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    prefix = ""
    if path.exists():
        existing = path.read_text(encoding="utf-8")
        if existing and not existing.endswith("\n"):
            prefix = "\n"
    with path.open("a", encoding="utf-8") as handle:
        handle.write(f"{prefix}- [ ] {title}\n")


def add_note(path: Path, text: str, now: datetime | None = None) -> Path:
    now = now or datetime.now()
    path.mkdir(parents=True, exist_ok=True)
    filename = path / f"{now:%Y-%m-%d-%H%M%S}.md"
    filename.write_text(text.rstrip() + "\n", encoding="utf-8")
    return filename


def complete_lesson(path: Path, lesson_id: str) -> bool:
    """Tick a lesson row in PROGRESS.md, matching the lesson number column."""
    if not path.exists():
        return False
    lines = path.read_text(encoding="utf-8").splitlines()
    for index, line in enumerate(lines):
        match = PROGRESS_RE.match(line)
        if match and match.group(1) == " " and match.group(2).strip() == lesson_id:
            lines[index] = line.replace("[ ]", "[x]", 1)
            path.write_text("\n".join(lines) + "\n", encoding="utf-8")
            return True
    return False


def uncomplete_lesson(path: Path, lesson_id: str) -> bool:
    """Put one completed lesson back in the queue."""
    if not path.exists():
        return False
    lines = path.read_text(encoding="utf-8").splitlines()
    for index, line in enumerate(lines):
        match = PROGRESS_RE.match(line)
        if match and match.group(1).lower() == "x" and match.group(2).strip() == lesson_id:
            lines[index] = re.sub(r"\[[xX]\]", "[ ]", line, count=1)
            path.write_text("\n".join(lines) + "\n", encoding="utf-8")
            return True
    return False


def parse_progress(path: Path) -> Progress:
    if not path.exists():
        return Progress(0, 0, None, None, None)

    done = 0
    total = 0
    next_id: str | None = None
    next_title: str | None = None
    for line in path.read_text(encoding="utf-8").splitlines():
        match = PROGRESS_RE.match(line)
        if not match:
            continue
        total += 1
        if match.group(1).lower() == "x":
            done += 1
        elif next_id is None:
            next_id = match.group(2).strip()
            next_title = match.group(3).strip()

    return Progress(
        done=done,
        total=total,
        next_id=next_id,
        next_title=next_title,
        mtime=datetime.fromtimestamp(path.stat().st_mtime),
    )


def inbox_stats(path: Path) -> InboxStats:
    if not path.exists():
        return InboxStats(0, 0, None)
    files = [
        item
        for item in path.rglob("*")
        if item.is_file() and not any(part.startswith(".") for part in item.relative_to(path).parts)
    ]
    if not files:
        return InboxStats(0, 0, None)
    now = datetime.now()
    ages = [(now - datetime.fromtimestamp(item.stat().st_mtime)).total_seconds() for item in files]
    return InboxStats(
        count=len(files),
        oldest_days=int(max(ages) // 86_400),
        newest_age_seconds=int(min(ages)),
        oldest_age_seconds=int(max(ages)),
    )


def git_commits(path: Path, days: int = 7) -> int | None:
    """Commits in the window, or None when this is not a readable git repo."""
    try:
        result = subprocess.run(
            ["git", "-C", str(path), "log", f"--since={days}.days", "--oneline"],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
    except Exception:  # noqa: BLE001
        return None
    if result.returncode != 0:
        return None
    return len([line for line in result.stdout.splitlines() if line.strip()])


def fetch_weather(cfg: Config) -> tuple[str, str]:
    """Fetch current conditions. Never raises; returns a usable failure string."""
    import httpx

    params = {
        "latitude": cfg.latitude,
        "longitude": cfg.longitude,
        "current": "temperature_2m,weather_code",
        "hourly": "precipitation_probability",
        "forecast_days": 1,
        "timezone": "auto",
    }
    try:
        response = httpx.get("https://api.open-meteo.com/v1/forecast", params=params, timeout=5)
        response.raise_for_status()
        data = response.json()
        current = data["current"]
        temperature = round(float(current["temperature_2m"]))
        condition = WMO.get(int(current["weather_code"]), "cloudy")

        detail = "no rain today"
        hourly = data.get("hourly", {})
        times = hourly.get("time", [])
        probabilities = hourly.get("precipitation_probability", [])
        now_iso = datetime.now().strftime("%Y-%m-%dT%H:%M")
        for moment, probability in zip(times, probabilities):
            if moment >= now_iso and probability is not None and probability >= 50:
                detail = f"rain {moment[11:16]}"
                break

        return f"{temperature}° {condition}", detail
    except Exception:  # noqa: BLE001
        return "—", "weather unavailable"


# ---------------------------------------------------------------------------
# synthesis
# ---------------------------------------------------------------------------


def free_window(
    events: list[Event], now: datetime
) -> tuple[Event | None, Event | None, int | None]:
    """Return (event happening now, next event, free minutes before it)."""
    current = next((event for event in events if event.ongoing(now)), None)
    upcoming = sorted((event for event in events if event.start > now), key=lambda e: e.start)
    nxt = upcoming[0] if upcoming else None
    if nxt is None:
        return current, None, None
    anchor = max(now, current.end) if current else now
    return current, nxt, max(0, int((nxt.start - anchor).total_seconds() // 60))


def until_next(events: list[Event], now: datetime) -> str:
    """A compact line about the shape of the rest of the day."""
    current, nxt, free = free_window(events, now)
    if current and nxt:
        return f"{current.title} until {current.end:%H:%M} · then {_span(free or 0)} free"
    if current:
        return f"{current.title} until {current.end:%H:%M}"
    if nxt and free is not None:
        return f"open until {nxt.start:%H:%M} · {_span(free)} free"
    return "open day"


def _span(minutes: int) -> str:
    hours, mins = divmod(max(0, minutes), 60)
    return f"{hours}h{mins:02d}" if hours else f"{mins}m"


def parse_clock(value: str) -> dtime | None:
    try:
        hour, minute = (int(part) for part in value.split(":", 1))
        return dtime(hour=hour, minute=minute)
    except (ValueError, TypeError):
        return None


def free_blocks(
    events: list[Event], now: datetime, day_end: datetime, minimum: int = 15
) -> list[tuple[datetime, datetime]]:
    """Open windows from now until the day ends, events removed."""
    cursor = now
    blocks: list[tuple[datetime, datetime]] = []
    for event in sorted(events, key=lambda item: item.start):
        if event.end <= now:
            continue
        if event.start > day_end:
            break
        start = max(event.start, now)
        if start > cursor:
            minutes = int((start - cursor).total_seconds() // 60)
            if minutes >= minimum:
                blocks.append((cursor, start))
        cursor = max(cursor, event.end)
    if day_end > cursor:
        minutes = int((day_end - cursor).total_seconds() // 60)
        if minutes >= minimum:
            blocks.append((cursor, day_end))
    return blocks


def rank(candidates: list[Candidate]) -> list[Action]:
    """Deterministic: score descending, then action id for a stable tie-break."""
    return [item.action for item in sorted(candidates, key=lambda c: (-c.score, c.action.id))]


def build_state(cfg: Config, store: Store, now: datetime | None = None) -> State:
    now = now or datetime.now()
    today: date = now.date()
    sources: dict[str, Source] = {}
    failures: list[str] = []

    try:
        events = store.events_for_day(today)
        sources["agenda"] = Source("agenda", age_seconds=0)
        try:
            store.record_open(today)
        except Exception:  # noqa: BLE001, S110 - an unrecorded open must not break the screen
            pass
    except Exception as exc:  # noqa: BLE001  # pragma: no cover - defensive
        events = []
        failures.append("agenda")
        sources["agenda"] = Source("agenda", ok=False, error=str(exc))

    try:
        tasks = parse_tasks(cfg.tasks_path)
        age = _age_seconds(cfg.tasks_path)
        sources["tasks"] = Source("tasks", age_seconds=age)
    except Exception as exc:  # noqa: BLE001  # pragma: no cover - defensive
        tasks = []
        failures.append("tasks")
        sources["tasks"] = Source("tasks", ok=False, error=str(exc))

    try:
        progress = parse_progress(cfg.progress_path)
        progress_age = _age_seconds(cfg.progress_path)
        sources["learning"] = Source("learning", age_seconds=progress_age)
    except Exception as exc:  # noqa: BLE001  # pragma: no cover - defensive
        progress = Progress(0, 0, None, None, None)
        failures.append("learning")
        sources["learning"] = Source("learning", ok=False, error=str(exc))

    try:
        inbox = inbox_stats(cfg.inbox_path)
        sources["inbox"] = Source("inbox", age_seconds=inbox.oldest_age_seconds)
    except Exception as exc:  # noqa: BLE001  # pragma: no cover - defensive
        inbox = InboxStats(0, 0, None)
        sources["inbox"] = Source("inbox", ok=False, error=str(exc))

    try:
        raw_commits = git_commits(cfg.tasks_path.parent)
        commits = raw_commits or 0
        sources["commits"] = Source(
            "commits",
            ok=raw_commits is not None,
            age_seconds=0 if raw_commits is not None else None,
            error=None if raw_commits is not None else "not a git repo",
        )
    except Exception as exc:  # noqa: BLE001  # pragma: no cover - defensive
        commits = 0
        sources["commits"] = Source("commits", ok=False, error=str(exc))

    current, nxt, free = free_window(events, now)
    end_clock = parse_clock(cfg.day_end) or dtime(23, 59)
    blocks = free_blocks(events, now, datetime.combine(today, end_clock))

    try:
        job_done = store.is_done(today, "job")
    except Exception:  # noqa: BLE001  # pragma: no cover - defensive
        job_done = False

    candidates: list[Candidate] = []
    if not job_done:
        candidates.append(Candidate(Action("job", JOB_TITLE, JOB_REASON, "job", 15), 60))

    open_index = 0
    for task in tasks:
        if task.done:
            continue
        score = 50 - min(open_index, 5) * 5
        candidates.append(
            Candidate(
                Action(
                    f"task:{task.line}",
                    task.title,
                    "next in line",
                    "task",
                    line=task.line,
                ),
                score,
            )
        )
        open_index += 1

    if progress.next_id and progress.next_title:
        reason = "next TinyGPT lesson"
        score = 40
        if free is not None and free >= 40:
            score += 20
            reason = f"{reason} · fits before {nxt.start:%H:%M}" if nxt else reason
        candidates.append(
            Candidate(
                Action(
                    f"lesson:{progress.next_id}",
                    f"Lesson {progress.next_id} — {progress.next_title}",
                    reason,
                    "lesson",
                    40,
                ),
                score,
            )
        )

    ordered = rank(candidates)
    do_now = ordered[0] if ordered else None
    then = ordered[1:3]

    rotting: list[str] = []
    learning_idle: int | None = None
    if progress.mtime:
        learning_idle = max(0, (now - progress.mtime).days)
        if learning_idle >= 3:
            rotting.append(f"tinygpt idle {learning_idle}d")
    if inbox.oldest_days >= 7:
        noun = "item" if inbox.count == 1 else "items"
        rotting.append(f"{inbox.count} inbox {noun} > 7 days")
    open_tasks = sum(1 for task in tasks if not task.done)
    if open_tasks >= 8:
        rotting.append(f"{open_tasks} open tasks")

    momentum = Momentum(
        lessons_done=progress.done,
        lessons_total=progress.total,
        commits_week=commits,
        tasks_done=sum(1 for task in tasks if task.done),
        days_active=store.days_active(),
    )

    weather = store.cache_get("weather.current") or "—"
    weather_detail = store.cache_get("weather.detail") or "run helm weather"
    weather_age = store.cache_age_seconds("weather.current")
    sources["weather"] = Source(
        "weather",
        ok=weather not in {"—", "weather unavailable"},
        age_seconds=weather_age,
        error=None if weather != "weather unavailable" else "weather unavailable",
    )

    return State(
        now=now,
        events=events,
        do_now=do_now,
        then=then,
        rotting=rotting[:3],
        momentum=momentum,
        weather=weather,
        weather_detail=weather_detail,
        age="fresh"
        if not failures and all(source.ok for source in sources.values())
        else "partial",
        sources=sources,
        free_minutes=free,
        current_event=current,
        next_event=nxt,
        open_tasks=open_tasks,
        inbox_count=inbox.count,
        inbox_oldest_days=inbox.oldest_days,
        learning_idle_days=learning_idle,
        free_blocks=blocks,
    )


def _age_seconds(path: Path) -> int | None:
    try:
        return max(0, int(datetime.now().timestamp() - path.stat().st_mtime))
    except OSError:
        return None
