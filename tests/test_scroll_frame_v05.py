"""P0.4 in the frame: the scroll keeps a margin of context around the caret.

``notebuf.scroll_for`` grew its ``margin`` (the buffer agent's commit); this is
the renderer's half: ``render_frame(..., margin=n)`` asks for it and clamps the
result to the last full window, so the margin collapses at the end of the note
instead of scrolling past the paper. ``margin=0`` is the v0.4 edge rule and
every frame is byte-identical (48 recorded frames, compared before and after).
"""

from __future__ import annotations

import time
from datetime import datetime

from rich.cells import cell_len

from helm.notebuf import Pos, pos_to_visual, scroll_for
from helm.noterail import Rail, build_rail
from helm.noteui import PAD, RenderCache, render_frame

NOW = datetime(2026, 12, 3, 9, 41)
SIZES = ((60, 18), (80, 24), (120, 40))
BODY_START = 3
#: The body's row budget and the margin the shell asks for at each size.
BODY_ROWS = {60: 10, 80: 15, 120: 35}
MARGIN = {60: 2, 80: 3, 120: 3}


def text_width(width: int) -> int:
    from helm.noteui import GUTTER, PANEL_MIN_WIDTH, PANEL_WIDTH

    content = width - 2 * PAD
    if width >= PANEL_MIN_WIDTH:
        content -= PANEL_WIDTH + 1 + 2
    return max(1, max(8, content) - GUTTER)


def note(lines: int = 200) -> list[str]:
    return ["## thu 03 dec"] + [f"line {index}" for index in range(lines)]


def render(width, height, lines=None, cursor=None, **kwargs):
    lines = note() if lines is None else lines
    cursor = Pos(0, 0) if cursor is None else cursor
    rail = kwargs.pop("rail", None)
    if rail is None:
        rail = build_rail(lines, NOW)
    kwargs.setdefault("show_caret", True)
    return render_frame(lines, cursor, None, rail, NOW, width, height, **kwargs)


def assert_exact(result, width, height):
    assert len(result.lines) == height
    for index, row in enumerate(result.lines):
        assert cell_len(row.plain) == width, (index, cell_len(row.plain))


def caret_row(result) -> int:
    assert result.caret is not None
    return result.caret[0] - BODY_START


def test_a_caret_in_the_bottom_band_keeps_its_margin():
    for width, height in SIZES:
        body = BODY_ROWS[width]
        margin = MARGIN[width]
        lines = note()
        # Land on a row deep in the note, nowhere near its end.
        cursor = Pos(100, 0)
        result = render(width, height, lines=lines, cursor=cursor, margin=margin)
        assert_exact(result, width, height)
        assert margin <= caret_row(result) <= body - 1 - margin
        # The caret is exactly `margin` rows above the bottom edge: the scroll
        # moved the least it could to satisfy the band.
        assert caret_row(result) == body - 1 - margin, (width, caret_row(result))
        assert result.scroll == 100 - body + 1 + margin, (width, result.scroll)


def test_typing_downward_keeps_the_margin_until_the_note_ends():
    for width, height in SIZES:
        body = BODY_ROWS[width]
        margin = MARGIN[width]
        for cursor_row in range(body, body + 12):
            result = render(width, height, cursor=Pos(cursor_row, 0), margin=margin)
            assert caret_row(result) == body - 1 - margin, (width, cursor_row)


def test_the_first_line_sits_on_the_top_edge():
    for width, height in SIZES:
        result = render(width, height, cursor=Pos(0, 0), margin=MARGIN[width], scroll=40)
        assert result.scroll == 0
        assert caret_row(result) == 0


def test_the_last_line_sits_on_the_bottom_edge_and_shows_no_blank_paper():
    for width, height in SIZES:
        body = BODY_ROWS[width]
        lines = note()
        last = len(lines) - 1
        result = render(width, height, lines=lines, cursor=Pos(last, 0), margin=MARGIN[width])
        assert_exact(result, width, height)
        # The margin collapses: the last row is on the last body row, and the
        # window is the last full one.
        assert caret_row(result) == body - 1, (width, caret_row(result))
        assert result.scroll == len(lines) - body, (width, result.scroll)


