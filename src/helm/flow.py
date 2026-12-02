from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path

import httpx

from .config import Config
from .state import Action, Event, Momentum, State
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


@dataclass
class Candidate:
    action: Action
    score: int


@dataclass
class Progress:
    done: int
    total: int
    next_id: str | None
    next_title: str | None
    mtime: datetime | None


def parse_tasks(path: Path) -> list[tuple[int, str, bool]]:
    if not path.exists():
        return []
    tasks: list[tuple[int, str, bool]] = []
    for index, line in enumerate(path.read_text(encoding="utf-8").splitlines()):
        match = TASK_RE.match(line)
        if match:
            tasks.append((index, match.group(2), match.group(1).lower() == "x"))
    return tasks


def complete_task(path: Path, title: str) -> bool:
    if not path.exists():
        return False
    lines = path.read_text(encoding="utf-8").splitlines()
    for index, line in enumerate(lines):
        match = TASK_RE.match(line)
        if match and match.group(1) == " " and match.group(2) == title:
            lines[index] = re.sub(r"\[ \]", "[x]", line, count=1)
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


def inbox_stats(path: Path) -> tuple[int, int]:
    if not path.exists():
        return 0, 0
    files = [item for item in path.rglob("*") if item.is_file() and not item.name.startswith(".")]
    if not files:
        return 0, 0
    now = datetime.now()
    oldest = max((now - datetime.fromtimestamp(item.stat().st_mtime)).days for item in files)
    return len(files), oldest


def git_commits(path: Path, days: int = 7) -> int:
    try:
        result = subprocess.run(
            ["git", "-C", str(path), "log", f"--since={days}.days", "--oneline"],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
    except Exception:
        return 0
    return len([line for line in result.stdout.splitlines() if line.strip()])


def fetch_weather(cfg: Config) -> tuple[str, str]:
    params = {
        "latitude": cfg.latitude,
        "longitude": cfg.longitude,
        "current": "temperature_2m,weather_code",
        "hourly": "precipitation_probability",
        "forecast_days": 1,
        "timezone": "auto",
    }
    try:
        response = httpx.get(
            "https://api.open-meteo.com/v1/forecast", params=params, timeout=5
        )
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
    except Exception:
        return "—", "weather unavailable"


def until_next(events: list[Event], now: datetime) -> str:
    upcoming = [event for event in events if event.start > now]
    if not upcoming:
        return "open day"
    nxt = min(upcoming, key=lambda event: event.start)
    minutes = max(0, int((nxt.start - now).total_seconds() // 60))
    hours, mins = divmod(minutes, 60)
    span = f"{hours}h{mins:02d}" if hours else f"{mins}m"
    return f"open until {nxt.start:%H:%M} · {span}"


def build_state(cfg: Config, store: Store, now: datetime | None = None) -> State:
    now = now or datetime.now()
    today: date = now.date()

    events = store.events_for_day(today)
    tasks = parse_tasks(cfg.tasks_path)
    progress = parse_progress(cfg.progress_path)
    inbox_count, inbox_oldest = inbox_stats(cfg.inbox_path)
    commits = git_commits(cfg.tasks_path.parent)
    store.record_open(today)

    candidates: list[Candidate] = []

    if not store.is_done(today, "job"):
        candidates.append(
            Candidate(
                Action(
                    "job",
                    "Check jobs — LinkedIn, jobs.ge",
                    "you apply daily · not done today",
                    "job",
                    15,
                ),
                60,
            )
        )

    for index, (line_no, title, done) in enumerate(tasks):
        if done:
            continue
        score = 50 - min(index, 5) * 5
        candidates.append(
            Candidate(Action(f"task:{line_no}", title, "task · next in line", "task"), score)
        )

    if progress.next_id and progress.next_title:
        candidates.append(
            Candidate(
                Action(
                    "lesson",
                    f"Lesson {progress.next_id} — {progress.next_title}",
                    "next TinyGPT lesson",
                    "lesson",
                    40,
                ),
                40,
            )
        )

    ordered = sorted(candidates, key=lambda candidate: (-candidate.score, candidate.action.id))
    do_now = ordered[0].action if ordered else None
    then = [candidate.action for candidate in ordered[1:3]]

    rotting: list[str] = []
    if progress.mtime and (now - progress.mtime).days >= 3:
        rotting.append(f"tinygpt idle {(now - progress.mtime).days}d")
    if inbox_oldest >= 7:
        noun = "item" if inbox_count == 1 else "items"
        rotting.append(f"{inbox_count} inbox {noun} > 7 days")
    open_tasks = sum(1 for _, _, done in tasks if not done)
    if open_tasks >= 8:
        rotting.append(f"{open_tasks} open tasks")

    tasks_done = sum(1 for _, _, done in tasks if done)
    momentum = Momentum(
        lessons_done=progress.done,
        lessons_total=progress.total,
        commits_week=commits,
        tasks_done=tasks_done,
        days_active=store.days_active(),
    )

    weather = store.cache_get("weather.current") or "—"
    weather_detail = store.cache_get("weather.detail") or "run `helm weather`"
    weather_detail = f"{weather_detail} · {until_next(events, now)}"

    return State(
        now=now,
        events=events,
        do_now=do_now,
        then=then,
        rotting=rotting[:3],
        momentum=momentum,
        weather=weather,
        weather_detail=weather_detail,
        age="fresh",
    )
