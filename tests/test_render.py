"""Headless snapshot and invariant tests for helm.render.

`render.py` is pure: `State` + terminal size -> `rich.text.Text`. Every test
here prints that Text through a fixed-size `Console` and inspects the plain
text, so the assertions are about what a terminal actually shows, not about
internal objects. Snapshots live next to this file in `tests/snapshots/`.
"""

from __future__ import annotations

from datetime import datetime

import pytest
from _snap import assert_snapshot, render_lines, render_plain, snapshot_path
from rich.cells import cell_len

from helm.render import DARK, MONO, render_help, render_screen, render_welcome
from helm.state import Action, Event, Source, State, fake_state

NOW = datetime(2026, 12, 2, 10, 4, 0)
ALL_SOURCES = ("agenda", "tasks", "learning", "inbox", "commits", "weather")


# --------------------------------------------------------------------------- fixtures


def empty_state() -> State:
    """A quiet morning: no events, no actions, nothing stale, every source ok."""
    return State(
        now=NOW,
        weather="7° clear",
        weather_detail="no rain today",
        sources={name: Source(name, age_seconds=30) for name in ALL_SOURCES},
    )


def unicode_state() -> State:
    """CJK, emoji (including a ZWJ sequence) and combining marks in every title."""
    state = fake_state()
    state.do_now = Action(
        "unicode",
        "日本語のタイトル 🧪 cafe\u0301 e\u0301\u0301 combining marks 中文 中文 中文 end",
        "理由 ✓ · reason",
        "task",
        10,
    )
    state.events = [
        Event("u1", "会議 🚀 cafe\u0301", NOW.replace(hour=11, minute=0), 45),
        Event("u2", "家族 👨‍👩‍👧‍👦 emoji", NOW.replace(hour=15, minute=0), 30),
        Event(
            "u3", "الاجتماع 中文 中文 中文 中文 中文 中文 中文 中文 中文 中文", NOW.replace(hour=18)
        ),
    ]
    return state


def screen_lines(state: State, width: int, height: int, **kwargs: object) -> list[str]:
    return render_lines(render_screen(state, width, height, **kwargs), width, height)


def footer_of(state: State, width: int, height: int, **kwargs: object) -> str:
    return screen_lines(state, width, height, **kwargs)[-1].rstrip()


SIZES = [(80, 24), (120, 40), (60, 20), (50, 16)]


# --------------------------------------------------------------------------- snapshots


def test_snapshot_screen_80x24() -> None:
    assert_snapshot("screen-80x24.txt", screen_lines(fake_state(), 80, 24))


def test_snapshot_screen_120x40() -> None:
    assert_snapshot("screen-120x40.txt", screen_lines(fake_state(), 120, 40))


def test_snapshot_screen_60x20() -> None:
    assert_snapshot("screen-60x20.txt", screen_lines(fake_state(), 60, 20))


def test_snapshot_empty_80x24() -> None:
    assert_snapshot("empty-80x24.txt", screen_lines(empty_state(), 80, 24))


def test_snapshot_help_80x24() -> None:
    text = render_help(fake_state(), 80, 24)
    assert_snapshot("help-80x24.txt", render_lines(text, 80, 24))


def test_snapshot_welcome_80x24() -> None:
    text = render_welcome(fake_state(), 80, 24)
    assert_snapshot("welcome-80x24.txt", render_lines(text, 80, 24))


def test_welcome_explains_the_keys_in_plain_words() -> None:
    rendered = render_plain(render_welcome(fake_state(), 80, 24), 80, 24)
    assert "WELCOME TO HELM" in rendered
    assert "DO THIS NOW" in rendered
    assert "Press d" in rendered
    assert "Press u" in rendered
    assert "Press any key to start" in rendered


def test_welcome_fits_without_overflow() -> None:
    for width, height in ((80, 24), (60, 18)):
        lines = render_lines(render_welcome(fake_state(), width, height), width, height)
        assert len(lines) == height
        assert all(cell_len(line) <= width for line in lines)


def test_snapshot_files_exist() -> None:
    names = [
        "screen-80x24.txt",
        "screen-120x40.txt",
        "screen-60x20.txt",
        "empty-80x24.txt",
        "help-80x24.txt",
    ]
    for name in names:
        path = snapshot_path(name)
        assert path.is_file(), f"missing {path}"
        assert path.read_text(encoding="utf-8").strip(), f"{name} is empty"


# --------------------------------------------------------------------------- geometry


@pytest.mark.parametrize(("width", "height"), SIZES)
def test_screen_has_exactly_height_lines(width: int, height: int) -> None:
    """One line per terminal row: no wrapped line, no trailing blank row."""
    lines = screen_lines(fake_state(), width, height)
    assert len(lines) == height


