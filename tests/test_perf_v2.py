"""v2 performance budgets, with CI headroom.

The real numbers and the tight budgets live in `scripts/bench.py`; the asserts
here are several times looser so a loaded CI box never fails a correct change.
Run `PYTHONPATH=src python scripts/bench.py` to see the measured values.

What is asserted:

| path | p95 budget here | measured (bench) |
|---|---|---|
| `render_view` at 60x18, 80x24, 120x40, demo and 200-row stress | 25 ms | 0.7-4.5 ms |
| `Agenda.view(200)` on a real SQLite agenda | 400 ms | 4-6 ms |
| `Agenda.view(1000)` | 1.5 s | 42-60 ms |
| `parse_quick_add` | 1 ms/call | 20 µs |
| `build_receipt` + `sparkline`, 7 days x 100 moves | 15 ms | 0.15 ms |

The fixtures come from the bench script so the two can never drift: one
definition of "stress".
"""

from __future__ import annotations

import importlib.util
import inspect
import socket
import sys
import types
from collections.abc import Callable, Iterator
from functools import partial
from pathlib import Path

import pytest

from helm import ui
from helm.editor import focus as focus_module
from helm.editor import parse as parse_module
from helm.editor import rows as rows_module
from helm.editor.demo import demo_view
from helm.editor.focus import build_receipt, sparkline
from helm.editor.model import View
from helm.editor.parse import parse_quick_add
from helm.editor.service import Agenda
from helm.ui import render_view

BENCH_PATH = Path(__file__).resolve().parents[1] / "scripts" / "bench.py"

RENDER_P95_MS = 25.0
VIEW_SMALL_P95_MS = 400.0
VIEW_LARGE_P95_MS = 1500.0
PARSE_P95_US = 1000.0
RECEIPT_P95_MS = 15.0


def _load_bench() -> types.ModuleType:
    spec = importlib.util.spec_from_file_location("helm_bench", BENCH_PATH)
    if spec is None or spec.loader is None:  # pragma: no cover - defensive
        raise RuntimeError(f"cannot load the benchmark script at {BENCH_PATH}")
    module = importlib.util.module_from_spec(spec)
    # `@dataclass` resolves `sys.modules[cls.__module__]` while executing the
    # module, so register it first or the bench's Bench dataclass blows up.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


bench = _load_bench()


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def p95(fn: Callable[[], object], iterations: int, warmup: int = 10, scale: float = 1.0) -> float:
    """p95 of per-call samples, in milliseconds times `scale`."""
    samples = bench.measure(fn, iterations, warmup)
    return bench.percentile([sample * scale for sample in samples], 0.95)


@pytest.fixture(scope="module")
def views() -> dict[str, View]:
    """The demo day and the 200-row, 30-tag stress day, built once."""
    return {"demo": demo_view(bench.NOW), "stress": bench.stress_view()}


@pytest.fixture(scope="module")
def agendas(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[int, Agenda]]:
    """Real SQLite agendas with 200 and 1000 items. Only `view()` is measured."""
    root = tmp_path_factory.mktemp("perf-v2")
    built = {
        200: bench.build_agenda(root / "small", 200),
        1000: bench.build_agenda(root / "large", 1000),
    }
    try:
        yield {count: agenda for count, (agenda, _store) in built.items()}
    finally:
        for _agenda, store in built.values():
            store.close()


# ---------------------------------------------------------------------------
# fixtures are what they claim to be
# ---------------------------------------------------------------------------


def test_stress_view_is_actually_stress(views: dict[str, View]) -> None:
    stress = views["stress"]
    assert len(stress.rows) == bench.STRESS_ROWS == 200
    assert len({tag for row in stress.rows for tag in row.tags}) == bench.STRESS_TAGS == 30
    assert stress.agenda and stress.open_rows, "both sections must be populated"
    assert stress.focus is not None
    assert stress.receipt.moves > 0


def test_agenda_fixtures_hold_the_items_they_claim(agendas: dict[int, Agenda]) -> None:
    assert agendas[200].store.item_count() == 200
    assert agendas[1000].store.item_count() == 1000


# ---------------------------------------------------------------------------
# render_view
# ---------------------------------------------------------------------------

RENDER_CASES = [
    ("demo", 80, 24),
    ("demo", 120, 40),
    ("demo", 60, 18),
    ("stress", 80, 24),
    ("stress", 120, 40),
    ("stress", 60, 18),
]


