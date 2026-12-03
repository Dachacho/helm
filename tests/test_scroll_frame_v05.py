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

from helm.notebuf import Pos
from helm.noterail import build_rail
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
