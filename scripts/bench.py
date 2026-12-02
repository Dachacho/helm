"""Measure helm v2's hot paths against budgets that are measured, not guessed.

    PYTHONPATH=src python scripts/bench.py
    PYTHONPATH=src python scripts/bench.py --profile

Not a test: `tests/test_perf_v2.py` asserts the same paths with CI headroom;
this prints the real numbers so a regression is visible before it fails.

The frame budget follows the 150 ms first-paint target in `docs/SPEC.md`:
one `render_view` at 120x40 must stay far under a frame, `Agenda.view` is the
one rebuild that can cost real time, `parse_quick_add` runs on every keystroke,
and the receipt line is built with every view.

| path | budget |
|---|---|
| `render_view` p95 at 60x18, 80x24, 120x40 (demo and stress) | < 8 ms |
| `Agenda.view(1000)` p95 on a real SQLite agenda | < 250 ms |
| `Agenda.view(200)` p95 | < 100 ms |
| `parse_quick_add` | < 200 µs/call |
| `build_receipt` + `sparkline` (7 days x 100 moves) | < 1 ms |
"""

from __future__ import annotations

import argparse
import cProfile
import platform
import pstats
import sys
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from helm.config import Config
from helm.editor.demo import demo_view
from helm.editor.focus import build_receipt, sparkline
from helm.editor.model import Move, View
from helm.editor.parse import parse_quick_add
from helm.editor.service import Agenda
from helm.store import Store
from helm.ui import render_view

ITERATIONS = 200
WARMUP = 20
VIEW_ITERATIONS = 50
VIEW_WARMUP = 3
PARSE_CALLS = 10_000

RENDER_BUDGET_MS = 8.0
VIEW_BUDGET_MS = 250.0
VIEW_SMALL_BUDGET_MS = 100.0
PARSE_BUDGET_US = 200.0
RECEIPT_BUDGET_MS = 1.0

NOW = datetime(2026, 12, 3, 9, 41)

STRESS_ROWS = 200
STRESS_TAGS = 30
RECEIPT_DAYS = 7
RECEIPT_MOVES_PER_DAY = 100

PARSE_SAMPLES = (
    "dentist tomorrow 14:00",
    "every mon,wed gym 18:00",
    "write the spec 45m",
    "renew passport 12 dec #admin",
    "read csapp #study",
    "apply to one job #job",
)


# ---------------------------------------------------------------------------
# fixtures
# ---------------------------------------------------------------------------


def stress_tags(index: int, pool: tuple[str, ...]) -> tuple[str, ...]:
    """One tag each, two on every third row, so all 30 distinct tags appear."""
    first = pool[index % len(pool)]
    if index % 3:
        return (first,)
    return (first, pool[(index + 7) % len(pool)])


def stress_due(index: int, now: datetime) -> datetime | None:
    """120 dated rows across every group the renderer draws, 80 undated."""
    if index >= 120:
        return None
    if index < 12:
        return (now - timedelta(days=1 + index % 5)).replace(hour=9, minute=0)
    if index < 52:
        return now.replace(hour=8, minute=0) + timedelta(minutes=15 * index)
    if index < 72:
        return (now + timedelta(days=1)).replace(hour=9, minute=0)
    if index < 102:
        return (now + timedelta(days=2 + index % 5)).replace(hour=9, minute=0)
    return (now + timedelta(days=12 + index % 15)).replace(hour=9, minute=0)


