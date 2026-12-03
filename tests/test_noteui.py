"""Frame tests: exact cells, exact rows, and the states the design names.

``NOW`` is the clock used by the design frames — Thursday 3 December 2026,
09:41. Every assertion here is about what a person sees: the line count, the
cell width of each line, the words in each band, and the palette token that
colours them.
"""

from __future__ import annotations

import time
from datetime import datetime

from rich.cells import cell_len
from rich.text import Text

from helm.note import stale_age
from helm.notebuf import Pos
from helm.noterail import Rail, RailRow, RailSection, build_rail, empty_message
from helm.noteui import GHOST, render_frame
from helm.theme import DARK

NOW = datetime(2026, 12, 3, 9, 41)

NOTE = [
    "## thu 03 dec",
    "",
    "- [ ] apply to one job today",
    "- [ ] dentist today 14:00 #health",
    "read the attention paper, take notes",
    "- [ ] renew passport 2026-11-30",
    "- [x] ship the parser fix",
    "- [ ] gym every mon,wed 18:00",
    "- [ ] taxes 2027-03-01",
    "## wed 02 dec",
    "- [ ] call nika about the referral",
    "- [x] draft the v0.4 brief",
    "- [ ] standup fri 10:00",
]

STALE_NOTE = [
    "## sun 22 nov",
    "- [ ] clean the desk",
    "read CSAPP chapter 3",
    "- [ ] dentist tomorrow 14:00",
    "- [x] reply to the recruiter",
]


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
        cursor = Pos(1, 0)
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


def rail_text(result, width: int) -> str:
    padded = plain_rows(result)
    if width >= 108:
        note_width = width - 4 - 37
        start = 2 + note_width + 1
        return " ".join(row[start : start + 36].strip() for row in padded)
    return " ".join(row.strip() for row in padded if "NEXT" in row)


# ---------------------------------------------------------------------------
# exact frames
# ---------------------------------------------------------------------------


def test_exact_dimensions_at_three_sizes():
    for width, height in ((60, 18), (80, 24), (120, 40)):
        assert_exact(frame(width, height), width, height)


def test_minimum_size_is_still_a_complete_frame():
    result = frame(60, 18)
    assert_exact(result, 60, 18)
    # Header, rule, sticky marker, ten note rows, spacer, two strip rows, two
    # footer rows — nothing is missing and nothing overflows.
    assert plain_rows(result)[0].startswith("  helm")
    assert plain_rows(result)[-2].startswith("  ctrl-d done")
    assert result.scroll == 0


def test_below_minimum_is_the_padded_resize_notice():
    result = frame(50, 16)
    assert_exact(result, 50, 16)
    rows = plain_rows(result)
    assert rows[0].startswith("  helm")
    assert "needs 60x18 · this is 50x16" in rows[1]
    assert "resize the window or press q" in rows[2]
    assert result.caret is None


def test_header_clock_and_rule():
    result = frame(80, 24)
    header = result.lines[0]
    assert header.plain.startswith("  helm")
    assert header.plain.rstrip().endswith("thu 03 dec · 09:41")
    assert has_token(header, "thu 03 dec · 09:41", DARK.muted)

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


# ---------------------------------------------------------------------------
# the note body
# ---------------------------------------------------------------------------


def test_capture_line_shows_the_ghost_and_the_caret():
    result = frame(60, 18, show_caret=True)
    ghost_row = row_with(result, GHOST)
    assert ghost_row.plain.startswith("  ▌ ")
    assert ghost_row.plain[4:].startswith(GHOST)
    assert DARK.faint in styles_for(ghost_row, GHOST)
    # The caret sits on the first ghost cell: two pad + gutter.
    assert result.caret == (4, 4)
    assert any("reverse" in str(span.style) for span in ghost_row.spans)


