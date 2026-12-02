from __future__ import annotations

from rich.table import Table
from rich.text import Text
from textual.app import App, ComposeResult
from textual.containers import Vertical
from textual.widgets import Rule, Static

from .state import State, fake_state

BG = "#0B0C0E"
TEXT = "#E8E8E3"
MUTED = "#9A9FA8"
FAINT = "#3A3F47"
ACCENT = "#E5B567"


def label(text: str) -> Text:
    return Text(text.upper(), style=f"bold {MUTED}")


def two_col(left: Text, right: Text) -> Table:
    grid = Table.grid(expand=True, padding=(0, 2))
    grid.add_column(ratio=1)
    grid.add_column(ratio=1)
    grid.add_row(left, right)
    return grid


def top_bar(state: State) -> Table:
    grid = Table.grid(expand=True, padding=(0, 2))
    grid.add_column(justify="left")
    grid.add_column(justify="right")
    grid.add_row(
        Text("helm", style=f"bold {TEXT}"),
        Text(f"{state.now:%a %d %b · %H:%M} · {state.age}", style=MUTED),
    )
    return grid


def today_block(state: State) -> Text:
    text = label("Today")
    if not state.events:
        text.append("\n— nothing today", style=FAINT)
        return text
    for event in state.events[:5]:
        text.append("\n")
        text.append(event.start.strftime("%H:%M"), style=ACCENT)
        text.append("  ")
        text.append(event.title, style=f"bold {TEXT}")
        text.append(f" · {event.duration_min}m", style=MUTED)
    return text


def conditions_block(state: State) -> Text:
    text = label("Conditions")
    text.append("\n")
    text.append(state.weather, style=f"bold {TEXT}")
    text.append("\n")
    text.append(state.weather_detail, style=MUTED)
    return text


def do_now_block(state: State) -> Text:
    text = label("Do now")
    text.append("\n")
    action = state.do_now
    if action is None:
        text.append("— nothing pressing", style=FAINT)
        return text
    text.append("● ", style=ACCENT)
    text.append(action.title, style=f"bold {TEXT}")
    text.append("\n   ")
    text.append(action.reason, style=MUTED)
    return text


def then_block(state: State) -> Text:
    text = Text("\n")
    text.append_text(label("Then"))
    for action in state.then[:2]:
        text.append("\n")
        text.append("○ ", style=MUTED)
        text.append(action.title, style=TEXT)
        if action.minutes:
            text.append(f" · {action.minutes}m", style=MUTED)
    return text


def rotting_block(state: State) -> Text:
    text = label("Rotting")
    if not state.rotting:
        text.append("\n— nothing stale", style=FAINT)
        return text
    for item in state.rotting[:3]:
        text.append("\n")
        text.append("· ", style=FAINT)
        text.append(item, style=MUTED)
    return text


def momentum_block(state: State) -> Text:
    momentum = state.momentum
    text = label("Momentum")
    text.append("\n")
    text.append(f"{momentum.lessons_done}/{momentum.lessons_total} lessons", style=TEXT)
    text.append(" · ", style=FAINT)
    text.append(f"{momentum.commits_week} commits", style=TEXT)
    text.append("\n")
    text.append(f"{momentum.tasks_done} tasks", style=TEXT)
    text.append(" · ", style=FAINT)
    text.append(f"{momentum.days_active} days active", style=TEXT)
    return text


def footer() -> Text:
    text = Text()
    keys = [
        ("a", "add"),
        ("d", "done"),
        ("n", "note"),
        ("r", "refresh"),
        ("R", "regenerate"),
        (":", "command"),
        ("?", "help"),
    ]
    for index, (key, name) in enumerate(keys):
        if index:
            text.append("   ", style=FAINT)
        text.append(key, style=f"bold {ACCENT}")
        text.append(f" {name}", style=MUTED)
    return text


class HelmApp(App):
    CSS = """
    Screen {
        background: #0B0C0E;
        color: #E8E8E3;
    }
    #top {
        height: 1;
        width: 1fr;
        padding: 0 2;
    }
    #body {
        height: 1fr;
        padding: 0 2;
    }
    #body Static {
        width: 1fr;
    }
    #footer {
        height: 1;
        width: 1fr;
        padding: 0 2;
    }
    Rule {
        color: #3A3F47;
        margin: 0;
    }
    """

    BINDINGS = [("q", "quit", "Quit")]

    def __init__(self, state: State | None = None) -> None:
        super().__init__()
        self.state = state or fake_state()

    def on_mount(self) -> None:
        self.title = "helm"

    def compose(self) -> ComposeResult:
        yield Static(top_bar(self.state), id="top")
        yield Rule()
        with Vertical(id="body"):
            yield Static(two_col(today_block(self.state), conditions_block(self.state)))
            yield Rule()
            yield Static(do_now_block(self.state))
            yield Static(then_block(self.state))
            yield Rule()
            yield Static(two_col(rotting_block(self.state), momentum_block(self.state)))
        yield Rule()
        yield Static(footer(), id="footer")
