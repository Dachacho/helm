"""The command palette's catalogue. Plain data; the app runs the action ids."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

from .model import View


@dataclass(frozen=True)
class Command:
    action: str
    title: str
    note: str = ""
    key: str = ""


def has_selection(view: View, cursor: int) -> bool:
    return 0 <= cursor < len(view.rows)


def build_commands(view: View, cursor: int, timer: bool = False) -> tuple[Command, ...]:
    selected = has_selection(view, cursor)
    commands: list[Command] = [
        Command("add", "add a line", "type like you talk", "a"),
        Command("edit", "edit selected", "title, date, tags", "⏎"),
        Command("done", "mark selected done", "logs a move", "d"),
        Command("focus", "focus 25", "timer on selected", "f"),
        Command("focus15", "focus 15", "a short block"),
        Command("focus50", "focus 50", "a deep block"),
    ]
    if timer:
        commands += [
            Command("pause", "pause or resume", "keep the block", "space"),
            Command("cancel", "cancel timer", "nothing logged", "esc"),
        ]
    if selected:
        commands += [
            Command("today", "schedule today", "all-day"),
            Command("tomorrow", "schedule tomorrow", "all-day"),
            Command("clear", "clear the date", "back to someday"),
            Command("next", "mark next", "moves to the front"),
            Command("wait", "mark waiting", "blocked on someone"),
            Command("someday", "mark someday", "off the agenda"),
            Command("delete", "delete selected", "u brings it back", "⌫"),
        ]
    commands += [
        Command("undo", "undo last change", "edits, deletes, completions", "u"),
        Command("refresh", "refresh", "rebuild the view", "r"),
        Command("help", "keys and parser", "what this screen can do", "?"),
        Command("quit", "quit", "back to the terminal", "q"),
    ]
    return tuple(commands)


def filter_commands(commands: tuple[Command, ...], query: str) -> tuple[Command, ...]:
    needle = query.strip().lower()
    if not needle:
        return commands
    words = needle.split()
    scored: list[tuple[int, int, Command]] = []
    for index, command in enumerate(commands):
        haystack = f"{command.title} {command.note} {command.action}".lower()
        if all(word in haystack for word in words):
            # Prefer a title prefix, then earlier entries.
            rank = 0 if command.title.lower().startswith(needle) else 1
            scored.append((rank, index, command))
    scored.sort(key=lambda entry: (entry[0], entry[1]))
    return tuple(command for _, _, command in scored)


def tomorrow_label(view: View) -> str:
    return f"{(view.now + timedelta(days=1)):%a %d %b}".lower()
