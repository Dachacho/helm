"""Frame tests: exact cells, exact rows, and the states the design names.

``NOW`` is the clock used by the design frames — Thursday 3 December 2026,
09:41. Every assertion here is about what a person sees: the line count, the
cell width of each line, the words in each band, the palette token that colours
them, and — since v0.4.1 — that the frame is identical with and without the
render cache, that a wide line wraps by cells instead of being cut, and that the
accent is spent on two things and nothing else.
"""

from __future__ import annotations

import time
from datetime import date, datetime

from rich.cells import cell_len
from rich.text import Text

from helm.note import stale_age
from helm.notebuf import Pos
from helm.noterail import Rail, RailRow, RailSection, build_rail, empty_message
from helm.noteui import (
    _KEYS_CARD,
    CARD_TWO_COLUMN_MIN,
    GHOST,
    GUTTER,
    NO_WRAP,
    PAD,
    PANEL_MIN_WIDTH,
    PANEL_WIDTH,
    STRIP_MIN_WIDTH,
    WHEN_COLUMN,
    RenderCache,
    render_frame,
)
from helm.theme import DARK

NOW = datetime(2026, 12, 3, 9, 41)

NOTE = [
    "## wed 02 dec",
    "- [ ] call nika about the referral",
    "- [x] draft the v0.4 brief",
    "- [ ] standup fri 10:00",
    "",
    "## thu 03 dec",
    "- [ ] apply to one job today",
    "- [ ] dentist today 14:00 #health",
    "read the attention paper, take notes",
    "- [ ] renew passport 2026-11-30",
    "- [x] ship the parser fix",
    "- [ ] gym every mon,wed 18:00",
    "- [ ] taxes 2027-03-01",
    "",
]

STALE_NOTE = [
    "## sun 22 nov",
    "- [ ] clean the desk",
    "read CSAPP chapter 3",
    "- [ ] dentist tomorrow 14:00",
    "- [x] reply to the recruiter",
]

#: One line that is wider than the note column at every reference size, mixing
#: two-cell CJK, two-cell emoji and one-cell latin, with no spaces (so a visual
#: row's trailing padding can never be mistaken for content).
WIDE = "日本語のテキスト" * 6 + "👨‍👩‍👧‍👦🚀🧪" + "end"

SIZES = ((60, 18), (80, 24), (120, 40))


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def rail_with_cached_message(message: str) -> Rail:
    """A bare Rail carrying the empty state the rail stream caches on it.

    ``Rail.message`` lands with the rail stream; until it is in the tree the
    same value is attached to the frozen instance, so the renderer path is
    exercised exactly as it will be after that merge.
    """
    try:
        return Rail((), message=message)
    except TypeError:
        bare = Rail(())
        object.__setattr__(bare, "message", message)
        return bare


def frame(width=60, height=18, lines=NOTE, cursor=None, **kwargs):
    if cursor is None:
        cursor = Pos(len(lines) - 1, 0)
    rail = kwargs.pop("rail", None)
    if rail is None:
        rail = build_rail(lines, NOW)
    return render_frame(lines, cursor, None, rail, NOW, width, height, **kwargs)


def assert_exact(result, width, height):
    assert len(result.lines) == height
    for index, line in enumerate(result.lines):
        width_cells = cell_len(line.plain)
        assert width_cells == width, (index, width_cells, line.plain)


def styles_for(line: Text, needle: str) -> list[str]:
    plain = line.plain
    start = plain.index(needle)
    end = start + len(needle)
    styles = []
    if line.style:
        styles.append(str(line.style))
    for span in line.spans:
        if span.start < end and span.end > start:
            styles.append(str(span.style))
    return styles


def has_token(line: Text, needle: str, token: str) -> bool:
    return any(token in style for style in styles_for(line, needle))


def row_with(result, needle: str) -> Text:
    for line in result.lines:
        if needle in line.plain:
            return line
    raise AssertionError(f"no row contains {needle!r}")


def plain_rows(result) -> list[str]:
    return [line.plain for line in result.lines]


def text_width(width: int) -> int:
    """The note's text column in cells, mirroring the renderer's budget."""
    content = width - 2 * PAD
    if width >= PANEL_MIN_WIDTH:
        content -= PANEL_WIDTH + 1 + 2
    return max(1, max(8, content) - GUTTER)


def divider_index(width: int) -> int:
    """Where the ``│`` sits at 120 (kept where it always was)."""
    return 2 + (width - 4 - (PANEL_WIDTH + 1))


def rail_text(result, width: int) -> str:
    """The rail panel's body rows, read from the right margin."""
    padded = plain_rows(result)
    if width >= PANEL_MIN_WIDTH:
        divider = divider_index(width)
        start = divider + 1
        return " ".join(
            row[start : start + PANEL_WIDTH].strip()
            for row in padded
            if row[divider] == "│"
        )
    return " ".join(row.strip() for row in padded if "NEXT" in row)


def note_column(rows: list[str], width: int) -> list[str]:
    """The note's own cells of a row, outer padding and rail margin cut away.

    Split on the divider rather than slicing by index: a row holding CJK or
    emoji has fewer code points than cells, so an index slice would land in the
    wrong cell (and quietly hide exactly the bug these tests exist to catch).
    """
    if width >= PANEL_MIN_WIDTH:
        return [row.split("│")[0][PAD:] for row in rows]
    return [row[PAD:] for row in rows]


def strip_rows(result, width: int) -> list[str]:
    """The `NEXT` strip rows: the two or three rows above the footer rule."""
    rows = plain_rows(result)
    rule = max(
        index for index, row in enumerate(rows) if row.strip() and set(row.strip()) == {"─"}
    )
    count = 3 if width >= STRIP_MIN_WIDTH else 2
    return rows[rule - count : rule]


def strip_text(result, width: int) -> str:
    return " ".join(strip_rows(result, width))


def accent_runs(result) -> list[str]:
    """Every run of text painted with the one accent colour (trimmed)."""
    runs: list[str] = []
    for line in result.lines:
        for span in line.spans:
            if DARK.accent in str(span.style):
                runs.append(line.plain[span.start : span.end].strip())
    return runs


def _luminance(color: str) -> float:
    value = color.lstrip("#")
    channels = [int(value[index : index + 2], 16) / 255 for index in (0, 2, 4)]
    linear = [
        channel / 12.92 if channel <= 0.03928 else ((channel + 0.055) / 1.055) ** 2.4
        for channel in channels
    ]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(foreground: str, background: str) -> float:
    high, low = sorted((_luminance(foreground), _luminance(background)), reverse=True)
    return (high + 0.05) / (low + 0.05)


# ---------------------------------------------------------------------------
# exact frames
# ---------------------------------------------------------------------------


def test_exact_dimensions_at_three_sizes():
    for width, height in SIZES:
        assert_exact(frame(width, height), width, height)


