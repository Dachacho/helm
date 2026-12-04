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
from pathlib import Path

CONFIG_PATH = Path.home() / ".config" / "helm" / "config.toml"


def note_path(path: Path | None = None) -> Path:
    """The note this process should open, config file included.

    ``HELM_NOTE`` wins, then ``[paths] note`` in the config file, then
    ``~/helm.md``. An empty override counts as absent, so a shell that exports
    ``HELM_NOTE=`` still gets the default note. A missing, unreadable or
    invalid config file means defaults too.
    """
    override = (os.environ.get("HELM_NOTE") or "").strip()
    if override:
        return Path(override).expanduser()

    target = CONFIG_PATH if path is None else Path(path)
    configured: str | None = None
    try:
        data = tomllib.loads(target.read_text(encoding="utf-8"))
        paths = data.get("paths", {})
        if isinstance(paths, dict):
            candidate = paths.get("note")
            if isinstance(candidate, str) and candidate.strip():
                configured = candidate
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        configured = None

    if configured:
        return Path(configured).expanduser()
    return Path.home() / "helm.md"


def tilde_path(path: Path) -> str:
    """``/Users/me/helm.md`` -> ``~/helm.md``; anything else stays absolute."""
    try:
        relative = Path(path).expanduser().relative_to(Path.home())
    except (ValueError, RuntimeError, OSError):
        return str(path)
    return f"~/{relative.as_posix()}" if relative.parts else "~"
