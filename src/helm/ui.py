"""Pure rendering for the editor-first helm.

`View + size + a little UI state -> Rich Text`. No I/O, no clock, no widgets:
the caller passes everything in. Tests render this headlessly at fixed sizes.

The screen is one page, no boxes: a header, the hero for the one move, the
agenda grouped by day, the seven-day receipt, and a key line. At wide sizes the
agenda and the receipt sit in two columns with a faint rule between them.
`screen()` is the only place that pads, so every render is exactly
`height` lines of `width` cells.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from rich.cells import cell_len
from rich.text import Text

from .editor.focus import sparkline, timer_label
from .editor.model import EditState, Row, TimerState, View
from .editor.parse import parse_quick_add
from .theme import DARK, MONO, Palette

__all__ = [
    "DARK",
    "MONO",
    "Overlay",
    "OverlayItem",
    "Palette",
    "render_help",
    "render_view",
]

PAD = 2
RULE = "─"
BAR = "▌"
DIVIDER = "│"
CARET = "▏"
PLUS = "+"
MIN_WIDTH = 60
MIN_HEIGHT = 18
DAY_END = 22 * 60  # minutes since midnight, the edge of the open-time block


# ---------------------------------------------------------------------------
# primitives
# ---------------------------------------------------------------------------


def _clip(text: Text, width: int, overflow: str = "ellipsis") -> Text:
    if width <= 0:
        return Text("")
    if text.cell_len <= width:
        return text.copy()
    out = text.copy()
    out.truncate(max(1, width), overflow=overflow)
    return out


def _fit(text: Text, width: int) -> Text:
    """Exactly `width` cells: content left, spaces right."""
    out = _clip(text, width)
    gap = width - out.cell_len
    if gap > 0:
        out.append(" " * gap)
    return out


def _fit_right(text: Text, width: int) -> Text:
    """Exactly `width` cells: spaces left, content right."""
    body = _clip(text, width)
    gap = width - body.cell_len
    if gap <= 0:
        return body
    out = Text(" " * gap)
    out.append_text(body)
    return out


def _merge(left: Text, right: Text, width: int, gap: int = 2) -> Text:
    """Left content, then air, then right content flush to the edge."""
    if width <= 0:
        return Text("")
    right_width = right.cell_len
    if right_width >= width:
        return _clip(right, width)
    room = width - right_width - gap
    left = _clip(left, room) if room > 0 else Text("")
    out = Text()
    out.append_text(left)
    spaces = width - left.cell_len - right_width
    if spaces > 0:
        out.append(" " * spaces)
    out.append_text(right)
    return out


def _blank() -> Text:
    return Text("")


def _label(name: str, p: Palette) -> Text:
    return Text(name.upper(), style=p.heading)


def _keycap(key: str, name: str, p: Palette) -> Text:
    out = Text(key, style=p.warm_bold)
    out.append(f" {name}", style=p.quiet)
    return out


def _keycaps(pairs: list[tuple[str, str]], p: Palette) -> Text:
    out = Text()
    for index, (key, name) in enumerate(pairs):
        if index:
            out.append("  ", style=p.whisper)
        out.append_text(_keycap(key, name, p))
    return out


def _span(minutes: int) -> str:
    hours, mins = divmod(max(0, minutes), 60)
    if hours and mins:
        return f"{hours}h{mins:02d}"
    if hours:
        return f"{hours}h"
    return f"{mins}m"


def _screen(lines: list[Text], width: int, height: int) -> Text:
    """The one place that pads: exactly `height` lines, `width` cells each."""
    margin = min(PAD, max(0, width // 2))
    content = max(0, width - 2 * margin)
    out = Text()
    for index in range(height):
        line = lines[index] if index < len(lines) else _blank()
        line = _clip(line, content)
        pad = content - line.cell_len
        out.append(" " * margin)
        out.append_text(line)
        if pad > 0:
            out.append(" " * pad)
        out.append(" " * margin)
        if index < height - 1:
            out.append("\n")
    return out


# ---------------------------------------------------------------------------
# header
# ---------------------------------------------------------------------------


def _weather(view: View, p: Palette) -> Text:
    value = (view.weather or "").strip()
    if not value or value in {"—", "-", "weather unavailable"}:
        return Text("weather —", style=p.quiet)
    temp, _, condition = value.partition(" ")
    out = Text(temp, style=p.warm_bold)
    if condition:
        out.append(f" {condition}", style=p.quiet)
    if view.weather_age is not None and view.weather_age > 2 * 3600:
        out.append(f" · {view.weather_age // 3600}h old", style=p.quiet)
    return out


def _header(view: View, width: int, p: Palette) -> list[Text]:
    stamp = f"{view.now:%a} {view.now.day:02d} {view.now:%b}".lower()
    right = Text(stamp, style=p.quiet)
    right.append(" · ", style=p.whisper)
    right.append(f"{view.now:%H:%M}", style=p.body)
    right.append(" · ", style=p.whisper)
    right.append_text(_weather(view, p))
    return [_merge(Text("helm", style=p.strong), right, width), Text(RULE * width, style=p.whisper)]


# ---------------------------------------------------------------------------
# hero
# ---------------------------------------------------------------------------


def _event_end(entry: Row) -> datetime | None:
    if entry.due is None:
        return None
    return entry.due + timedelta(minutes=entry.minutes or 30)


def _is_past_event(entry: Row, now: datetime) -> bool:
    if entry.kind != "event":
        return False
    end = _event_end(entry)
    return end is not None and end <= now


def _next_event(view: View) -> Row | None:
    for entry in view.agenda:
        if entry.kind != "event":
            continue
        end = _event_end(entry)
        if end is not None and end > view.now:
            return entry
    return None


def _context(view: View, p: Palette, *, short: bool = False) -> Text:
    nxt = _next_event(view)
    if nxt is None or nxt.due is None:
        text = "nothing left today" if short else "no commitments left · the day is yours"
        return Text(text, style=p.quiet)
    end = _event_end(nxt)
    if nxt.due <= view.now and end is not None:
        return Text(f"{nxt.title} until {end:%H:%M}", style=p.quiet)
    day = nxt.due.strftime("%H:%M")
    if nxt.due.date() > view.now.date():
        return Text(f"{nxt.title} tomorrow" if short else f"{nxt.title} tomorrow {day}", style=p.quiet)
    return Text(f"{nxt.title} {day}" if short else f"{nxt.title} at {day}", style=p.quiet)


def _hero_meta(view: View, focus, inner: int, p: Palette) -> Text:
    """`20 min · reason · context`, shedding the context before the reason."""
    for context in (_context(view, p), _context(view, p, short=True), None):
        meta = Text(f"{focus.minutes} min", style=p.warm)
        meta.append(" · ", style=p.whisper)
        meta.append(focus.reason, style=p.quiet)
        if context is not None:
            meta.append(" · ", style=p.whisper)
            meta.append_text(context)
        if meta.cell_len <= inner:
            return meta
    return meta


def _hero_focus(view: View, inner: int, p: Palette) -> list[Text]:
    focus = view.focus
    if focus is None:
        return [
            _merge(Text("NOW", style=p.warm_bold), _keycap("a", "add", p), inner),
            Text("Nothing queued", style=p.strong),
            Text.assemble(
                ("a", p.warm_bold),
                (" add something · ", p.quiet),
                (":", p.warm_bold),
                (" commands", p.quiet),
            ),
        ]
    return [
        _merge(Text("NOW", style=p.warm_bold), _keycap("f", "focus", p), inner),
        Text(focus.title, style=p.strong),
        _hero_meta(view, focus, inner, p),
    ]


def _hero_timer(timer: TimerState, inner: int, p: Palette) -> list[Text]:
    if timer.done:
        keys = _keycap("d", "log it", p)
    elif timer.running:
        keys = _keycaps([("f", "pause"), ("d", "finish")], p)
    else:
        keys = _keycaps([("f", "resume"), ("d", "finish")], p)
    title = _merge(
        Text(timer.title, style=p.strong),
        Text(timer_label(timer.remaining), style=p.warm_bold),
        inner,
    )
    bar_width = max(10, min(28, inner // 3))
    spent = 0.0 if timer.total <= 0 else 1 - (timer.remaining / timer.total)
    filled = max(0, min(bar_width, round(bar_width * spent)))
    bar = Text("▓" * filled, style=p.warm)
    bar.append("░" * (bar_width - filled), style=p.whisper)
    if timer.done:
        state = Text("time is up", style=p.warm_bold)
    elif timer.running:
        state = Text("in focus", style=p.warm)
    else:
        state = Text("paused", style=p.quiet)
    state.append(f" · {_span(round(timer.total / 60))} block", style=p.quiet)
    line = Text()
    line.append_text(bar)
    if bar_width + 3 < inner:
        line.append("   ", style=p.whisper)
        line.append_text(state)
    return [
        _merge(Text("FOCUS", style=p.warm_bold), keys, inner),
        title,
        line,
    ]


def _hero(
    view: View,
    width: int,
    p: Palette,
    timer: TimerState | None,
    *,
    roomy: bool = False,
) -> list[Text]:
    inner = max(0, width - 2)
    if timer is not None:
        body = _hero_timer(timer, inner, p)
    else:
        body = _hero_focus(view, inner, p)
    if roomy:
        body = [_blank(), *body, _blank()]
    out: list[Text] = []
    for line in body:
        full = Text(BAR, style=p.warm_bold)
        full.append(" ")
        full.append_text(_fit(line, inner))
        full.stylize(p.on_panel)
        out.append(full)
    return out


# ---------------------------------------------------------------------------
# agenda
# ---------------------------------------------------------------------------


def _group_of(entry: Row, now: datetime) -> str:
    if entry.overdue:
        return "OVERDUE"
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


def _glyph(entry: Row, p: Palette, *, past: bool) -> tuple[str, str]:
    if entry.state == "DONE":
        return "✓", p.done
    if entry.overdue:
        return "!", p.bad
    if entry.state == "NEXT":
        return "◐", p.warm
    if entry.state in {"WAIT", "SOMEDAY"}:
        return "◌", p.quiet
    return "○", p.whisper if past else p.quiet


def _row_meta(entry: Row, now: datetime, p: Palette) -> Text:
    out = Text()
    if entry.overdue and entry.due is not None:
        if entry.due.date() == now.date():
            late = max(1, int((now - entry.due).total_seconds() // 60))
            out.append(f"{late}m late" if late < 60 else f"{late // 60}h{late % 60:02d} late", style=p.bad)
        else:
            days = max(2, (now.date() - entry.due.date()).days)
            out.append(f"{days}d over", style=p.bad)
        return out
    if entry.due is None:
        out.append("someday" if entry.state == "TODO" else entry.state.lower(), style=p.quiet)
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


def _agenda_line(entry: Row, now: datetime, width: int, p: Palette, *, selected: bool) -> Text:
    past = _is_past_event(entry, now)
    marker = Text(BAR if selected else " ", style=p.warm_bold)
    glyph, glyph_style = _glyph(entry, p, past=past)
    when = Text(f"{entry.due:%H:%M}") if entry.due is not None and not entry.all_day else Text("")
    if past or (entry.due is not None and entry.due.date() != now.date()):
        when.style = p.quiet
    else:
        when.style = p.warm
    if entry.state == "DONE":
        title_style = p.done
    elif past:
        title_style = p.quiet
    elif selected:
        title_style = p.strong
    else:
        title_style = p.body
    title = Text(entry.title, style=title_style)
    for tag in entry.tags:
        title.append(f"  #{tag}", style=p.whisper)
    left = Text()
    left.append_text(marker)
    left.append_text(Text(glyph + " ", style=glyph_style))
    left.append_text(_fit_right(when, 5))
    left.append("  ")
    left.append_text(title)
    return _merge(left, _row_meta(entry, now, p), width)


# ---------------------------------------------------------------------------
# edit-in-place
# ---------------------------------------------------------------------------


def _window(buffer: str, cursor: int, width: int) -> tuple[str, int]:
    """The part of `buffer` that fits `width` cells with the caret visible."""
    if width <= 0:
        return "", 0
    cursor = max(0, min(cursor, len(buffer)))
    start = cursor
    cells = 0
    while start > 0:
        step = cell_len(buffer[start - 1])
        if cells + step > width - 1:
            break
        start -= 1
        cells += step
    end = cursor
    while end < len(buffer):
        step = cell_len(buffer[end])
        if cells + step > width - 1:
            break
        cells += step
        end += 1
    return buffer[start:end], cursor - start


def _parsed_preview(edit: EditState, now: datetime, width: int, p: Palette) -> Text:
    parsed = parse_quick_add(edit.buffer, now)
    parts: list[tuple[str, str]] = []
    if parsed.due is not None:
        if parsed.all_day:
            when = f"{parsed.due.day} {parsed.due:%b}"
            if parsed.due.date() == now.date():
                when = "Today"
            elif parsed.due.date() == now.date() + timedelta(days=1):
                when = "Tomorrow"
        else:
            day = parsed.due.date()
            if day == now.date():
                prefix = "Today"
            elif day == now.date() + timedelta(days=1):
                prefix = "Tomorrow"
            elif day < now.date():
                prefix = "Overdue"
            elif day < now.date() + timedelta(days=7):
                prefix = parsed.due.strftime("%a")
            else:
                prefix = f"{parsed.due.day} {parsed.due:%b}"
            when = f"{prefix} {parsed.due:%H:%M}"
        parts.append((when, p.warm))
    if parsed.repeat:
        parts.append((f"↻ {parsed.repeat}", p.quiet))
    for tag in parsed.tags:
        parts.append((f"#{tag}", p.quiet))
    if parsed.minutes:
        parts.append((f"{parsed.minutes}m", p.quiet))
    out = Text("→ ", style=p.whisper)
    if not parts:
        out.append("no date or tag · save keeps what it had", style=p.whisper)
        return _clip(out, width)
    for index, (value, style) in enumerate(parts):
        if index:
            out.append("  ", style=p.whisper)
        out.append(value, style=style)
    return _clip(out, width)


def _edit_block(
    edit: EditState,
    now: datetime,
    width: int,
    p: Palette,
    *,
    marker: str,
) -> list[Text]:
    hint = Text("⏎ save  esc cancel", style=p.whisper)
    body_width = max(6, width - 2 - hint.cell_len - 2)
    visible, caret = _window(edit.buffer, edit.cursor, body_width)
    body = Text()
    body.append(visible[:caret], style=p.strong)
    body.append(CARET, style=p.warm_bold)
    body.append(visible[caret:], style=p.strong)
    line = Text()
    line.append(marker, style=p.warm_bold)
    line.append(" ")
    line.append_text(_fit(body, body_width))
    line.append("  ")
    line.append_text(hint)
    return [_fit(line, width), _parsed_preview(edit, now, width, p)]


# ---------------------------------------------------------------------------
# agenda window
# ---------------------------------------------------------------------------


def _agenda_lines(
    view: View,
    width: int,
    p: Palette,
    *,
    cursor: int,
    edit: EditState | None,
    airy: bool = False,
    tight: bool = False,
) -> tuple[list[tuple[Text, str]], int, int]:
    """The list as `(line, kind)` pairs: `label`, `row`, `edit`, `blank`, `note`.

    Only a window of rows around the cursor is turned into Text. A 200-row
    agenda must not cost 200 styled lines when 14 are visible.
    """
    all_rows = view.rows
    if all_rows and (edit is None or edit.item_id is not None):
        cursor = max(0, min(cursor, len(all_rows) - 1))
    offset = 0
    rows = all_rows
    if len(all_rows) > 80:
        low = max(0, cursor - 40)
        high = min(len(all_rows), cursor + 40)
        rows = all_rows[low:high]
        offset = low
    new_item = edit is not None and edit.item_id is None
    items: list[tuple[Text, str]] = []
    cursor_line = 0
    group: str | None = None

    def add(line: Text, kind: str) -> None:
        items.append((line, kind))
        if airy and kind == "row":
            items.append((_blank(), "blank"))

    def add_edit(block: list[Text]) -> None:
        for index, line in enumerate(block):
            items.append((line, "edit" if index == 0 else "note"))

    for index, entry in enumerate(rows):
        current = _group_of(entry, view.now)
        if current != group:
            if items and not tight:
                items.append((_blank(), "blank"))
            items.append((_label(current, p), "label"))
            group = current
        absolute = offset + index
        if edit is not None and not new_item and absolute == cursor:
            cursor_line = len(items)
            add_edit(_edit_block(edit, view.now, width, p, marker=BAR))
            continue
        if absolute == cursor:
            cursor_line = len(items)
        add(_agenda_line(entry, view.now, width, p, selected=absolute == cursor), "row")
    if new_item:
        block = _edit_block(edit, view.now, width, p, marker=PLUS)
        prefix = [(line, "edit" if index == 0 else "note") for index, line in enumerate(block)]
        if items:
            prefix.append((_blank(), "blank"))
        items = prefix + items
        cursor_line = 0
    elif not all_rows:
        items.append((Text("— nothing queued · a adds the first thing", style=p.quiet), "note"))
    while items and items[-1][1] in {"blank", "label"}:
        items.pop()
    return items, cursor_line, offset


def _window_items(
    items: list[tuple[Text, str]],
    cursor_line: int,
    capacity: int,
    total_rows: int,
    p: Palette,
    *,
    row_offset: int = 0,
) -> list[Text]:
    """Show the cursor, start at a group label, and never strand a label or the editor."""
    if capacity <= 0:
        return []
    if len(items) <= capacity:
        return [line for line, _ in items]
    start = max(0, min(cursor_line - capacity // 2, len(items) - capacity))
    need = min(len(items), cursor_line + 2)
    for back in range(4):
        candidate = start - back
        if candidate <= 0 or candidate >= len(items):
            continue
        if candidate + capacity < need:
            continue
        if items[candidate - 1][1] in {"blank", "label"}:
            start = candidate
            break
    window = list(items[start : start + capacity])
    while window and window[-1][1] in {"blank", "label"}:
        window.pop()
    rows_before = sum(1 for _, kind in items[:start] if kind == "row")
    rows_shown = sum(1 for _, kind in window if kind == "row")
    above = row_offset + rows_before
    hidden = max(0, total_rows - above - rows_shown)
    out = [line for line, _ in window]
    if hidden and len(out) < capacity:
        out.append(Text(f"↓ {hidden} more", style=p.whisper))
    if above and len(out) < capacity:
        out.insert(0, Text(f"↑ {above} above", style=p.whisper))
    return out


# ---------------------------------------------------------------------------
# receipt
# ---------------------------------------------------------------------------


def _minutes_label(minutes: int, p: Palette) -> Text:
    if minutes <= 0:
        return Text("—", style=p.whisper)
    return Text(_span(minutes), style=p.quiet)


def _receipt_line(view: View, width: int, p: Palette) -> Text:
    receipt = view.receipt
    if receipt.moves == 0:
        return Text("last 7 days  ·  nothing logged yet — f starts a timer", style=p.quiet)
    left = Text("last 7 days", style=p.quiet)
    left.append("  ", style=p.whisper)
    left.append(sparkline(receipt), style=p.warm)
    left.append("  ", style=p.whisper)
    left.append(f"{receipt.moves} moves", style=p.strong)
    left.append(f" · {_span(receipt.minutes)}", style=p.quiet)
    right = Text(f"today {receipt.today_moves} · {_span(receipt.today_minutes)}", style=p.quiet)
    return _merge(left, right, width)


def _receipt_days(view: View, width: int, p: Palette) -> list[Text]:
    receipt = view.receipt
    today = view.now.date().isoformat()
    peak = max((day.minutes for day in receipt.days), default=0)
    bar_width = max(6, min(18, width - 17))
    out: list[Text] = []
    for day in receipt.days:
        line = Text()
        is_today = day.iso == today
        line.append(day.label, style=p.strong if is_today else p.quiet)
        line.append("  ", style=p.whisper)
        filled = 0 if peak <= 0 else round(bar_width * day.minutes / peak)
        style = p.warm if is_today else p.quiet
        line.append("█" * filled, style=style)
        line.append("░" * (bar_width - filled), style=p.whisper)
        right = Text()
        if day.moves:
            right.append_text(_fit_right(Text(str(day.moves), style=p.strong if is_today else p.quiet), 2))
        else:
            right.append_text(_fit_right(Text("·", style=p.whisper), 2))
        right.append("  ")
        right.append_text(_fit_right(_minutes_label(day.minutes, p), 5))
        out.append(_merge(line, right, width))
    return out


def _receipt_totals(view: View, width: int, p: Palette) -> list[Text]:
    receipt = view.receipt
    total = Text(f"{receipt.moves} moves", style=p.strong)
    total.append("  ·  ", style=p.whisper)
    total.append(_span(receipt.minutes), style=p.warm)
    out = [_label("THIS WEEK", p), total]
    if receipt.best is not None:
        best = Text(f"best {receipt.best.label}", style=p.quiet)
        best.append("  ·  ", style=p.whisper)
        best.append(_span(receipt.best.minutes), style=p.quiet)
        out.append(best)
    return out


def _receipt_chart(view: View, width: int, p: Palette, levels: int) -> list[Text]:
    days = view.receipt.days
    if not days:
        return []
    today = view.now.date().isoformat()
    peak = max((day.minutes for day in days), default=0)
    cells = 2
    step = cells + 2
    out: list[Text] = []
    for level in range(levels, 0, -1):
        line = Text()
        for day in days:
            on = peak > 0 and day.minutes > 0 and round(day.minutes / peak * levels) >= level
            style = p.warm if day.iso == today else p.quiet
            line.append("█" * cells if on else " " * cells, style=style)
            line.append("  ")
        out.append(_clip(line, width))
    labels = Text()
    for day in days:
        label = day.label
        labels.append(label + " " * max(0, step - cell_len(label)), style=p.whisper)
    out.append(_clip(labels, width))
    return out


def _upcoming_events(view: View, limit: int = 2) -> list[Row]:
    out: list[Row] = []
    for entry in view.agenda:
        if entry.kind != "event":
            continue
        end = _event_end(entry)
        if end is None or end <= view.now:
            continue
        out.append(entry)
        if len(out) >= limit:
            break
    return out


def _receipt_up_next(view: View, width: int, p: Palette) -> list[Text]:
    out = [_label("UP NEXT", p)]
    events = _upcoming_events(view)
    if not events:
        out.append(Text("— clear day", style=p.whisper))
        return out
    for entry in events:
        assert entry.due is not None
        when = Text(f"{entry.due:%H:%M}", style=p.warm)
        when.append("  ", style=p.whisper)
        when.append(entry.title, style=p.body)
        if entry.due <= view.now:
            note = "now"
        elif entry.due.date() > view.now.date():
            note = "tomorrow"
        else:
            ahead = max(1, int((entry.due - view.now).total_seconds() // 60))
            note = f"in {_span(ahead)}"
        out.append(_merge(when, Text(note, style=p.quiet), width))
    return out


def _receipt_panel(view: View, width: int, height: int, p: Palette) -> list[Text]:
    receipt = view.receipt
    if receipt.moves == 0 or not receipt.days:
        empty = [
            _label("RECEIPT", p),
            _blank(),
            Text("nothing logged yet", style=p.quiet),
            Text("f starts a timer · d finishes", style=p.whisper),
        ]
        return empty + [_blank() for _ in range(max(0, height - len(empty)))]

    sections: list[list[Text]] = [
        [_label("RECEIPT", p), _blank(), *_receipt_days(view, width, p)],
        _receipt_totals(view, width, p),
    ]
    if height >= 22:
        budget = max(0, height - 21)
        levels = max(3, min(7, budget))
        sections.append([_label("MINUTES", p), *_receipt_chart(view, width, p, levels)])
    sections.append(_receipt_up_next(view, width, p))

    out: list[Text] = []
    for section in sections:
        block = ([_blank()] if out else []) + section
        if len(out) + len(block) > height:
            room = height - len(out) - (1 if out else 0)
            if room > 0:
                out.append(_blank())
                out.extend(section[:room])
            break
        out.extend(block)
    out.extend(_blank() for _ in range(height - len(out)))
    return out[:height]


# ---------------------------------------------------------------------------
# open time
# ---------------------------------------------------------------------------


def _open_windows(view: View) -> list[tuple[int, int]]:
    now_minutes = view.now.hour * 60 + view.now.minute
    cursor = now_minutes
    windows: list[tuple[int, int]] = []
    events = sorted(
        (
            entry
            for entry in view.agenda
            if entry.kind == "event" and entry.due is not None and entry.due.date() == view.now.date()
        ),
        key=lambda entry: entry.due or view.now,
    )
    for entry in events:
        assert entry.due is not None
        start = entry.due.hour * 60 + entry.due.minute
        end = start + (entry.minutes or 30)
        if end <= cursor:
            continue
        if start > cursor and start - cursor >= 20:
            windows.append((cursor, start))
        cursor = max(cursor, end)
    if DAY_END - cursor >= 20:
        windows.append((cursor, DAY_END))
    return windows[:3]


def _open_block(view: View, width: int, p: Palette) -> list[Text]:
    windows = _open_windows(view)
    if not windows:
        return []
    out = [_label("OPEN", p)]
    for start, end in windows:
        left = Text(f"{start // 60:02d}:{start % 60:02d}", style=p.quiet)
        left.append(" → ", style=p.whisper)
        left.append(f"{end // 60:02d}:{end % 60:02d}", style=p.quiet)
        out.append(_merge(left, Text(_span(end - start), style=p.quiet), width))
    return out


# ---------------------------------------------------------------------------
# help
# ---------------------------------------------------------------------------


HELP_KEYS: tuple[tuple[str, str], ...] = (
    ("a", "add a line"),
    ("⏎", "edit it"),
    ("d", "done"),
    ("f", "focus"),
    ("space", "pause"),
    ("u", "undo"),
    ("↑↓", "select"),
    ("g G", "top / bottom"),
    ("r", "refresh"),
    (":", "commands"),
    ("?", "this page"),
    ("q", "quit"),
)


HELP_EXAMPLES: tuple[str, ...] = (
    "dentist tomorrow 14:00",
    "every mon,wed gym 18:00",
    "write the spec 45m",
    "renew passport 12 dec",
    "read csapp #study",
)


def _example_result(text: str, now: datetime) -> str:
    parsed = parse_quick_add(text, now)
    parts: list[str] = []
    if parsed.due is not None:
        day = parsed.due.date()
        if day == now.date() + timedelta(days=1):
            prefix = "Tomorrow"
        elif day == now.date():
            prefix = "Today"
        elif day < now.date():
            prefix = "Overdue"
        elif day < now.date() + timedelta(days=7):
            prefix = parsed.due.strftime("%a")
        else:
            prefix = f"{parsed.due.day} {parsed.due:%b}"
        parts.append(prefix if parsed.all_day else f"{prefix} {parsed.due:%H:%M}")
    if parsed.repeat:
        parts.append(f"↻ {parsed.repeat}")
    for tag in parsed.tags:
        parts.append(f"#{tag}")
    if parsed.minutes:
        parts.append(f"{parsed.minutes}m")
    return "   ".join(parts) or "plain text"


def _help_body(view: View, width: int, p: Palette) -> list[Text]:
    sections: list[list[Text]] = []

    columns = 3
    col_width = max(16, min(22, width // columns))
    keys: list[Text] = [_label("KEYS", p)]
    row: list[Text] = []
    for key, name in HELP_KEYS:
        row.append(_fit(_keycap(key, name, p), col_width))
        if len(row) == columns:
            line = Text()
            for cell in row:
                line.append_text(cell)
            keys.append(_clip(line, width))
            row = []
    if row:
        line = Text()
        for cell in row:
            line.append_text(cell)
        keys.append(_clip(line, width))
    sections.append(keys)

    example_width = max(len(text) for text in HELP_EXAMPLES)
    result_width = max(cell_len(_example_result(text, view.now)) for text in HELP_EXAMPLES)
    result_width = min(result_width, max(0, width - example_width - 4))
    examples: list[Text] = [_label("TYPE LIKE YOU TALK", p)]
    for text in HELP_EXAMPLES:
        line = Text(text, style=p.body)
        line.append(" " * max(1, example_width - len(text) + 2), style=p.whisper)
        line.append("→  ", style=p.whisper)
        line.append(_example_result(text, view.now), style=p.warm)
        examples.append(_clip(line, width))
    sections.append(examples)

    note: list[Text] = [_label("THE RECEIPT", p)]
    note.append(Text("every timed block and finished thing lands in the week.", style=p.quiet))
    note.append(
        Text.assemble(
            ("f", p.warm_bold),
            (" starts a timer · ", p.quiet),
            ("d", p.warm_bold),
            (" finishes it · ", p.quiet),
            ("u", p.warm_bold),
            (" undoes it.", p.quiet),
        )
    )
    sections.append(note)
    return sections


def _help_screen(view: View, width: int, height: int, p: Palette) -> Text:
    content = width - 2 * PAD
    lines = [*_header(view, content, p)]
    for section in _help_body(view, content, p):
        block = ([_blank()] if lines else []) + section
        if len(lines) + len(block) + 2 > height:
            break
        lines.extend(block)
    while len(lines) < height - 1:
        lines.append(_blank())
    lines.append(Text("? or any key closes", style=p.whisper))
    return _screen(lines, width, height)


def render_help(view: View, width: int, height: int, palette: Palette = DARK) -> Text:
    if width < MIN_WIDTH or height < MIN_HEIGHT:
        return notice(width, height, palette)
    return _help_screen(view, width, height, palette)


# ---------------------------------------------------------------------------
# overlay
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


def _overlay_lines(overlay: Overlay, width: int, p: Palette, capacity: int) -> list[Text]:
    out = [Text(RULE * width, style=p.warm)]
    query = Text(": ", style=p.warm_bold)
    query.append(overlay.query, style=p.strong)
    query.append(CARET, style=p.warm)
    out.append(_fit(query, width))
    if not overlay.items:
        out.append(Text("  no matching command", style=p.whisper))
        return out
    items = overlay.items[: max(1, capacity)]
    key_width = min(8, max(2, max(cell_len(item.key) for item in items)))
    selected = max(0, min(overlay.selected, len(items) - 1))
    start = max(0, selected - capacity + 1) if len(overlay.items) > capacity else 0
    for index in range(start, min(len(overlay.items), start + capacity)):
        item = items[index] if index < len(items) else overlay.items[index]
        chosen = index == selected
        line = Text("▸ " if chosen else "  ", style=p.warm_bold)
        line.append(f"{item.key:<{key_width}}", style=p.warm_bold if chosen else p.warm)
        line.append("  ")
        title = Text(item.title, style=p.strong if chosen else p.body)
        if item.note:
            note = Text(item.note, style=p.quiet)
            left = Text()
            left.append_text(line)
            left.append_text(title)
            line = _merge(left, note, width)
        else:
            line.append_text(title)
            line = _fit(line, width)
        out.append(line)
    return out


# ---------------------------------------------------------------------------
# notice
# ---------------------------------------------------------------------------


def notice(width: int, height: int, p: Palette) -> Text:
    lines = [
        _blank(),
        Text("helm", style=p.strong),
        Text(f"needs {MIN_WIDTH}×{MIN_HEIGHT} · this is {width}×{height}", style=p.quiet),
        Text("resize the window or press q", style=p.quiet),
    ]
    return _screen(lines, width, height)


# ---------------------------------------------------------------------------
# layout
# ---------------------------------------------------------------------------


def _footer(
    width: int,
    p: Palette,
    *,
    flash: str | None,
    flash_kind: str,
) -> Text:
    tiers = [
        (
            ("a", "add"),
            ("⏎", "edit"),
            ("d", "done"),
            ("f", "focus"),
            ("u", "undo"),
            (":", "cmd"),
            ("?", "help"),
            ("q", "quit"),
        ),
        (
            ("a", "add"),
            ("⏎", "edit"),
            ("d", "done"),
            ("f", "focus"),
            (":", "cmd"),
            ("?", "help"),
        ),
    ]
    keys = _keycaps(list(tiers[-1]), p)
    for tier in tiers:
        candidate = _keycaps(list(tier), p)
        if candidate.cell_len <= width:
            keys = candidate
            break
    if not flash:
        return _fit(keys, width)
    style = p.bad if flash_kind == "bad" else (p.quiet if flash_kind == "quiet" else p.warm)
    note = Text(flash, style=style)
    room = width - keys.cell_len - 2
    if room >= 4:
        return _merge(keys, _clip(note, room), width)
    return _fit(keys, width)


def _columns(
    left: list[Text],
    right: list[Text],
    left_width: int,
    right_width: int,
    height: int,
    p: Palette,
) -> list[Text]:
    out: list[Text] = []
    last = 0
    for index in range(max(len(left), len(right))):
        if index < len(left) and left[index].cell_len:
            last = index
        if index < len(right) and right[index].cell_len:
            last = index
    for index in range(height):
        left_line = left[index] if index < len(left) else Text("")
        right_line = right[index] if index < len(right) else Text("")
        line = _fit(left_line, left_width)
        line.append(" ", style=p.whisper)
        line.append(DIVIDER if index <= last else " ", style=p.whisper)
        line.append(" ", style=p.whisper)
        line.append_text(_fit(right_line, right_width))
        out.append(line)
    return out


def _stacked_bottom(
    view: View,
    width: int,
    p: Palette,
    *,
    flash: str | None,
    flash_kind: str,
    rule: bool,
    band_rule: bool,
) -> list[Text]:
    out: list[Text] = [_blank()]
    if band_rule:
        out.append(Text(RULE * width, style=p.whisper))
    out.append(_receipt_line(view, width, p))
    if rule:
        out.append(Text(RULE * width, style=p.whisper))
    out.append(_footer(width, p, flash=flash, flash_kind=flash_kind))
    return out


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
    p = palette
    if width < MIN_WIDTH or height < MIN_HEIGHT:
        return notice(width, height, p)

    content = width - 2 * PAD
    wide = content >= 92 and height >= 30
    roomy = height >= 34
    bottom_rule = height >= 30

    head = _header(view, content, p)
    head.append(_blank())
    head.extend(_hero(view, content, p, timer, roomy=roomy))
    head.append(_blank())

    footer = _footer(content, p, flash=flash, flash_kind=flash_kind)

    if overlay is not None:
        budget = max(1, min(6, height - len(head) - 1 - 4 - 2))
        band = _overlay_lines(overlay, content, p, budget)
        body_height = max(0, height - len(head) - len(band) - 1)
        body = _body(view, content, body_height, p, cursor=cursor, edit=edit, wide=wide, roomy=roomy)
        while len(body) < body_height:
            body.append(_blank())
        lines = head + body[:body_height] + band + [footer]
        return _screen(lines, width, height)

    if wide:
        tail = [_blank(), Text(RULE * content, style=p.whisper)] if bottom_rule else []
        body_height = height - len(head) - len(tail) - 1
        body = _body(view, content, body_height, p, cursor=cursor, edit=edit, wide=True, roomy=roomy)
        while len(body) < body_height:
            body.append(_blank())
        lines = head + body[:body_height] + tail + [footer]
        return _screen(lines, width, height)

    tail = _stacked_bottom(
        view,
        content,
        p,
        flash=flash,
        flash_kind=flash_kind,
        rule=bottom_rule,
        band_rule=22 <= height < 30,
    )
    body_height = height - len(head) - len(tail)
    body = _body(view, content, body_height, p, cursor=cursor, edit=edit, wide=False, roomy=roomy)
    while len(body) < body_height:
        body.append(_blank())
    lines = head + body[:body_height] + tail
    return _screen(lines, width, height)


def _body(
    view: View,
    width: int,
    height: int,
    p: Palette,
    *,
    cursor: int,
    edit: EditState | None,
    wide: bool,
    roomy: bool,
) -> list[Text]:
    if height <= 0:
        return []
    if not wide:
        return _agenda_window(view, width, height, p, cursor, edit, roomy=roomy)

    gutter = 3
    left_width = max(30, round(width * 0.57))
    right_width = width - left_width - gutter
    if right_width < 28:
        right_width = 28
        left_width = width - right_width - gutter

    left = _left_column(
        view, left_width, height, p, cursor=cursor, edit=edit, roomy=roomy
    )

    right = _receipt_panel(view, right_width, height, p)
    return _columns(left, right, left_width, right_width, height, p)


def _agenda_window(
    view: View,
    width: int,
    height: int,
    p: Palette,
    cursor: int,
    edit: EditState | None,
    *,
    roomy: bool,
) -> list[Text]:
    items, cursor_line, offset = _agenda_lines(
        view, width, p, cursor=cursor, edit=edit, airy=roomy
    )
    if len(items) > height and roomy:
        items, cursor_line, offset = _agenda_lines(view, width, p, cursor=cursor, edit=edit)
    if len(items) > height and edit is not None and edit.item_id is None:
        tight, tight_line, tight_offset = _agenda_lines(
            view, width, p, cursor=cursor, edit=edit, tight=True
        )
        if len(tight) <= height:
            items, cursor_line, offset = tight, tight_line, tight_offset
    out = _window_items(
        items, cursor_line, height, len(view.rows), p, row_offset=offset
    )
    if roomy:
        block = _open_block(view, width, p)
        if block and len(out) + len(block) + 1 <= height:
            out = [*out, _blank(), *block]
    return out


def _left_column(
    view: View,
    width: int,
    height: int,
    p: Palette,
    *,
    cursor: int,
    edit: EditState | None,
    roomy: bool,
) -> list[Text]:
    def build(airy: bool, tight: bool = False) -> tuple[list[tuple[Text, str]], int, int]:
        items, cursor_line, offset = _agenda_lines(
            view, width, p, cursor=cursor, edit=edit, airy=airy, tight=tight
        )
        block = _open_block(view, width, p) if roomy else []
        if block and len(items) + len(block) + 1 <= height:
            items = items + [(_blank(), "blank")] + [(line, "note") for line in block]
        return items, cursor_line, offset

    items, cursor_line, offset = build(roomy)
    if len(items) > height:
        items, cursor_line, offset = build(False)
    if len(items) > height and edit is not None and edit.item_id is None:
        tight, tight_line, tight_offset = build(False, True)
        if len(tight) <= height:
            items, cursor_line, offset = tight, tight_line, tight_offset
    return _window_items(
        items, cursor_line, height, len(view.rows), p, row_offset=offset
    )
