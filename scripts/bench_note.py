"""Measure the v0.4 note against its budgets: open a big note, compose a frame.

    PYTHONPATH=src python scripts/bench_note.py --lines 50000
    PYTHONPATH=src python scripts/bench_note.py --lines 200

Three numbers decide whether the note is usable:

| path | budget at 50k lines |
|---|---|
| ``open`` — load + buffer + first 60x18 frame (uncached), wall clock | < 350 ms |
| ``compose`` — ``render_frame`` at 60x18 with the cache the app uses, p95 | < 3 ms |
| ``keystroke`` — ``render_frame`` with a :class:`RenderCache`, caret at line 1 | < 16.7 ms p95 |
| ``keystroke_last`` — the same with the caret on the last line | < 16.7 ms p95 |
| ``keystroke_panel`` (120x40, the rail is a panel) — caret at line 1 | < 16.7 ms p95 |
| ``keystroke_panel_last`` — the same with the caret on the last line | < 16.7 ms p95 |

``open`` is what the user waits for: the note is loaded, buffered and painted
before the rail exists. That first frame is uncached and scans to the caret;
with the chronological model the caret opens on the capture line at the end of
the note, so it is the expensive frame and ``open`` is the budget that gates it.
``compose`` then measures the steady-state frame the way the app paints every
frame after the first: with the ``RenderCache`` built off the UI thread. The
rail is a worker projection in the app (design brief §8), so ``rail_ms`` is
measured and printed but never gates — holding the first frame hostage to a
50k-line projection would be the wrong budget. The first frame is composed
against an empty rail, which is exactly the state the screen is in before the
worker patches it in.

The keystroke runs are the v0.4.1 latency contract: ``RenderCache.build`` is the
worker-side O(n) pass (its cost is reported as ``cache_ms``, also never gated),
and every keystroke afterwards must be O(visible) at the *first* and the *last*
line of the note. The caret sits on line 1 and then on the final line, the frame
is painted with ``show_caret=True`` (the app's path), and every row must still
be exactly 60x18 cells so a resize notice can never be what was measured.

The script prints one JSON object on stdout: ``lines``, ``open_ms``,
``rail_ms``, ``compose_p50_ms``, ``compose_p95_ms``, ``rss_mb``, the two
keystroke percentiles at the first and last line, and ``cache_ms``. It exits
non-zero when a budget is exceeded, so the gate can read it without parsing
prose. It never touches the network and never reads or writes the real note:
the fixture lives in a temp directory.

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
#: The grinder's size: the rail is a 36-column panel here, not a strip.
PANEL_TEST_WIDTH = 120
PANEL_TEST_HEIGHT = 40
COMPOSE_RUNS = 31  # one discarded warmup, 30 measured
KEYSTROKE_RUNS = 41  # one discarded warmup, 40 measured
COMPOSE_BUDGET_MS = 3.0
OPEN_BUDGET_MS = 350.0
KEYSTROKE_BUDGET_MS = 16.7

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
    """A deterministic note: one marker a day, prose-heavy, some dated work.

    Blocks are generated newest day first, then reversed so the file reads
    top-down: the oldest day is first and today's block (the one a caret types
    in) is last, exactly as the model says.
    """
    blocks: list[list[str]] = []
    block = 0
    day = now.date()
    produced = 0
    while produced < count:
        lines = [today_marker(datetime.combine(day, clock_time.min))]
        for offset in range(1, BLOCK):
            n = block * BLOCK + offset
            if offset <= len(TASK_PATTERNS):
                lines.append(TASK_PATTERNS[offset - 1].format(n=n, day=day.isoformat()))
            else:
                lines.append(PROSE_PATTERNS[offset % len(PROSE_PATTERNS)].format(n=n))
        blocks.append(lines)
        produced += len(lines)
        day -= timedelta(days=1)
        block += 1
    blocks.reverse()
    flat = [line for lines in blocks for line in lines]
    return flat[len(flat) - count :]


def write_fixture(count: int, now: datetime, path: Path) -> None:
    text = "\n".join(build_lines(count, now)) + "\n"
    path.write_text(text, encoding="utf-8")


def text_width(width: int) -> int:
    """The note's text column in cells, mirroring ``render_frame``'s budget."""
    from helm.noteui import GUTTER, PAD

    content = max(4, width - 2 * PAD)
    return max(1, max(8, content) - GUTTER)


def panel_text_width(width: int = PANEL_TEST_WIDTH) -> int:
    """The note column when the rail is a panel rather than a strip."""
    from helm.noteui import DIVIDER, GUTTER, GUTTER_BEFORE_DIVIDER, PAD, PANEL_WIDTH

    content = max(4, width - 2 * PAD)
    note_width = content - (PANEL_WIDTH + DIVIDER + GUTTER_BEFORE_DIVIDER)
    return max(1, max(8, note_width) - GUTTER)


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


def _render(buffer: Buffer, rail: object, now: datetime, cache: object = None) -> object:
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
        cache=cache,
    )


def measure_cache(buffer: Buffer, now: datetime, width: int | None = None) -> tuple[float, object]:
    """The worker-side O(n) pass: the row prefix, capture line, stale ages."""

    from helm.noteui import RenderCache

    column = text_width(WIDTH) if width is None else width
    started = time.perf_counter_ns()
    cache = RenderCache.build(buffer.lines, now, column)
    cache_ms = (time.perf_counter_ns() - started) / 1_000_000
    if not cache.fits(buffer.lines, column):
        raise SystemExit("the render cache does not fit the frame it was built for")
    return cache_ms, cache


def measure_keystrokes(
    buffer: Buffer,
    rail: object,
    cache: object,
    now: datetime,
    cursor: Pos,
    width: int = WIDTH,
    height: int = HEIGHT,
) -> tuple[float, float]:
    """p50/p95 of one cached repaint with the caret on ``cursor``, in ms.

    Measured with the caret drawn and the real frame in hand: if the renderer
    fell back to the resize notice or a lazy scan, the row check fails instead
    of reporting a fast number for the wrong screen.
    """
    from rich.cells import cell_len

    from helm.noteui import render_frame

    def paint() -> object:
        return render_frame(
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

    sample = paint()  # warmup, not measured
    if len(sample.lines) != height:
        raise SystemExit(f"the keystroke frame has {len(sample.lines)} rows, not {height}")
    if any(cell_len(line.plain) != width for line in sample.lines):
        raise SystemExit("a keystroke frame row is not exactly the terminal width")

    samples: list[float] = []
    for _ in range(KEYSTROKE_RUNS - 1):
        started = time.perf_counter_ns()
        paint()
        samples.append((time.perf_counter_ns() - started) / 1_000_000)
    return percentile(samples, 0.50), percentile(samples, 0.95)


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

        # Steady-state compose: every frame after the first uses the cache the
        # app builds in a worker. The uncached first frame is ``open_ms``.
        cache_ms, cache = measure_cache(buffer, now)
        _render(buffer, rail, now, cache)  # warmup, not measured
        samples: list[float] = []
        for _ in range(COMPOSE_RUNS - 1):
            started = time.perf_counter_ns()
            _render(buffer, rail, now, cache)
            samples.append((time.perf_counter_ns() - started) / 1_000_000)

        keystroke_p50, keystroke_p95 = measure_keystrokes(buffer, rail, cache, now, Pos(1, 0))
        keystroke_last_p50, keystroke_last_p95 = measure_keystrokes(
            buffer, rail, cache, now, Pos(len(buffer.lines) - 1, 0)
        )

        # The same contract at the size where the rail is a panel and the note
        # has 40 rows: the grinder's 120x40 case, first line and last line.
        panel_cache_ms, panel_cache = measure_cache(
            buffer, now, panel_text_width(PANEL_TEST_WIDTH)
        )
        panel_p50, panel_p95 = measure_keystrokes(
            buffer,
            rail,
            panel_cache,
            now,
            Pos(1, 0),
            PANEL_TEST_WIDTH,
            PANEL_TEST_HEIGHT,
        )
        panel_last_p50, panel_last_p95 = measure_keystrokes(
            buffer,
            rail,
            panel_cache,
            now,
            Pos(len(buffer.lines) - 1, 0),
            PANEL_TEST_WIDTH,
            PANEL_TEST_HEIGHT,
        )

    return {
        "lines": count,
        "open_ms": round(open_ms, 1),
        "rail_ms": round(rail_ms, 1),
        "compose_p50_ms": round(percentile(samples, 0.50), 3),
        "compose_p95_ms": round(percentile(samples, 0.95), 3),
        "rss_mb": rss_mb(),
        "keystroke_p50_ms": round(keystroke_p50, 3),
        "keystroke_p95_ms": round(keystroke_p95, 3),
        "keystroke_last_p50_ms": round(keystroke_last_p50, 3),
        "keystroke_last_p95_ms": round(keystroke_last_p95, 3),
        "keystroke_panel_p50_ms": round(panel_p50, 3),
        "keystroke_panel_p95_ms": round(panel_p95, 3),
        "keystroke_panel_last_p50_ms": round(panel_last_p50, 3),
        "keystroke_panel_last_p95_ms": round(panel_last_p95, 3),
        "cache_ms": round(cache_ms, 1),
        "panel_cache_ms": round(panel_cache_ms, 1),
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
    over_keys = (
        max(
            float(result["keystroke_p95_ms"]),
            float(result["keystroke_last_p95_ms"]),
            float(result["keystroke_panel_p95_ms"]),
            float(result["keystroke_panel_last_p95_ms"]),
        )
        >= KEYSTROKE_BUDGET_MS
    )
    return 1 if over_compose or over_open or over_keys else 0


if __name__ == "__main__":
    raise SystemExit(main())