def test_the_scroll_never_starts_after_the_last_full_window():
    for width, height in SIZES:
        body = BODY_ROWS[width]
        lines = note()
        # A caller's stale scroll past the end is clamped, margin or not.
        result = render(width, height, lines=lines, cursor=Pos(len(lines) - 1, 0), scroll=10_000)
        assert result.scroll == len(lines) - body


def test_a_cached_frame_and_an_uncached_frame_scroll_the_same():
    for width, height in SIZES:
        lines = note()
        for cursor_row in (0, 1, 12, 100, len(lines) - 2, len(lines) - 1):
            for margin in (0, MARGIN[width]):
                cursor = Pos(cursor_row, 0)
                lazy = render(width, height, lines=lines, cursor=cursor, margin=margin)
                cached = render(
                    width,
                    height,
                    lines=lines,
                    cursor=cursor,
                    margin=margin,
                    cache=RenderCache.build(lines, NOW, width=text_width(width)),
                )
                assert cached.scroll == lazy.scroll, (width, cursor_row, margin)
                assert cached.rows == lazy.rows
                assert [row.plain for row in cached.lines] == [
                    row.plain for row in lazy.lines
                ]


def test_margin_zero_is_the_edge_rule_and_unchanged():
    for width, height in SIZES:
        lines = note()
        for cursor_row in (0, 40, 100, len(lines) - 1):
            cursor = Pos(cursor_row, 0)
            plain = render(width, height, lines=lines, cursor=cursor)
            explicit = render(width, height, lines=lines, cursor=cursor, margin=0)
            assert plain.scroll == explicit.scroll
            assert plain.caret == explicit.caret
            assert [row.plain for row in plain.lines] == [
                row.plain for row in explicit.lines
            ]


def test_the_margin_does_not_change_the_frame_shape():
    for width, height in SIZES:
        result = render(width, height, cursor=Pos(100, 0), margin=MARGIN[width])
        assert_exact(result, width, height)
        # The rail, the footer and the header are untouched by the scroll.
        plain = [row.plain for row in result.lines]
        assert plain[0].startswith("  helm")
        assert any(row.strip().startswith("ctrl-d") for row in plain[-2:])


def test_the_margin_is_off_the_50k_compose_path():
    lines = ["## thu 03 dec", ""] + [f"line {index} of a note" for index in range(50_000)]
    cache = RenderCache.build(lines, NOW, width=text_width(60))
    for margin in (0, 2):
        samples: list[float] = []
        for _ in range(30):
            started = time.perf_counter()
            result = render_frame(
                lines,
                Pos(len(lines) - 40, 0),
                None,
                build_rail([], NOW),
                NOW,
                60,
                18,
                show_caret=True,
                cache=cache,
                margin=margin,
            )
            samples.append(time.perf_counter() - started)
        samples.sort()
        p95 = samples[int(len(samples) * 0.95) - 1]
        assert p95 < 0.003, f"margin {margin}: p95 {p95 * 1e3:.2f} ms"
        assert result.scroll > 0


# ---------------------------------------------------------------------------
# the clamp is bounded: no second pass over the document
# ---------------------------------------------------------------------------


def test_the_margin_clamp_adds_at_most_a_body_of_rows(monkeypatch):
    """A margin frame wraps what a margin=0 frame wraps, plus O(body).

    The uncached frame already scans to the caret's row (that is the 50k open
    cost the budget allows); what the clamp must not do is scan to the end of
    the document as well. Counting every wrap shows the clamp's own work is
    bounded by the viewport, whatever the caret's position.
    """
    from helm import noteui

    lines = ["## thu 03 dec", ""] + [
        f"line {index} of the note" for index in range(50_000)
    ]
    calls = {"n": 0}
    real_count = noteui.row_count
    real_wrap = noteui.wrap_line

    def counted_count(text: str, width: int) -> int:
        calls["n"] += 1
        return real_count(text, width)

    def counted_wrap(text: str, width: int) -> list[tuple[int, int]]:
        calls["n"] += 1
        return real_wrap(text, width)

    monkeypatch.setattr(noteui, "row_count", counted_count)
    monkeypatch.setattr(noteui, "wrap_line", counted_wrap)

    def wraps(cursor: Pos, margin: int) -> int:
        calls["n"] = 0
        render_frame(
            lines,
            cursor,
            None,
            Rail(()),
            NOW,
            60,
            18,
            show_caret=True,
            margin=margin,
        )
        return calls["n"]

    for cursor in (Pos(len(lines) - 1, 0), Pos(25_000, 0), Pos(1, 0)):
        baseline = wraps(cursor, 0)
        assert baseline > 10  # the frame really did some work
        for margin in (2, 3):
            added = wraps(cursor, margin) - baseline
            assert 0 <= added < 100, (cursor, margin, added)