def build_agenda(
    root: Path,
    count: int,
    now: datetime = NOW,
    tag_count: int = STRESS_TAGS,
) -> tuple[Agenda, Store]:
    """A temp agenda with `count` items. Built once; only `view()` is measured."""
    cfg = Config(
        tasks_path=root / "tasks.md",
        progress_path=root / "PROGRESS.md",
        inbox_path=root / "inbox",
        db_path=root / "helm.db",
    )
    store = Store(cfg.db_path)
    store.cache_set("items_seeded", "1")  # a fixture, not a first launch
    agenda = Agenda(store, cfg)
    pool = tuple(f"tag{index:02d}" for index in range(tag_count))
    for index in range(count):
        due = stress_due(index, now)
        store.add_item(
            f"Stress item {index:03d} that needs truncating before its tags",
            kind="event" if index % 5 == 0 and index >= 52 else "task",
            due=due,
            minutes=25 if index % 3 else None,
            tags=",".join(stress_tags(index, pool)),
            repeat="daily" if index % 11 == 3 else None,
        )
    # One logged move per day so the receipt panel draws its real shape.
    for offset in range(7):
        store.add_move(
            item_id=None,
            kind="task",
            title=f"logged move {offset}",
            minutes=25 + 10 * (offset % 3),
            at=(now - timedelta(days=offset)).replace(hour=10, minute=0),
        )
    return agenda, store


def stress_view(now: datetime = NOW, rows: int = STRESS_ROWS, tag_count: int = STRESS_TAGS) -> View:
    """A bad week in one view: 200 rows, 30 tags, every due band, a full receipt."""
    with tempfile.TemporaryDirectory(prefix="helm-stress-") as tmp:
        agenda, store = build_agenda(Path(tmp), rows, now, tag_count=tag_count)
        try:
            return agenda.view(now=now, weather="7° clear", weather_detail="no rain today")
        finally:
            store.close()


def receipt_moves(
    now: datetime = NOW,
    days: int = RECEIPT_DAYS,
    per_day: int = RECEIPT_MOVES_PER_DAY,
) -> list[Move]:
    """7 days x 100 moves: the receipt at its heaviest."""
    moves: list[Move] = []
    move_id = 0
    for offset in range(days):
        day = (now - timedelta(days=offset)).replace(hour=10, minute=0, second=0, microsecond=0)
        for index in range(per_day):
            move_id += 1
            moves.append(
                Move(
                    id=move_id,
                    item_id=None,
                    day=day.date().isoformat(),
                    kind="task",
                    title=f"move {index}",
                    minutes=5 + index % 20,
                    at=day + timedelta(minutes=index),
                )
            )
    return moves


# ---------------------------------------------------------------------------
# timing
# ---------------------------------------------------------------------------


def measure(fn: Callable[[], object], iterations: int, warmup: int) -> list[float]:
    """Wall-clock milliseconds per call, one sample per call, after a warmup."""
    for _ in range(warmup):
        fn()
    samples: list[float] = []
    for _ in range(iterations):
        started = time.perf_counter_ns()
        fn()
        samples.append((time.perf_counter_ns() - started) / 1_000_000)
    return samples


def percentile(samples: list[float], fraction: float) -> float:
    ordered = sorted(samples)
    return ordered[min(len(ordered) - 1, round(fraction * (len(ordered) - 1)))]


@dataclass(frozen=True)
class Bench:
    name: str
    fn: Callable[[], object]
    budget: float
    unit: str = "ms"
    scale: float = 1.0  # milliseconds per call -> display unit
    iterations: int = ITERATIONS
    warmup: int = WARMUP


# ---------------------------------------------------------------------------
# report
# ---------------------------------------------------------------------------


def run(benches: list[Bench], note: str = "") -> bool:
    header = (
        f"{'benchmark':<30}{'mean':>9}{'p95':>9}{'max':>9}  {'unit':<4}{'budget':>9}  verdict"
    )
    print(f"helm v2 perf · python {platform.python_version()} · {sys.platform}")
    if note:
        print(note)
    print("-" * len(header))
    print(header)
    print("-" * len(header))

    failures: list[str] = []
    for bench in benches:
        samples = measure(bench.fn, bench.iterations, bench.warmup)
        values = [sample * bench.scale for sample in samples]
        mean = sum(values) / len(values)
        tail = percentile(values, 0.95)
        peak = max(values)
        passed = tail < bench.budget
        if not passed:
            failures.append(bench.name)
        print(
            f"{bench.name:<30}{mean:>9.3f}{tail:>9.3f}{peak:>9.3f}  {bench.unit:<4}"
            f"{f'<{bench.budget:g}{bench.unit}':>9}  {'PASS' if passed else 'FAIL'}"
        )
    print("-" * len(header))
    if failures:
        print(f"FAIL — {len(failures)} of {len(benches)} budgets exceeded: {', '.join(failures)}")
    else:
        print(f"PASS — {len(benches)} of {len(benches)} budgets under limit")
    return not failures


