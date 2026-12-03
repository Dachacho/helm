"""v0.5 P0.4 — a scroll margin, without moving a caret that is already fine.

The contract (`docs/v05/03-contracts.md` §1):

    scroll_for(cursor_row, scroll, height, margin: int = 0) -> int

The result is the **smallest** change to ``scroll`` that keeps the caret
``margin`` rows inside the window: a caret already in the band moves nothing, a
caret above the band lands ``margin`` rows below the top edge, a caret below it
lands ``margin`` rows above the bottom edge. ``margin=0`` is exactly the v0.4
edge rule. The result is never negative, and the margin cannot exceed half the
window.

``scroll_for`` does not know the note's length, so the caller clamps to
``0 <= scroll <= rows - height``. That clamp is how the margin collapses at the
first and last line of the note instead of scrolling past the paper, and the
tests below exercise the composition, not just the function.
"""

from __future__ import annotations

import random

import pytest

from helm.notebuf import Buffer, Pos, scroll_for


def view(cursor_row: int, rows: int, height: int, margin: int, scroll: int = 0) -> int:
    """``scroll_for`` as the app calls it: with the note's own end clamp.

    ``rows`` is the note's visual row count, so ``rows - height`` is the last
    page. Clamping there is the renderer's job; the buffer only knows the caret.
    """
    return min(scroll_for(cursor_row, scroll, height, margin), max(0, rows - height))


# ---------------------------------------------------------------------------
# margin=0 is the v0.4 rule, unchanged
# ---------------------------------------------------------------------------


def test_margin_zero_is_the_v04_edge_behaviour() -> None:
    assert scroll_for(0, 0, 10) == 0
    assert scroll_for(9, 0, 10) == 0
    assert scroll_for(10, 0, 10) == 1
    assert scroll_for(25, 0, 10) == 16
    assert scroll_for(15, 10, 10) == 10  # already visible: no move
    assert scroll_for(5, 10, 10) == 5  # above: caret on the top edge
    assert scroll_for(3, 10, 10) == 3
    assert scroll_for(25, 20, 10) == 20  # already visible
    assert scroll_for(25, 10, 10) == 16  # below: caret on the bottom edge
    assert scroll_for(0, 5, 5) == 0
    assert scroll_for(-3, 4, 5) == 0
    assert scroll_for(7, 3, 0) == 7
    assert scroll_for(7, -4, 5) == 3


def test_margin_zero_matches_the_old_rule_over_random_inputs() -> None:
    """The v0.4 function, restated, is an oracle for the default margin."""
    rng = random.Random(20261205)
    for _ in range(500):
        cursor = rng.randint(0, 200)
        scroll = rng.randint(0, 200)
        height = rng.randint(1, 40)

        def old(cursor_row: int, top: int, rows: int) -> int:
            top = max(0, top)
            if cursor_row < top:
                return cursor_row
            if cursor_row >= top + rows:
                return cursor_row - rows + 1
            return top

        assert scroll_for(cursor, scroll, height) == old(cursor, scroll, height)


# ---------------------------------------------------------------------------
# the margin keeps context at both edges
# ---------------------------------------------------------------------------


def test_the_first_line_stays_on_the_top_edge() -> None:
    # No negative scroll exists, so the margin collapses at the note's start.
    assert scroll_for(0, 0, 10, 2) == 0
    assert scroll_for(0, 40, 10, 2) == 0
    assert scroll_for(1, 0, 10, 2) == 0  # still inside the top margin
    assert scroll_for(2, 0, 10, 2) == 0  # exactly on the margin: no move


def test_the_last_line_stays_on_the_bottom_edge() -> None:
    # 30 rows, 10 visible: the last page starts at 20. The caret on the last row
    # would like two rows of context below it, and the clamp refuses.
    assert view(29, 30, 10, 2) == 20
    assert 29 - view(29, 30, 10, 2) == 9  # the bottom row, no blank paper
    assert view(28, 30, 10, 2) == 20  # one row of context, then the clamp
    assert view(27, 30, 10, 2) == 20  # the last row with a full margin


