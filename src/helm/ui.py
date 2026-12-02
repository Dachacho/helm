"""Pure rendering for the editor-first helm.

`View + size + a little UI state -> Rich Text`. No I/O, no widgets, no clock:
the caller passes everything in. Tests render this headlessly at fixed sizes.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from rich.text import Text

from .editor.focus import sparkline, timer_label
from .editor.model import EditState, Row, TimerState, View
from .editor.parse import parse_quick_add
from .theme import DARK, Palette

PAD = 2
RULE = "─"
BAR = "▌"
DIVIDER = "│"
MIN_WIDTH = 60
MIN_HEIGHT = 18


# ---------------------------------------------------------------------------
# primitives
# ---------------------------------------------------------------------------


def truncate(text: Text, width: int) -> Text:
    out = text.copy()
    if width <= 0:
        return Text("")
    if out.cell_len > width:
        out.truncate(width, overflow="ellipsis")
    return out


def fit(text: Text, width: int, align: str = "left") -> Text:
    out = truncate(text, width)
    gap = width - out.cell_len
    if gap <= 0:
        return out
    if align == "right":
        padded = Text(" " * gap)
        padded.append_text(out)
        return padded
    out.append(" " * gap)
    return out


def row(left: Text, right: Text, width: int, gap: int = 2) -> Text:
    if width <= 0:
        return Text("")
    rw = right.cell_len
    if rw >= width:
        return truncate(right, width)
    left = truncate(left, max(0, width - rw - gap))
    spaces = width - left.cell_len - rw
    out = Text()
    out.append_text(left)
    if spaces > 0:
        out.append(" " * spaces)
    out.append_text(right)
    return out


def blank(width: int) -> Text:
    return Text(" " * max(0, width))


def label(name: str, p: Palette) -> Text:
    return Text(name.upper(), style=p.style(p.muted, bold=True))


def keycap(key: str, name: str, p: Palette) -> Text:
    out = Text()
    out.append(key, style=p.warm_bold)
    out.append(f" {name}", style=p.quiet)
    return out


def span(minutes: int) -> str:
    hours, mins = divmod(max(0, minutes), 60)
    if hours and mins:
        return f"{hours}h{mins:02d}"
    if hours:
        return f"{hours}h"
    return f"{mins}m"


def clock(view: View) -> Text:
    return Text(f"{view.now:%a} {view.now:%d} {view.now:%b} · {view.now:%H:%M}".lower())


def weather(view: View, p: Palette) -> Text:
    if view.weather in {"—", "", "weather unavailable"}:
        return Text("weather —", style=p.quiet)
    temp, _, condition = view.weather.partition(" ")
    out = Text(temp, style=p.warm_bold)
    if condition:
        out.append(f" {condition}", style=p.quiet)
    return out


# ---------------------------------------------------------------------------
# header / footer
# ---------------------------------------------------------------------------


def header(view: View, width: int, p: Palette) -> list[Text]:
    left = Text("helm", style=p.strong)
    right = clock(view)
    right.append(" · ", style=p.whisper)
    right.append_text(weather(view, p))
    return [row(left, right, width), Text(RULE * width, style=p.whisper)]


def footer(
    width: int,
    p: Palette,
    *,
    flash: str | None = None,
    flash_kind: str = "ok",
    hint: str | None = None,
) -> Text:
    if hint is not None:
        left = Text(hint, style=p.quiet)
        right = Text("")
    else:
        keys = [
            ("a", "add"),
            ("⏎", "edit"),
            ("d", "done"),
            ("f", "focus"),
            ("u", "undo"),
            (":", "cmd"),
            ("?", "help"),
            ("q", "quit"),
        ]
        if width < 58:
            keys = [("a", "add"), ("⏎", "edit"), ("d", "done"), ("f", "focus"), (":", "cmd")]
            keys.append(("?", "help"))
        left = Text()
        for index, (key, name) in enumerate(keys):
            if index:
                left.append("  ", style=p.whisper)
            left.append_text(keycap(key, name, p))
        right = Text("")
        if flash:
            style = p.bad if flash_kind == "bad" else (p.quiet if flash_kind == "quiet" else p.warm)
            right = Text(flash, style=style)
    if right.cell_len + left.cell_len + 2 > width:
        left = truncate(left, max(0, width - right.cell_len - 2))
    return row(left, right, width)


# ---------------------------------------------------------------------------
# hero
# ---------------------------------------------------------------------------


def next_event(view: View) -> Row | None:
    for entry in view.agenda:
        if entry.kind != "event" or entry.due is None:
            continue
        end = entry.due + timedelta(minutes=entry.minutes or 30)
        if end > view.now:
            return entry
    return None


def context(view: View, p: Palette) -> Text:
    nxt = next_event(view)
    if nxt is not None and nxt.due is not None:
        if nxt.due <= view.now:
            end = nxt.due + timedelta(minutes=nxt.minutes or 30)
            return Text(f"{nxt.title} until {end:%H:%M}", style=p.quiet)
        minutes = max(0, int((nxt.due - view.now).total_seconds() // 60))
        if minutes >= 45:
            return Text.assemble(
                (span(minutes), p.warm),
                (f" clear before {nxt.title} at {nxt.due:%H:%M}", p.quiet),
            )
        return Text(f"{nxt.title} at {nxt.due:%H:%M}", style=p.quiet)
    return Text("no commitments left · the day is yours", style=p.quiet)


def hero(
    view: View,
    width: int,
    p: Palette,
    timer: TimerState | None,
    *,
    roomy: bool,
) -> list[Text]:
    inner = max(0, width - 2)
    focus = view.focus
    top = row(
        Text("NOW", style=p.warm_bold),
        Text("f pause" if timer and timer.running else ("f resume" if timer else "f focus"), style=p.quiet)
        if timer
        else keycap("f", "focus", p),
        inner,
    )
    lines: list[Text] = [top]
    if focus is None and timer is None:
        lines.append(Text("Nothing queued", style=p.strong))
        lines.append(
            Text.assemble(
                ("a", p.warm_bold),
                (" add something · ", p.quiet),
                (":", p.warm_bold),
                (" commands", p.quiet),
            )
        )
    elif timer is not None:
        lines.append(
            row(
                Text(timer.title, style=p.strong),
                Text(timer_label(timer.remaining), style=p.warm_bold),
                inner,
            )
        )
        bar_width = max(8, inner - 2)
        filled = 0 if timer.total <= 0 else round(bar_width * (1 - timer.remaining / timer.total))
        bar = Text("▓" * filled, style=p.warm)
        bar.append("░" * (bar_width - filled), style=p.whisper)
        lines.append(bar)
        note = Text()
        state = "paused" if not timer.running else ("time is up" if timer.done else "in focus")
        note.append(state, style=p.warm if timer.running else p.quiet)
        note.append(f" · {span(round(timer.total / 60))} block", style=p.quiet)
        lines.append(note)
    else:
        assert focus is not None
        lines.append(Text(focus.title, style=p.strong))
        meta = Text()
        meta.append(f"{focus.minutes} min", style=p.warm)
        meta.append(" · ", style=p.whisper)
        meta.append(focus.reason, style=p.quiet)
        meta.append(" · ", style=p.whisper)
        meta.append_text(context(view, p))
        lines.append(meta)
    if roomy:
        lines.insert(1, blank(inner))
        lines.append(blank(inner))
    out: list[Text] = []
    for line in lines:
        body = fit(line, inner)
        full = Text()
        full.append(BAR, style=p.style(p.accent, bold=True))
        full.append(" ", style=p.on_panel)
        full.append_text(body)
        full.stylize(p.on_panel)
        out.append(full)
    return out


# ---------------------------------------------------------------------------
# agenda
# ---------------------------------------------------------------------------


def group_of(entry: Row, now: datetime) -> str:
    if entry.due is None:
        return "SOMEDAY"
    day = entry.due.date()
    if day < now.date():
        return "OVERDUE"
    if day == now.date():
        return "TODAY"
    if day == now.date() + timedelta(days=1):
        return "TOMORROW"
    if day <= now.date() + timedelta(days=7):
        return "THIS WEEK"
    return "LATER"


def due_text(entry: Row, now: datetime, p: Palette) -> Text:
    if entry.due is None or entry.all_day:
        return Text("     ", style=p.quiet)
    return Text(f"{entry.due:%H:%M}", style=p.warm if entry.due.date() == now.date() else p.quiet)


def entry_right(entry: Row, now: datetime, p: Palette) -> Text:
    out = Text()
    if entry.overdue:
        days = max(1, (now.date() - entry.due.date()).days) if entry.due else 1
        out.append(f"{days}d over", style=p.bad)
        return out
    if entry.due is None:
        state = entry.state.lower() if entry.state != "TODO" else "someday"
        out.append(state, style=p.quiet)
        return out
    if entry.due.date() > now.date():
        out.append(entry.when, style=p.quiet)
        if entry.minutes:
            out.append(f" · {entry.minutes}m", style=p.whisper)
        return out
    if entry.repeat:
        out.append(f"↻ {entry.repeat}", style=p.quiet)
        if entry.minutes:
            out.append(f" · {entry.minutes}m", style=p.whisper)
        return out
    if entry.minutes:
        out.append(f"{entry.minutes}m", style=p.quiet)
    return out


def agenda_line(
    entry: Row,
    now: datetime,
    width: int,
    p: Palette,
    *,
    selected: bool,
    checked: bool = False,
) -> Text:
    marker = Text(BAR if selected else " ", style=p.warm_bold)
    if checked:
        box = Text("✓ ", style=p.good)
    elif entry.overdue:
        box = Text("! ", style=p.bad)
    elif entry.state == "NEXT":
        box = Text("◐ ", style=p.warm)
    elif entry.state in {"WAIT", "SOMEDAY"}:
        box = Text("◌ ", style=p.quiet)
    else:
        box = Text("○ ", style=p.quiet)
    when = due_text(entry, now, p)
    title = Text(entry.title, style=p.strong if selected else p.body)
    if entry.state == "DONE":
        title.stylize(p.done)
    for tag in entry.tags:
        title.append(f"  #{tag}", style=p.whisper)
    right = entry_right(entry, now, p)
    left = Text()
    left.append_text(marker)
    left.append_text(box)
    left.append_text(when)
    left.append("  ", style=p.whisper)
    left.append_text(title)
    return row(left, right, width)


def agenda_entries(
    view: View,
    width: int,
    p: Palette,
    *,
    cursor: int,
    capacity: int,
    edit: EditState | None = None,
) -> list[Text]:
    rows = view.rows
    entries: list[tuple[str, int | None]] = []
    last_group: str | None = None
    for index, entry in enumerate(rows):
        group = group_of(entry, view.now)
        if group != last_group:
            entries.append((group, None))
            last_group = group
        entries.append(("row", index))

    def render_window(window: list[tuple[str, int | None]]) -> list[Text]:
        out: list[Text] = []
        for kind, index in window:
            if index is None:
                out.append(label(kind, p))
                continue
            entry = rows[index]
            if edit is not None and index == cursor:
                out.append(edit_line(edit, width, p, viewing=entry))
                out.append(edit_preview(edit, view.now, width, p))
                continue
            out.append(agenda_line(entry, view.now, width, p, selected=index == cursor))
        return out

    capture: list[Text] = []
    if edit is not None and edit.item_id is None:
        capture = [
            edit_line(edit, width, p, viewing=None),
            edit_preview(edit, view.now, width, p),
        ]
        budget = max(0, capacity - len(capture))
        return (capture + render_window(entries[:budget]))[:capacity]

    if not entries:
        return [Text("  — nothing queued · a adds the first thing", style=p.quiet)]

    # Keep the selected row on screen, and start at a group label when possible.
    cursor_entry = next((i for i, (kind, idx) in enumerate(entries) if idx == cursor), 0)
    start = max(0, cursor_entry - capacity // 2)
    if start > 0:
        while start > 0 and entries[start][0] != "row":
            start -= 1
        if start > 0 and entries[start - 1][0] == "row":
            start = cursor_entry
            while start > 0 and entries[start][0] != "row":
                start -= 1
            while start > 0 and entries[start - 1][0] != "row":
                start -= 1
    window = entries[start : start + capacity]
    if cursor_entry >= start + capacity:
        window = entries[cursor_entry - capacity + 1 : cursor_entry + 1]
    return render_window(window)[:capacity]


def edit_line(edit: EditState, width: int, p: Palette, *, viewing: Row | None) -> Text:
    hint = Text("⏎ save  esc cancel", style=p.whisper)
    body_width = max(8, width - hint.cell_len - 4)
    buffer, caret = window_buffer(edit.buffer, edit.cursor, body_width)
    body = Text(buffer, style=p.strong)
    body.stylize(p.on_panel)
    if 0 <= caret <= len(buffer):
        body = Text()
        body.append(buffer[:caret], style=p.strong)
        body.append("▏", style=p.warm_bold)
        body.append(buffer[caret:], style=p.strong)
        body.stylize(p.on_panel)
    marker = Text(BAR, style=p.warm_bold)
    line = Text()
    line.append_text(marker)
    line.append(" ", style=p.on_panel)
    line.append_text(fit(body, body_width))
    line.append("  ", style=p.whisper)
    line.append_text(hint)
    line.stylize(p.on_panel)
    return fit(line, width)


def edit_preview(edit: EditState, now: datetime, width: int, p: Palette) -> Text:
    parsed = parse_quick_add(edit.buffer, now)
    parts: list[tuple[str, str]] = []
    if parsed.due is not None:
        when = f"{parsed.due:%a %H:%M}" if not parsed.all_day else f"{parsed.due:%a %d %b}"
        parts.append((when, p.warm))
    if parsed.repeat:
        parts.append((f"↻ {parsed.repeat}", p.quiet))
    if parsed.minutes:
        parts.append((f"{parsed.minutes}m", p.quiet))
    for tag in parsed.tags:
        parts.append((f"#{tag}", p.quiet))
    out = Text("→ ", style=p.whisper)
    if not parts:
        out.append("no date or tag · save keeps what it had", style=p.whisper)
        return out
    for index, (value, style) in enumerate(parts):
        if index:
            out.append("  ", style=p.whisper)
        out.append(value, style=style)
    return truncate(out, width)


def window_buffer(buffer: str, cursor: int, width: int) -> tuple[str, int]:
    """Return a window of the buffer that contains the caret."""
    if width <= 0:
        return "", 0
    if len(buffer) <= width:
        return buffer, cursor
    start = max(0, cursor - width + 1)
    if start == 0:
        return buffer[:width], cursor
    window = buffer[start : start + width]
    return window, cursor - start


# ---------------------------------------------------------------------------
# receipt
# ---------------------------------------------------------------------------


def receipt_line(view: View, width: int, p: Palette) -> Text:
    receipt = view.receipt
    if receipt.moves == 0:
        return Text("last 7 days  ·  nothing logged yet — f starts a timer", style=p.quiet)
    left = Text("last 7 days", style=p.quiet)
    left.append("  ", style=p.whisper)
    left.append(sparkline(receipt), style=p.warm)
    left.append("  ", style=p.whisper)
    left.append(f"{receipt.moves} moves", style=p.strong)
    left.append(f" · {span(receipt.minutes)}", style=p.quiet)
    right = Text(f"today {receipt.today_moves} · {span(receipt.today_minutes)}", style=p.quiet)
    return row(left, right, width)


def week_chart(view: View, width: int, p: Palette, levels: int = 7) -> list[Text]:
    """Seven vertical columns of minutes. The shape of the week at a glance."""
    days = view.receipt.days
    if not days:
        return []
    col = max(2, min(4, width // len(days)))
    peak = max((day.minutes for day in days), default=0)
    today = view.now.date().isoformat()
    out: list[Text] = []
    for level in range(levels, 0, -1):
        threshold = peak * level / levels
        line = Text()
        for day in days:
            on = day.minutes > 0 and day.minutes >= threshold
            style = p.warm if day.iso == today else p.quiet
            line.append("█" if on else " ", style=style)
            line.append(" " * (col - 1))
        out.append(fit(line, width))
    labels = Text()
    for day in days:
        labels.append(f"{day.label:<{col}}", style=p.whisper)
    out.append(fit(labels, width))
    return out


def receipt_panel(view: View, width: int, p: Palette) -> list[Text]:
    receipt = view.receipt
    out: list[Text] = [label("receipt", p)]
    if receipt.moves == 0:
        out.append(Text("nothing logged yet", style=p.quiet))
        out.append(Text("f starts a timer · d finishes", style=p.whisper))
        return out
    peak = max((day.minutes for day in receipt.days), default=0)
    bar_width = max(4, min(10, width - 22))
    for day in receipt.days:
        line = Text()
        line.append(day.label, style=p.quiet)
        line.append("  ", style=p.whisper)
        filled = 0 if peak <= 0 else round(bar_width * day.minutes / peak)
        line.append("█" * filled, style=p.warm if day.iso == view.now.date().isoformat() else p.quiet)
        line.append("·" * (bar_width - filled), style=p.whisper)
        line.append("  ", style=p.whisper)
        line.append(f"{day.moves}", style=p.strong if day.moves else p.whisper)
        line.append(f"  {span(day.minutes)}" if day.minutes else "  —", style=p.quiet)
        out.append(fit(line, width))
    out.append(blank(width))
    out.append(label("this week", p))
    total = Text(f"{receipt.moves} moves", style=p.strong)
    total.append(f" · {span(receipt.minutes)}", style=p.warm)
    out.append(total)
    if receipt.best is not None:
        out.append(
            Text(f"best {receipt.best.label} · {span(receipt.best.minutes)}", style=p.quiet)
        )
    out.append(blank(width))
    out.extend(week_chart(view, width, p, levels=7))
    out.append(blank(width))
    out.append(label("up next", p))
    nxt = next_event(view)
    if nxt is not None and nxt.due is not None:
        ahead = max(0, int((nxt.due - view.now).total_seconds() // 60))
        out.append(Text(f"{nxt.title}", style=p.body))
        out.append(
            Text.assemble(
                (f"{nxt.due:%H:%M}", p.warm),
                (" · ", p.whisper),
                (f"in {span(ahead)}" if ahead else "now", p.quiet),
            )
        )
    else:
        out.append(Text("— clear day", style=p.whisper))
    return out


# ---------------------------------------------------------------------------
# overlays
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class OverlayItem:
    key: str
    title: str
    note: str = ""


@dataclass(frozen=True)
class Overlay:
    query: str
    items: tuple[OverlayItem, ...]
    selected: int = 0


def overlay_block(overlay: Overlay, width: int, p: Palette, height: int) -> list[Text]:
    out: list[Text] = [Text(RULE * width, style=p.warm)]
    line = Text(": ", style=p.warm_bold)
    line.append(overlay.query, style=p.strong)
    line.append("▏", style=p.warm_bold)
    out.append(fit(line, width))
    budget = max(1, height - 2)
    start = 0
    if overlay.selected >= budget:
        start = overlay.selected - budget + 1
    for index, item in enumerate(overlay.items[start : start + budget], start=start):
        marker = "▸ " if index == overlay.selected else "  "
        key = f"{item.key:<10}"
        note = item.note
        line = Text(marker, style=p.warm_bold)
        line.append(key, style=p.strong if index == overlay.selected else p.quiet)
        line.append(note, style=p.quiet)
        out.append(fit(line, width))
    return out


# ---------------------------------------------------------------------------
# help
# ---------------------------------------------------------------------------


def notice(width: int, height: int, p: Palette) -> Text:
    lines = [
        Text("helm", style=p.strong),
        Text(f"needs {MIN_WIDTH}×{MIN_HEIGHT} · this is {width}×{height}", style=p.quiet),
        Text("resize the window or press q", style=p.quiet),
    ]
    return screen(lines, width, height)


def screen(lines: list[Text], width: int, height: int) -> Text:
    content = max(0, width - 2 * PAD)
    out: list[Text] = [fit(line, content) for line in lines[:height]]
    while len(out) < height:
        out.append(blank(content))
    text = Text()
    for index, line in enumerate(out):
        text.append(" " * PAD)
        text.append_text(line)
        text.append(" " * PAD)
        if index < len(out) - 1:
            text.append("\n")
    return text


def help_screen(view: View, width: int, height: int, p: Palette) -> Text:
    content = max(0, width - 2 * PAD)
    lines: list[Text] = [*header(view, content, p), blank(content)]
    lines.append(label("keys", p))
    pairs = [
        ("a", "add a line", "⏎", "edit it", "d", "done"),
        ("f", "start focus", "space", "pause", "u", "undo"),
        (":", "commands", "?", "this page", "q", "quit"),
    ]
    for left, lname, mid, mname, right, rname in pairs:
        line = Text()
        line.append_text(keycap(left, lname, p))
        line.append("     ", style=p.whisper)
        line.append_text(keycap(mid, mname, p))
        line.append("     ", style=p.whisper)
        line.append_text(keycap(right, rname, p))
        lines.append(line)
    lines.append(blank(content))
    lines.append(label("type like you talk", p))
    examples = [
        ("dentist tomorrow 14:00", "Tomorrow 14:00"),
        ("every mon,wed gym 18:00", "repeats mon,wed"),
        ("write the spec 45m", "45 min"),
        ("renew passport 12 dec", "12 Dec"),
        ("read csapp #study", "a tag"),
    ]
    for text, result in examples:
        line = Text(f"  {text:<26}", style=p.body)
        line.append("→  ", style=p.whisper)
        line.append(result, style=p.warm)
        lines.append(line)
    lines.append(blank(content))
    lines.append(label("the receipt", p))
    lines.append(
        Text("  every timed block and finished thing lands in the week.", style=p.quiet)
    )
    lines.append(blank(content))
    lines.append(Text("? or any key closes", style=p.whisper))
    return screen(lines, width, height)


# ---------------------------------------------------------------------------
# layouts
# ---------------------------------------------------------------------------


def render_view(
    view: View,
    width: int,
    height: int,
    *,
    cursor: int = 0,
    edit: EditState | None = None,
    timer: TimerState | None = None,
    flash: str | None = None,
    flash_kind: str = "ok",
    palette: Palette = DARK,
    overlay: Overlay | None = None,
    offset: int = 0,
) -> Text:
    if width < MIN_WIDTH or height < MIN_HEIGHT:
        return notice(width, height, palette)
    content = width - 2 * PAD
    p = palette
    wide = content >= 92 and height >= 30
    roomy = height >= 34

    head = header(view, content, p)
    if overlay is not None:
        overlay_lines = overlay_block(overlay, content, p, min(8, height - 6))
    else:
        overlay_lines = []

    if wide:
        main = _wide(view, content, height, p, cursor=cursor, edit=edit, timer=timer, roomy=roomy)
        head_lines = head + [blank(content)] + main
    else:
        head_lines = head + [blank(content)] + _stacked(
            view, content, height, p, cursor=cursor, edit=edit, timer=timer, roomy=roomy
        )

    footer_rule = [Text(RULE * content, style=p.whisper)] if height >= 30 else []
    foot = [footer(content, p, flash=flash, flash_kind=flash_kind)]
    if overlay_lines:
        body = head_lines[: max(0, height - len(footer_rule) - len(foot) - len(overlay_lines))]
        body += [blank(content)] * (
            height - len(body) - len(footer_rule) - len(foot) - len(overlay_lines)
        )
        lines = body + overlay_lines + footer_rule + foot
    else:
        fixed = len(footer_rule) + len(foot)
        body = head_lines[: max(0, height - fixed)]
        body += [blank(content)] * (height - len(body) - fixed)
        lines = body + footer_rule + foot
    return screen(lines, width, height)


def _stacked(
    view: View,
    width: int,
    height: int,
    p: Palette,
    *,
    cursor: int,
    edit: EditState | None,
    timer: TimerState | None,
    roomy: bool,
) -> list[Text]:
    hero_lines = hero(view, width, p, timer, roomy=roomy)
    capacity = max(1, height - len(hero_lines) - 7 - (1 if height >= 30 else 0))
    lines: list[Text] = [*hero_lines, blank(width)]
    lines.extend(
        agenda_entries(
            view, width, p, cursor=cursor, capacity=capacity, edit=edit
        )
    )
    lines.append(blank(width))
    lines.append(receipt_line(view, width, p))
    return lines


def _wide(
    view: View,
    width: int,
    height: int,
    p: Palette,
    *,
    cursor: int,
    edit: EditState | None,
    timer: TimerState | None,
    roomy: bool,
) -> list[Text]:
    hero_lines = hero(view, width, p, timer, roomy=roomy)
    main_height = max(6, height - len(hero_lines) - 6)
    left_width = round(width * 0.56)
    right_width = max(20, width - left_width - 3)
    left_width = width - right_width - 3

    left: list[Text] = []
    left.extend(
        agenda_entries(
            view,
            left_width,
            p,
            cursor=cursor,
            capacity=max(1, main_height),
            edit=edit,
        )
    )
    right = receipt_panel(view, right_width, p)
    lines: list[Text] = [*hero_lines, blank(width)]
    for index in range(main_height):
        l = left[index] if index < len(left) else blank(left_width)
        r = right[index] if index < len(right) else blank(right_width)
        has_left = index < len(left) and left[index].cell_len > 0
        has_right = index < len(right) and right[index].cell_len > 0
        connector = Text(DIVIDER, style=p.whisper) if has_left or has_right else blank(1)
        line = Text()
        line.append_text(fit(l, left_width))
        line.append(" ", style=p.whisper)
        line.append_text(connector)
        line.append(" ", style=p.whisper)
        line.append_text(fit(r, right_width))
        lines.append(line)
    return lines


# ---------------------------------------------------------------------------
# public helpers
# ---------------------------------------------------------------------------


def render_help(view: View, width: int, height: int, palette: Palette = DARK) -> Text:
    if width < MIN_WIDTH or height < MIN_HEIGHT:
        return notice(width, height, palette)
    return help_screen(view, width, height, palette)
