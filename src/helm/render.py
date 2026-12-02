"""Pure rendering: State + terminal size -> Rich Text.

No file reads, no network, no widgets. `app.py` only paints what this returns,
and tests render it headlessly at fixed sizes.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from rich.text import Text

from .state import Event, Source, State

PAD_X = 2
RULE = "─"
BAR = "▌"
GUTTER = 4


@dataclass(frozen=True)
class Palette:
    bg: str = "#0B0C0E"
    panel: str = "#14171C"
    text: str = "#E8E8E3"
    muted: str = "#9A9FA8"
    faint: str = "#4A4F57"
    accent: str = "#E5B567"
    danger: str = "#E06C75"
    success: str = "#8FBF7F"
    mono: bool = False

    def style(
        self,
        color: str | None = None,
        *,
        bg: str | None = None,
        bold: bool = False,
        dim: bool = False,
    ) -> str:
        parts: list[str] = []
        if bold:
            parts.append("bold")
        if dim:
            parts.append("dim")
        if not self.mono and color:
            parts.append(color)
        if not self.mono and bg:
            parts.append(f"on {bg}")
        return " ".join(parts)

    @property
    def body(self) -> str:
        return self.style(self.text)

    @property
    def quiet(self) -> str:
        return self.style(self.muted)

    @property
    def whisper(self) -> str:
        return self.style(self.faint)

    @property
    def warm(self) -> str:
        return self.style(self.accent)

    @property
    def warm_bold(self) -> str:
        return self.style(self.accent, bold=True)

    @property
    def strong(self) -> str:
        return self.style(self.text, bold=True)

    @property
    def bad(self) -> str:
        return self.style(self.danger)

    @property
    def good(self) -> str:
        return self.style(self.success)

    @property
    def on_panel(self) -> str:
        return self.style(bg=self.panel)


DARK = Palette()
MONO = Palette(mono=True)


# ---------------------------------------------------------------------------
# text primitives
# ---------------------------------------------------------------------------


def truncate_text(text: Text, width: int) -> Text:
    out = text.copy()
    if width <= 0:
        return Text("")
    if out.cell_len > width:
        out.truncate(width, overflow="ellipsis")
    return out


def fit_text(text: Text, width: int, align: str = "left") -> Text:
    out = truncate_text(text, width)
    gap = width - out.cell_len
    if gap <= 0:
        return out
    if align == "right":
        padded = Text(" " * gap)
        padded.append_text(out)
        return padded
    out.append(" " * gap)
    return out


def row(left: Text, right: Text, width: int, gap: int = 1) -> Text:
    """One full-width line with a right-aligned tail."""
    if width <= 0:
        return Text("")
    rw = right.cell_len
    if rw >= width:
        return truncate_text(right, width)
    left_budget = max(0, width - rw - gap)
    left = truncate_text(left, left_budget)
    spaces = width - left.cell_len - rw
    out = Text()
    out.append_text(left)
    if spaces > 0:
        out.append(" " * spaces)
    out.append_text(right)
    return out


def blank(width: int) -> Text:
    return Text(" " * max(0, width))


def clip(line: Text, width: int) -> Text:
    return fit_text(line, width)


# ---------------------------------------------------------------------------
# atoms
# ---------------------------------------------------------------------------


def age_text(seconds: int | None, p: Palette) -> Text:
    if seconds is None:
        return Text("absent", style=p.quiet)
    if seconds < 60:
        return Text("fresh", style=p.quiet)
    if seconds < 3600:
        return Text(f"{seconds // 60}m old", style=p.quiet)
    if seconds < 86_400:
        return Text(f"{seconds // 3600}h old", style=p.quiet)
    return Text(f"{seconds // 86_400}d old", style=p.quiet)


def span_text(minutes: int) -> str:
    hours, mins = divmod(max(0, minutes), 60)
    return f"{hours}h{mins:02d}" if hours else f"{mins}m"


def weather_text(state: State, p: Palette) -> Text:
    source = state.sources.get("weather", Source("weather"))
    if not source.ok or state.weather in {"—", "weather unavailable", ""}:
        if not source.ok and source.age_seconds is None and not source.error:
            return Text("weather —", style=p.quiet)
        return Text("weather unavailable", style=p.bad)
    temp, _, condition = state.weather.partition(" ")
    out = Text()
    out.append(temp, style=p.warm_bold)
    if condition:
        out.append(f" {condition}", style=p.quiet)
    stale = source.age_seconds
    if stale is not None and stale > 2 * 3600:
        out.append(f" · {stale // 3600}h old", style=p.quiet)
    return out


def clock_text(state: State, p: Palette) -> Text:
    return Text(f"{state.now:%a} {state.now.day} {state.now:%b} · {state.now:%H:%M}", style=p.quiet)


def section_label(name: str, width: int, p: Palette, right: Text | None = None) -> Text:
    label = Text(name.upper(), style=p.style(p.muted, bold=True))
    if right is None:
        return fit_text(label, width)
    return row(label, right, width)


def button(key: str, label: str, p: Palette) -> Text:
    out = Text()
    out.append(f"[{key}]", style=p.warm_bold)
    out.append(f" {label}", style=p.quiet)
    return out


def keycap(key: str, label: str, p: Palette) -> Text:
    out = Text()
    out.append(key, style=p.warm_bold)
    out.append(f" {label}", style=p.quiet)
    return out


def items_text(parts: list[tuple[str, str]], p: Palette, sep: str = "   ") -> Text:
    out = Text()
    for index, (value, label) in enumerate(parts):
        if index:
            out.append(sep, style=p.whisper)
        out.append(value, style=p.strong)
        out.append(f" {label}", style=p.quiet)
    return out


# ---------------------------------------------------------------------------
# blocks
# ---------------------------------------------------------------------------


def header_block(state: State, width: int, p: Palette) -> list[Text]:
    left = Text("helm", style=p.strong)
    right = clock_text(state, p)
    weather = weather_text(state, p)
    if weather.cell_len:
        right.append(" · ", style=p.whisper)
        right.append_text(weather)
    return [row(left, right, width), Text(RULE * width, style=p.whisper)]


def context_line(state: State, p: Palette) -> Text:
    """The shape of the day, next to the one action."""
    current, nxt = state.current_event, state.next_event
    if current and nxt:
        return Text.assemble(
            (f"{current.title} until {current.end:%H:%M}", p.quiet),
            (" · ", p.whisper),
            (f"then {nxt.title} at {nxt.start:%H:%M}", p.quiet),
        )
    if current:
        return Text(f"{current.title} until {current.end:%H:%M}", style=p.quiet)
    if nxt:
        minutes = max(0, int((nxt.start - state.now).total_seconds() // 60))
        if minutes <= 1:
            return Text(f"{nxt.title} starts now", style=p.quiet)
        if minutes < 60:
            return Text(f"{nxt.title} in {minutes}m", style=p.quiet)
        if state.free_minutes is not None:
            return Text.assemble(
                (f"{span_text(state.free_minutes)} free before ", p.quiet),
                (f"{nxt.title}", p.body),
                (f" at {nxt.start:%H:%M}", p.quiet),
            )
        return Text(f"{nxt.title} at {nxt.start:%H:%M}", style=p.quiet)
    return Text("no more commitments today · the day is yours", style=p.quiet)


def hero_block(
    state: State, width: int, p: Palette, roomy: bool, compact: bool = False
) -> list[Text]:
    inner = max(0, width - 2)
    action = state.do_now

    label = Text("DO THIS NOW", style=p.style(p.accent, bold=True))
    hint = keycap("d", "mark done", p) if action else Text("")
    lines: list[Text] = [row(label, hint, inner)]

    if roomy:
        lines.append(blank(inner))

    if action is None:
        lines.append(Text("NOTHING QUEUED", style=p.style(p.text, bold=True)))
        lines.append(Text("Add the next thing:", style=p.quiet))
        actions = Text()
        actions.append_text(button("a", "add a task", p))
        actions.append("   ", style=p.whisper)
        actions.append_text(button("n", "note", p))
        actions.append("   ", style=p.whisper)
        actions.append_text(button("u", "undo", p))
        actions.append("   ", style=p.whisper)
        actions.append_text(button("?", "guide", p))
        lines.append(actions)
    else:
        lines.append(Text(action.title, style=p.strong))
        meta = Text()
        if action.minutes:
            meta.append(f"{action.minutes} min", style=p.warm)
            meta.append(" · ", style=p.whisper)
        meta.append(action.reason, style=p.quiet)
        lines.append(meta)
        if not compact:
            lines.append(context_line(state, p))
    if roomy:
        lines.append(blank(inner))

    out: list[Text] = []
    for line in lines:
        body = fit_text(line, inner)
        full = Text()
        full.append(BAR, style=p.warm_bold)
        full.append(" ", style=p.on_panel)
        full.append_text(body)
        full.stylize(p.on_panel)
        out.append(full)
    return out


def next_block(state: State, width: int, p: Palette, limit: int = 2) -> list[Text]:
    actions = [action for action in state.then if action is not state.do_now][:limit]
    if not actions:
        return []
    lines = [section_label("up next", width, p)]
    for action in actions:
        marker = Text("○ ", style=p.quiet)
        title = Text(action.title, style=p.body)
        left = Text()
        left.append_text(marker)
        left.append_text(title)
        right = Text(f"{action.minutes}m", style=p.quiet) if action.minutes else Text("")
        lines.append(row(left, right, width))
    return lines


def event_time(event: Event, state: State, p: Palette) -> Text:
    upcoming = state.next_event is not None and event.id == state.next_event.id
    past = event.end <= state.now
    if past:
        return Text(f"{event.start:%H:%M}", style=p.quiet)
    return Text(f"{event.start:%H:%M}", style=p.warm if upcoming else p.body)


def today_block(state: State, width: int, p: Palette, limit: int = 3) -> list[Text]:
    right = Text("")
    if state.current_event:
        right = Text(
            f"● {state.current_event.title} until {state.current_event.end:%H:%M}", style=p.warm
        )
    elif state.next_event:
        right = Text(f"next {state.next_event.start:%H:%M}", style=p.quiet)
    else:
        right = Text("open day", style=p.whisper)
    lines = [section_label("today", width, p, right=right)]
    weather_ok = state.sources.get("weather", Source("weather")).ok
    agenda = state.sources.get("agenda")
    if agenda is not None and not agenda.ok:
        lines.append(Text("agenda unavailable", style=p.bad))
        return lines

    if not state.events:
        lines.append(Text("— nothing on the agenda", style=p.whisper))
        if state.weather_detail and weather_ok:
            lines.append(Text(state.weather_detail, style=p.whisper))
        if width >= 70:
            lines.append(Text('add one: helm cal add "Dentist" --at 14:00', style=p.whisper))
        return lines

    events = state.events
    if len(events) <= limit:
        shown = events
    else:
        upcoming = next(
            (index for index, event in enumerate(events) if event.end > state.now),
            len(events),
        )
        if upcoming == len(events):
            shown = events[-limit:]
        else:
            start = max(0, upcoming - 1) if limit > 1 else upcoming
            shown = events[start : start + limit]

    for event in shown:
        past = event.end <= state.now
        upcoming = state.next_event is not None and event.id == state.next_event.id
        marker = "▸ " if upcoming else "  "
        left = Text()
        left.append(marker, style=p.warm_bold if upcoming else p.whisper)
        left.append_text(event_time(event, state, p))
        left.append("  ", style=p.whisper)
        left.append(event.title, style=p.quiet if past else p.body)
        right = Text(f"{event.duration_min}m", style=p.quiet)
        lines.append(row(left, right, width))

    # The hero already carries the free-time synthesis. Keep this line for
    # conditions so the two panes do not say the same thing twice.
    summary = Text()
    if weather_ok and state.weather_detail and not state.weather_detail.startswith("run "):
        summary.append(state.weather_detail, style=p.quiet)
    elif state.current_event:
        summary.append(
            f"{state.current_event.title} until {state.current_event.end:%H:%M}", style=p.quiet
        )
    elif not state.next_event:
        summary.append("the rest of the day is open", style=p.whisper)
    if summary.cell_len:
        lines.append(fit_text(summary, width))
    return lines


def day_strip(state: State, width: int, p: Palette) -> list[Text]:
    """A one-line map of the day, 08:00 to 22:00. Decorative, but honest."""
    if not state.events or width < 40:
        return []
    start_hour, end_hour = 8, 22
    for event in state.events:
        start_hour = min(start_hour, event.start.hour)
        end_hour = max(end_hour, event.end.hour + (1 if event.end.minute else 0))
    start_hour = max(0, start_hour)
    end_hour = min(24, max(start_hour + 1, end_hour))
    labels = 6 + 1 + 6  # "08:00 " + track + " 22:00"
    track = max(10, width - labels)
    total = (end_hour - start_hour) * 60

    line = Text()
    line.append(f"{start_hour:02d}:00 ", style=p.quiet)
    cells: list[tuple[str, str]] = []
    for index in range(track):
        minute = start_hour * 60 + (index + 0.5) * total / track
        covering = next(
            (
                event
                for event in state.events
                if event.start.hour * 60 + event.start.minute
                <= minute
                < event.end.hour * 60 + event.end.minute
            ),
            None,
        )
        if covering is None:
            cells.append(("─", p.whisper))
        elif covering.end <= state.now:
            cells.append(("▓", p.faint))
        else:
            cells.append(("▓", p.warm))

    now_minute = state.now.hour * 60 + state.now.minute
    if start_hour * 60 <= now_minute <= end_hour * 60:
        now_cell = min(track - 1, max(0, int((now_minute - start_hour * 60) / total * track)))
        if cells[now_cell][0] == "─":
            cells[now_cell] = ("│", p.strong)

    for char, style in cells:
        line.append(char, style=style)
    line.append(f" {end_hour:02d}:00", style=p.quiet)
    return [fit_text(line, width)]


def free_block(state: State, width: int, p: Palette, limit: int = 3) -> list[Text]:
    if not state.free_blocks:
        return []
    _, last_end = state.free_blocks[-1]
    lines = [
        section_label("open time", width, p, right=Text(f"until {last_end:%H:%M}", style=p.whisper))
    ]
    for start, end in state.free_blocks[:limit]:
        minutes = int((end - start).total_seconds() // 60)
        left = Text(f"  {start:%H:%M} → {end:%H:%M}", style=p.quiet)
        lines.append(row(left, Text(span_text(minutes), style=p.warm), width))
    return lines


def compact_slipping(state: State, width: int, p: Palette) -> Text:
    labels = {"tasks": "tasks", "learning": "progress", "inbox": "inbox"}
    problems = [
        labels[name] for name, source in state.sources.items() if not source.ok and name in labels
    ]
    head = Text()
    head.append("ATTENTION  ", style=p.style(p.muted, bold=True))
    if not state.rotting and not problems:
        head.append("— nothing stale", style=p.whisper)
        return fit_text(head, width)
    line = head
    line.append("! ", style=p.warm_bold)
    if problems:
        line.append(" · ".join(problems) + " unavailable", style=p.bad)
        if state.rotting:
            line.append("  ·  ", style=p.whisper)
    line.append(" · ".join(state.rotting), style=p.quiet)
    return fit_text(line, width)


def compact_momentum(state: State, width: int, p: Palette) -> Text:
    m = state.momentum
    learning_ok = state.sources.get("learning", Source("learning")).ok
    commits_ok = state.sources.get("commits", Source("commits")).ok
    tasks_ok = state.sources.get("tasks", Source("tasks")).ok
    lessons = (
        (f"{m.lessons_done}/{m.lessons_total}", "lessons")
        if m.lessons_total and learning_ok
        else ("—", "lessons")
    )
    day_label = "day" if m.days_active == 1 else "days"
    parts = [
        lessons,
        (str(m.commits_week) if commits_ok else "—", "commits"),
        (str(m.tasks_done) if tasks_ok else "—", "tasks"),
        (str(m.days_active), day_label),
    ]
    line = Text()
    line.append("PROGRESS  ", style=p.style(p.muted, bold=True))
    line.append_text(items_text(parts, p, sep="  "))
    return fit_text(line, width)


def slipping_block(state: State, width: int, p: Palette) -> list[Text]:
    lines = [section_label("attention", width, p)]
    labels = {
        "tasks": "tasks",
        "learning": "progress",
        "inbox": "inbox",
    }
    problems = [
        labels[name] for name, source in state.sources.items() if not source.ok and name in labels
    ]
    items = state.rotting
    if not problems and not items:
        lines.append(Text("— nothing stale", style=p.whisper))
        return lines
    line = Text()
    line.append("! ", style=p.warm_bold)
    if problems:
        line.append(" · ".join(problems) + " unavailable", style=p.bad)
        if items:
            line.append("  ·  ", style=p.whisper)
    line.append(" · ".join(items), style=p.quiet)
    lines.append(fit_text(line, width))
    return lines


def momentum_block(state: State, width: int, p: Palette) -> list[Text]:
    m = state.momentum
    learning_ok = state.sources.get("learning", Source("learning")).ok
    commits_ok = state.sources.get("commits", Source("commits")).ok
    tasks_ok = state.sources.get("tasks", Source("tasks")).ok
    if m.lessons_total and learning_ok:
        lessons = (f"{m.lessons_done}/{m.lessons_total}", "lessons")
    else:
        lessons = ("—", "lessons")
    compact = width < 72
    day_label = "day" if compact else ("day active" if m.days_active == 1 else "days active")
    parts = [
        lessons,
        (str(m.commits_week) if commits_ok else "—", "commits" if compact else "commits this week"),
        (str(m.tasks_done) if tasks_ok else "—", "tasks" if compact else "tasks done"),
        (str(m.days_active), day_label),
    ]
    sep = "  " if compact else "   "
    return [section_label("progress", width, p), fit_text(items_text(parts, p, sep=sep), width)]


def footer_block(
    state: State,
    width: int,
    p: Palette,
    *,
    flash: str | None = None,
    flash_kind: str = "ok",
    refreshed_at: datetime | None = None,
    hint: str | None = None,
) -> Text:
    d_label = "mark done" if state.do_now else "done"
    full = [
        ("a", "add"),
        ("n", "note"),
        ("d", d_label),
        ("u", "undo"),
        ("r", "refresh"),
        ("?", "guide"),
        ("q", "quit"),
    ]
    mid = [
        ("a", "add"),
        ("n", "note"),
        ("d", d_label),
        ("u", "undo"),
        ("?", "guide"),
        ("q", "quit"),
    ]
    short = [
        ("a", "add"),
        ("n", "note"),
        ("d", "done"),
        ("u", "undo"),
        ("?", "help"),
        ("q", "quit"),
    ]

    if hint:
        right = Text(hint, style=p.whisper)
    elif flash:
        style = p.good if flash_kind == "ok" else (p.bad if flash_kind == "bad" else p.quiet)
        right = Text(flash, style=style)
    elif state.age != "fresh" and refreshed_at:
        right = Text(f"partial · {refreshed_at:%H:%M}", style=p.bad)
    elif refreshed_at:
        right = Text(f"refreshed {refreshed_at:%H:%M}", style=p.quiet)
    else:
        right = Text("")

    def build(keys: list[tuple[str, str]], sep: str) -> Text:
        line = Text()
        for index, (key, name) in enumerate(keys):
            if index:
                line.append(sep, style=p.whisper)
            line.append_text(keycap(key, name, p))
        return line

    if width >= 84:
        keys, sep = full, "   "
    elif width >= 68:
        keys, sep = mid, "   "
    else:
        keys, sep = short, "  "

    left = build(keys, sep)
    budget = width - left.cell_len - 1
    if budget >= 7:
        if not flash and not hint and refreshed_at and right.cell_len > budget:
            compact = "partial" if state.age != "fresh" else f"{refreshed_at:%H:%M}"
            right = Text(compact, style=p.bad if state.age != "fresh" else p.quiet)
        return row(left, truncate_text(right, budget), width)
    return fit_text(left, width)


def render_screen(
    state: State,
    width: int,
    height: int,
    *,
    palette: Palette = DARK,
    flash: str | None = None,
    flash_kind: str = "ok",
    refreshed_at: datetime | None = None,
) -> Text:
    p = palette
    width = max(1, width)
    height = max(1, height)
    content = max(1, width - PAD_X * 2)

    if width < 60 or height < 18:
        lines = [
            Text("helm", style=p.strong),
            Text(f"needs 60×18 · this is {width}×{height}", style=p.quiet),
            Text("resize the window or press q", style=p.whisper),
        ]
    else:
        roomy = height >= 34
        tight = height < 24
        wide = content >= 92
        gap = 2 if height >= 38 else 1
        event_limit = 5 if roomy else (1 if tight else 2)
        next_limit = 3 if roomy else (1 if tight else 2)

        lines = header_block(state, content, p)
        lines.append(blank(content))
        lines.extend(hero_block(state, content, p, roomy))
        lines.extend([blank(content)] * gap)

        if wide:
            left_w = int((content - GUTTER) * 0.52)
            right_w = content - left_w - GUTTER
            next_lines = next_block(state, left_w, p, limit=next_limit)
            today_lines = today_block(state, right_w, p, limit=event_limit)
            empty_next = "— nothing after this" if state.do_now else "— nothing queued"
            left = next_lines or [
                section_label("up next", left_w, p),
                Text(empty_next, style=p.whisper),
            ]
            rows = max(len(left), len(today_lines))
            for index in range(rows):
                left_line = left[index] if index < len(left) else blank(left_w)
                right_line = today_lines[index] if index < len(today_lines) else blank(right_w)
                merged = fit_text(left_line, left_w)
                merged.append(" " * GUTTER)
                merged.append_text(fit_text(right_line, right_w))
                lines.append(merged)
            lines.extend([blank(content)] * gap)
        else:
            next_lines = next_block(state, content, p, limit=next_limit)
            if not next_lines and not tight and state.do_now is not None:
                empty_next = "— nothing after this"
                next_lines = [
                    section_label("up next", content, p),
                    Text(empty_next, style=p.whisper),
                ]
            if next_lines:
                lines.extend(next_lines)
                if not tight:
                    lines.append(blank(content))
            lines.extend(today_block(state, content, p, limit=event_limit))
            lines.extend([blank(content)] * gap)

        if roomy:
            if wide:
                strip = day_strip(state, content, p)
                if strip:
                    lines.extend(strip)
                    lines.extend([blank(content)] * gap)
            if wide or height >= 40:
                open_windows = free_block(state, content, p)
                if open_windows:
                    lines.extend(open_windows)
                    lines.extend([blank(content)] * gap)

        if tight:
            lines.append(compact_slipping(state, content, p))
            lines.append(compact_momentum(state, content, p))
        else:
            lines.extend(slipping_block(state, content, p))
            lines.extend([blank(content)] * gap)
            lines.extend(momentum_block(state, content, p))

    footer = footer_block(
        state,
        content,
        p,
        flash=flash,
        flash_kind=flash_kind,
        refreshed_at=refreshed_at or state.now,
    )

    framed = height >= 34 and width >= 52
    reserved = 3 if framed else 2
    body = lines[: max(0, height - reserved)]
    while len(body) < height - reserved:
        body.append(blank(content))
    body.append(blank(content))
    if framed:
        body.append(Text(RULE * content, style=p.whisper))
    body.append(footer)

    out = Text()
    for index, line in enumerate(body[:height]):
        out.append(" " * PAD_X)
        out.append_text(clip(line, content))
        if index < height - 1:
            out.append("\n")
    return out


def render_help(
    state: State,
    width: int,
    height: int,
    *,
    palette: Palette = DARK,
    refreshed_at: datetime | None = None,
) -> Text:
    p = palette
    width = max(1, width)
    height = max(1, height)
    content = max(1, width - PAD_X * 2)

    def key(k: str, label: str, note: str) -> Text:
        line = Text()
        head = keycap(k, label, p)
        line.append_text(fit_text(head, 13))
        line.append(note, style=p.quiet)
        return fit_text(line, content)

    lines = header_block(state, content, p)
    lines.append(blank(content))
    lines.append(Text("HOW TO USE HELM", style=p.strong))
    lines.append(blank(content))
    lines.extend(
        [
            key("d", "mark done", "finish the top thing — the next one moves up"),
            key("u", "undo", "put the last completed thing back in the queue"),
            key("a", "add", "add a task to tasks.md · enter saves · esc cancels"),
            key("n", "note", "write a timestamped note to inbox/"),
            key("r", "refresh", "re-read every source and rebuild the screen"),
            key("?", "guide", "close this guide"),
            key("q", "quit", "leave helm"),
        ]
    )
    lines.append(blank(content))
    if height >= 24:
        lines.append(Text("SOURCES", style=p.style(p.muted, bold=True)))
        ordered = ["tasks", "learning", "inbox", "agenda", "commits", "weather"]
        for name in ordered:
            source = state.sources.get(name)
            if source is None:
                continue
            label = {
                "tasks": "tasks.md",
                "learning": "PROGRESS.md",
                "inbox": "inbox/",
                "agenda": "local agenda",
                "commits": "git log",
                "weather": "Open-Meteo",
            }[name]
            line = Text(f"{label:<16}", style=p.quiet)
            if not source.ok:
                line.append(source.error or "unavailable", style=p.bad)
            else:
                line.append_text(age_text(source.age_seconds, p))
            lines.append(fit_text(line, content))
    else:
        lines.append(Text("source ages · run helm doctor", style=p.quiet))

    body = lines[: max(0, height - 2)]
    while len(body) < height - 2:
        body.append(blank(content))
    body.append(blank(content))
    help_footer = Text()
    help_footer.append("esc", style=p.warm_bold)
    help_footer.append(" close", style=p.quiet)
    help_footer.append("   ·   any key closes", style=p.whisper)
    body.append(fit_text(help_footer, content))

    out = Text()
    for index, line in enumerate(body[:height]):
        out.append(" " * PAD_X)
        out.append_text(clip(line, content))
        if index < height - 1:
            out.append("\n")
    return out


def render_welcome(
    state: State,
    width: int,
    height: int,
    *,
    palette: Palette = DARK,
) -> Text:
    """The once-per-install explanation. Plain words, five steps, no jargon."""
    p = palette
    width = max(1, width)
    height = max(1, height)
    content = max(1, width - PAD_X * 2)

    if width < 60 or height < 18:
        lines = [
            Text("WELCOME TO HELM", style=p.strong),
            Text(f"needs 60×18 · this is {width}×{height}", style=p.quiet),
            Text("resize, then press any key", style=p.whisper),
        ]
    else:
        lines = header_block(state, content, p)
        lines.append(blank(content))
        lines.append(Text("WELCOME TO HELM", style=p.strong))
        lines.append(blank(content))
        if height >= 24:
            lines.append(
                Text("helm reads your files and tells you one thing to do next.", style=p.quiet)
            )
            lines.append(blank(content))

        def step(number: str, parts: list[tuple[str, str]]) -> Text:
            line = Text(f"{number}  ", style=p.whisper)
            for text, style in parts:
                line.append(text, style=style)
            return fit_text(line, content)

        lines.append(
            step(
                "1",
                [
                    ("Read ", p.quiet),
                    ("DO THIS NOW", p.warm_bold),
                    (" — that is the one thing.", p.quiet),
                ],
            )
        )
        lines.append(
            step(
                "2",
                [
                    ("Press ", p.quiet),
                    ("d", p.warm_bold),
                    (" when it is done — the next thing moves up.", p.quiet),
                ],
            )
        )
        lines.append(
            step(
                "3",
                [
                    ("Press ", p.quiet),
                    ("a", p.warm_bold),
                    (" to add a task, or ", p.quiet),
                    ("n", p.warm_bold),
                    (" to write a note.", p.quiet),
                ],
            )
        )
        lines.append(
            step(
                "4",
                [
                    ("Press ", p.quiet),
                    ("u", p.warm_bold),
                    (" to undo the last completion.", p.quiet),
                ],
            )
        )
        lines.append(
            step(
                "5",
                [
                    ("Press ", p.quiet),
                    ("?", p.warm_bold),
                    (" anytime for the full guide.", p.quiet),
                ],
            )
        )
        lines.append(blank(content))
        if height >= 24:
            lines.append(Text("READING", style=p.style(p.muted, bold=True)))
        files = (
            "tasks.md · PROGRESS.md · inbox/ · agenda · git"
            if width >= 76
            else "tasks.md · PROGRESS.md · inbox/"
        )
        lines.append(Text(files, style=p.quiet))
        lines.append(blank(content))
        lines.append(Text("Press any key to start.", style=p.warm_bold))

    if width < 60 or height < 18:
        body = lines[: max(0, height - 1)]
        while len(body) < height - 1:
            body.append(blank(content))
        body.append(Text("any key starts", style=p.whisper))
    else:
        body = lines[:height]
        while len(body) < height:
            body.append(blank(content))

    out = Text()
    for index, line in enumerate(body[:height]):
        out.append(" " * PAD_X)
        out.append_text(clip(line, content))
        if index < height - 1:
            out.append("\n")
    return out
