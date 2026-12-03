"""Where the note lives, and the v0.3 knobs that have not been deleted yet.

v0.4 has exactly one path that matters: the note. It comes from ``HELM_NOTE``
when set (tests and second notes), then ``~/.config/helm/config.toml``
``[paths] note``, then ``~/helm.md``. A missing or unreadable config is not an
error: it means defaults, and the app still opens.

The old v0.3 fields (weather, day window, tasks/inbox/db) are kept only so the
remaining v0.3 modules still import while qa removes them. Nothing in the v0.4
path reads them.
"""

from __future__ import annotations

import os
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

CONFIG_PATH = Path.home() / ".config" / "helm" / "config.toml"


@dataclass
class Config:
    """The resolved config. ``note_path`` is the only v0.4 field."""

    # v0.4
    note_path: Path = Path.home() / "helm.md"

    # v0.3, kept for the modules qa has not deleted yet.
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


def resolve_note_path(
    paths: Mapping[str, object] | None = None,
    *,
    environ: Mapping[str, str] | None = None,
) -> Path:
    """``HELM_NOTE`` first, then ``[paths] note``, then ``~/helm.md``.

    An empty override counts as absent, so a shell that exports ``HELM_NOTE=``
    still gets the default note instead of a path called ``""``.
    """
    env = os.environ if environ is None else environ
    override = (env.get("HELM_NOTE") or "").strip()
    if override:
        return Path(override).expanduser()

    configured = (paths or {}).get("note")
    if isinstance(configured, str) and configured.strip():
        return Path(configured).expanduser()

    return Path.home() / "helm.md"


def load_config(path: Path | None = None) -> Config:
    """Read the config file if it is there and valid; otherwise use defaults."""
    target = CONFIG_PATH if path is None else Path(path)
    cfg = Config()
    data: dict = {}
    try:
        data = tomllib.loads(target.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        data = {}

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
    cfg.note_path = resolve_note_path(paths)

    cfg.refresh_seconds = data.get("refresh", {}).get("seconds", cfg.refresh_seconds)
    return cfg


def note_path(path: Path | None = None) -> Path:
    """The note this process should open, config file included."""
    return load_config(path).note_path