@pytest.mark.parametrize(("width", "height"), SIZES)
def test_help_has_exactly_height_lines(width: int, height: int) -> None:
    lines = render_lines(render_help(fake_state(), width, height), width, height)
    assert len(lines) == height


@pytest.mark.parametrize(
    ("width", "height"),
    [
        (52, 16),
        (51, 16),
        (56, 16),
        (79, 23),
        (80, 17),
        (80, 34),
        (81, 25),
        (100, 30),
        (160, 50),
        (200, 60),
    ],
)
def test_line_count_matches_height_across_sizes(width: int, height: int) -> None:
    """Sizes on either side of every layout breakpoint keep the frame exact."""
    lines = screen_lines(fake_state(), width, height)
    assert len(lines) == height


@pytest.mark.parametrize(("width", "height"), SIZES)
def test_screen_never_exceeds_width(width: int, height: int) -> None:
    for number, line in enumerate(screen_lines(fake_state(), width, height), start=1):
        assert cell_len(line) <= width, (
            f"line {number} is {cell_len(line)} cells at {width}x{height}"
        )


@pytest.mark.parametrize(("width", "height"), SIZES)
def test_help_never_exceeds_width(width: int, height: int) -> None:
    lines = render_lines(render_help(fake_state(), width, height), width, height)
    for number, line in enumerate(lines, start=1):
        assert cell_len(line) <= width, f"help line {number} overflows at {width}x{height}"


# --------------------------------------------------------------------------- content


def test_screen_shows_every_section_and_the_decision() -> None:
    rendered = render_plain(render_screen(fake_state(), 80, 24), 80, 24)
    assert "DO THIS NOW" in rendered
    assert "UP NEXT" in rendered
    assert "TODAY" in rendered
    assert "ATTENTION" in rendered
    assert "PROGRESS" in rendered
    assert "Check jobs — LinkedIn, jobs.ge" in rendered
    assert "3° overcast" in rendered


@pytest.mark.parametrize(("width", "height"), [(80, 24), (120, 40)])
def test_footer_has_every_key(width: int, height: int) -> None:
    footer = footer_of(fake_state(), width, height)
    for keys in ("a add", "n note", "d mark done", "u undo", "? guide", "q quit"):
        assert keys in footer
    assert ("r refresh" in footer) == (width >= 100)


def test_tight_screen_keeps_every_section_and_label() -> None:
    """60x20 is the minimum: every section survives, with inline labels."""
    lines = screen_lines(fake_state(), 60, 20)
    rendered = "\n".join(lines)
    assert "Check jobs — LinkedIn, jobs.ge" in rendered
    assert "TODAY" in rendered
    assert "ATTENTION" in rendered
    assert "PROGRESS" in rendered
    assert "tinygpt idle 4d" in rendered
    assert "8/32 lessons" in rendered


def test_minimum_size_message() -> None:
    rendered = "\n".join(screen_lines(fake_state(), 50, 16))
    assert "needs 60×18" in rendered
    assert "50×16" in rendered
    assert "DO THIS NOW" not in rendered
    assert "ATTENTION" not in rendered


def test_below_minimum_height_message() -> None:
    rendered = "\n".join(screen_lines(fake_state(), 80, 17))
    assert "needs 60×18" in rendered
    assert "80×17" in rendered


def test_minimum_size_keeps_the_core_keys() -> None:
    footer = footer_of(fake_state(), 60, 18)
    for keys in ("a add", "n note", "d done", "u undo", "? help", "q quit"):
        assert keys in footer
    # Refresh still works; it just does not need footer space at 60 cols.
    assert "r refresh" not in footer


# --------------------------------------------------------------------------- help


def test_help_lists_every_key() -> None:
    rendered = render_plain(render_help(fake_state(), 80, 24), 80, 24)
    for keys in (
        "a add",
        "n note",
        "d mark done",
        "u undo",
        "r refresh",
        "? guide",
        "q quit",
    ):
        assert keys in rendered
    assert "esc close" in rendered
    assert "any key closes" in rendered


def test_help_lists_every_source() -> None:
    rendered = render_plain(render_help(fake_state(), 80, 24), 80, 24)
    assert "SOURCES" in rendered
    for label in ("tasks.md", "PROGRESS.md", "inbox/", "local agenda", "git log", "Open-Meteo"):
        assert label in rendered


def test_help_reports_unavailable_sources() -> None:
    state = fake_state()
    state.sources["weather"] = Source("weather", ok=False, error="timed out")
    rendered = render_plain(render_help(state, 80, 24), 80, 24)
    assert "timed out" in rendered


# --------------------------------------------------------------------------- palette


def test_mono_palette_has_identical_text() -> None:
    """Colour must never carry meaning; mono must degrade to the same words."""
    dark = render_plain(render_screen(fake_state(), 80, 24, palette=DARK), 80, 24)
    mono = render_plain(render_screen(fake_state(), 80, 24, palette=MONO), 80, 24)
    assert mono == dark
    assert render_plain(render_help(fake_state(), 80, 24, palette=MONO), 80, 24) == render_plain(
        render_help(fake_state(), 80, 24, palette=DARK), 80, 24
    )


