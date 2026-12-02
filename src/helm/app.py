from __future__ import annotations

from rich.console import Group
from rich.table import Table
from rich.text import Text
from textual.app import App, ComposeResult
from textual.containers import Vertical
from textual.widgets import Static

from .state import State, fake_state

BG = "#0B0C0E"
HEADER = "#111317"
PANEL = "#14171C"
TEXT = "#E8E8E3"
MUTED = "#A7ACB5"
FAINT = "#4A4F57"
ACCENT = "#E5B567"


def truncate(value: str, width: int) -> str:
    return value if len(value) <= width else value[: width - 1] + "…"


def dot_label(title: str) -> Text:
    text = Text()
    text.append("● ", style=ACCENT)
    text.append(title.upper(), style=f"bold {MUTED}")
    return text


def header(state: State) -> Table:
    grid = Table.grid(expand=True, padding=(0, 2))
    grid.add_column(justify="left")
    grid.add_column(justify="center")
    grid.add_column(justify="right")
    grid.add_row(
        Text("helm", style=f"bold {TEXT}"),
        Text(state.now.strftime("%a %d %b · %H:%M"), style=MUTED),
        Text(f"{state.weather} · {state.age}", style=MUTED),
    )
    return grid


def hero(state: State) -> Group:
    action = state.do_now
    grid = Table.grid(expand=True)
    grid.add_column(ratio=1)
    grid.add_column(justify="right")
    grid.add_row(dot_label("Now"), Text(f"{action.minutes} min" if action and action.minutes else "", style=MUTED))

    body = Text()
    if action is None:
        body.append("— nothing pressing", style=FAINT)
    else:
        body.append(action.title, style=f"bold {TEXT}")
        body.append("\n")
        body.append(action.reason, style=MUTED)
    return Group(grid, body)


def next_block(state: State) -> Text:
    text = dot_label("Next")
    for action in state.then[:2]:
        text.append("\n  ")
        text.append("○ ", style=MUTED)
        text.append(truncate(action.title, 56), style=TEXT)
        if action.minutes:
            text.append(f"  {action.minutes}m", style=MUTED)
    return text


def today_block(state: State) -> Group:
    label = dot_label("Today")
    if not state.events:
        return Group(label, Text("— nothing today", style=FAINT))

    grid = Table.grid(expand=True)
    grid.add_column(width=2)
    grid.add_column(width=6)
    grid.add_column(ratio=1)
    grid.add_column(justify="right", width=4)
    for event in state.events[:3]:
        grid.add_row(
            Text(""),
            Text(event.start.strftime("%H:%M"), style=ACCENT),
            Text(truncate(event.title, 50), style=TEXT),
            Text(f"{event.duration_min}m", style=MUTED),
        )

    parts: list = [label, grid]
    if state.weather_detail:
        parts.append(Text(f"  {state.weather_detail}", style=FAINT))
    return Group(*parts)


def slipping_block(state: State) -> Text:
    text = dot_label("Slipping")
    if not state.rotting:
        text.append("\n  — nothing stale", style=FAINT)
        return text
    for item in state.rotting[:2]:
        text.append("\n  ! ", style=ACCENT)
        text.append(item, style=MUTED)
    return text


def momentum_block(state: State) -> Group:
    momentum = state.momentum
    grid = Table.grid(expand=True)
    cols = [
        (f"{momentum.lessons_done}/{momentum.lessons_total}", "lessons"),
        (str(momentum.commits_week), "commits"),
        (str(momentum.tasks_done), "tasks"),
        (str(momentum.days_active), "days"),
    ]
    grid.add_column(width=2)
    for _ in cols:
        grid.add_column(justify="left", ratio=1)
    grid.add_row(
        Text(""),
        *[
            Text.assemble((value, f"bold {TEXT}"), (f" {label}", MUTED))
            for value, label in cols
        ],
    )
    return Group(dot_label("Momentum"), grid)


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
    #header {
        height: 1;
        width: 1fr;
        padding: 0 2;
        background: #111317;
    }
    #main {
        height: 1fr;
        padding: 1 2 0 2;
    }
    #hero {
        width: 1fr;
        background: #14171C;
        border-left: solid #E5B567;
        padding: 0 2;
        margin-bottom: 1;
    }
    .section {
        width: 1fr;
        margin-top: 1;
    }
    #footer {
        height: 1;
        width: 1fr;
        padding: 0 2;
        background: #111317;
    }
    """

    BINDINGS = [("q", "quit", "Quit")]

    def __init__(self, state: State | None = None) -> None:
        super().__init__()
        self.state = state or fake_state()

    def on_mount(self) -> None:
        self.title = "helm"

    def compose(self) -> ComposeResult:
        yield Static(header(self.state), id="header")
        with Vertical(id="main"):
            yield Static(hero(self.state), id="hero")
            yield Static(next_block(self.state), classes="section")
            yield Static(today_block(self.state), classes="section")
            yield Static(slipping_block(self.state), classes="section")
            yield Static(momentum_block(self.state), classes="section")
        yield Static(footer(), id="footer")