def test_ghost_disappears_when_the_cursor_moves_away():
    result = frame(60, 18, cursor=Pos(3, 0), show_caret=True)
    assert GHOST not in "".join(plain_rows(result))
    assert plain_rows(result)[4].strip() == ""


def test_caret_is_none_without_show_caret():
    assert frame(60, 18).caret is None


def test_caret_column_is_cells_not_code_points():
    lines = ["## thu 03 dec", "", "日本語テストの行"]
    result = frame(60, 18, lines=lines, cursor=Pos(2, 3), show_caret=True)
    # Two pad + two gutter + the three wide glyphs before the caret.
    assert result.caret == (5, 10)


def test_caret_on_a_soft_wrapped_row():
    lines = ["## thu 03 dec", "", "word " * 40]
    # text_width is 54 at 60 columns; column 60 is six cells into row two.
    result = frame(60, 18, lines=lines, cursor=Pos(2, 60), show_caret=True)
    assert result.caret == (6, 10)


def test_cursor_gutter_marks_only_the_current_line():
    result = frame(60, 18)
    marked = [line for line in result.lines if "▌" in line.plain]
    assert len(marked) == 1
    assert marked[0].plain[4:].startswith(GHOST)
    apply_row = row_with(result, "- [ ] apply to one job")
    assert apply_row.plain.startswith("    - [ ]")
    assert has_token(marked[0], "▌", DARK.accent)


def test_scroll_is_minimal_and_the_caret_lands_on_screen():
    lines = [f"line {index}" for index in range(200)]
    result = frame(80, 24, lines=lines, cursor=Pos(100, 0), show_caret=True)
    # 15 note rows: a caret at row 100 scrolls to 86, not to a centred jump.
    assert result.scroll == 86
    assert "line 100" in "".join(plain_rows(result))
    assert result.caret is not None
    assert result.caret[0] == 17
    assert_exact(result, 80, 24)


def test_done_line_is_faint_and_struck():
    result = frame(60, 18)
    done = row_with(result, "ship the parser fix")
    styles = styles_for(done, "ship the parser fix")
    assert any(DARK.faint in style and "strike" in style for style in styles)
    assert has_token(done, "- [x]", DARK.faint)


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
    assert has_token(stale_row, "clean the desk", DARK.faint)
    # A dated line under the same old marker is not stale.
    dentist = row_with(result, "dentist tomorrow")
    assert "·" not in dentist.plain.split("dentist")[0]
    assert "· 11d" not in dentist.plain


def test_stale_rendering_agrees_with_note_stale_age():
    ages = [stale_age(STALE_NOTE, index, NOW) for index in range(len(STALE_NOTE))]
    assert ages[1] == 11 and ages[2] == 11
    result = frame(80, 24, lines=STALE_NOTE, cursor=Pos(1, 0))
    assert "· 11d" in row_with(result, "read CSAPP chapter 3").plain


# ---------------------------------------------------------------------------
# rail panel and NEXT strip
# ---------------------------------------------------------------------------


def test_wide_frame_has_the_rail_panel_with_a_divider():
    result = frame(120, 40)
    padded = plain_rows(result)
    divider = 2 + (120 - 4 - 37)
    assert all(row[divider] == "│" for row in padded[3:38])
    assert DARK.faint in styles_for(result.lines[3], "│")
    rail = rail_text(result, 120)
    for label in ("OVERDUE", "TODAY", "NEXT", "LATER"):
        assert label in rail
    assert "renew passport" in rail
    assert "! 3d" in rail


def test_rail_times_are_accent_and_titles_body():
    result = frame(120, 40)
    rail_start = 2 + (120 - 4 - 37) + 1
    timed = [
        line
        for line in result.lines
        if line.plain[rail_start:].lstrip().startswith("14:00")
    ]
    assert timed, "the rail should show dentist at 14:00"
    assert has_token(timed[0], "14:00", DARK.accent)
    assert has_token(timed[0], "dentist", DARK.text)