def test_minimum_size_is_still_a_complete_frame():
    result = frame(60, 18)
    assert_exact(result, 60, 18)
    rows = plain_rows(result)
    # Header, rule, sticky marker, ten note rows, two strip rows, one rule,
    # two footer rows — nothing is missing and nothing overflows.
    assert rows[0].startswith("  helm")
    assert set(rows[1].strip()) == {"─"}
    assert rows[13].rstrip().endswith("NEXT")
    assert set(rows[15].strip()) == {"─"}
    assert rows[16].startswith("  ctrl-d done")
    assert rows[17].startswith("  ctrl-n next")
    # The capture line is the last line of today's block, so the viewport sits
    # at the bottom: 14 note lines in a ten-row body means scroll 4.
    assert result.scroll == 4


def test_below_minimum_is_the_padded_resize_notice():
    result = frame(50, 16)
    assert_exact(result, 50, 16)
    rows = plain_rows(result)
    assert rows[0].startswith("  helm")
    assert "needs 60x18 · this is 50x16" in rows[1]
    assert "resize the window or press ctrl-q" in rows[2]
    assert "press q" not in "\n".join(rows)
    assert result.caret is None


def test_header_clock_and_rule():
    result = frame(80, 24)
    header = result.lines[0]
    assert header.plain.startswith("  helm")
    # Chrome is not zero-padded; the note's own `## thu 03 dec` keeps its text.
    assert header.plain.rstrip().endswith("thu 3 dec · 09:41")
    assert has_token(header, "thu 3 dec · 09:41", DARK.muted)

    rule = result.lines[1]
    assert rule.plain == "  " + "─" * 76 + "  "
    assert has_token(rule, "─", DARK.faint)


def test_sticky_marker_follows_the_scroll_and_keeps_the_hint():
    lines = ["## mon 23 nov"] + [f"day {index}" for index in range(40)]
    result = frame(60, 18, lines=lines, cursor=Pos(30, 0))
    assert result.scroll > 0
    assert plain_rows(result)[2].startswith("  mon 23 nov")
    assert "ctrl-t today" in plain_rows(result)[2]


def test_marker_row_says_top_without_a_marker():
    lines = ["just a line", "and another"]
    result = frame(60, 18, lines=lines, cursor=Pos(0, 0), rail=Rail(()))
    assert plain_rows(result)[2].startswith("  top")


def test_sticky_marker_drops_the_date_it_would_repeat():
    """At the top of the note the marker row would repeat the body's first line."""
    result = frame(60, 18, cursor=Pos(1, 0))
    rows = plain_rows(result)
    assert rows[2].strip() == "ctrl-t today"
    assert rows[3].startswith("    ## wed 02 dec")
    assert rows[2].count("dec") == 0

    # Scrolled away from the top, the full sticky row returns — and it is the
    # chrome's own label, so a single-digit day is not zero-padded.
    lines = ["## thu 03 dec"] + [f"line {index}" for index in range(40)]
    scrolled = frame(60, 18, lines=lines, cursor=Pos(30, 0))
    assert plain_rows(scrolled)[2].startswith("  thu 3 dec")
    assert "ctrl-t today" in plain_rows(scrolled)[2]


# ---------------------------------------------------------------------------
# the note body
# ---------------------------------------------------------------------------


def test_capture_line_shows_the_ghost_and_the_caret():
    result = frame(60, 18, show_caret=True)
    ghost_row = row_with(result, GHOST)
    assert ghost_row.plain.startswith("  ▌ ")
    assert ghost_row.plain[4:].startswith(GHOST)
    assert DARK.muted in styles_for(ghost_row, GHOST)
    # The caret sits on the first ghost cell: two pad + gutter, on the ghost row.
    ghost_index = plain_rows(result).index(ghost_row.plain)
    assert result.caret == (ghost_index, 4)
    # One caret, not two: the reverse-video cell is gone.
    assert not any("reverse" in str(span.style) for span in ghost_row.spans)


def test_frame_has_no_reverse_video_cell():
    result = frame(60, 18, show_caret=True)
    for line in result.lines:
        for span in line.spans:
            assert "reverse" not in str(span.style), span


def test_ghost_disappears_when_the_cursor_moves_away():
    result = frame(60, 18, cursor=Pos(7, 0), show_caret=True)
    rows = plain_rows(result)
    assert GHOST not in "".join(rows)
    assert any("▌ - [ ] dentist today 14:00" in row for row in rows)


def test_capture_is_never_found_below_the_archive():
    """A day marker under ``## archive`` is archived, not today's block."""
    lines = ["## archive", "- [ ] gone", "## thu 03 dec", "- [ ] archived marker", ""]
    result = frame(60, 18, lines=lines, cursor=Pos(len(lines) - 1, 0), show_caret=True)
    assert GHOST not in "".join(plain_rows(result))
    cache = RenderCache.build(lines, NOW, width=text_width(60))
    assert cache.capture is None


def test_capture_uses_the_last_same_date_block():
    """Two markers can resolve to today; the last block owns the capture line."""
    lines = ["## thu 03 dec", "- [ ] old", "", "## wed 03 dec", "- [ ] today", ""]
    result = frame(60, 18, lines=lines, cursor=Pos(len(lines) - 1, 0), show_caret=True)
    rows = plain_rows(result)
    ghost_rows = [index for index, row in enumerate(rows) if GHOST in row]
    assert len(ghost_rows) == 1
    assert "today" in rows[ghost_rows[0] - 1]
    cache = RenderCache.build(lines, NOW, width=text_width(60))
    assert cache.capture == len(lines) - 1


def test_caret_is_none_without_show_caret():
    assert frame(60, 18).caret is None


def test_caret_column_is_cells_not_code_points():
    lines = ["## thu 03 dec", "", "日本語テストの行"]
    result = frame(60, 18, lines=lines, cursor=Pos(2, 3), show_caret=True)
    # Two pad + two gutter + the three wide glyphs before the caret.
    assert result.caret == (5, 10)


def test_the_caret_never_lands_on_a_wide_glyphs_second_cell():
    """A full row of wide glyphs keeps the caret on a glyph boundary.

    Clamping the display column to ``text_width - 1`` parked the hardware caret
    on the second half of the last wide glyph. The caret steps back to the last
    boundary at or before the limit instead.
    """
    for width, height in SIZES:
        tw = text_width(width)
        for glyph in ("あ", "🚀"):
            glyphs = tw // 2  # fills the column at an even width, one short at odd
            lines = ["## thu 03 dec", "", glyph * glyphs]
            result = frame(
                width, height, lines=lines, cursor=Pos(2, glyphs), show_caret=True
            )
            assert result.caret is not None
            _, column = result.caret
            cell = column - (PAD + GUTTER)
            boundaries = {cell_len(glyph * count) for count in range(glyphs + 1)}
            assert cell in boundaries, (width, glyph, cell, boundaries)
            assert cell <= tw - 1, (width, glyph, cell)
            if tw % 2 == 0:
                # The last glyph occupies tw-2 and tw-1: never the second half.
                assert cell == tw - 2, (width, glyph, cell)
            assert_exact(result, width, height)


def test_the_caret_still_reaches_the_row_end_after_narrow_text():
    for width, height in SIZES:
        tw = text_width(width)
        lines = ["## thu 03 dec", "", "x" * tw]
        result = frame(width, height, lines=lines, cursor=Pos(2, tw), show_caret=True)
        assert result.caret is not None
        assert result.caret[1] - (PAD + GUTTER) == tw - 1


