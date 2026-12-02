"""Headless render helpers for the rendering tests.

Rendering goes through Rich's `Console` so tests exercise the same wrapping and
padding path the real terminal does: a `Text` is printed at an exact size, then
the recorded plain text is read back. Nothing here touches the UI layer.
"""

from __future__ import annotations

import os
from pathlib import Path

from rich.console import Console
from rich.text import Text

SNAPSHOT_DIR = Path(__file__).resolve().parent / "snapshots"
UPDATE_ENV = "HELM_UPDATE_SNAPSHOTS"


def render_lines(text: Text, width: int, height: int) -> list[str]:
    """Print `text` at exactly `width` x `height` and return its plain lines.

    `export_text()` ends with the newline `Console.print` wrote, so exactly one
    trailing empty string is dropped. A well-behaved render therefore leaves
    `height` lines; an over-long line wraps and leaves more.
    """
    console = Console(width=width, height=height, record=True, color_system=None)
    console.print(text)
    lines = console.export_text().split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return lines


def render_plain(text: Text, width: int, height: int) -> str:
    return "\n".join(render_lines(text, width, height))


def visible(lines: list[str]) -> list[str]:
    """Right-trim padding so snapshots carry no trailing whitespace."""
    return [line.rstrip() for line in lines]


def snapshot_text(lines: list[str]) -> str:
    return "\n".join(visible(lines)) + "\n"


def snapshot_path(name: str) -> Path:
    return SNAPSHOT_DIR / name


def read_snapshot(name: str) -> str:
    return snapshot_path(name).read_text(encoding="utf-8")


def write_snapshot(name: str, text: str) -> None:
    SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)
    snapshot_path(name).write_text(text, encoding="utf-8")


def diff_rows(actual: str, expected: str) -> str:
    """A compact, readable description of the first differing lines."""
    got = actual.split("\n")
    want = expected.split("\n")
    rows: list[str] = []
    for index in range(max(len(got), len(want))):
        left = got[index] if index < len(got) else "<missing>"
        right = want[index] if index < len(want) else "<extra>"
        if left != right:
            rows.append(f"line {index + 1}:\n  actual   {left!r}\n  snapshot {right!r}")
        if len(rows) == 3:
            break
    return "\n".join(rows) or "no textual difference"


def assert_snapshot(name: str, lines: list[str]) -> None:
    """Compare a rendered screen against `tests/snapshots/<name>`.

    Set `HELM_UPDATE_SNAPSHOTS=1` to regenerate the file from the renderer.
    """
    rendered = snapshot_text(lines)
    if os.environ.get(UPDATE_ENV) == "1":
        write_snapshot(name, rendered)
        return
    assert snapshot_path(name).is_file(), (
        f"missing snapshot {name}; run the tests with {UPDATE_ENV}=1 to create it"
    )
    expected = read_snapshot(name)
    assert rendered == expected, (
        f"snapshot mismatch: {snapshot_path(name)}\n{diff_rows(rendered, expected)}"
    )