def test_medium_frame_uses_the_strip_not_the_panel():
    result = frame(100, 24)
    assert "│" not in "".join(plain_rows(result))
    assert any("NEXT" in row for row in plain_rows(result))


def test_strip_has_two_rows_at_60_and_three_at_80():
    small = plain_rows(frame(60, 18))
    assert small[14].startswith("  NEXT")
    assert "renew passport" in small[14]
    assert "NEXT" not in small[15]
    assert "dentist" in small[15]

    medium = plain_rows(frame(80, 24))
    assert medium[19].startswith("  NEXT")
    assert "renew passport" in medium[19]
    assert "dentist" in medium[20]
    assert "apply to one job" in medium[21]
    assert "NEXT" not in medium[21]


def test_rail_rows_are_when_then_title():
    result = frame(120, 40)
    panel = rail_text(result, 120)
    assert "14:00" in panel and "dentist" in panel
    row = row_with(result, "renew passport")
    # `  when  title`, with the overdue age in the when column.
    assert "  ! 3d" in row.plain


# ---------------------------------------------------------------------------
# empty states
# ---------------------------------------------------------------------------


def test_empty_message_prose_only():
    lines = ["## thu 03 dec", "", "read the attention paper, take notes"]
    assert build_rail(lines, NOW).is_empty()
    message = empty_message(lines)
    assert message == "nothing dated · ctrl-d turns a line into a task"
    result = frame(80, 24, lines=lines, rail=rail_with_cached_message(message))
    text = " ".join(row for row in plain_rows(result) if "NEXT" in row)
    assert message in text


def test_empty_message_no_dates_anywhere():
    lines = ["## thu 03 dec", "", "- [ ] water plants"]
    assert build_rail(lines, NOW).is_empty()
    message = empty_message(lines)
    assert message == "nothing dated · the note is the list"
    result = frame(80, 24, lines=lines, rail=rail_with_cached_message(message))
    text = " ".join(row for row in plain_rows(result) if "NEXT" in row)
    assert message in text


def test_empty_message_nothing_waiting():
    lines = ["## thu 03 dec", "", "- [x] dentist 2026-12-20"]
    assert build_rail(lines, NOW).is_empty()
    message = empty_message(lines)
    assert message == "nothing waiting · the note is the record"
    result = frame(80, 24, lines=lines, rail=rail_with_cached_message(message))
    text = " ".join(row for row in plain_rows(result) if "NEXT" in row)
    assert message in text


def test_empty_rail_without_a_cached_message_uses_the_generic_line():
    lines = ["## thu 03 dec", "", "read the attention paper, take notes"]
    result = frame(80, 24, lines=lines, rail=Rail(()))
    text = " ".join(row for row in plain_rows(result) if "NEXT" in row)
    assert "nothing dated · the note is the list" in text


def test_empty_message_in_the_wide_panel_wraps_without_overflow():
    lines = ["## thu 03 dec", "", "read the attention paper, take notes"]
    message = empty_message(lines)
    result = frame(120, 40, lines=lines, rail=rail_with_cached_message(message))
    assert_exact(result, 120, 40)
    assert message in rail_text(result, 120)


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


def test_footer_at_120_adds_today_and_undo():
    rows = plain_rows(frame(120, 40))
    footer = rows[-1]
    for key in (
        "ctrl-d done",
        "ctrl-f find",
        "ctrl-r rescue",
        "ctrl-t today",
        "ctrl-n next",
        "ctrl-z undo",
        "ctrl-/ keys",
        "ctrl-q quit",
    ):
        assert key in footer


def test_rule_above_the_footer_only_from_80_columns():
    medium = plain_rows(frame(80, 24))
    assert set(medium[-2].strip()) == {"─"}
    small = plain_rows(frame(60, 18))
    assert not any(set(row.strip()) == {"─"} for row in small[-4:])


# ---------------------------------------------------------------------------
# search
# ---------------------------------------------------------------------------