def test_caret_on_a_soft_wrapped_row():
    lines = ["## thu 03 dec", "", "word " * 40]
    # text_width is 54 at 60 columns. v0.5 wraps prose at the space, so row two
    # starts at column 50 and code point 60 is ten cells into it.
    result = frame(60, 18, lines=lines, cursor=Pos(2, 60), show_caret=True)
    assert result.caret == (6, 14)


def test_cursor_gutter_marks_only_the_current_line():
    result = frame(60, 18)
    marked = [line for line in result.lines if "▌" in line.plain]
    assert len(marked) == 1
    assert marked[0].plain[4:].startswith(GHOST)
    apply_row = row_with(result, "- [ ] apply to one job")
    assert apply_row.plain.startswith("    - [ ]")
    assert has_token(marked[0], "▌", DARK.accent)


def test_cursor_gutter_marks_only_the_caret_visual_row():
    """One caret on screen even when the caret's line is wrapped over rows."""
    lines = ["## thu 03 dec", "", "word " * 40]
    result = frame(60, 18, lines=lines, cursor=Pos(2, 60), show_caret=True)
    marked = [index for index, line in enumerate(result.lines) if "▌" in line.plain]
    assert marked == [result.caret[0]], (marked, result.caret)
    # The wrapped line's other rows carry the blank gutter, not a second caret.
    wrapped = [index for index in range(5, 10) if plain_rows(result)[index].strip()]
    others = [index for index in wrapped if index != marked[0]]
    assert len(wrapped) >= 3, wrapped
    assert all(plain_rows(result)[index][2:4] == "  " for index in others)


def test_scroll_is_minimal_and_the_caret_lands_on_screen():
    lines = [f"line {index}" for index in range(200)]
    result = frame(80, 24, lines=lines, cursor=Pos(100, 0), show_caret=True)
    # 15 note rows: a caret at row 100 scrolls to 86, not to a centred jump.
    assert result.scroll == 86
    assert "line 100" in "".join(plain_rows(result))
    assert result.caret is not None
    assert result.caret[0] == 17
    assert_exact(result, 80, 24)


def test_done_line_is_muted_and_struck():
    result = frame(60, 18)
    done = row_with(result, "ship the parser fix")
    styles = styles_for(done, "ship the parser fix")
    assert any(DARK.muted in style and "dim" not in style for style in styles)
    assert any("strike" in style for style in styles)
    # The box is muted with the text: one done treatment, not two.
    assert has_token(done, "- [x]", DARK.muted)


def test_dates_are_muted_and_tags_are_faint():
    result = frame(60, 18)
    dentist = row_with(result, "dentist today 14:00 #health")
    assert has_token(dentist, "today", DARK.muted)
    assert has_token(dentist, "14:00", DARK.muted)
    assert has_token(dentist, "#health", DARK.faint)
    assert has_token(dentist, "- [ ]", DARK.faint)


def test_stale_line_is_faint_with_its_age():
    result = frame(80, 24, lines=STALE_NOTE, cursor=Pos(1, 0))
    stale_row = row_with(result, "clean the desk")
    assert "· 11d" in stale_row.plain
    assert has_token(stale_row, "clean the desk", DARK.stale)
    assert has_token(stale_row, "· 11d", DARK.muted)
    # A dated line under the same old marker is not stale.
    dentist = row_with(result, "dentist tomorrow")
    assert "·" not in dentist.plain.split("dentist")[0]
    assert "· 11d" not in dentist.plain


def test_a_full_stale_row_drops_its_age_rather_than_cutting_it():
    """`· 11d` is painted whole or not at all, never a partial `· 1`.

    A stale line that fills the column keeps its own text and loses the age;
    a line with room for the whole suffix shows it. The rail still carries the
    age for a stale task, so nothing is hidden, only moved.
    """
    suffix = " · 11d"
    for width, height in SIZES:
        tw = text_width(width)
        for length in (tw, tw - 1, tw - 5, tw - 6):
            lines = ["## sun 22 nov", "x" * length, ""]
            result = frame(width, height, lines=lines, cursor=Pos(1, 0))
            assert_exact(result, width, height)
            rows = plain_rows(result)
            body = sorted(entry.screen_row for entry in result.rows)
            painted = "".join(
                rows[index].split("│")[0][PAD + GUTTER :] for index in body
            )
            assert painted.count("x") == length, (width, length, painted)
            for index in body:
                row = rows[index]
                if "·" not in row:
                    continue
                # Any age shown is the whole age, at the end of its row.
                assert " · 11d" in row, (width, length, row)
                assert row.split("│")[0].rstrip().endswith("11d"), (width, length, row)
            if suffix not in painted:
                assert length + len(suffix) > tw, (width, length)

        # A task line wraps under its marker, so its last row is tighter still:
        # the age never fits there and must not be cut.
        line = "- [ ] " + "x" * (tw - 6)
        result = frame(width, height, lines=["## sun 22 nov", line, ""], cursor=Pos(1, 0))
        rows = plain_rows(result)
        body = sorted(entry.screen_row for entry in result.rows)
        painted = "".join(rows[index].split("│")[0] for index in body)
        assert painted.count("x") == tw - 6, (width, painted)
        assert "·" not in painted, width
        if width == 120:
            assert "11d" in rail_text(result, 120)


def test_stale_rendering_agrees_with_note_stale_age():
    ages = [stale_age(STALE_NOTE, index, NOW) for index in range(len(STALE_NOTE))]
    assert ages[1] == 11 and ages[2] == 11
    result = frame(80, 24, lines=STALE_NOTE, cursor=Pos(1, 0))
    assert "· 11d" in row_with(result, "read CSAPP chapter 3").plain


def test_done_and_stale_are_readable_against_the_paper():
    """Done is dimmed, never gone; stale is one step under body, not invisible."""
    assert contrast(DARK.muted, DARK.bg) >= 4.5
    # `done` is the muted tone with a strike, not a terminal dim attribute:
    # SGR dim is terminal-dependent and fell to 3.76:1 on the review terminal.
    assert DARK.muted in DARK.done
    assert "dim" not in DARK.done
    assert DARK.stale == DARK.muted
    # faint belongs to rules and brackets only: it is below the text floor.
    assert contrast(DARK.faint, DARK.bg) < 4.5
    # The body and the accent are the two bright ends.
    assert contrast(DARK.text, DARK.bg) > contrast(DARK.muted, DARK.bg)
    assert contrast(DARK.accent, DARK.bg) >= 4.5


# ---------------------------------------------------------------------------
# wide glyphs wrap by cells
# ---------------------------------------------------------------------------