@pytest.mark.parametrize(
    ("view_name", "width", "height"),
    RENDER_CASES,
    ids=[f"{name}-{width}x{height}" for name, width, height in RENDER_CASES],
)
def test_render_view_stays_under_a_frame(
    views: dict[str, View], view_name: str, width: int, height: int
) -> None:
    fn = partial(render_view, views[view_name], width, height)
    tail = p95(fn, iterations=40)
    assert tail < RENDER_P95_MS, f"render {view_name} {width}x{height} p95 {tail:.2f}ms"


# ---------------------------------------------------------------------------
# Agenda.view
# ---------------------------------------------------------------------------


def test_agenda_view_200_items_stays_snappy(agendas: dict[int, Agenda]) -> None:
    agenda = agendas[200]
    tail = p95(lambda: agenda.view(now=bench.NOW), iterations=30, warmup=3)
    assert tail < VIEW_SMALL_P95_MS, f"Agenda.view(200) p95 {tail:.1f}ms"


def test_agenda_view_1000_items_stays_within_budget(agendas: dict[int, Agenda]) -> None:
    agenda = agendas[1000]
    tail = p95(lambda: agenda.view(now=bench.NOW), iterations=15, warmup=3)
    assert tail < VIEW_LARGE_P95_MS, f"Agenda.view(1000) p95 {tail:.1f}ms"


# ---------------------------------------------------------------------------
# parser
# ---------------------------------------------------------------------------


def test_parse_quick_add_is_keystroke_cheap() -> None:
    counter = [0]
    texts = bench.PARSE_SAMPLES

    def call() -> object:
        counter[0] += 1
        return parse_quick_add(texts[counter[0] % len(texts)], bench.NOW)

    tail_us = p95(call, iterations=600, warmup=50, scale=1000.0)
    assert tail_us < PARSE_P95_US, f"parse_quick_add p95 {tail_us:.1f}us/call"


# ---------------------------------------------------------------------------
# receipt
# ---------------------------------------------------------------------------


def test_receipt_and_sparkline_stay_cheap() -> None:
    moves = bench.receipt_moves()
    assert len(moves) == bench.RECEIPT_DAYS * bench.RECEIPT_MOVES_PER_DAY == 700
    tail = p95(lambda: sparkline(build_receipt(moves, bench.NOW)), iterations=100)
    assert tail < RECEIPT_P95_MS, f"receipt p95 {tail:.2f}ms"


# ---------------------------------------------------------------------------
# purity: rendering is a pure function of the View
# ---------------------------------------------------------------------------

NETWORK_MARKERS = ("httpx", "urllib", "socket", "requests", "http.client", "subprocess")


@pytest.mark.parametrize(
    "module",
    (ui, focus_module, parse_module, rows_module),
    ids=lambda module: module.__name__,
)
def test_render_path_source_mentions_no_network(module: types.ModuleType) -> None:
    source_path = inspect.getsourcefile(module)
    assert source_path is not None
    source = Path(source_path).read_text(encoding="utf-8")
    for marker in NETWORK_MARKERS:
        assert marker not in source, (
            f"{module.__name__} mentions {marker!r}; the render path stays pure"
        )


def test_ui_source_does_no_file_io() -> None:
    source_path = inspect.getsourcefile(ui)
    assert source_path is not None
    source = Path(source_path).read_text(encoding="utf-8")
    for marker in ("pathlib", "open("):
        assert marker not in source, f"helm.ui mentions {marker!r}; it must not read files"


def test_render_view_opens_no_socket(
    views: dict[str, View], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A View already carries the weather text; painting it must touch nothing."""

    def refuse(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("render_view opened a socket")

    monkeypatch.setattr(socket, "socket", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    for name in ("demo", "stress"):
        assert views[name].weather and views[name].weather != "—"
        text = render_view(views[name], 120, 40)
        assert text.plain.strip(), f"{name} rendered an empty frame"


def test_view_renders_are_deterministic(views: dict[str, View]) -> None:
    """Same View in, same cells and styles out: no clock, no cache, no drift."""
    view = views["stress"]
    first = render_view(view, 120, 40)
    second = render_view(view, 120, 40)
    assert second.plain == first.plain
    assert [(span.start, span.end, str(span.style)) for span in second.spans] == [
        (span.start, span.end, str(span.style)) for span in first.spans
    ]
