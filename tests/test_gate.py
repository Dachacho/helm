"""The release gate: exact real frames and the performance budgets.

Every test here runs a real subprocess, the way the gate in ``docs/SPEC.md``
runs. Nothing is mocked. The CLI contract, the add path, the load guard and the
release version live with the other CLI tests in ``test_cli_v04``; the v0.3
archaeology stopped being a daily check once v0.5 shipped.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest
from rich.cells import cell_len

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
BENCH = ROOT / "scripts" / "bench_note.py"

SIZES = {
    "60x18": (60, 18),
    "80x24": (80, 24),
    "120x40": (120, 40),
}

#: v0.4.1 copy: the ghost names where the line goes, not what typing does.
GHOST = "type here"

#: The chrome clock is unpadded: `thu 3 dec · 16:49`. The note's own marker is
#: `## thu 03 dec` and keeps the bytes the user typed.
HEADER_RE = re.compile(
    r"^\s*helm\s+(?P<weekday>[a-z]{3}) (?P<day>\d{1,2}) (?P<month>[a-z]{3}) · "
    r"(?P<clock>\d{2}:\d{2})\s*$"
)
MARKER_RE = re.compile(
    r"^\s*## (?P<weekday>[a-z]{3}) (?P<day>\d{2}) (?P<month>[a-z]{3})(?=\s|$)"
)

#: Rail rows say `when` in words: `3d late`, `all day`, `9d`.
RAIL_WORDS = {
    "60x18": ("3d late", "14:00"),
    "80x24": ("3d late", "14:00", "all day", "9d"),
    "120x40": ("OVERDUE", "3d late", "TODAY", "all day", "NEXT", "LATER", "STALE", "9d"),
}


def cli_env(note: Path | None = None) -> dict[str, str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(SRC)
    if note is not None:
        env["HELM_NOTE"] = str(note)
    return env


def run_helm(*args: str, note: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "helm", *args],
        cwd=str(ROOT),
        env=cli_env(note),
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


# --------------------------------------------------------------------------- frames


@pytest.mark.parametrize("size", list(SIZES))
def test_preview_is_exact_at_every_reference_size(size: str) -> None:
    width, height = SIZES[size]
    result = run_helm("--demo", "--preview", size)
    assert result.returncode == 0, result.stderr

    lines = result.stdout.splitlines()
    assert len(lines) == height, f"{size} printed {len(lines)} lines"
    for number, line in enumerate(lines, start=1):
        assert cell_len(line) == width, (
            f"{size} line {number} is {cell_len(line)} cells, not {width}: {line!r}"
        )
    assert "\x1b" not in result.stdout, "the plain preview must not contain ANSI"

    frame = "\n".join(lines)
    assert "helm" in lines[0]
    # v0.4.2: the ghost is `type here`; both old sentences are gone.
    assert f"▌ {GHOST}" in frame, f"{size} lost the v0.4.1 ghost line"
    assert "type a line" not in frame

    # The chrome date is unpadded; the note's own marker keeps its zero pad.
    # At 60x18 today's block is longer than the body, so its marker has scrolled
    # into the sticky row instead of being a note line; 80 and 120 must still
    # paint the note's own `## ` row.
    header = HEADER_RE.match(lines[0])
    assert header is not None, f"{size} header does not match: {lines[0]!r}"
    assert header["day"] == str(int(header["day"])), f"{size} zero-pads the chrome day"
    marker_day = f"{int(header['day']):02d}"
    markers = [line for line in lines if MARKER_RE.match(line)]
    if size == "60x18":
        assert "ctrl-t today" in lines[2], f"{size} lost the day marker and its sticky row"
    else:
        assert markers, f"{size} lost the note's day marker row"
        assert any(MARKER_RE.match(marker)["day"] == marker_day for marker in markers), (
            f"{size} rewrote today's marker: {markers!r} vs {lines[0]!r}"
        )

    # v0.4.1 rail words: an age in words, an all-day row, a stale age.
    for word in RAIL_WORDS[size]:
        assert word in frame, f"{size} lost the v0.4.1 rail word {word!r}"
    assert "! 3d" not in frame, f"{size} still paints the old `! 3d` badge"

    # One rule under the header and one above the footer, at every size, and no
    # footer glyph past the rule it sits under.
    rules = [line for line in lines if "─" in line]
    assert len(rules) == 2, f"{size} has {len(rules)} rules, not 2"
    rule_end = max(cell_len(line.rstrip()) for line in rules)
    footers = lines[-2:] if size == "60x18" else lines[-1:]
    for footer in footers:
        assert cell_len(footer.rstrip()) <= rule_end, (
            f"{size} footer overhangs its rule: {footer!r}"
        )

    # v0.4.1: at 120 no body cell touches the divider; the gutter is two cells.
    if size == "120x40":
        for number, line in enumerate(lines, start=1):
            if "│" not in line:
                continue
            before = line[: line.index("│")]
            assert before.endswith("  "), (
                f"{size} line {number} touches the divider: {line!r}"
            )

    for cut in ("NOW", "receipt", "weather", "palette"):
        assert cut not in frame


def test_the_three_sizes_come_from_the_same_note() -> None:
    rendered = {}
    for size in SIZES:
        result = run_helm("--demo", "--preview", size)
        assert result.returncode == 0, result.stderr
        rendered[size] = result.stdout
    for size, text in rendered.items():
        assert "apply to one job" in text, f"{size} lost the note body"
        assert "NEXT" in text, f"{size} lost the rail"
        assert GHOST in text, f"{size} lost the capture ghost"
        if size == "60x18":
            # The note marker has scrolled away; exactly one sticky hint replaces it.
            assert text.count("ctrl-t today") == 1, (
                f"{size} lost or duplicated the sticky day hint"
            )
        else:
            # The hint is always present; it cannot stand in for the note's marker.
            assert any(MARKER_RE.match(line) for line in text.splitlines()), (
                f"{size} lost the note's day marker row"
            )


def test_an_empty_strip_has_no_label_and_insets_its_message(tmp_path: Path) -> None:
    """v0.4.1: an empty NEXT strip drops its label and starts at the note's cell."""
    note = tmp_path / "helm.md"
    note.write_text("read the attention paper, take notes\n", encoding="utf-8")

    result = run_helm("--preview", "80x24", note=note)
    assert result.returncode == 0, result.stderr
    lines = result.stdout.splitlines()
    assert len(lines) == 24
    for line in lines:
        assert cell_len(line) == 80

    assert "NEXT" not in result.stdout, "an empty strip must not be labelled NEXT"
    message = "no dates — ctrl-d makes a task"
    row = next((line for line in lines if message in line), None)
    assert row is not None, result.stdout
    assert row.startswith("    " + message), f"the message is out of column: {row!r}"


