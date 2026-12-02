"""Measure helm's two hot paths against the v0 performance budgets.

    PYTHONPATH=src python scripts/bench.py
    PYTHONPATH=src python scripts/bench.py --profile

Not a test: `tests/test_perf.py` asserts CI-safe numbers, this prints the real
ones so a regression is visible before it starts failing the test.

Budgets (`docs/SPEC.md` -> Performance): first paint target < 150 ms, so the
pure renderer gets 5 ms at p95 and one full `build_state` (files + SQLite +
`git log`) gets 150 ms at p95.
"""

from __future__ import annotations

import argparse
import cProfile
import os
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
from helm.flow import build_state
from helm.render import render_help, render_screen
from helm.state import fake_state
from helm.store import Store

WARMUP = 20
ITERATIONS = 200
RENDER_BUDGET_MS = 5.0
BUILD_BUDGET_MS = 150.0

NOW = datetime(2026, 12, 2, 10, 4, 0)

# Fixture sizes. Roughly "a busy week", not a stress test.
TASKS = 30
LESSONS = 40
EVENTS = 10
NOTES = 20


# ---------------------------------------------------------------------------
# fixture
# ---------------------------------------------------------------------------


def build_fixture(root: Path) -> tuple[Config, Store]:
    """A temp Config/Store with every source populated. No network."""
    cfg = Config(
        tasks_path=root / "tasks.md",
        progress_path=root / "PROGRESS.md",
        inbox_path=root / "inbox",
        db_path=root / "helm.db",
        day_end="23:00",
    )

    lines = ["# Tasks", ""]
    for index in range(TASKS):
        mark = "x" if index % 5 == 4 else " "
        lines.append(f"- [{mark}] Task {index} skim the changelog")
    cfg.tasks_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    rows = ["| Status | # | Lesson |", "|:---:|---|---|"]
    for index in range(LESSONS):
        mark = "x" if index < 12 else " "
        rows.append(f"| [{mark}] | 3.{index} | Lesson topic number {index} |")
    cfg.progress_path.write_text("\n".join(rows) + "\n", encoding="utf-8")

    cfg.inbox_path.mkdir(parents=True)
    for index in range(NOTES):
        note = cfg.inbox_path / f"note-{index:02d}.md"
        note.write_text(f"note {index}\n", encoding="utf-8")
        age_days = 12 - index * 0.5
        stamp = time.time() - age_days * 86_400
        os.utime(note, (stamp, stamp))

    store = Store(cfg.db_path)
    for index in range(EVENTS):
        start = NOW.replace(hour=9, minute=0) + timedelta(minutes=75 * index)
        store.add_event(f"Commitment {index}", start, 45)
    store.cache_set("weather.current", "3° overcast")
    store.cache_set("weather.detail", "no rain today")
    return cfg, store


# ---------------------------------------------------------------------------
# timing
# ---------------------------------------------------------------------------


def measure(fn: Callable[[], object], iterations: int, warmup: int) -> list[float]:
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
    budget_ms: float


def rendered_chars(result: object) -> str:
    plain = getattr(result, "plain", None)
    return "—" if plain is None else str(len(plain))


# ---------------------------------------------------------------------------
# report
# ---------------------------------------------------------------------------


def run(benches: list[Bench], iterations: int, warmup: int) -> bool:
    header = (
        f"{'benchmark':<22}{'median':>9}{'p95':>9}{'max':>9}{'chars':>8}  {'budget':>10}  verdict"
    )
    print(
        f"helm perf · python {platform.python_version()} · {sys.platform}"
        f" · {iterations} iters (warmup {warmup})"
    )
    print("-" * len(header))
    print(header)
    print("-" * len(header))

    ok = True
    for bench in benches:
        samples = measure(bench.fn, iterations, warmup)
        median = percentile(samples, 0.50)
        tail = percentile(samples, 0.95)
        peak = max(samples)
        passed = tail < bench.budget_ms
        ok = ok and passed
        print(
            f"{bench.name:<22}{median:>8.2f} {tail:>8.2f} {peak:>8.2f}"
            f"{rendered_chars(bench.fn()):>8}  {f'<{bench.budget_ms:g}ms':>10}"
            f"  {'PASS' if passed else 'FAIL'}"
        )
    print("-" * len(header))
    print("PASS" if ok else "FAIL: one or more budgets exceeded")
    return ok


def profile_top(label: str, fn: Callable[[], object], limit: int = 5) -> None:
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
    parser = argparse.ArgumentParser(description="Benchmark helm's render and build_state paths.")
    parser.add_argument("--iterations", type=int, default=ITERATIONS)
    parser.add_argument("--warmup", type=int, default=WARMUP)
    parser.add_argument(
        "--profile",
        action="store_true",
        help="also print cProfile top 5 cumulative for one build_state and one 120x40 render",
    )
    args = parser.parse_args(argv)

    with tempfile.TemporaryDirectory(prefix="helm-bench-") as tmp:
        cfg, store = build_fixture(Path(tmp))
        state = fake_state()

        def build() -> object:
            return build_state(cfg, store, now=NOW)

        benches = [
            Bench("render_screen 80x24", lambda: render_screen(state, 80, 24), RENDER_BUDGET_MS),
            Bench("render_screen 120x40", lambda: render_screen(state, 120, 40), RENDER_BUDGET_MS),
            Bench("render_help 80x24", lambda: render_help(state, 80, 24), RENDER_BUDGET_MS),
            Bench("build_state", build, BUILD_BUDGET_MS),
        ]

        print(
            f"fixture · {TASKS} tasks · {LESSONS} progress rows · {EVENTS} events"
            f" · {NOTES} inbox files · weather cached"
        )
        ok = run(benches, args.iterations, args.warmup)

        if args.profile:
            profile_top("build_state", build)
            profile_top(
                "render_screen 120x40",
                lambda: render_screen(state, 120, 40),
            )

        store.close()
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
