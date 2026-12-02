from __future__ import annotations

import asyncio
from datetime import datetime

from textual import events
from textual.app import App, ComposeResult
from textual.containers import Horizontal
from textual.widgets import Input, Static

from .config import Config
from .flow import (
    add_note,
    add_task,
    build_state,
    complete_lesson,
    complete_task,
    fetch_weather,
    free_window,
)
from .render import DARK, MONO, Palette, render_help, render_screen
from .state import Source, State, fake_state
from .store import Store
from .term import ColorMode, color_mode


class HelmApp(App):
    """One screen. Renders a State. Never blocks on the network."""

    CSS_PATH = "theme.tcss"
    TITLE = "helm"
    ENABLE_COMMAND_PALETTE = False

    def __init__(
        self,
        state: State | None = None,
        cfg: Config | None = None,
        store: Store | None = None,
    ) -> None:
        super().__init__()
        self.state = state or fake_state()
        self.cfg = cfg
        self.store = store
        self.palette: Palette = MONO if color_mode() is ColorMode.NONE else DARK
        self.show_help = False
        self.prompt_kind: str | None = None
        self.flash: str | None = None
        self.flash_kind = "ok"
        self.last_refresh: datetime = self.state.now
        self._flash_timer = None

    # ------------------------------------------------------------------ lifecycle
    def compose(self) -> ComposeResult:
        yield Static("", id="screen")
        with Horizontal(id="prompt-row"):
            yield Static("", id="prompt-label")
            yield Input(compact=True, id="prompt-input", disabled=True)
            yield Static("enter saves · esc cancels", id="prompt-hint")

    def on_mount(self) -> None:
        self._paint()
        self.set_interval(15, self._tick)
        self.set_interval(max(60, self._refresh_seconds()), self._auto_refresh)
        self._maybe_fetch_weather()

    def on_unmount(self) -> None:
        if self.store is not None:
            self.store.close()

    def _refresh_seconds(self) -> int:
        return self.cfg.refresh_seconds if self.cfg else 300

    # ------------------------------------------------------------------ painting
    def _paint(self, width: int | None = None, height: int | None = None) -> None:
        size = self.screen.size
        width = width or size.width
        height = height or size.height
        if width <= 0 or height <= 0:
            return
        if self.show_help:
            art = render_help(
                self.state,
                width,
                height,
                palette=self.palette,
            )
        else:
            art = render_screen(
                self.state,
                width,
                height,
                palette=self.palette,
                flash=self.flash,
                flash_kind=self.flash_kind,
                refreshed_at=self.last_refresh,
            )
        self.query_one("#screen", Static).update(art)

    def _set_flash(self, text: str, kind: str = "ok") -> None:
        self.flash = text
        self.flash_kind = kind
        self._paint()
        if self._flash_timer is not None:
            self._flash_timer.stop()
        self._flash_timer = self.set_timer(4, self._clear_flash)

    def _clear_flash(self) -> None:
        self.flash = None
        self._paint()

    def on_resize(self, event: events.Resize) -> None:
        self._paint(event.size.width, event.size.height)

    def _tick(self) -> None:
        now = datetime.now()
        if now.date() != self.state.now.date():
            self.run_worker(self.action_refresh())
            return
        self.state.now = now
        current, nxt, free = free_window(self.state.events, now)
        self.state.current_event = current
        self.state.next_event = nxt
        self.state.free_minutes = free
        self.state.free_blocks = [
            (max(start, now), end) for start, end in self.state.free_blocks if end > now
        ]
        self._paint()

    # ------------------------------------------------------------------ data
    async def action_refresh(self) -> None:
        if self.cfg is None or self.store is None:
            self._set_flash("demo mode")
            return
        self.state = build_state(self.cfg, self.store)
        self.last_refresh = self.state.now
        self.flash = None
        self._paint()
        self._maybe_fetch_weather()

    def _auto_refresh(self) -> None:
        self.run_worker(self.action_refresh())

    def _maybe_fetch_weather(self) -> None:
        if self.cfg is None or self.store is None:
            return
        source = self.state.sources.get("weather")
        if source is not None and source.ok and (source.age_seconds or 0) < 1800:
            return
        self.run_worker(self._fetch_weather(), name="weather", exclusive=True)

    async def _fetch_weather(self) -> None:
        if self.cfg is None or self.store is None:
            return
        current, detail = await asyncio.to_thread(fetch_weather, self.cfg)
        if current == "—":
            return
        self.store.cache_set("weather.current", current)
        self.store.cache_set("weather.detail", detail)
        self.state.weather = current
        self.state.weather_detail = detail
        self.state.sources["weather"] = Source("weather", age_seconds=0)
        self._paint()

    # ------------------------------------------------------------------ actions
    async def action_done(self) -> None:
        action = self.state.do_now
        if action is None:
            self._set_flash("nothing pending")
            return
        if self.cfg is None or self.store is None:
            self._set_flash("demo mode")
            return

        message = "not found"
        if action.kind == "job":
            self.store.mark_done(self.state.now.date(), "job")
            message = "✓ jobs checked"
        elif action.kind == "task":
            if complete_task(self.cfg.tasks_path, action.title, action.line):
                message = "✓ task done"
        elif action.kind == "lesson":
            lesson_id = action.id.split(":", 1)[1] if ":" in action.id else ""
            if complete_lesson(self.cfg.progress_path, lesson_id):
                message = "✓ lesson done"
        else:
            message = "complete it in the source"
        await self.action_refresh()
        self._set_flash(message, "ok" if message.startswith("✓") else "bad")

    async def action_add(self) -> None:
        self._begin_prompt("task")

    async def action_note(self) -> None:
        self._begin_prompt("note")

    def action_help(self) -> None:
        self.show_help = not self.show_help
        self._paint()

    # ------------------------------------------------------------------ prompt
    def _begin_prompt(self, kind: str) -> None:
        if self.prompt_kind is not None:
            return
        self.prompt_kind = kind
        label = self.query_one("#prompt-label", Static)
        label.update("+ task" if kind == "task" else "+ note")
        prompt = self.query_one("#prompt-input", Input)
        prompt.disabled = False
        prompt.value = ""
        prompt.placeholder = "what needs doing?" if kind == "task" else "what is on your mind?"
        self.query_one("#prompt-row").display = True
        prompt.focus()
        self._paint()

    def _end_prompt(self) -> None:
        self.prompt_kind = None
        self.query_one("#prompt-row").display = False
        prompt = self.query_one("#prompt-input", Input)
        prompt.disabled = True
        prompt.value = ""
        self.set_focus(None)
        self._paint()

    async def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id != "prompt-input":
            return
        value = event.value.strip()
        kind = self.prompt_kind
        self._end_prompt()
        if not value or self.cfg is None:
            return
        if kind == "task":
            add_task(self.cfg.tasks_path, value)
            await self.action_refresh()
            self._set_flash(f"✓ added · {self.state.open_tasks} open")
        elif kind == "note":
            path = add_note(self.cfg.inbox_path, value)
            await self.action_refresh()
            self._set_flash(f"✓ noted · {path.name}")

    # ------------------------------------------------------------------ keys
    async def on_key(self, event: events.Key) -> None:
        if self.show_help:
            self.show_help = False
            self._paint()
            event.stop()
            return

        if self.prompt_kind is not None:
            if event.key == "escape":
                self._end_prompt()
                event.stop()
            return

        key = event.key
        if key == "q":
            self.exit()
        elif key == "r":
            await self.action_refresh()
        elif key == "d":
            await self.action_done()
        elif key == "a":
            await self.action_add()
        elif key == "n":
            await self.action_note()
        elif key in {"question_mark", "?"}:
            self.action_help()
        else:
            return
        event.stop()
