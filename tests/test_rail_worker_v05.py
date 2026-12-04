"""The rail projection is single-flight: one build at a time, one follow-up.

``asyncio.to_thread`` cannot be cancelled: when the worker coroutine is
cancelled the thread keeps building the rail and the cache. Starting a new
projection on every typing pause therefore stacks builds, and on a 50k note the
cache build that took 0.7 s alone took 6.2 s under the contention. These tests
hold the worker in a gate and prove that a storm of requests produces one
running projection plus at most one follow-up for the newest revision.

The tests never sleep for a fixed time and never assume a worker thread has
started: every step polls the recorded state (``calls``/``active``) or the
shell's own flags (``_projecting``, ``_project_pending``, ``_rail_timer``) with
a generous deadline, and a test drains the shell to quiescence before it counts.
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import pytest

from helm import noteapp as noteapp_module
from helm.note import today_marker
from helm.noteapp import NoteApp
from helm.noterail import Rail

pytestmark = pytest.mark.anyio

#: A loaded CI box may take seconds to schedule a worker thread; polling is
#: free, a fixed sleep is a coin flip.
DEADLINE = 10.0


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def note(tmp_path: Path, count: int = 200) -> Path:
    path = tmp_path / "helm.md"
    lines = [today_marker(datetime.now()), ""]
    lines.extend(f"- [ ] line {index:03d}" for index in range(count))
    lines.append("")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


async def until[T](check: Callable[[], T], message: str, timeout: float = DEADLINE) -> T:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while loop.time() < deadline:
        value = check()
        if value:
            return value
        await asyncio.sleep(0.005)
    raise AssertionError(message)


async def quiescent(app: NoteApp) -> None:
    """Drain the shell: no projection running, none pending, no timer armed.

    A worker's ``finally`` can arm the follow-up timer between two reads, so the
    predicate is polled, then the loop is given one turn and the predicate is
    polled again. No fixed delay is involved.
    """

    def settled() -> bool:
        return not app._projecting and not app._project_pending and app._rail_timer is None

    await until(settled, "the rail never settled")
    await asyncio.sleep(0)
    await until(settled, "the rail never settled")


class Projector:
    """A ``_project`` stand-in: records concurrency, blocks each call on a gate."""

    def __init__(self, gates: list[threading.Event], spare: int = 8) -> None:
        self.gates = gates + [threading.Event() for _ in range(spare)]
        for gate in self.gates[len(gates) :]:
            gate.set()
        self.calls = 0
        self.active = 0
        self.max_active = 0
        self.widths: list[int] = []
        self._lock = threading.Lock()

    def __call__(self, lines: list[str], now: datetime, width: int) -> tuple[Rail, None]:
        with self._lock:
            index = self.calls
            self.calls += 1
            self.active += 1
            self.max_active = max(self.max_active, self.active)
            self.widths.append(width)
        self.gates[index].wait(DEADLINE * 2)
        with self._lock:
            self.active -= 1
        return Rail(()), None


async def test_one_projection_at_a_time_and_exactly_one_follow_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gates = [threading.Event(), threading.Event()]
    projector = Projector(gates)
    monkeypatch.setattr(noteapp_module, "_project", projector)

    app = NoteApp(note(tmp_path))
    async with app.run_test(size=(80, 24)) as pilot:
        await until(
            lambda: projector.calls == 1 and projector.active == 1,
            "the first projection never started",
        )
        assert app._projecting

        # A storm of same-revision, same-width requests queues nothing. The
        # direct calls are synchronous, so no timer is involved yet.
        for _ in range(20):
            app._build_rail()
        assert projector.calls == 1
        assert not app._project_pending

        # The scheduled path too: wait for the timer to fire, then look.
        app._schedule_rail(noteapp_module.RAIL_NOW)
        await until(lambda: app._rail_timer is None, "the scheduled build never fired")
        assert projector.calls == 1
        assert not app._project_pending

        # A newer revision while the first is still running is remembered once.
        app.buffer.insert("x", run=True)
        app._changed()  # arms the 0.25 s rebuild...
        app._schedule_rail(noteapp_module.RAIL_NOW)  # ...replaced by "now"
        await until(lambda: app._project_pending, "the newer revision was not remembered")
        assert projector.calls == 1

        # Release the first: exactly one follow-up starts, for the new revision.
        gates[0].set()
        await until(lambda: projector.calls == 2, "no follow-up projection")
        await until(lambda: projector.active == 1, "the follow-up never entered")
        assert app._project_revision == app._revision

        # The same revision again while the follow-up runs queues nothing.
        for _ in range(10):
            app._build_rail()
        assert projector.calls == 2
        assert not app._project_pending

        gates[1].set()
        await quiescent(app)
        assert projector.calls == 2, "the follow-up was not the last one"
        assert projector.max_active == 1
        assert app.rail_ready
        assert app.render_cache is None  # the fake returns no cache
        await pilot.pause()


async def test_two_resizes_while_projecting_cost_one_extra_projection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gates = [threading.Event()]
    projector = Projector(gates)
    monkeypatch.setattr(noteapp_module, "_project", projector)

    app = NoteApp(note(tmp_path))
    async with app.run_test(size=(80, 24)) as pilot:
        await until(
            lambda: projector.calls == 1 and projector.active == 1,
            "the first projection never started",
        )

        # The mount's resizes arrive while the first projection is running.
        await pilot.resize_terminal(120, 40)
        await pilot.resize_terminal(80, 24)
        await until(lambda: app._project_pending, "the resize was not remembered")
        assert projector.calls == 1

        gates[0].set()
        await until(lambda: projector.calls == 2, "the resize never rebuilt the cache")
        await quiescent(app)
        assert projector.calls == 2, "one follow-up, not one per resize"
        assert projector.max_active == 1
        await pilot.pause()


async def test_a_same_width_resize_queues_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gates = [threading.Event()]
    projector = Projector(gates)
    monkeypatch.setattr(noteapp_module, "_project", projector)

    app = NoteApp(note(tmp_path))
    async with app.run_test(size=(80, 24)) as pilot:
        await until(
            lambda: projector.calls == 1 and projector.active == 1,
            "the first projection never started",
        )

        # A height-only resize keeps the text width, so the cache still fits.
        await pilot.resize_terminal(80, 25)
        await pilot.resize_terminal(80, 24)
        await until(lambda: app._rail_timer is None, "the resize build never fired")
        assert projector.calls == 1
        assert not app._project_pending

        gates[0].set()
        await quiescent(app)
        assert projector.calls == 1
        assert projector.max_active == 1
        await pilot.pause()