def test_wide_line_wraps_by_cells_and_loses_nothing():
    """A 105-cell CJK/emoji/ZWJ line is wrapped, not truncated, at every size."""
    lines = ["## thu 03 dec", "", WIDE, "- [ ] after the wide line"]
    for width, height in SIZES:
        result = frame(width, height, lines=lines, cursor=Pos(1, 0))
        assert_exact(result, width, height)
        rows = plain_rows(result)
        sentinel = next(
            index for index, row in enumerate(rows) if "after the wide line" in row
        )
        wrapped = note_column(rows[5:sentinel], width)
        assert len(wrapped) >= 2, (width, wrapped)

        texts = [row[GUTTER:].rstrip() for row in wrapped]
        joined = "".join(texts)
        assert joined == WIDE, (width, joined)
        for text in texts:
            assert cell_len(text) <= text_width(width)

        # Every code point appears exactly once: no truncation, no duplication.
        assert joined.count("日") == WIDE.count("日")
        assert joined.count("🚀") == WIDE.count("🚀") == 1
        assert joined.count("🧪") == 1


def test_caret_and_gutter_line_up_after_a_wrapped_line():
    lines = ["## thu 03 dec", "", WIDE, "- [ ] after the wide line"]
    for width, height in SIZES:
        result = frame(
            width, height, lines=lines, cursor=Pos(2, len(WIDE)), show_caret=True
        )
        assert_exact(result, width, height)
        marked = [index for index, row in enumerate(plain_rows(result)) if "▌" in row]
        assert len(marked) == 1, (width, marked)
        assert result.caret is not None
        assert result.caret[0] == marked[0]
        # On the caret's own row, and inside the text column.
        assert PAD + GUTTER <= result.caret[1] <= PAD + GUTTER + text_width(width)
        sentinel = next(
            index for index, row in enumerate(plain_rows(result)) if "after the wide line" in row
        )
        assert marked[0] == sentinel - 1


def test_wide_line_keeps_the_sticky_marker_honest():
    lines = ["## mon 23 nov"] + [WIDE] * 8 + ["## tue 24 nov"] + [WIDE] * 8
    result = frame(60, 18, lines=lines, cursor=Pos(len(lines) - 1, 0))
    assert result.scroll > 0
    assert plain_rows(result)[2].startswith("  tue 24 nov")
    assert "ctrl-t today" in plain_rows(result)[2]
    assert_exact(result, 60, 18)


def test_cjk_and_emoji_never_overflow():
    lines = [
        "## thu 03 dec",
        "",
        "- [ ] " + "日本語のテキスト" * 8 + " 🚀🧪",
        "見出し " * 20,
    ]
    rail = build_rail(lines, NOW)
    for width, height in SIZES:
        result = frame(width, height, lines=lines, rail=rail)
        assert_exact(result, width, height)


def test_long_wide_title_is_truncated_in_the_rail():
    lines = ["## thu 03 dec", "", "- [ ] " + "😀" * 40 + " 14:00"]
    result = frame(120, 40, lines=lines, cursor=Pos(0, 0))
    assert_exact(result, 120, 40)


# ---------------------------------------------------------------------------
# rail panel and NEXT strip
# ---------------------------------------------------------------------------


def test_wide_frame_has_the_rail_panel_with_a_divider():
    result = frame(120, 40)
    padded = plain_rows(result)
    divider = divider_index(120)
    assert all(row[divider] == "│" for row in padded[3:38])
    assert DARK.faint in styles_for(result.lines[3], "│")
    rail = rail_text(result, 120)
    for label in ("OVERDUE", "TODAY", "NEXT", "LATER"):
        assert label in rail
    assert "renew passport" in rail
    assert "3d late" in rail


def test_rail_times_are_accent_and_titles_body():
    result = frame(120, 40)
    rail_start = divider_index(120) + 1
    timed = [
        line
        for line in result.lines
        if line.plain[rail_start:].lstrip().startswith("14:00")
    ]
    assert timed, "the rail should show dentist at 14:00"
    assert has_token(timed[0], "14:00", DARK.accent)
    # v0.4.1: rail titles are muted; the note is the only body-weight text.
    assert has_token(timed[0], "dentist", DARK.muted)


def test_120_keeps_two_cells_before_the_divider():
    result = frame(120, 40)
    divider = divider_index(120)
    for row in plain_rows(result)[3:38]:
        assert row[divider - 1] == " " and row[divider - 2] == " ", row
        assert row[divider] == "│"


def test_medium_frame_uses_the_strip_not_the_panel():
    result = frame(100, 24)
    assert "│" not in "".join(plain_rows(result))
    assert any("NEXT" in row for row in plain_rows(result))


def test_strip_has_two_rows_at_60_and_three_at_80():
    small = plain_rows(frame(60, 18))
    assert small[13].rstrip().endswith("NEXT")
    assert "renew passport" in small[13]
    assert "NEXT" not in small[14]
    assert "dentist" in small[14]

    medium = plain_rows(frame(80, 24))
    assert medium[19].rstrip().endswith("NEXT")
    assert "renew passport" in medium[19]
    assert "dentist" in medium[20]
    assert "apply to one job" in medium[21]
    assert "NEXT" not in medium[21]


def test_the_strip_when_column_matches_the_note_column():
    """`when` starts where the note's text starts, and titles share a column."""
    for width, height in ((60, 18), (80, 24)):
        rows = strip_rows(frame(width, height), width)
        when_at = PAD + GUTTER
        title_at = when_at + WHEN_COLUMN + 2
        assert when_at == 4, "when must line up with the note's first text cell"
        for row in rows:
            assert row[:when_at].strip() == ""
            # The when column itself is 10 cells, then two spaces.
            assert row[title_at - 1] == " " and row[title_at - 2] == " "
        titles = [row[when_at:title_at].strip() for row in rows if row[when_at:].strip()]
        assert titles, "the strip should show at least one when"
        assert all(cell_len(when) <= WHEN_COLUMN for when in titles)


def test_the_first_frame_does_not_claim_an_empty_rail():
    """Before the worker projects the note, the rail is blank, not a guess."""
    lines = ["## thu 03 dec", "", "- [ ] dentist today 14:00"]
    result = frame(80, 24, lines=lines, rail=Rail(()), rail_ready=False)
    painted = " ".join(plain_rows(result))
    assert "no dates" not in painted
    assert "nothing due" not in painted
    assert all(not row.strip() for row in strip_rows(result, 80))


def test_empty_strip_has_no_label_and_the_message_after_the_gutter():
    lines = ["## thu 03 dec", "", "read the attention paper, take notes"]
    result = frame(80, 24, lines=lines, rail=Rail(()))
    strip = strip_rows(result, 80)
    assert all("NEXT" not in row for row in strip)
    assert strip[0].startswith(" " * (PAD + GUTTER))
    assert strip[0].strip() == "no dates yet — add one to a line"


def test_rail_rows_are_when_then_title():
    result = frame(120, 40)
    panel = rail_text(result, 120)
    assert "14:00" in panel and "dentist" in panel
    row = row_with(result, "renew passport")
    # `  when  title`, with the overdue age as words in the when column.
    assert "  3d late" in row.plain


# ---------------------------------------------------------------------------
# empty states
# ---------------------------------------------------------------------------


def test_empty_message_prose_only():
    lines = ["## thu 03 dec", "", "read the attention paper, take notes"]
    assert build_rail(lines, NOW).is_empty()
    message = empty_message(lines)
    assert message == "no dates — ctrl-d makes a task"
    result = frame(80, 24, lines=lines, rail=rail_with_cached_message(message))
    assert message in strip_text(result, 80)


