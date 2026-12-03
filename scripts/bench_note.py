"""Measure the v0.4 note against its budgets: open a big note, compose a frame.

    PYTHONPATH=src python scripts/bench_note.py --lines 50000
    PYTHONPATH=src python scripts/bench_note.py --lines 200

Two numbers decide whether the note is usable:

| path | budget at 50k lines |
|---|---|
| ``open`` — load + buffer + first 60x18 frame, wall clock | < 350 ms |
| ``compose`` — ``render_frame`` at 60x18, p95 over 30 runs | < 3 ms |

``open`` is what the user waits for: the note is loaded, buffered and painted
before the rail exists. The rail is a worker projection in the app (design
brief §8), so ``rail_ms`` is measured and printed but never gates — holding the
first frame hostage to a 50k-line projection would be the wrong budget. The
first frame is composed against an empty rail, which is exactly the state the
screen is in before the worker patches it in.

The script prints one JSON object (``lines``, ``open_ms``, ``rail_ms``,
``compose_p50_ms``, ``compose_p95_ms``, ``rss_mb``) and exits non-zero when a
budget is exceeded, so the gate can read it without parsing prose. It never
touches the network and never reads or writes the real note: the fixture lives in
a temp directory.

The fixture follows the usage audit (``docs/v04/06``): mostly prose, a minority
of checkboxes, a handful of dated lines per day, one marker per day. A note that
is 60% rail rows would measure a product nobody has.
"""

from __future__ import annotations

import argparse
import json
import resource
import sys
import tempfile
import time
from datetime import datetime, timedelta
from datetime import time as clock_time
from pathlib import Path

from helm.note import Note, ensure_capture, today_marker
from helm.notebuf import Buffer, Pos
from helm.noterail import Rail, build_rail

WIDTH = 60
HEIGHT = 18
COMPOSE_RUNS = 31  # one discarded warmup, 30 measured
COMPOSE_BUDGET_MS = 3.0
OPEN_BUDGET_MS = 350.0

BLOCK = 50  # one day marker every 50 lines -> 1000 days for a 50k note

#: Per 50-line day: one marker, four dated/task lines, one done, 44 prose lines.
TASK_PATTERNS = (
    "- [ ] apply to one job {n:06d} #job",
    "- [ ] dentist {day} 14:00 #health",
    "- [ ] renew passport {day} #admin",
    "- [ ] gym every mon,wed 18:00",
    "- [x] ship the parser fix {n:06d}",
)

PROSE_PATTERNS = (
    "prose line {n:06d}: the note is the list and the rail is a projection of it",
    "read the attention paper, take notes, and write the parts worth keeping ({n:06d})",
    "idea {n:06d}: capture is typing; there is no gesture between the thought and the line",
    "wrote: keep the rail minimal at sixty columns and let the note own the width ({n:06d})",
)


def build_lines(count: int, now: datetime) -> list[str]:
    """A deterministic note: one marker a day, prose-heavy, some dated work."""
    lines: list[str] = []
    block = 0
    day = now.date()
    while len(lines) < count:
        lines.append(today_marker(datetime.combine(day, clock_time.min)))
        for offset in range(1, BLOCK):
            n = block * BLOCK + offset
            if offset <= len(TASK_PATTERNS):
                lines.append(TASK_PATTERNS[offset - 1].format(n=n, day=day.isoformat()))
            else:
                lines.append(PROSE_PATTERNS[offset % len(PROSE_PATTERNS)].format(n=n))
        day -= timedelta(days=1)
        block += 1
    return lines[:count]


def write_fixture(count: int, now: datetime, path: Path) -> None:
    text = "\n".join(build_lines(count, now)) + "\n"
    path.write_text(text, encoding="utf-8")


def measure_open(path: Path, now: datetime) -> tuple[float, float, Buffer, Rail, object]:
    """First paint: load, buffer, first frame. The rail is not on this path.

    The frame is composed against an empty rail because that is the state the
    app paints before its worker has the projection. ``rail_ms`` is measured
    right after, on the same buffer, and is reported but never gates.
    """
    started = time.perf_counter_ns()
    lines, capture = ensure_capture(Note.load(path).lines(), now)
    buffer = Buffer.from_lines(lines, Pos(capture, 0))
    frame = _render(buffer, Rail(()), now)
    open_ms = (time.perf_counter_ns() - started) / 1_000_000

    started = time.perf_counter_ns()
    rail = build_rail(buffer.lines, now)
    rail_ms = (time.perf_counter_ns() - started) / 1_000_000
    return open_ms, rail_ms, buffer, rail, frame


def _render(buffer: Buffer, rail: object, now: datetime) -> object:
    from helm.noteui import render_frame

    return render_frame(
        buffer.lines,
        buffer.cursor,
        buffer.anchor,
        rail,
        now,
        WIDTH,
        HEIGHT,
        show_caret=False,
    )


def percentile(samples: list[float], fraction: float) -> float:
    ordered = sorted(samples)
    return ordered[min(len(ordered) - 1, round(fraction * (len(ordered) - 1)))]


def rss_mb() -> float:
    """Peak resident memory. ``ru_maxrss`` is bytes on macOS, KiB on Linux."""
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    divisor = 1024 * 1024 if sys.platform == "darwin" else 1024
    return round(peak / divisor, 1)


def run(count: int) -> dict[str, object]:
    now = datetime.now().replace(second=0, microsecond=0)
    with tempfile.TemporaryDirectory(prefix="helm-bench-") as tmp:
        path = Path(tmp) / "helm.md"
        write_fixture(count, now, path)
        open_ms, rail_ms, buffer, rail, _first_frame = measure_open(path, now)

        _render(buffer, rail, now)  # warmup, not measured
        samples: list[float] = []
        for _ in range(COMPOSE_RUNS - 1):
            started = time.perf_counter_ns()
            _render(buffer, rail, now)
            samples.append((time.perf_counter_ns() - started) / 1_000_000)

    return {
        "lines": count,
        "open_ms": round(open_ms, 1),
        "rail_ms": round(rail_ms, 1),
        "compose_p50_ms": round(percentile(samples, 0.50), 3),
        "compose_p95_ms": round(percentile(samples, 0.95), 3),
        "rss_mb": rss_mb(),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Benchmark the v0.4 note: open and compose.")
    parser.add_argument(
        "--lines",
        type=int,
        default=50_000,
        metavar="N",
        help="note size in lines (default: 50000)",
    )
    args = parser.parse_args(argv)
    if args.lines < 1:
        parser.error("--lines must be positive")

    try:
        result = run(args.lines)
    except ImportError as exc:  # render lives in noteui; be explicit, not a traceback
        raise SystemExit(f"bench needs helm.noteui: {exc}") from exc

    print(json.dumps(result, indent=2))

    over_compose = float(result["compose_p95_ms"]) >= COMPOSE_BUDGET_MS
    over_open = float(result["open_ms"]) >= OPEN_BUDGET_MS
    return 1 if over_compose or over_open else 0


if __name__ == "__main__":
    raise SystemExit(main())
