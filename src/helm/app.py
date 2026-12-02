"""The Textual shell: one screen, an editable agenda, a timer, a receipt.

It renders a `View` and never reads the network. The only I/O on the UI thread
is a tiny local SQLite write; refreshes build their own connection off-thread.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import replace
from datetime import datetime, timedelta

from textual import events
from textual.app import App, ComposeResult
from textual.widgets import Static

from .config import Config
from .editor.commands import build_commands, filter_commands
from .editor.edit import (
    Cursor,
    backspace,
    delete,
    end,
    home,
    insert,
    kill_line,
    kill_word,
    move_left,
    move_right,
    word_left,
    word_right,
)
from .editor.focus import (
    elapsed_minutes,
    pause_timer,
    resume_timer,
    start_timer,
)
from .editor.model import EditState, Focus, Row, TimerState, View
from .editor.service import Agenda
from .flow import fetch_weather
from .store import Store
from .term import ColorMode, color_mode
from .theme import DARK, MONO, Palette
from .ui import Overlay, OverlayItem, render_help, render_view

REFRESH_TICK = 15
DONE_GUARD_SECONDS = 1.0
DONE_BURST = 4
DONE_BURST_WINDOW = 10.0


class HelmApp(App):
    CSS_PATH = "theme.tcss"
    TITLE = "helm"
    ENABLE_COMMAND_PALETTE = False

    def __init__(
        self,
        view: View | None = None,
        agenda: Agenda | None = None,
        cfg: Config | None = None,
        store: Store | None = None,
    ) -> None:
        super().__init__()
        self.cfg = cfg
        self.store = store
        self.agenda = agenda
        if self.agenda is None and self.cfg is not None:
            self.store = self.store or Store(self.cfg.db_path)
            self.agenda = Agenda(self.store, self.cfg)
        if view is None:
            if self.agenda is not None:
                view = self.agenda.view()
            else:
                from .editor.demo import demo_view

                view = demo_view()
        self.view = view
        self.palette: Palette = MONO if color_mode() is ColorMode.NONE else DARK
        self.cursor = 0
        self.mode = "normal"  # normal | edit | palette | help
        self.edit: EditState | None = None
        self.edit_buffer = Cursor()
        self.new_edit = False
        self.timer: TimerState | None = None
        self._deadline: datetime | None = None
        self.flash: str | None = None
        self.flash_kind = "ok"
        self._flash_handle = None
        self._selected_id: str | None = None
        self._last_done_at = 0.0
        self._done_times: list[float] = []
        self._ticks = 0
        self._closing = False
        self.overlay: Overlay | None = None
        self._commands = ()
        self._palette_cursor = Cursor()
        self._filtered = ()
        self._palette_index = 0

    # ------------------------------------------------------------------ lifecycle
    def compose(self) -> ComposeResult:
        yield Static("", id="screen")

    def on_mount(self) -> None:
        self._paint()
        self.set_interval(1, self._tick)
        self.set_interval(max(60, self.cfg.refresh_seconds if self.cfg else 300), self._auto_refresh)
        self._maybe_fetch_weather()

    def on_unmount(self) -> None:
        self._closing = True
        if self.store is not None:
            self.store.close()

    def on_resize(self, event: events.Resize) -> None:
        self._paint(event.size.width, event.size.height)

    # ------------------------------------------------------------------ painting
    def _paint(self, width: int | None = None, height: int | None = None) -> None:
        if not self.is_mounted:
            return
        size = self.screen.size
        width = width or size.width
        height = height or size.height
        if width <= 0 or height <= 0:
            return
        try:
            screen = self.query_one("#screen", Static)
        except Exception:  # noqa: BLE001 - the widget tree is not ready yet
            return
        if self.mode == "help":
            art = render_help(self.view, width, height, palette=self.palette)
        else:
            art = render_view(
                self.view,
                width,
                height,
                cursor=self.cursor,
                edit=self.edit,
                timer=self.timer,
                flash=self.flash,
                flash_kind=self.flash_kind,
                palette=self.palette,
                overlay=self.overlay if self.mode == "palette" else None,
            )
        screen.update(art)

    def _set_flash(self, text: str, kind: str = "ok") -> None:
        self.flash = text
        self.flash_kind = kind
        self._paint()
        if self._flash_handle is not None:
            self._flash_handle.stop()
        self._flash_handle = self.set_timer(4, self._clear_flash)

    def _clear_flash(self) -> None:
        self.flash = None
        self._paint()

    def _tick(self) -> None:
        if self.timer is not None and self.timer.running:
            self.timer = self._timer_now()
            if self.timer.done:
                self._finish_timer()
                return
            self._paint()
        self._ticks += 1
        if self._ticks % REFRESH_TICK == 0:
            now = datetime.now()
            if now.date() != self.view.now.date():
                self.run_worker(self._refresh(), name="rollover", exclusive=True)
                return
            self.view = replace(self.view, now=now)
            self._paint()

    # ------------------------------------------------------------------ data
    def _build_view_off_thread(self, focus_index: int) -> View:
        assert self.cfg is not None
        worker = Store(self.cfg.db_path)
        try:
            agenda = Agenda(worker, self.cfg)
            return agenda.view(focus_index=focus_index)
        finally:
            worker.close()

    async def _refresh(self, announce: bool = False) -> None:
        if self.agenda is None:
            self._set_flash("demo mode", "quiet")
            return
        if self.cfg is None:
            # A caller supplied an Agenda; read it directly.
            self.view = self.agenda.view()
        else:
            try:
                self.view = await asyncio.to_thread(
                    self._build_view_off_thread, getattr(self, "focus_index", 0)
                )
            except Exception:  # noqa: BLE001 - a broken source must not kill the screen
                self._set_flash("refresh failed", "bad")
                return
        self._clamp_cursor()
        self._paint()
        if announce:
            self._set_flash(f"refreshed {self.view.now:%H:%M}")

    def _auto_refresh(self) -> None:
        self.run_worker(self._refresh(), name="refresh", exclusive=True)

    def _clamp_cursor(self) -> None:
        rows = len(self.view.rows)
        if rows == 0:
            self.cursor = 0
        elif self.cursor >= rows:
            self.cursor = rows - 1
        elif self.cursor < 0:
            self.cursor = 0
        if self._selected_id is not None:
            for index, row in enumerate(self.view.rows):
                if row.item_id == self._selected_id:
                    self.cursor = index
                    break
        self._selected_id = None

    # ------------------------------------------------------------------ weather
    def _maybe_fetch_weather(self) -> None:
        if self.cfg is None or self.store is None:
            return
        age = self.store.cache_age_seconds("weather.current")
        if age is not None and age < 1800:
            return
        self.run_worker(self._fetch_weather(), name="weather", exclusive=True)

    async def _fetch_weather(self) -> None:
        if self.cfg is None or self.store is None:
            return
        current, detail = await asyncio.to_thread(fetch_weather, self.cfg)
        if self._closing or current == "—":
            return
        self.store.cache_set("weather.current", current)
        self.store.cache_set("weather.detail", detail)
        self.view = replace(self.view, weather=current, weather_detail=detail, weather_age=0)
        self._paint()

    # ------------------------------------------------------------------ selection
    def _selected_row(self) -> Row | None:
        if 0 <= self.cursor < len(self.view.rows):
            return self.view.rows[self.cursor]
        return None

    def _move_cursor(self, delta: int) -> None:
        rows = len(self.view.rows)
        if rows == 0:
            return
        self.cursor = max(0, min(rows - 1, self.cursor + delta))
        self._paint()

    def _focus_for_row(self, row: Row) -> Focus:
        return Focus(
            key=f"item:{row.item_id}",
            title=row.title,
            reason=row.meta or "selected",
            kind=row.kind,
            minutes=row.minutes or 25,
            item_id=row.item_id,
        )

    # ------------------------------------------------------------------ timer
    def _start_focus(self, minutes: int | None = None) -> None:
        if self.timer is not None:
            self._toggle_pause()
            return
        row = self._selected_row()
        if row is not None and row.kind == "event":
            self._set_flash("appointments aren't moves", "quiet")
            return
        focus = self._focus_for_row(row) if row is not None else self.view.focus
        if focus is None:
            self._set_flash("nothing to focus on", "quiet")
            return
        self.timer = start_timer(focus, minutes)
        self._deadline = datetime.now() + timedelta(seconds=self.timer.remaining)
        self._set_flash(f"▶ {self.timer.remaining // 60}m · {focus.title}")

    def _timer_now(self) -> TimerState:
        assert self.timer is not None
        if self._deadline is None:
            return self.timer
        remaining = max(0, int((self._deadline - datetime.now()).total_seconds()))
        return replace(
            self.timer,
            remaining=remaining,
            running=remaining > 0,
            done=remaining == 0,
        )

    def _toggle_pause(self) -> None:
        if self.timer is None:
            return
        if self.timer.done:
            self.timer = None
            self._deadline = None
            self._paint()
            return
        if self.timer.running:
            self.timer = pause_timer(self._timer_now())
            self._deadline = None
        else:
            self.timer = resume_timer(self.timer)
            self._deadline = datetime.now() + timedelta(seconds=self.timer.remaining)
        self._set_flash("paused" if not self.timer.running else "running")

    def _cancel_timer(self) -> None:
        if self.timer is None:
            return
        self.timer = None
        self._deadline = None
        self._set_flash("timer cancelled", "quiet")

    def _finish_timer(self) -> None:
        timer = self.timer
        self.timer = None
        self._deadline = None
        if timer is None:
            return
        minutes = max(1, round(timer.total / 60))
        if self.agenda is not None:
            try:
                if timer.item_id:
                    self.agenda.complete(timer.item_id, minutes)
                elif timer.lesson_id:
                    self.agenda.complete_focus(
                        Focus(
                            key=f"lesson:{timer.lesson_id}",
                            title=timer.title,
                            reason="next lesson",
                            kind="lesson",
                            minutes=minutes,
                            lesson_id=timer.lesson_id,
                        ),
                        minutes,
                    )
                else:
                    self.agenda.log(timer.title, minutes, kind=timer.kind)
            except Exception:  # noqa: BLE001 - a failed write must not kill the app
                self._set_flash("could not log it", "bad")
                return
        self._set_flash(f"✓ {minutes}m logged · u undo")
        self.run_worker(self._refresh(), name="focus-done", exclusive=True)

    # ------------------------------------------------------------------ actions
    def _begin_add(self) -> None:
        if self.agenda is None:
            self._set_flash("demo mode", "quiet")
            return
        self.mode = "edit"
        self.new_edit = True
        self.edit_buffer = Cursor()
        self.edit = EditState(item_id=None, buffer="", cursor=0)
        self.cursor = len(self.view.rows)
        self._paint()

    def _begin_edit(self) -> None:
        row = self._selected_row()
        if row is None:
            self._begin_add()
            return
        if self.agenda is None:
            self._set_flash("demo mode", "quiet")
            return
        self.mode = "edit"
        self.new_edit = False
        self.edit_buffer = Cursor(row.title, len(row.title))
        self.edit = EditState(item_id=row.item_id, buffer=row.title, cursor=len(row.title))
        self._paint()

    def _sync_edit(self) -> None:
        self.edit = EditState(
            item_id=self.edit.item_id if self.edit else None,
            buffer=self.edit_buffer.buffer,
            cursor=self.edit_buffer.pos,
            section="open",
        )

    def _cancel_edit(self) -> None:
        self.mode = "normal"
        self.edit = None
        self.edit_buffer = Cursor()
        self._clamp_cursor()
        self._paint()

    def _save_edit(self) -> None:
        edit = self.edit
        if edit is None:
            self._cancel_edit()
            return
        text = self.edit_buffer.buffer.strip()
        if not text:
            self._cancel_edit()
            return
        if self.agenda is None:
            self._set_flash("demo mode", "quiet")
            self._cancel_edit()
            return
        try:
            if edit.item_id is None:
                item = self.agenda.add(text)
                message = "✓ added"
            else:
                item = self.agenda.update(edit.item_id, text)
                message = "✓ saved"
        except Exception:  # noqa: BLE001 - never take the screen down for a write
            self._set_flash("could not save", "bad")
            return
        self.mode = "normal"
        self.edit = None
        self.edit_buffer = Cursor()
        if item is not None:
            self._selected_id = item.id
        self._set_flash(message)
        self.run_worker(self._refresh(), name="save", exclusive=True)

    def _done(self) -> None:
        row = self._selected_row()
        if row is None:
            self._set_flash("nothing queued", "quiet")
            return
        if self.agenda is None:
            self._set_flash("demo mode", "quiet")
            return
        now = time.monotonic()
        if now - self._last_done_at < DONE_GUARD_SECONDS:
            self._set_flash("one at a time", "quiet")
            return
        self._done_times = [stamp for stamp in self._done_times if now - stamp < DONE_BURST_WINDOW]
        if len(self._done_times) >= DONE_BURST:
            self._set_flash("paused · u undo", "quiet")
            return
        minutes = row.minutes or 0
        if self.timer is not None and self.timer.item_id == row.item_id:
            self.timer = self._timer_now()
            minutes = elapsed_minutes(self.timer)
            self.timer = None
            self._deadline = None
        try:
            if row.kind == "event":
                # A meeting is attended, not a "move" in the receipt.
                self.agenda.set_state(row.item_id, "DONE")
                self._set_flash("✓ done · u undo")
                self.run_worker(self._refresh(), name="done", exclusive=True)
                return
            self.agenda.complete(row.item_id, max(0, minutes))
        except Exception:  # noqa: BLE001
            self._set_flash("could not complete it", "bad")
            return
        self._last_done_at = now
        self._done_times.append(now)
        message = f"✓ {minutes}m logged · u undo" if minutes else "✓ done · u undo"
        self._selected_id = row.item_id
        self._set_flash(message)
        self.run_worker(self._refresh(), name="done", exclusive=True)

    def _undo(self) -> None:
        if self.agenda is None:
            self._set_flash("demo mode", "quiet")
            return
        label = self.agenda.undo()
        if label is None:
            self._set_flash("nothing to undo", "quiet")
            return
        self._set_flash(f"↶ {label}")
        self.run_worker(self._refresh(), name="undo", exclusive=True)

    def _cycle_state(self) -> None:
        row = self._selected_row()
        if row is None or self.agenda is None:
            return
        order = ["TODO", "NEXT", "WAIT", "SOMEDAY"]
        state = order[(order.index(row.state) + 1) % len(order)] if row.state in order else "NEXT"
        self.agenda.set_state(row.item_id, state)
        self._selected_id = row.item_id
        self._set_flash(f"{state.lower()}")
        self.run_worker(self._refresh(), name="state", exclusive=True)

    def _schedule(self, word: str) -> None:
        row = self._selected_row()
        if row is None or self.agenda is None:
            return
        if word == "clear":
            self.agenda.clear_due(row.item_id)
        else:
            day = self.view.now.date() + (
                timedelta(days=1) if word == "tomorrow" else timedelta()
            )
            due = datetime.combine(day, datetime.min.time())
            self.agenda.schedule(row.item_id, due)
        self._selected_id = row.item_id
        self._set_flash(f"→ {word}")
        self.run_worker(self._refresh(), name="schedule", exclusive=True)

    def _delete(self) -> None:
        row = self._selected_row()
        if row is None or self.agenda is None:
            return
        self.agenda.delete(row.item_id)
        self._set_flash("deleted · u undo")
        self.run_worker(self._refresh(), name="delete", exclusive=True)

    # ------------------------------------------------------------------ palette
    def _open_palette(self) -> None:
        self.mode = "palette"
        self._palette_cursor = Cursor()
        self._refresh_palette()

    def _refresh_palette(self) -> None:
        commands = build_commands(self.view, self.cursor, timer=self.timer is not None)
        self._commands = commands
        self._filtered = filter_commands(commands, self._palette_cursor.buffer)
        items = tuple(
            OverlayItem(key=command.key or "·", title=command.title, note=command.note)
            for command in self._filtered[:8]
        )
        selected = min(self._palette_index, max(0, len(items) - 1))
        self._palette_index = selected
        self.overlay = Overlay(
            query=self._palette_cursor.buffer,
            items=items,
            selected=selected,
        )
        self._paint()

    def _close_palette(self) -> None:
        self.mode = "normal"
        self.overlay = None
        self._paint()

    def _run_selected(self) -> None:
        if not self._filtered:
            self._close_palette()
            return
        command = self._filtered[min(self._palette_index, len(self._filtered) - 1)]
        self._close_palette()
        action = command.action
        if action == "add":
            self._begin_add()
        elif action == "edit":
            self._begin_edit()
        elif action == "done":
            self._done()
        elif action == "focus":
            self._start_focus(None)
        elif action == "focus15":
            self._start_focus(15)
        elif action == "focus50":
            self._start_focus(50)
        elif action == "pause":
            self._toggle_pause()
        elif action == "cancel":
            self._cancel_timer()
        elif action == "today":
            self._schedule("today")
        elif action == "tomorrow":
            self._schedule("tomorrow")
        elif action == "clear":
            self._schedule("clear")
        elif action == "next":
            self._set_selected_state("NEXT")
        elif action == "wait":
            self._set_selected_state("WAIT")
        elif action == "someday":
            self._set_selected_state("SOMEDAY")
        elif action == "delete":
            self._delete()
        elif action == "undo":
            self._undo()
        elif action == "refresh":
            self.run_worker(self._refresh(announce=True), name="refresh", exclusive=True)
        elif action == "help":
            self.mode = "help"
            self._paint()
        elif action == "quit":
            self.exit()

    def _set_selected_state(self, state: str) -> None:
        row = self._selected_row()
        if row is None or self.agenda is None:
            return
        self.agenda.set_state(row.item_id, state)
        self._selected_id = row.item_id
        self._set_flash(state.lower())
        self.run_worker(self._refresh(), name="state", exclusive=True)

    # ------------------------------------------------------------------ keys
    async def on_key(self, event: events.Key) -> None:
        if self.mode == "help":
            self.mode = "normal"
            self._paint()
            event.stop()
            return

        if self.mode == "edit":
            self._key_edit(event)
            return

        if self.mode == "palette":
            self._key_palette(event)
            return

        key = event.key
        char = event.character
        if key == "q":
            self.exit()
        elif key == "a":
            self._begin_add()
        elif key == "enter":
            self._begin_edit()
        elif key == "d" or char == "x":
            self._done()
        elif key == "f":
            self._start_focus(None)
        elif key == "space":
            if self.timer is not None:
                self._toggle_pause()
            else:
                self._start_focus(None)
        elif key == "u":
            self._undo()
        elif key == "s":
            self._cycle_state()
        elif key == "r":
            await self._refresh(announce=True)
        elif key in {"question_mark", "?"} or char == "?":
            self.mode = "help"
            self._paint()
        elif key == ":" or char == ":":
            self._open_palette()
        elif key in {"up", "k"}:
            self._move_cursor(-1)
        elif key in {"down", "j"}:
            self._move_cursor(1)
        elif key == "home" or key == "g":
            self.cursor = 0
            self._paint()
        elif key == "end" or key == "G":
            self.cursor = max(0, len(self.view.rows) - 1)
            self._paint()
        elif key == "escape":
            self._cancel_timer()
        else:
            return
        event.stop()

    def _key_edit(self, event: events.Key) -> None:
        key = event.key
        if key == "enter":
            self._save_edit()
        elif key == "escape":
            self._cancel_edit()
        elif key == "backspace":
            self.edit_buffer = backspace(self.edit_buffer)
            self._sync_edit()
            self._paint()
        elif key == "delete":
            self.edit_buffer = delete(self.edit_buffer)
            self._sync_edit()
            self._paint()
        elif key == "left":
            self.edit_buffer = move_left(self.edit_buffer)
            self._sync_edit()
            self._paint()
        elif key == "right":
            self.edit_buffer = move_right(self.edit_buffer)
            self._sync_edit()
            self._paint()
        elif key == "word_left" or key == "ctrl+left":
            self.edit_buffer = word_left(self.edit_buffer)
            self._sync_edit()
            self._paint()
        elif key == "word_right" or key == "ctrl+right":
            self.edit_buffer = word_right(self.edit_buffer)
            self._sync_edit()
            self._paint()
        elif key in {"home", "ctrl+a"}:
            self.edit_buffer = home(self.edit_buffer)
            self._sync_edit()
            self._paint()
        elif key in {"end", "ctrl+e"}:
            self.edit_buffer = end(self.edit_buffer)
            self._sync_edit()
            self._paint()
        elif key == "ctrl+w":
            self.edit_buffer = kill_word(self.edit_buffer)
            self._sync_edit()
            self._paint()
        elif key == "ctrl+u":
            self.edit_buffer = kill_line(self.edit_buffer)
            self._sync_edit()
            self._paint()
        elif event.character and event.character.isprintable():
            self.edit_buffer = insert(self.edit_buffer, event.character)
            self._sync_edit()
            self._paint()
        event.stop()

    def _key_palette(self, event: events.Key) -> None:
        key = event.key
        if key == "escape":
            self._close_palette()
        elif key == "enter":
            self._run_selected()
        elif key in {"up", "ctrl+p"}:
            self._palette_index = max(0, self._palette_index - 1)
            self._refresh_palette()
        elif key in {"down", "ctrl+n"}:
            self._palette_index = min(
                max(0, len(self._filtered) - 1), self._palette_index + 1
            )
            self._refresh_palette()
        elif key == "backspace":
            self._palette_cursor = backspace(self._palette_cursor)
            self._palette_index = 0
            self._refresh_palette()
        elif key == "ctrl+u":
            self._palette_cursor = kill_line(self._palette_cursor)
            self._palette_index = 0
            self._refresh_palette()
        elif event.character and event.character.isprintable():
            self._palette_cursor = insert(self._palette_cursor, event.character)
            self._palette_index = 0
            self._refresh_palette()
        event.stop()