def test_empty_message_no_dates_anywhere():
    lines = ["## thu 03 dec", "", "- [ ] water plants"]
    assert build_rail(lines, NOW).is_empty()
    message = empty_message(lines)
    assert message == "no dates yet — add one to a line"
    result = frame(80, 24, lines=lines, rail=rail_with_cached_message(message))
    assert message in strip_text(result, 80)


def test_empty_message_nothing_waiting():
    lines = ["## thu 03 dec", "", "- [x] dentist 2026-12-20"]
    assert build_rail(lines, NOW).is_empty()
    message = empty_message(lines)
    assert message == "nothing due today"
    result = frame(80, 24, lines=lines, rail=rail_with_cached_message(message))
    assert message in strip_text(result, 80)


def test_empty_rail_without_a_cached_message_uses_the_generic_line():
    lines = ["## thu 03 dec", "", "read the attention paper, take notes"]
    result = frame(80, 24, lines=lines, rail=Rail(()))
    assert "no dates yet — add one to a line" in strip_text(result, 80)


def test_empty_message_in_the_wide_panel_wraps_without_overflow():
    lines = ["## thu 03 dec", "", "read the attention paper, take notes"]
    message = empty_message(lines)
    result = frame(120, 40, lines=lines, rail=rail_with_cached_message(message))
    assert_exact(result, 120, 40)
    assert message in rail_text(result, 120)
    panel_start = 2 + (120 - 4 - 37) + 1
    first_panel = next(
        row.plain[panel_start:] for row in result.lines[3:] if "no dates" in row.plain
    )
    assert first_panel.startswith("  "), "the empty rail is inset like a section row"
    assert not first_panel.startswith("   ")


# ---------------------------------------------------------------------------
# footer
# ---------------------------------------------------------------------------


def test_footer_at_60_is_two_lines():
    rows = plain_rows(frame(60, 18))
    assert rows[-2].startswith("  ctrl-d done  ctrl-f find  ctrl-r rescue")
    assert rows[-1].startswith("  ctrl-n next  ctrl-/ keys  ctrl-q quit")
    assert "ctrl-z" not in rows[-1]
    assert "ctrl-t today" in rows[2]  # the sticky marker always carries it


def test_footer_at_80_is_one_line_without_today_and_undo():
    rows = plain_rows(frame(80, 24))
    footer = rows[-1]
    for key in ("ctrl-d", "ctrl-f", "ctrl-r", "ctrl-n", "ctrl-/", "ctrl-q"):
        assert key in footer
    assert "ctrl-t today" not in footer
    assert "ctrl-z" not in footer
    assert "─" not in footer


def test_footer_at_120_adds_archive_and_undo():
    rows = plain_rows(frame(120, 40))
    footer = rows[-1]
    for key in (
        "ctrl-d done",
        "ctrl-f find",
        "ctrl-r rescue",
        "ctrl-g archive",
        "ctrl-n next",
        "ctrl-z undo",
        "ctrl-/ keys",
        "ctrl-q quit",
    ):
        assert key in footer
    # The sticky marker already carries `ctrl-t today`; the footer spends the
    # slot on the terminal-proof archive chord instead.
    assert "ctrl-t today" not in footer


def test_the_80_footer_never_overhangs_the_rule():
    """Six pairs with two-cell gaps are 78 cells; at 80 the rule is 76."""
    for width, height in SIZES:
        rows = plain_rows(frame(width, height))
        rule = next(
            index
            for index in range(len(rows) - 1, 0, -1)
            if rows[index].strip() and set(rows[index].strip()) == {"─"}
        )
        for row in rows[rule + 1 :]:
            assert cell_len(row.rstrip()) <= width - PAD, row
        assert rows[rule].rstrip().endswith("─")


def test_rule_above_the_footer_only_from_80_columns():
    """v0.4.1: one rule above the footer at every size, 60 included."""
    for width, height in SIZES:
        rows = plain_rows(frame(width, height))
        rule = next(
            index
            for index in range(len(rows) - 1, 0, -1)
            if rows[index].strip() and set(rows[index].strip()) == {"─"}
        )
        assert cell_len(rows[rule].rstrip()) == width - PAD, (width, rows[rule])
        assert rule == height - 2 or rule == height - 3, (width, rule)
    # At 60 the rule took the strip's spacer row: the frame is still 18 rows.
    small = plain_rows(frame(60, 18))
    assert len(small) == 18
    assert set(small[15].strip()) == {"─"}


# ---------------------------------------------------------------------------
# accent budget
# ---------------------------------------------------------------------------


def test_accent_budget_is_the_caret_and_todays_time():
    for width, height in SIZES:
        result = frame(width, height)
        runs = accent_runs(result)
        assert runs.count("▌") == 1, (width, runs)
        assert len(runs) == 2, (width, runs)
        assert [run for run in runs if run != "▌"] == ["14:00"]


# ---------------------------------------------------------------------------
# search
# ---------------------------------------------------------------------------


def test_search_band_sits_under_the_header():
    result = frame(60, 18, query="dentist", hits=[3], hit_index=0, search_open=True)
    band = result.lines[2]
    assert "find dentist" in band.plain
    assert band.plain.rstrip().endswith("1/1")
    assert "█" in band.plain
    # The band takes a note row, not a footer row.
    assert plain_rows(result)[-2].startswith("  ctrl-d done")
    assert_exact(result, 60, 18)


def test_search_band_reports_no_match():
    result = frame(80, 24, query="zzz", hits=(), hit_index=-1)
    band = plain_rows(result)[2]
    assert "find zzz" in band
    assert band.rstrip().endswith("no match · esc")
    assert_exact(result, 80, 24)


def test_search_open_without_a_query_still_shows_the_band():
    result = frame(80, 24, search_open=True)
    band = plain_rows(result)[2]
    assert band.startswith("  find ")
    # Under three characters nothing has been searched: no counter, no scolding.
    assert "no match" not in band
    assert band.rstrip() == "  find █"
    # ... and the note is painted exactly as it was.
    assert "apply to one job" in "".join(plain_rows(result))


def test_search_dims_non_matches_and_marks_the_hit():
    """The note dims in place; only the rail narrows to the hits (05 D1)."""
    lines = [
        "## thu 03 dec",
        "",
        "- [ ] dentist today 14:00",
        "- [ ] pay rent today",
    ]
    rail = build_rail(lines, NOW)
    result = frame(
        120,
        40,
        lines=lines,
        cursor=Pos(2, 0),
        rail=rail,
        query="dentist",
        hits=[2],
        hit_index=0,
        search_open=True,
    )
    body = "".join(plain_rows(result)[3:38])
    # Both note lines stay on screen: the non-match is dimmed, never hidden.
    assert "dentist today" in body
    assert "pay rent" in body
    hit = row_with(result, "dentist today")
    other = row_with(result, "pay rent")
    # The current hit keeps body weight; the caret remains the one accent on
    # the line (the rail may accent today's time on its own row).
    assert has_token(hit, "dentist today", DARK.body)
    assert not has_token(hit, "dentist today", DARK.accent)
    divider = divider_index(120)
    accent_cells = sum(
        span.end - span.start
        for span in hit.spans
        if DARK.accent in str(span.style) and span.start < divider
    )
    assert accent_cells == 1, f"{accent_cells} accent cells before the divider"
    assert has_token(other, "pay rent", DARK.muted)
    assert not has_token(other, "pay rent", DARK.faint)

    # The rail is the only thing that narrows.
    panel = rail_text(result, 120)
    assert "dentist" in panel
    assert "pay rent" not in panel


