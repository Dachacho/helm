from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path


@dataclass
class Config:
    latitude: float = 41.7151
    longitude: float = 44.8271
    weather_label: str = "Tbilisi"
    day_start: str = "09:00"
    day_end: str = "23:00"
    refresh_seconds: int = 300
    tasks_path: Path = Path("tasks.md")
    progress_path: Path = Path("PROGRESS.md")
    inbox_path: Path = Path("inbox")
    db_path: Path = Path.home() / ".local" / "share" / "helm" / "helm.db"


def load_config(path: Path | None = None) -> Config:
    path = path or Path.home() / ".config" / "helm" / "config.toml"
    cfg = Config()
    if not path.exists():
        return cfg

    data = tomllib.loads(path.read_text(encoding="utf-8"))
    weather = data.get("weather", {})
    cfg.latitude = weather.get("latitude", cfg.latitude)
    cfg.longitude = weather.get("longitude", cfg.longitude)
    cfg.weather_label = weather.get("label", cfg.weather_label)

    day = data.get("day", {})
    cfg.day_start = day.get("start", cfg.day_start)
    cfg.day_end = day.get("end", cfg.day_end)

    paths = data.get("paths", {})
    cfg.tasks_path = Path(paths.get("tasks", cfg.tasks_path)).expanduser()
    cfg.progress_path = Path(paths.get("progress", cfg.progress_path)).expanduser()
    cfg.inbox_path = Path(paths.get("inbox", cfg.inbox_path)).expanduser()
    cfg.db_path = Path(paths.get("db", cfg.db_path)).expanduser()

    cfg.refresh_seconds = data.get("refresh", {}).get("seconds", cfg.refresh_seconds)
    return cfg
