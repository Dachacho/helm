"""Where the note lives.

v0.4 has exactly one path that matters: the note. It comes from ``HELM_NOTE``
when set (tests and second notes), then ``~/.config/helm/config.toml``
``[paths] note``, then ``~/helm.md``. A missing or unreadable config is not an
error: it means defaults, and the app still opens.

There is no database, no weather, no tasks file: those were v0.3, and the note
is the only store.
"""

from __future__ import annotations

import os
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

CONFIG_PATH = Path.home() / ".config" / "helm" / "config.toml"


@dataclass(frozen=True)
class Config:
    """The resolved config. ``note_path`` is the only field v0.4 reads."""

    note_path: Path = Path.home() / "helm.md"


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
    data: dict = {}
    try:
        data = tomllib.loads(target.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        data = {}

    paths = data.get("paths", {})
    if not isinstance(paths, dict):
        paths = {}
    return Config(note_path=resolve_note_path(paths))


def note_path(path: Path | None = None) -> Path:
    """The note this process should open, config file included."""
    return load_config(path).note_path