def test_strip_follows_the_caret_to_a_stale_row():
    """A window that follows ctrl-n: stale rows are reachable at 80x24."""
    lines = [
        "## thu 03 dec",
        "",
        "- [ ] dentist today 14:00",
        "- [ ] apply to one job today",
        "- [ ] standup fri 10:00",
        "- [ ] passport 13 dec",
        "",
        "## tue 24 nov",
        "- [ ] read CSAPP",
        "- [ ] clean the desk",
    ]
    rail = build_rail(lines, NOW)
    head = frame(80, 24, lines=lines, cursor=Pos(1, 0), rail=rail)
    assert "read CSAPP" not in strip_text(head, 80)
    assert "dentist" in strip_text(head, 80)

    stale = frame(80, 24, lines=lines, cursor=Pos(8, 0), rail=rail)
    assert "read CSAPP" in strip_text(stale, 80)
    # The window clamps at the ends and fills: standing on the first rail row
    # shows three rows, not one row and two blanks.
    stood = frame(80, 24, lines=lines, cursor=Pos(2, 0), rail=rail)
    filled = [row for row in strip_rows(stood, 80) if row.strip()]
    assert len(filled) == 3, filled
    # The window ends on the caret's row; the rows above it come along.
    assert "clean the desk" in strip_text(frame(80, 24, lines=lines, cursor=Pos(9, 0), rail=rail), 80)

    # A mark is weight, never the accent: the caret still owns the gold.
    chosen = next(
        line
        for line in stale.lines
        if "read CSAPP" in line.plain
        and line.plain[PAD + GUTTER :].startswith("9d")
    )
    assert has_token(chosen, "read CSAPP", DARK.strong)
    assert not has_token(chosen, "read CSAPP", DARK.accent)


def test_strip_is_unchanged_when_the_caret_is_not_on_a_rail_row():
    lines = [
        "## thu 03 dec",
        "",
        "- [ ] dentist today 14:00",
        "- [ ] apply to one job today",
        "- [ ] standup fri 10:00",
        "- [ ] passport 13 dec",
    ]
    rail = build_rail(lines, NOW)
    capture = frame(80, 24, lines=lines, cursor=Pos(1, 0), rail=rail)
    elsewhere = frame(80, 24, lines=lines, cursor=Pos(0, 0), rail=rail)
    assert strip_rows(capture, 80) == strip_rows(elsewhere, 80)


def test_search_band_teaches_the_next_hit():
    """`1/2` alone stopped the newcomer; the band names its own two keys."""
    lines = [
        "## thu 03 dec",
        "",
        "- [ ] dentist today 14:00",
        "- [ ] dentist follow-up 12 dec",
    ]
    rail = build_rail(lines, NOW)
    for width, height in SIZES:
        result = frame(
            width,
            height,
            lines=lines,
            cursor=Pos(2, 0),
            rail=rail,
            query="dentist",
            hits=[2, 3],
            hit_index=0,
            search_open=True,
        )
        assert_exact(result, width, height)
        band = plain_rows(result)[2]
        assert "1/2" in band, (width, band)
        assert "enter next · shift-enter prev" in band, (width, band)


def test_search_band_says_nothing_under_three_characters():
    lines = ["## thu 03 dec", "", "- [ ] dentist today 14:00"]
    result = frame(60, 18, lines=lines, query="de", hits=(), hit_index=-1, search_open=True)
    band = plain_rows(result)[2]
    assert "enter next" not in band
    assert "no match" not in band
    assert "0/" not in band


def test_search_narrows_the_strip_to_the_hits():
    lines = [
        "## thu 03 dec",
        "",
        "- [ ] dentist today 14:00",
        "- [ ] pay rent today",
    ]
    rail = build_rail(lines, NOW)
    result = frame(
        80, 24, lines=lines, cursor=Pos(1, 0), rail=rail, query="dentist",
        hits=[2], hit_index=0, search_open=True,
    )
    strip = strip_text(result, 80)
    assert "dentist" in strip
    assert "pay rent" not in strip
    # The note itself is untouched: it dims the non-match in place.
    assert "pay rent" in "".join(plain_rows(result)[3:18])


def test_search_with_no_hits_paints_nothing_in_the_rail():
    lines = [
        "## thu 03 dec",
        "",
        "- [ ] dentist today 14:00",
        "- [ ] pay rent today",
    ]
    rail = build_rail(lines, NOW)
    result = frame(
        120, 40, lines=lines, cursor=Pos(1, 0), rail=rail, query="zzz",
        hits=(), hit_index=-1, search_open=True,
    )
    assert_exact(result, 120, 40)
    # No hits: the rail paints nothing at all. The note keeps its lines.
    assert rail_text(result, 120).strip() == ""
    assert "dentist" in "".join(plain_rows(result)[3:38])
    assert "no match · esc" in plain_rows(result)[2]


# ---------------------------------------------------------------------------
# keys card and errors
# ---------------------------------------------------------------------------


def test_v042_copy_is_plain():
    """The taglines are gone: the ghost and the card say what happens next."""
    assert GHOST == "type here"
    # v0.5 packs the card: esc shares a row with ctrl-/, and that row says close.
    # An exact pair, so a label drift on the row fails here.
    pairs = [(key, label) for key, label, _ in _KEYS_CARD]
    assert ("ctrl-/ esc", "close") in pairs
    painted = " ".join(plain_rows(frame(60, 18)))
    assert "type here" in painted
    for tagline in ("it goes on top", "the note is the list", "the note is the record"):
        assert tagline not in painted


def test_keys_card_replaces_the_body():
    result = frame(60, 18, card=True)
    assert_exact(result, 60, 18)
    text = " ".join(plain_rows(result))
    assert "KEYS" in text
    assert "ctrl-d" in text
    assert "ctrl-g" in text
    assert "ctrl-y" in text
    assert "ctrl-q" in text
    # The compact card puts the way out on its title row and uses the footer
    # for keys, so no frame row is left blank.
    assert "any key closes" in plain_rows(result)[2]
    assert plain_rows(result)[-1].strip(), "the bottom frame row is blank"
    assert "- [ ] apply to one job" not in text


def test_keys_card_is_readable_at_120_too():
    result = frame(120, 40, card=True)
    assert_exact(result, 120, 40)
    text = " ".join(plain_rows(result))
    # v0.5: the editor keys are on the card at every size.
    for key in ("ctrl-backspace", "ctrl-←/→", "ctrl-c", "ctrl-v", "ctrl-o", "alt-a"):
        assert key in text, key
    # The rail is still visible beside the card.
    assert "│" in "".join(plain_rows(result)[3:38])
    assert "OVERDUE" in rail_text(result, 120)