def test_rows_after_stops_at_the_limit(monkeypatch):
    """The helper counts the rest of the line plus at most ``limit`` lines."""
    from helm import noteui

    lines = [f"line {index}" for index in range(50_000)]
    calls = {"n": 0}
    real_count = noteui.row_count

    def counted_count(text: str, width: int) -> int:
        calls["n"] += 1
        return real_count(text, width)

    monkeypatch.setattr(noteui, "row_count", counted_count)

    assert noteui._rows_after(lines, 54, 0, 0, 2) == 2
    assert calls["n"] <= 3, calls["n"]  # the caret's line and at most two more

    calls["n"] = 0
    assert noteui._rows_after(lines, 54, 0, 0, 0) == 0
    assert calls["n"] == 0, "a margin of zero must not scan at all"

    # Fewer rows remain than the margin asks for: the end of the note.
    calls["n"] = 0
    assert noteui._rows_after(lines, 54, len(lines) - 1, 0, 3) == 0
    assert calls["n"] == 1

    # A caret in the middle of a wrapped line counts the rest of that line.
    wrapped = ["word " * 40] + [f"line {index}" for index in range(10)]
    rows = noteui._rows_of(wrapped[0], 54)
    assert noteui._rows_after(wrapped, 54, 0, 0, rows - 1) == rows - 1
    # On the line's last row, the following lines are counted, capped by limit.
    assert noteui._rows_after(wrapped, 54, 0, rows - 1, 1) == 1
    assert noteui._rows_after(wrapped, 54, 0, rows - 1, 3) == 3


def test_the_bounded_clamp_equals_the_total_rows_clamp():
    """The new formula is the old ``min(scroll_for, total - body)``, exactly."""
    from helm.noteui import _rows_of

    cases = []
    plain = ["## thu 03 dec"] + [f"line {index}" for index in range(60)]
    cases.append((plain, Pos(0, 0)))
    cases.append((plain, Pos(1, 0)))
    cases.append((plain, Pos(len(plain) // 2, 0)))
    cases.append((plain, Pos(len(plain) - 2, 0)))
    cases.append((plain, Pos(len(plain) - 1, 0)))
    wrapped = ["## thu 03 dec"] + [f"line {index}" for index in range(20)]
    wrapped[20] = "word " * 40  # a caret line that wraps at every size
    cases.append((wrapped, Pos(20, 60)))
    cases.append((wrapped, Pos(20, len(wrapped[20]))))
    short = ["## thu 03 dec", "", "one", ""]
    cases.append((short, Pos(3, 0)))

    for lines, cursor in cases:
        for width, height in SIZES:
            tw = text_width(width)
            body = BODY_ROWS[width]
            row, _ = pos_to_visual(lines, tw, cursor)
            total = sum(_rows_of(text, tw) for text in lines)
            for margin in (0, 2, 3):
                for incoming in (0, 5, total + 50):
                    expected = min(
                        scroll_for(row, incoming, body, margin),
                        max(0, total - body),
                    )
                    result = render_frame(
                        lines,
                        cursor,
                        None,
                        build_rail(lines, NOW),
                        NOW,
                        width,
                        height,
                        margin=margin,
                        scroll=incoming,
                    )
                    assert result.scroll == expected, (
                        width,
                        cursor,
                        margin,
                        incoming,
                        result.scroll,
                        expected,
                    )
