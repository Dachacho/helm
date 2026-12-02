"""Performance budgets for the two hot paths.

`render.py` is pure and must stay far under one frame; `flow.build_state` hits
files, SQLite, and `git log` but must still fit inside the 150 ms first-paint
target. The numbers here are deliberately loose (CI headroom); `scripts/bench.py`
prints the real timings and the tighter budgets.
"""

from __future__ import annotations

import gc
import os
import time
import tracemalloc
from collections.abc import Callable, Iterator
from datetime import datetime, timedelta
from functools import partial
from pathlib import Path

import pytest

from helm.config import Config
from helm.flow import build_state
from helm.render import render_help, render_screen
from helm.state import State, fake_state
from helm.store import Store

NOW = datetime(2026, 12, 2, 10, 4, 0)

TASKS = 30
LESSONS = 40
EVENTS = 10
NOTES = 20


def percentile(samples: list[float], fraction: float) -> float:
    ordered = sorted(samples)
    return ordered[min(len(ordered) - 1, round(fraction * (len(ordered) - 1)))]


def sample_ms(fn: Callable[[], object], iterations: int, warmup: int = 5) -> list[float]:
    """Wall-clock milliseconds per call, after a warmup. Never assert below 1 ms."""
    for _ in range(warmup):
        fn()
    samples: list[float] = []
    for _ in range(iterations):
        started = time.perf_counter_ns()
        fn()
        samples.append((time.perf_counter_ns() - started) / 1_000_000)
    return samples


# ---------------------------------------------------------------------------
# render
# ---------------------------------------------------------------------------

RENDER_CASES = [
    # name, renderer, width, height, p95 budget (ms), median budget (ms)
    ("screen-80x24", render_screen, 80, 24, 50.0, 10.0),
    ("screen-120x40", render_screen, 120, 40, 60.0, 10.0),
    ("help-80x24", render_help, 80, 24, 50.0, 10.0),
]


@pytest.mark.parametrize(
    ("name", "renderer", "width", "height", "p95_budget", "median_budget"),
    RENDER_CASES,
    ids=[case[0] for case in RENDER_CASES],
)
def test_render_stays_within_budget(
    name: str,
    renderer: Callable[..., object],
    width: int,
    height: int,
    p95_budget: float,
    median_budget: float,
) -> None:
    state = fake_state()
    samples = sample_ms(partial(renderer, state, width, height), iterations=40)

    median = percentile(samples, 0.50)
    tail = percentile(samples, 0.95)
    assert tail < p95_budget, f"{name} p95 {tail:.2f}ms > {p95_budget}ms"
    assert median < median_budget, f"{name} median {median:.2f}ms > {median_budget}ms"


def test_render_1000_frames_is_stable_and_quiet() -> None:
    state = fake_state()
    first = render_screen(state, 120, 40)
    expected = first.plain
    expected_spans = [(span.start, span.end, str(span.style)) for span in first.spans]

    frame = first
    for _ in range(1000):
        frame = render_screen(state, 120, 40)

    assert frame.plain == expected
    assert [(span.start, span.end, str(span.style)) for span in frame.spans] == expected_spans


def test_repeated_render_does_not_grow_memory() -> None:
    """Pure rendering should allocate per frame and release it, not accumulate."""
    state = fake_state()
    tracemalloc.start()
    try:
        for _ in range(40):  # let Rich's shared tables settle
            render_screen(state, 120, 40)
        gc.collect()
        baseline = tracemalloc.get_traced_memory()[0]
        for _ in range(300):
            render_screen(state, 120, 40)
        gc.collect()
        grown = tracemalloc.get_traced_memory()[0] - baseline
    finally:
        tracemalloc.stop()

    assert grown < 16 * 1024 * 1024, f"render grew {grown / 1024 / 1024:.1f}MB over 300 frames"


# ---------------------------------------------------------------------------
# build_state
# ---------------------------------------------------------------------------


def write_fixture(cfg: Config) -> None:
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
        stamp = time.time() - (12 - index * 0.5) * 86_400
        os.utime(note, (stamp, stamp))


@pytest.fixture()
def rig(tmp_path: Path) -> Iterator[tuple[Config, Store]]:
    cfg = Config(
        tasks_path=tmp_path / "tasks.md",
        progress_path=tmp_path / "PROGRESS.md",
        inbox_path=tmp_path / "inbox",
        db_path=tmp_path / "helm.db",
        day_end="23:00",
    )
    write_fixture(cfg)
    store = Store(cfg.db_path)
    for index in range(EVENTS):
        start = NOW.replace(hour=9, minute=0) + timedelta(minutes=75 * index)
        store.add_event(f"Commitment {index}", start, 45)
    store.cache_set("weather.current", "3° overcast")
    store.cache_set("weather.detail", "no rain today")
    try:
        yield cfg, store
    finally:
        store.close()


def test_build_state_stays_within_budget(rig: tuple[Config, Store]) -> None:
    cfg, store = rig
    fn = partial(build_state, cfg, store, now=NOW)
    samples = sample_ms(fn, iterations=20, warmup=3)

    median = percentile(samples, 0.50)
    tail = percentile(samples, 0.95)
    assert tail < 500.0, f"build_state p95 {tail:.1f}ms > 500ms"
    assert median < 250.0, f"build_state median {median:.1f}ms > 250ms"


def test_build_state_is_stable_for_a_fixed_now(rig: tuple[Config, Store]) -> None:
    cfg, store = rig
    # The first call inserts today's `opens` row *after* counting it, so
    # days_active lags by one call on a fresh DB. Prime it, then compare.
    build_state(cfg, store, now=NOW)
    first = build_state(cfg, store, now=NOW)
    second = build_state(cfg, store, now=NOW)

    def queue(state: State) -> list[str]:
        return [action.id for action in state.queue]

    assert queue(first) == queue(second)
    assert first.rotting == second.rotting
    assert first.momentum == second.momentum
    assert [event.id for event in first.events] == [event.id for event in second.events]
    assert first.weather == second.weather


def test_state_from_sources_renders_cheaply(rig: tuple[Config, Store]) -> None:
    """The real path end to end: sources -> State -> Text, once, without a budget fight."""
    cfg, store = rig
    state = build_state(cfg, store, now=NOW)
    text = render_screen(state, 80, 24)
    assert text.plain.strip()
    assert "helm" in text.plain