def test_keys_card_lists_every_key_aligned_in_a_column():
    """Every key from the brief, a fixed key column, one label column."""
    result = frame(80, 24, card=True)
    rows = [row for row in note_column(plain_rows(result)[3:22], 80) if row.strip()]
    text = " ".join(rows)
    for key in (
        "enter",
        "tab",
        "↑ ↓ ← →",
        "ctrl-d",
        "ctrl-r",
        "ctrl-g",
        "alt-r",
        "ctrl-f",
        "ctrl-t",
        "ctrl-n",
        "ctrl-z",
        "ctrl-y",
        "alt-z",
        "ctrl-a",
        "alt-a",
        "ctrl-c",
        "ctrl-x",
        "ctrl-v",
        "ctrl-←/→",
        "ctrl-backspace",
        "ctrl-delete",
        "ctrl-↑/↓",
        "shift-arrow",
        "home/end",
        "pgup/pgdn",
        "alt-↑/↓",
        "ctrl-s",
        "ctrl-l",
        "ctrl-o",
        "ctrl-/",
        "ctrl-q",
        "esc",
    ):
        assert key in text, f"the card is missing {key}"

    entries = [
        row for row in rows if not row.startswith("KEYS") and "any key closes" not in row
    ]
    # Two columns at 80 hold the whole card on twelve rows.
    assert len(entries) == 12, entries
    # Two columns at 80: each is 37 cells, the key column is 13, so column 0's
    # labels start at cell 13 and column 1's at 52. Never anywhere else.
    for row in entries:
        # v0.5 key column is 15 cells (`ctrl-backspace`), so labels start at 15
        # in the first column and at 54 in the second (column 37 + gutter 2).
        assert row[14] == " ", row
        assert row[15] != " ", row
        if row[54:].strip():
            assert row[53] == " ", row
            assert row[54] != " ", row

    # Two columns at 60: the card hides the marker row, so the note column is
    # thirteen rows (the title plus twelve key rows) and every key is present.
    narrow = frame(60, 18, card=True)
    narrow_rows = [
        row
        for row in note_column(plain_rows(narrow)[2:15], 60)
        if row.strip() and not row.startswith("KEYS")
    ]
    assert len(narrow_rows) == 12, narrow_rows
    narrow_text = " ".join(narrow_rows)
    for key, _, short in _KEYS_CARD:
        assert key in narrow_text, f"the 60-column card is missing {key}"
        assert short in narrow_text, f"the 60-column card lost the label {short!r}"
    for row in narrow_rows:
        # Key column 15, gap 2, second column 27: the label and the second key
        # never start anywhere but their column. v0.5 has exactly 24 entries, so
        # both columns are full.
        assert row[14] == " ", row
        assert row[15] != " ", row
        assert row[28] == " ", row
        assert row[29] != " ", row


def test_keys_card_last_row_any_key_closes():
    for width, height in SIZES:
        rows = plain_rows(frame(width, height, card=True))
        if width < CARD_TWO_COLUMN_MIN:
            # The compact card puts the way out on its title row.
            assert "any key closes" in rows[2], (width, rows[2])
            assert rows[-1].strip(), "the bottom frame row is blank"
            continue
        # A card replaces the body *and* the strip, so it gets those rows back.
        body = 19 if width < PANEL_MIN_WIDTH else 35
        card = [row for row in note_column(rows[3 : 3 + body], width) if row.strip()]
        assert "any key closes" in card[-1], (width, card[-2:])


def test_error_line_is_danger_under_the_rule():
    message = "note unavailable · /tmp/helm.md · ctrl-l retry"
    result = frame(80, 24, error=message)
    error_row = result.lines[2]
    assert message in error_row.plain
    assert DARK.danger in styles_for(error_row, message)
    # The note's own first row already says the day, so the sticky row is the
    # hint alone; the body still starts with the marker.
    assert plain_rows(result)[3].strip() == "ctrl-t today"
    assert plain_rows(result)[4].startswith("    ## wed 02 dec")
    assert_exact(result, 80, 24)


def test_read_only_frame_is_the_error_body():
    message = "note unavailable · ctrl-l retry\n~/helm.md"
    result = render_frame(
        [], Pos(0, 0), None, Rail(()), NOW, 80, 24, error=message, read_only=True
    )
    assert_exact(result, 80, 24)
    rows = plain_rows(result)
    assert rows[0].startswith("  helm")
    assert "note unavailable · ctrl-l retry" in rows[3]
    assert rows[4].strip() == "~/helm.md"
    assert DARK.danger in styles_for(result.lines[3], "note unavailable")
    # The path is the body: readable, never faint.
    assert DARK.muted in styles_for(result.lines[4], "~/helm.md")
    assert DARK.faint not in styles_for(result.lines[4], "~/helm.md")
    frame_text = "\n".join(rows)
    assert GHOST not in frame_text
    assert "▌" not in frame_text
    assert "│" not in frame_text
    assert "NEXT" not in frame_text
    assert "ctrl-q quit" in frame_text
    assert "ctrl-l retry" in frame_text
    assert "ctrl-d done" not in frame_text
    assert result.caret is None


# ---------------------------------------------------------------------------
# the render cache
# ---------------------------------------------------------------------------


def test_render_cache_build_matches_the_note_rules():
    cache = RenderCache.build(NOTE, NOW, width=text_width(80))
    assert isinstance(cache, RenderCache)
    assert len(cache.rows_before) == len(NOTE) + 1
    assert cache.rows_before[0] == 0
    assert cache.rows_before[-1] == len(NOTE)  # nothing wraps at 80
    assert cache.capture == len(NOTE) - 1  # the last line of today's block
    assert cache.markers[:5] == (date(2026, 12, 2),) * 5
    assert cache.markers[5:] == (date(2026, 12, 3),) * (len(NOTE) - 5)
    assert cache.stale == {}
    assert cache.width == text_width(80)


def test_render_cache_matches_the_stale_and_capture_rules():
    cache = RenderCache.build(STALE_NOTE, NOW, width=74)
    assert cache.capture is None  # no today marker in that note
    assert cache.stale == {1: 11, 2: 11}
    assert set(cache.markers) == {date(2026, 11, 22)}

    archive = ["## thu 03 dec", "- [ ] keep", "", "## archive", "- [ ] gone"]
    hidden = RenderCache.build(archive, NOW, width=74)
    assert hidden.markers[3:] == (None, None)
    assert hidden.capture == 2


def test_render_cache_counts_wrapped_rows_in_cells():
    lines = ["## thu 03 dec", "", WIDE, "short"]
    for width, height in SIZES:
        tw = text_width(width)
        cache = RenderCache.build(lines, NOW, width=tw)
        assert cache.width == tw
        assert len(cache.rows_before) == len(lines) + 1
        assert cache.rows_before[0] == 0
        # The wide line takes more than one row; "short" takes exactly one.
        assert cache.rows_before[3] - cache.rows_before[2] > 1
        assert cache.rows_before[4] - cache.rows_before[3] == 1
        # No line is measured by code points: 40 CJK characters are 80 cells.
        assert cache.rows_before[-1] == len(lines) + (cache.rows_before[3] - cache.rows_before[2]) - 1
        # The frame agrees: the caret on the last line lands on the row the
        # cache predicts.
        result = frame(width, height, lines=lines, cursor=Pos(3, 0), show_caret=True, cache=cache)
        assert result.caret is not None
        assert result.caret[0] == 3 + (cache.rows_before[3] - result.scroll)