def test_flash_kind_does_not_change_text() -> None:
    ok = render_plain(render_screen(fake_state(), 80, 24, flash="saved", flash_kind="ok"), 80, 24)
    bad = render_plain(render_screen(fake_state(), 80, 24, flash="saved", flash_kind="err"), 80, 24)
    assert ok == bad


# --------------------------------------------------------------------------- unicode


@pytest.mark.parametrize(("width", "height"), [(60, 20), (80, 24), (120, 40)])
def test_wide_glyphs_stay_within_width(width: int, height: int) -> None:
    """CJK, emoji and combining marks must not push a row past the terminal."""
    lines = screen_lines(unicode_state(), width, height)
    assert len(lines) == height
    for number, line in enumerate(lines, start=1):
        assert cell_len(line) <= width, (
            f"unicode line {number} is {cell_len(line)} cells at {width}"
        )


def test_wide_glyphs_survive_truncation() -> None:
    rendered = "\n".join(screen_lines(unicode_state(), 80, 24))
    assert "日本語のタイトル" in rendered
    assert "会議" in rendered


# --------------------------------------------------------------------------- truncation


def test_long_action_title_truncates_with_ellipsis() -> None:
    state = fake_state()
    state.do_now = Action("long", "A" * 300, "a very good reason", "task", 10)
    lines = screen_lines(state, 80, 24)
    assert len(lines) == 24
    hits = [line for line in lines if "AAAA" in line]
    assert len(hits) == 1, "the action title must occupy exactly one row"
    assert hits[0].rstrip().endswith("…")
    assert all(cell_len(line) <= 80 for line in lines)


def test_long_event_title_truncates_without_wrapping() -> None:
    state = fake_state()
    state.events = [Event("long", "Z" * 200, NOW.replace(hour=19, minute=0), 60)]
    state.next_event = None
    state.current_event = None
    lines = screen_lines(state, 80, 24)
    assert len(lines) == 24
    hits = [line for line in lines if "ZZZZ" in line]
    assert len(hits) == 1, "one agenda row, never a second wrapped row"
    assert "…" in hits[0]
    assert hits[0].rstrip().endswith("60m")


def test_minimum_width_never_overflows() -> None:
    state = fake_state()
    state.do_now = Action("job", "X" * 200, "why", "job", 15)
    lines = screen_lines(state, 60, 24)
    assert "…" in "\n".join(lines)
    assert all(cell_len(line) <= 60 for line in lines)


# --------------------------------------------------------------------------- footer + flash


def test_flash_does_not_shift_the_key_line() -> None:
    quiet = footer_of(fake_state(), 80, 24)
    flashed = footer_of(fake_state(), 80, 24, flash="task added")
    marker = "q quit"
    assert marker in quiet and marker in flashed
    assert (
        flashed[: flashed.index(marker) + len(marker)] == quiet[: quiet.index(marker) + len(marker)]
    )
    assert flashed.endswith("task added")
    assert cell_len(flashed) <= 80


def test_flash_replaces_the_refresh_stamp() -> None:
    footer = footer_of(fake_state(), 80, 24, flash="task added")
    assert "refreshed" not in footer
    assert "task added" in footer


def test_long_flash_keeps_the_keys_intact() -> None:
    """A flash wider than the free space must never break the key line."""
    footer = footer_of(fake_state(), 80, 24, flash="x" * 80)
    for keys in ("a add", "n note", "d mark done", "u undo", "? guide", "q quit"):
        assert keys in footer
    order = [footer.index(keys) for keys in ("a add", "n note", "d mark done", "q quit")]
    assert order == sorted(order)


# --------------------------------------------------------------------------- determinism


def test_render_is_deterministic() -> None:
    first = screen_lines(fake_state(), 80, 24)
    second = screen_lines(fake_state(), 80, 24)
    assert first == second
    assert render_plain(render_help(fake_state(), 80, 24), 80, 24) == render_plain(
        render_help(fake_state(), 80, 24), 80, 24
    )


# --------------------------------------------------------------------------- known issues


def test_roomy_narrow_keeps_momentum_at_80x34() -> None:
    lines = screen_lines(fake_state(), 80, 34)
    assert len(lines) == 34
    assert any(line.strip().startswith("PROGRESS") for line in lines)
    assert any("8/32 lessons" in line for line in lines)


def test_empty_state_shows_a_call_to_action() -> None:
    rendered = "\n".join(screen_lines(empty_state(), 80, 24))
    assert "NOTHING QUEUED" in rendered
    assert "[a] add a task" in rendered
    assert "[?] guide" in rendered