def test_typing_down_keeps_two_rows_at_a_ten_row_viewport() -> None:
    scroll = 0
    rows = 100
    for cursor in range(rows):
        scroll = view(cursor, rows, 10, 2)
        screen = cursor - scroll
        assert 0 <= screen <= 9
        if 2 <= cursor <= rows - 3:
            assert 2 <= screen <= 7, (cursor, scroll)
    # The steady state: the caret sits two rows above the bottom edge.
    assert view(40, 100, 10, 2) == 33
    assert 40 - 33 == 7


def test_typing_down_keeps_three_rows_at_fifteen_and_thirty_five() -> None:
    for height in (15, 35):
        scroll = 0
        rows = 200
        for cursor in range(rows):
            scroll = view(cursor, rows, height, 3)
            screen = cursor - scroll
            assert 0 <= screen <= height - 1
            if 3 <= cursor <= rows - 4:
                assert 3 <= screen <= height - 4, (height, cursor, scroll)


def test_a_caret_inside_the_window_never_moves_the_scroll() -> None:
    # 10 rows, margin 2, scroll 20: the band is rows 22..27.
    for cursor in range(22, 28):
        assert scroll_for(cursor, 20, 10, 2) == 20
    # One row above the band and one below pull it by exactly one row.
    assert scroll_for(21, 20, 10, 2) == 19
    assert scroll_for(28, 20, 10, 2) == 21


def test_the_margin_collapses_in_a_viewport_too_small_for_it() -> None:
    # A 3-row window fits a caret and one row each side; a 2-row window fits
    # none, so the margin degrades instead of asking for the impossible.
    assert scroll_for(10, 0, 3, 5) == 9  # effective margin 1
    assert scroll_for(10, 0, 2, 5) == 9  # effective margin 0
    assert scroll_for(10, 0, 1, 5) == 10
    assert scroll_for(10, 0, 0, 5) == 10


# ---------------------------------------------------------------------------
# paging
# ---------------------------------------------------------------------------


def test_page_moves_one_viewport_and_the_scroll_follows_minimally() -> None:
    buf = Buffer.from_lines([f"line {index}" for index in range(200)], Pos(10, 0))
    buf.page(1, 80, 12)  # 12 - 3 = 9 rows a page
    assert buf.cursor.line == 19
    assert scroll_for(19, 10, 12, 2) == 10  # already on the margin: no move
    buf.page(-1, 80, 12)
    assert buf.cursor.line == 10
    # Paging up, the margin pulls the top up so the caret keeps two rows of
    # context; the page itself still moved exactly nine rows.
    assert scroll_for(10, 10, 12, 2) == 8
    assert 10 - scroll_for(10, 10, 12, 2) == 2


# ---------------------------------------------------------------------------
# properties
# ---------------------------------------------------------------------------


def test_every_result_is_the_minimum_legal_scroll() -> None:
    rng = random.Random(1)
    for _ in range(2000):
        cursor = rng.randint(0, 200)
        scroll = rng.randint(0, 200)
        height = rng.randint(1, 40)
        margin = rng.randint(0, 8)

        result = scroll_for(cursor, scroll, height, margin)
        effective = max(0, min(margin, (height - 1) // 2))
        lowest = max(0, cursor - height + 1 + effective)
        highest = max(0, cursor - effective)

        assert 0 <= result
        assert result <= highest or highest < lowest
        assert lowest <= result or lowest < 0
        # The caret is inside the window.
        assert result <= cursor <= result + height - 1
        # Nothing smaller moves it, and nothing larger either: the result is
        # the clamp of the incoming scroll to the legal band.
        assert result == min(max(scroll, lowest), max(highest, lowest))


@pytest.mark.parametrize("height", [1, 2, 3, 5, 10, 15, 35])
@pytest.mark.parametrize("margin", [0, 1, 2, 3, 6])
def test_the_caret_is_always_inside_the_window(height: int, margin: int) -> None:
    for cursor in (0, 1, 2, 5, 20, 99):
        scroll = scroll_for(cursor, 0, height, margin)
        assert 0 <= cursor - scroll <= height - 1
        moved = scroll_for(cursor, 50, height, margin)
        assert 0 <= cursor - moved <= height - 1