# --------------------------------------------------------------------------- bench


def test_the_small_bench_runs_and_reports_every_phase(tmp_path: Path) -> None:
    result = subprocess.run(
        [sys.executable, str(BENCH), "--lines", "200"],
        cwd=str(ROOT),
        env=cli_env(tmp_path / "helm.md"),
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stderr

    payload = json.loads(result.stdout)
    assert payload["lines"] == 200
    for key in ("open_ms", "rail_ms", "compose_p95_ms"):
        assert key in payload, f"the bench does not report {key}"
    assert payload["compose_p95_ms"] < 3.0

    # The 50k last-line budget is the one that decides the release, at the
    # strip size and at the panel size the grinder used.
    for key in (
        "keystroke_p95_ms",
        "keystroke_last_p95_ms",
        "keystroke_panel_p95_ms",
        "keystroke_panel_last_p95_ms",
    ):
        assert key in payload, f"the bench does not report {key}"
        assert payload[key] < 16.7, f"{key} is {payload[key]} ms"


def test_a_thousand_line_note_types_under_the_keystroke_budget() -> None:
    """The small, fast version of the 50k bench: no scan, in-process, p95 only."""
    from datetime import datetime as clock

    from helm.note import today_marker
    from helm.notebuf import Buffer, Pos
    from helm.noterail import build_rail
    from helm.noteui import GUTTER, PAD, RenderCache, render_frame

    width, height = SIZES["80x24"]
    now = clock.now().replace(second=0, microsecond=0)
    lines = [today_marker(now), ""] + [
        f"line {index:04d} of a thousand-line note, the rail is a projection"
        for index in range(1000)
    ]
    buffer = Buffer.from_lines(lines, Pos(1, 0))
    rail = build_rail(buffer.lines, now)
    text_width = width - 2 * PAD - GUTTER
    cache = RenderCache.build(buffer.lines, now, text_width)
    assert cache.fits(buffer.lines, text_width)

    for label, cursor in (
        ("line 1", Pos(1, 0)),
        ("last line", Pos(len(buffer.lines) - 1, 0)),
    ):
        render_frame(
            buffer.lines,
            cursor,
            None,
            rail,
            now,
            width,
            height,
            cache=cache,
            show_caret=True,
        )
        samples: list[float] = []
        for _ in range(40):
            started = time.perf_counter_ns()
            frame = render_frame(
                buffer.lines,
                cursor,
                None,
                rail,
                now,
                width,
                height,
                cache=cache,
                show_caret=True,
            )
            samples.append((time.perf_counter_ns() - started) / 1_000_000)
        samples.sort()
        p95 = samples[int(len(samples) * 0.95) - 1]
        assert len(frame.lines) == height
        for line in frame.lines:
            assert cell_len(line.plain) == width
        assert p95 < 16.7, f"{label}: p95 {p95:.2f} ms"