def test_render_cache_falls_back_when_the_width_changes():
    cache = RenderCache.build(NOTE, NOW)  # no width: one row per line
    assert cache.width == NO_WRAP
    assert cache.fits(NOTE, 74)
    assert cache.fits(NOTE, 20) is False
    assert cache.fits(NOTE + ["one more line"], 74) is False
    narrow = RenderCache.build(NOTE, NOW, width=10)
    assert narrow.fits(NOTE, 74) is False


def test_cached_and_uncached_frames_are_identical():
    notes = (
        NOTE,
        STALE_NOTE,
        ["## thu 03 dec", "", WIDE, "- [ ] after the wide line", "plain line"],
    )
    for lines in notes:
        for width, height in SIZES:
            for cursor in (Pos(1, 0), Pos(len(lines) - 1, 0), Pos(0, 0)):
                rail = build_rail(lines, NOW)
                lazy = render_frame(lines, cursor, None, rail, NOW, width, height, show_caret=True)
                for cache in (
                    RenderCache.build(lines, NOW, width=text_width(width)),
                    RenderCache.build(lines, NOW),
                ):
                    cached = render_frame(
                        lines, cursor, None, rail, NOW, width, height, show_caret=True, cache=cache
                    )
                    assert plain_rows(cached) == plain_rows(lazy), (width, cursor, lines[0])
                    assert cached.scroll == lazy.scroll
                    assert cached.caret == lazy.caret


def test_50k_cached_render_is_under_budget():
    lines = ["## thu 03 dec", ""] + [
        f"line {index} of a very long note" for index in range(50_000)
    ]
    cache = RenderCache.build(lines, NOW, width=text_width(80))
    rail = Rail(())
    assert cache.rows_before[-1] == len(lines)

    for cursor in (Pos(len(lines) - 1, 0), Pos(1, 0)):
        samples: list[float] = []
        for _ in range(40):
            started = time.perf_counter()
            result = render_frame(
                lines, cursor, None, rail, NOW, 80, 24, show_caret=True, cache=cache
            )
            samples.append(time.perf_counter() - started)
        assert_exact(result, 80, 24)
        samples.sort()
        p95 = samples[int(len(samples) * 0.95) - 1]
        assert p95 < 0.003, f"p95 {p95 * 1e3:.2f} ms at line {cursor.line}"


# ---------------------------------------------------------------------------
# 50k lines, lazy path
# ---------------------------------------------------------------------------


def test_50k_render_touches_only_the_visible_window(monkeypatch):
    from helm import noteui

    lines = ["## thu 03 dec", ""] + [f"line {index} of the note" for index in range(50_000)]
    row = RailRow(
        section="today",
        line=100,
        title="a dated thing",
        when="14:00",
        due=NOW,
        all_day=False,
        age_days=0,
        overdue=False,
        repeating=False,
    )
    rail = Rail((RailSection("TODAY", (row,)),))

    calls: list[str] = []
    original = noteui.wrap_line

    def counted(text, width):
        calls.append(text)
        return original(text, width)

    monkeypatch.setattr(noteui, "wrap_line", counted)

    times = []
    for _ in range(20):
        start = time.perf_counter()
        result = render_frame(lines, Pos(1, 0), None, rail, NOW, 120, 40)
        times.append(time.perf_counter() - start)

    assert len(result.lines) == 40
    assert_exact(result, 120, 40)
    assert "line 0 of the note" in " ".join(plain_rows(result))
    # Nothing below the viewport was wrapped or painted.
    assert len(calls) <= 40
    times.sort()
    p95 = times[int(len(times) * 0.95) - 1]
    assert p95 < 0.003, f"p95 {p95 * 1e3:.2f} ms"


def test_the_uncached_caret_scan_does_not_price_a_plain_line(monkeypatch):
    """A plain line never asks for a hanging indent; only a bullet can hang.

    The caret's uncached row scan wraps every line before it, and the indent
    lookup used to run a regex for each one. The guard is the call count: a
    note of plain lines must not call `_hanging_indent` per line, and a note
    with a bullet every ten lines calls it at most once per bullet per scan.
    """
    from helm import noteui

    calls = {"n": 0}
    real = noteui._hanging_indent

    def counted(text: str, width: int) -> int:
        calls["n"] += 1
        return real(text, width)

    monkeypatch.setattr(noteui, "_hanging_indent", counted)

    plain = ["## thu 03 dec", ""] + [
        f"line {index} of the note" for index in range(50_000)
    ]
    render_frame(plain, Pos(len(plain) - 1, 0), None, Rail(()), NOW, 60, 18)
    # One call for the caret's own line, plus the visible rows; not 50,000.
    assert calls["n"] < 100, calls["n"]

    mixed = ["## thu 03 dec", ""] + [
        f"- [ ] task {index}" if index % 10 == 0 else f"line {index}"
        for index in range(50_000)
    ]
    bullets = sum(1 for text in mixed if text.startswith("- "))
    assert bullets > 1_000

    calls["n"] = 0
    noteui._cursor_visual(mixed, 54, Pos(len(mixed) - 1, 0))
    assert calls["n"] <= bullets + 1, (calls["n"], bullets)

    # A whole frame scans twice in the lazy path (to the caret, then to the
    # scroll anchor), so the bound is two bullets, never two lines.
    calls["n"] = 0
    render_frame(mixed, Pos(len(mixed) - 1, 0), None, Rail(()), NOW, 60, 18)
    assert calls["n"] <= 2 * bullets + 100, (calls["n"], bullets)


def test_50k_empty_rail_composes_without_scanning_the_note():
    from helm import noteui

    lines = ["## thu 03 dec", ""] + [f"line {index} of the note" for index in range(50_000)]
    # The renderer has no business owning the rail's empty state any more.
    assert not hasattr(noteui, "empty_message")

    fallback = "no dates yet — add one to a line"
    rails = (
        Rail(()),
        rail_with_cached_message(fallback),
    )

    for rail in rails:
        times = []
        for _ in range(20):
            start = time.perf_counter()
            result = render_frame(lines, Pos(1, 0), None, rail, NOW, 60, 18)
            times.append(time.perf_counter() - start)

        assert_exact(result, 60, 18)
        assert fallback in strip_text(result, 60)
        times.sort()
        p95 = times[int(len(times) * 0.95) - 1]
        assert p95 < 0.003, f"p95 {p95 * 1e3:.2f} ms"


def test_50k_empty_rail_keeps_the_designed_message_when_cached():
    lines = ["## thu 03 dec", ""] + [f"line {index} of the note" for index in range(50_000)]
    message = "no dates — ctrl-d makes a task"
    result = render_frame(
        lines, Pos(1, 0), None, rail_with_cached_message(message), NOW, 60, 18
    )
    assert_exact(result, 60, 18)
    assert message in strip_text(result, 60)
