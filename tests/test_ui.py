"""Headless tests for `helm.ui` — the one screen, at fixed sizes.

Everything here prints the returned `Text` through a fixed-size Rich console,
so the assertions are about what a terminal actually shows. No I/O, no store,
no clock: the demo `View` and hand-built rows are all the renderer gets.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta

import pytest
from _snap import assert_snapshot, render_lines
from rich.cells import cell_len
from rich.console import Console

from helm import ui
from helm.editor.demo import DEMO_NOW, demo_view
from helm.editor.focus import pause_timer, start_timer, tick_timer
from helm.editor.model import EditState, Row, View

SIZES = [(60, 18), (80, 24), (96, 30), (100, 34), (120, 40)]
ACCENT = ui.DARK.accent


# --------------------------------------------------------------------------- helpers


def plain(text, width: int, height: int) -> str:
    return "\n".join(render_lines(text, width, height))


def styles_at(text, needle: str, occurrence: int = 0):
    """The resolved Rich style of the first cell of `needle` in the plain text."""
    start = -1
    for _ in range(occurrence + 1):
        start = text.plain.index(needle, start + 1)
    return text.get_style_at_offset(Console(), start)


def make_row(index: int, now: datetime, **overrides) -> Row:
    row = Row(
        item_id=f"row-{index}",
        title=f"Item {index}",
        state="TODO",
        kind="task",
        due=now.replace(hour=0, minute=0) + timedelta(days=index % 5, hours=9 + index % 8),
        all_day=False,
        repeat=None,
        tags=(),
        when="Today 10:00",
        meta="",
        section="agenda",
        overdue=False,
        minutes=25,
    )
    return replace(row, **overrides)


def stress_view() -> View:
    """Long titles, several tags, wide glyphs and a long weather string."""
    base = demo_view()
    rows = []
    for index, entry in enumerate(base.rows):
        rows.append(
            replace(
                entry,
                title=(
                    f"{entry.title} — a deliberately overlong title that must truncate "
                    "日本語 中文 café ✦"
                ),
                tags=("health", "deep-work", "日本語"),
            )
        )
    return replace(
        base,
        agenda=tuple(rows[: len(base.agenda)]),
        weather="-13° heavy snow showers with strong gusts",
        weather_detail="snow until 16:00, then clearing",
    )


def long_view(count: int = 200) -> View:
    base = demo_view()
    rows = tuple(
        make_row(
            index,
            base.now,
            title=f"Task {index:03d} 日本語 with a long tail",
            tags=("work", "later"),
            due=base.now.replace(hour=9) + timedelta(hours=index * 3),
            repeat=None,
        )
        for index in range(count)
    )
    return replace(base, agenda=rows, open_rows=())


def empty_view() -> View:
    return View(now=DEMO_NOW)


# --------------------------------------------------------------------------- invariants


@pytest.mark.parametrize(("width", "height"), SIZES)
@pytest.mark.parametrize(
    "factory",
    [demo_view, stress_view, empty_view, long_view],
    ids=["demo", "stress", "empty", "200-rows"],
)
def test_exact_dimensions_and_width(factory, width: int, height: int) -> None:
    view = factory()
    lines = render_lines(ui.render_view(view, width, height), width, height)
    assert len(lines) == height
    assert all(cell_len(line) <= width for line in lines)


@pytest.mark.parametrize(("width", "height"), SIZES)
def test_large_cursor_stays_visible(width: int, height: int) -> None:
    view = long_view(40)
    text = ui.render_view(view, width, height, cursor=33)
    lines = render_lines(text, width, height)
    assert len(lines) == height
    assert any("Task 033" in line for line in lines)


def test_no_traceback_or_none_with_200_rows() -> None:
    for width, height in [(60, 18), (80, 24), (120, 40)]:
        text = plain(ui.render_view(long_view(200), width, height), width, height)
        assert "Traceback" not in text
        assert "None" not in text
        assert "→  no" not in text


def test_notice_below_minimum() -> None:
    text = plain(ui.render_view(demo_view(), 50, 16), 50, 16)
    assert "needs 60×18 · this is 50×16" in text
    assert "resize the window or press q" in text


# --------------------------------------------------------------------------- snapshots


def test_snapshot_80x24() -> None:
    assert_snapshot("v2-80x24.txt", render_lines(ui.render_view(demo_view(), 80, 24), 80, 24))


def test_snapshot_120x40() -> None:
    assert_snapshot(
        "v2-120x40.txt", render_lines(ui.render_view(demo_view(), 120, 40), 120, 40)
    )


def test_snapshot_60x18() -> None:
    assert_snapshot("v2-60x18.txt", render_lines(ui.render_view(demo_view(), 60, 18), 60, 18))


# --------------------------------------------------------------------------- the frame


def test_80x24_has_the_whole_story() -> None:
    text = plain(ui.render_view(demo_view(), 80, 24), 80, 24)
    assert "helm" in text
    assert "NOW" in text
    assert "TODAY" in text and "TOMORROW" in text
    assert "last 7 days" in text
    assert "a add" in text and "q quit" in text


def test_120x40_is_two_columns_with_a_divider() -> None:
    lines = render_lines(ui.render_view(demo_view(), 120, 40), 120, 40)
    divided = [line for line in lines if "│" in line]
    assert len(divided) >= 20
    assert any("RECEIPT" in line for line in lines)
    assert any("THIS WEEK" in line for line in lines)
    assert any("MINUTES" in line for line in lines)
    assert any("UP NEXT" in line for line in lines)


def test_60x18_stays_complete_and_marks_overflow() -> None:
    text = plain(ui.render_view(demo_view(), 60, 18), 60, 18)
    assert "NOW" in text
    assert "✓" not in text
    assert "more" in text  # the list is longer than 18 rows
    assert "last 7 days" in text


# --------------------------------------------------------------------------- empty states


def test_empty_view_explains_itself() -> None:
    text = plain(ui.render_view(empty_view(), 80, 24), 80, 24)
    assert "Nothing queued" in text
    assert "— nothing queued · a adds the first thing" in text
    assert "nothing logged yet — f starts a timer" in text
    assert "weather —" in text


def test_empty_receipt_panel() -> None:
    text = plain(ui.render_view(empty_view(), 120, 40), 120, 40)
    assert "RECEIPT" in text
    assert "nothing logged yet" in text


def test_no_weather_is_not_an_error() -> None:
    view = replace(demo_view(), weather="—", weather_detail="")
    text = plain(ui.render_view(view, 80, 24), 80, 24)
    assert "weather —" in text


# --------------------------------------------------------------------------- editing


def test_edit_mode_shows_buffer_preview_and_hint() -> None:
    view = demo_view()
    edit = EditState(
        item_id=view.rows[1].item_id,
        buffer="dentist tomorrow 14:00 #health 45m",
        cursor=len("dentist tomorrow 14:00 #health 45m"),
    )
    text = plain(ui.render_view(view, 80, 24, cursor=1, edit=edit), 80, 24)
    assert "▌ dentist tomorrow 14:00 #health 45m" in text
    assert "▏" in text
    assert "⏎ save  esc cancel" in text
    assert "→ Tomorrow 14:00  #health  45m" in text
    # The edited row is replaced, not duplicated.
    assert "10:00  Standup" not in text


def test_new_item_edit_renders_at_the_top_with_a_plus() -> None:
    view = demo_view()
    edit = EditState(item_id=None, buffer="write the spec 45m", cursor=len("write the spec 45m"))
    text = plain(ui.render_view(view, 80, 24, cursor=len(view.rows), edit=edit), 80, 24)
    assert "+ write the spec 45m" in text
    assert "→ 45m" in text
    assert text.index("+ write the spec") < text.index("TODAY")


def test_edit_preview_without_a_date_says_so() -> None:
    view = demo_view()
    edit = EditState(item_id=view.rows[0].item_id, buffer="just a thought", cursor=14)
    text = plain(ui.render_view(view, 80, 24, edit=edit), 80, 24)
    assert "→ no date or tag · save keeps what it had" in text


# --------------------------------------------------------------------------- timer


def test_timer_shows_clock_bar_and_state() -> None:
    view = demo_view()
    timer = tick_timer(start_timer(view.focus), 125)
    text = plain(ui.render_view(view, 80, 24, timer=timer), 80, 24)
    assert "FOCUS" in text
    assert "17:55" in text
    assert "▓" in text and "░" in text
    assert "in focus · 20m block" in text
    assert "f pause" in text and "d finish" in text


def test_timer_paused_and_done() -> None:
    view = demo_view()
    paused = pause_timer(tick_timer(start_timer(view.focus), 60))
    text = plain(ui.render_view(view, 80, 24, timer=paused), 80, 24)
    assert "paused" in text
    assert "f resume" in text

    done = tick_timer(start_timer(view.focus), 10_000)
    text = plain(ui.render_view(view, 80, 24, timer=done), 80, 24)
    assert "time is up" in text
    assert "d log it" in text


# --------------------------------------------------------------------------- overlay


def overlay_items() -> tuple[ui.OverlayItem, ...]:
    return (
        ui.OverlayItem("f", "focus 25", "timer on selected"),
        ui.OverlayItem("d", "done", "finish and log one move"),
        ui.OverlayItem("a", "add", "new line at the end"),
        ui.OverlayItem("e", "edit", "retitle or reschedule"),
        ui.OverlayItem("s", "someday", "park it until later"),
        ui.OverlayItem("x", "delete", "remove it, undoable"),
    )


def test_overlay_band_keeps_footer_positions() -> None:
    view = demo_view()
    plain_view = plain(ui.render_view(view, 80, 24), 80, 24)
    overlay = ui.Overlay("f", overlay_items(), selected=1)
    text = ui.render_view(view, 80, 24, overlay=overlay)
    lines = render_lines(text, 80, 24)
    assert len(lines) == 24
    assert plain_view.split("\n")[-1] == lines[-1]
    assert any(": f" in line for line in lines[-8:-4])
    assert any("▸ d" in line for line in lines)


def test_overlay_renders_key_title_and_bold_title() -> None:
    view = demo_view()
    text = ui.render_view(view, 80, 24, overlay=ui.Overlay("f", overlay_items(), selected=0))
    body = text.plain
    assert "focus 25" in body
    assert "timer on selected" in body
    style = styles_at(text, "focus 25")
    assert style.bold is True
    quiet = styles_at(text, "finish and log one move")
    assert quiet.bold is not True


def test_overlay_caps_at_six_commands() -> None:
    items = tuple(ui.OverlayItem(str(i), f"command {i}", "note") for i in range(9))
    lines = render_lines(ui.render_view(demo_view(), 80, 24, overlay=ui.Overlay("", items)), 80, 24)
    assert sum(1 for line in lines if line.strip().startswith("command")) <= 6


# --------------------------------------------------------------------------- help


@pytest.mark.parametrize(("width", "height"), [(80, 24), (60, 18), (120, 40)])
def test_help_fits_and_explains(width: int, height: int) -> None:
    lines = render_lines(ui.render_help(demo_view(), width, height), width, height)
    assert len(lines) == height
    assert all(cell_len(line) <= width for line in lines)
    body = "\n".join(lines)
    assert "KEYS" in body
    assert "TYPE LIKE YOU TALK" in body
    assert "→" in body
    assert "? or any key closes" in body


def test_help_examples_use_the_real_parser() -> None:
    body = plain(ui.render_help(demo_view(), 80, 24), 80, 24)
    assert "dentist tomorrow 14:00" in body
    assert "Tomorrow 14:00" in body
    assert "↻ mon,wed" in body


# --------------------------------------------------------------------------- mono


def test_mono_keeps_every_character_of_the_layout() -> None:
    for width, height in SIZES:
        dark = plain(ui.render_view(demo_view(), width, height), width, height)
        mono = plain(ui.render_view(demo_view(), width, height, palette=ui.MONO), width, height)
        assert dark == mono


@pytest.mark.parametrize(("width", "height"), SIZES)
def test_mono_does_not_rely_on_hue(width: int, height: int) -> None:
    view = demo_view()
    text = ui.render_view(view, width, height, palette=ui.MONO)
    for span in text.spans:
        style = str(span.style)
        assert ACCENT not in style
        assert "#E06C75" not in style


# --------------------------------------------------------------------------- row semantics


def test_past_event_is_dim_not_overdue() -> None:
    view = demo_view()
    past = make_row(
        99,
        view.now,
        title="Morning standup",
        kind="event",
        due=view.now.replace(hour=8, minute=0),
        minutes=30,
        overdue=False,
    )
    view = replace(view, agenda=(past, *view.agenda))
    text = ui.render_view(view, 80, 24)
    body = text.plain
    assert "Morning standup" in body
    assert "3d over" not in body.split("Morning standup")[0][-40:]
    assert "!" not in body.split("Morning standup")[0].splitlines()[-1]
    title_style = styles_at(text, "Morning standup")
    assert title_style.bold is not True
    time_style = styles_at(text, "08:00")
    assert time_style.color is None or str(time_style.color) != ACCENT


def test_selected_row_uses_a_bar_and_bold() -> None:
    text = ui.render_view(demo_view(), 80, 24, cursor=1)
    assert "▌" in text.plain
    assert styles_at(text, "Standup", 1).bold is True


def test_done_and_overdue_have_a_glyph_not_just_a_colour() -> None:
    view = demo_view()
    overdue = make_row(
        120,
        view.now,
        title="Overdue thing",
        due=view.now - timedelta(days=2),
        overdue=True,
    )
    done = make_row(121, view.now, title="Finished thing", state="DONE")
    view = replace(view, open_rows=(overdue, done))
    body = plain(ui.render_view(view, 120, 40), 120, 40)
    assert "Overdue thing" in body and "Finished thing" in body
    assert "!" in body and "✓" in body
    assert "2d over" in body


def test_a_task_late_today_says_minutes_not_one_day() -> None:
    from dataclasses import replace


    view = demo_view()
    late = replace(
        view.agenda[0],
        title="Send the invoice",
        due=view.now - __import__("datetime").timedelta(minutes=41),
        all_day=False,
        overdue=True,
    )
    view = replace(view, agenda=(late,), open_rows=())
    text = plain(ui.render_view(view, 80, 24), 80, 24)
    assert "41m late" in text
    assert "1d over" not in text