def profile_top(label: str, fn: Callable[[], object], limit: int = 6) -> None:
    profiler = cProfile.Profile()
    profiler.runcall(fn)
    rows = sorted(pstats.Stats(profiler).stats.items(), key=lambda item: item[1][3], reverse=True)
    print(f"\nprofile · {label} · top {limit} cumulative")
    for code, (_cc, calls, _own, cumulative, _callers) in rows[:limit]:
        if isinstance(code, tuple):
            name, where = code[2], ""
        else:
            name, where = code.co_name, f"{Path(code.co_filename).name}:{code.co_firstlineno}"
        print(f"  {cumulative * 1000:9.3f} ms  {calls:>7} calls  {name}  {where}")


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Benchmark helm v2's render, view, parse and receipt."
    )
    parser.add_argument("--profile", action="store_true", help="also profile the two slowest paths")
    args = parser.parse_args(argv)

    demo = demo_view(NOW)
    stress = stress_view(NOW)
    moves = receipt_moves(NOW)

    with tempfile.TemporaryDirectory(prefix="helm-bench-") as tmp:
        root = Path(tmp)
        small, small_store = build_agenda(root / "small", 200)
        large, large_store = build_agenda(root / "large", 1000)

        benches = [
            Bench("render demo 80x24", lambda: render_view(demo, 80, 24), RENDER_BUDGET_MS),
            Bench("render demo 120x40", lambda: render_view(demo, 120, 40), RENDER_BUDGET_MS),
            Bench("render demo 60x18", lambda: render_view(demo, 60, 18), RENDER_BUDGET_MS),
            Bench("render stress 80x24", lambda: render_view(stress, 80, 24), RENDER_BUDGET_MS),
            Bench("render stress 120x40", lambda: render_view(stress, 120, 40), RENDER_BUDGET_MS),
            Bench("render stress 60x18", lambda: render_view(stress, 60, 18), RENDER_BUDGET_MS),
            Bench(
                "Agenda.view 200 items",
                lambda: small.view(now=NOW),
                VIEW_SMALL_BUDGET_MS,
                iterations=VIEW_ITERATIONS,
                warmup=VIEW_WARMUP,
            ),
            Bench(
                "Agenda.view 1000 items",
                lambda: large.view(now=NOW),
                VIEW_BUDGET_MS,
                iterations=VIEW_ITERATIONS,
                warmup=VIEW_WARMUP,
            ),
            Bench(
                "parse_quick_add",
                _parse_sampler(),
                PARSE_BUDGET_US,
                unit="µs",
                scale=1000.0,
                iterations=PARSE_CALLS,
                warmup=200,
            ),
            Bench(
                "receipt+sparkline 7dx100",
                lambda: sparkline(build_receipt(moves, NOW)),
                RECEIPT_BUDGET_MS,
            ),
        ]

        note = (
            f"fixtures · demo {len(demo.rows)} rows · stress {len(stress.rows)} rows"
            f" / {len({tag for row in stress.rows for tag in row.tags})} tags"
            f" · agenda 200 & 1000 items · receipt {RECEIPT_DAYS}d x {RECEIPT_MOVES_PER_DAY}"
        )
        ok = run(benches, note)

        if args.profile:
            profile_top("Agenda.view 1000 items", lambda: large.view(now=NOW))
            profile_top("render_view stress 120x40", lambda: render_view(stress, 120, 40))

        small_store.close()
        large_store.close()
    return 0 if ok else 1


def _parse_sampler() -> Callable[[], object]:
    """Cycle the examples so the parser never sees one cached case."""
    counter = [0]

    def sample() -> object:
        counter[0] += 1
        return parse_quick_add(PARSE_SAMPLES[counter[0] % len(PARSE_SAMPLES)], NOW)

    return sample


if __name__ == "__main__":
    raise SystemExit(main())
