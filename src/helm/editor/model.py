"""The one dataclass the surviving parser returns.

v0.4 has no items, moves, focus, rows, receipt or timer: the note is the model.
``Parsed`` is what ``parse.py`` lifts out of a line, and ``note.LineInfo`` adds
the file-shaped fields (box, marker, ``@done``) on top of it.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class Parsed:
    title: str
    due: datetime | None
    all_day: bool
    repeat: str | None
    tags: tuple[str, ...]
    minutes: int | None = None