def test_search_band_sits_under_the_header():
    result = frame(60, 18, query="dentist", hits=[3], hit_index=0)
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
    assert plain_rows(result)[2].startswith("  find ")
    assert "no match · esc" in plain_rows(result)[2]


def test_search_dims_non_matches_and_marks_the_hit():
    lines = ["## thu 03 dec", "", "call the dentist", "buy milk"]
    rail = build_rail(lines, NOW)
    result = frame(
        80, 24, lines=lines, cursor=Pos(2, 0), rail=rail, query="dentist", hits=[2], hit_index=0
    )
    hit = row_with(result, "call the dentist")
    other = row_with(result, "buy milk")
    assert has_token(hit, "call the dentist", DARK.accent)
    assert has_token(other, "buy milk", DARK.faint)


# ---------------------------------------------------------------------------
# keys card and errors
# ---------------------------------------------------------------------------


def test_keys_card_replaces_the_body():
    result = frame(60, 18, card=True)
    assert_exact(result, 60, 18)
    text = " ".join(plain_rows(result))
    assert "KEYS" in text
    assert "ctrl-d" in text
    assert "ctrl-shift-r/alt-r" in text
    assert "ctrl-q" in text
    assert "- [ ] apply to one job" not in text
    assert plain_rows(result)[-2].startswith("  ctrl-d done")


def test_keys_card_is_readable_at_120_too():
    result = frame(120, 40, card=True)
    assert_exact(result, 120, 40)
    assert "ctrl-shift-r/alt-r" in " ".join(plain_rows(result))


def test_error_line_is_danger_under_the_rule():
    message = "note unavailable · /tmp/helm.md · ctrl-l retry"
    result = frame(80, 24, error=message)
    error_row = result.lines[2]
    assert message in error_row.plain
    assert DARK.danger in styles_for(error_row, message)
    assert plain_rows(result)[3].startswith("  thu 03 dec")
    assert_exact(result, 80, 24)


# ---------------------------------------------------------------------------
# wide glyphs
# ---------------------------------------------------------------------------


def test_cjk_and_emoji_never_overflow():
    lines = [
        "## thu 03 dec",
        "",
        "- [ ] " + "日本語のテキスト" * 8 + " 🚀🧪",
        "見出し " * 20,
    ]
    rail = build_rail(lines, NOW)
    for width, height in ((60, 18), (80, 24), (120, 40)):
        result = frame(width, height, lines=lines, rail=rail)
        assert_exact(result, width, height)


def test_long_wide_title_is_truncated_in_the_rail():
    lines = ["## thu 03 dec", "", "- [ ] " + "😀" * 40 + " 14:00"]
    result = frame(120, 40, lines=lines, cursor=Pos(0, 0))
    assert_exact(result, 120, 40)


# ---------------------------------------------------------------------------
# 50k lines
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


def test_50k_empty_rail_composes_without_scanning_the_note():
    from helm import noteui

    lines = ["## thu 03 dec", ""] + [f"line {index} of the note" for index in range(50_000)]
    # The renderer has no business owning the rail's empty state any more.
    assert not hasattr(noteui, "empty_message")

    fallback = "nothing dated · the note is the list"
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
        assert fallback in " ".join(plain_rows(result))
        times.sort()
        p95 = times[int(len(times) * 0.95) - 1]
        assert p95 < 0.003, f"p95 {p95 * 1e3:.2f} ms"


def test_50k_empty_rail_keeps_the_designed_message_when_cached():
    lines = ["## thu 03 dec", ""] + [f"line {index} of the note" for index in range(50_000)]
    message = "nothing dated · ctrl-d turns a line into a task"
    result = render_frame(
        lines, Pos(1, 0), None, rail_with_cached_message(message), NOW, 60, 18
    )
    assert_exact(result, 60, 18)
    strip = " ".join(row for row in plain_rows(result) if "NEXT" in row)
    assert message in strip
