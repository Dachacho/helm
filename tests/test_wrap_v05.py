"""v0.5 P0.2 — word-aware soft wrap: prose breaks at a space, never mid-word.

The contract (`docs/v05/03-contracts.md` §1): ``wrap_line`` keeps its shape and
its tiling, fills a row greedily to the column width, then ends the row at the
last space in it — the space is the row's final cell, so it paints as one blank
cell at the edge — and the next row starts on the next word. The only word ever
split is one wider than the whole column. CJK and emoji clusters are never
split, and the spans still tile the line exactly.

The boundary table below is the whole rule: exactly-full rows, a space at the
width, a space at index 0, runs of spaces, a 200-character prose line, CJK with
no spaces, an emoji ZWJ family, combining marks, fifty spaces, width 1, width 0.
After it come the invariants (tiling, cell width, no word split), the two-path
parity (ASCII fast path vs cluster path), caret facing at a wrap boundary and
a fixed-seed randomized sweep.
"""

from __future__ import annotations

import itertools
import random
import unicodedata

import pytest
from rich.cells import cell_len

from helm import notebuf
from helm.notebuf import (
    Buffer,
    Pos,
    _cluster_end,
    _wrap_ascii,
    _wrap_clusters,
    pos_to_visual,
    row_count,
    visual_rows,
    visual_to_pos,
    wrap_line,
)

FAMILY = "👨\u200d👩\u200d👦"  # one emoji glyph, five code points, two cells
PROSE = (
    "the note is the list and the rail is a projection of it, so capture is typing "
    "and every line you keep is a line you can find again without a second surface"
)


def rows(text: str, width: int) -> list[str]:
    """The wrapped rows as strings, for readable assertions."""
    return [text[start:end] for start, end in wrap_line(text, width)]


def assert_tiles(text: str, width: int) -> list[tuple[int, int]]:
    """The span invariant: start at 0, contiguous, non-empty, end at ``len``."""
    spans = wrap_line(text, width)
    assert spans, "a line always has at least one span"
    if not text:
        assert spans == [(0, 0)]
        return spans
    assert spans[0][0] == 0
    assert spans[-1][1] == len(text)
    assert all(end > start for start, end in spans), f"empty span in {spans}"
    for (_, end), (start, _) in itertools.pairwise(spans):
        assert end == start, f"gap in {spans}"
    return spans


def widest_cluster(text: str, start: int, end: int) -> int:
    """The widest grapheme-ish cluster inside ``start..end``, in cells."""
    widest = 1
    index = start
    while index < end:
        following = _cluster_end(text, index)
        widest = max(widest, cell_len(text[index:following]))
        index = following
    return widest


# ---------------------------------------------------------------------------
# the boundary table
# ---------------------------------------------------------------------------

BOUNDARIES: tuple[tuple[str, int, list[tuple[int, int]]], ...] = (
    # exactly full rows, and a line that fits in one
    ("", 10, [(0, 0)]),
    ("abcde", 5, [(0, 5)]),
    ("abcdefghij", 5, [(0, 5), (5, 10)]),
    ("abc", 120, [(0, 3)]),
    # a space at the last cell of the row: the space ends the row
    ("a b", 2, [(0, 2), (2, 3)]),
    ("ab c", 3, [(0, 3), (3, 4)]),
    # the space lands exactly on the width: the full row is hard, the space is
    # the next row's first (and only) character, so no word is split
    ("hello world", 5, [(0, 5), (5, 6), (6, 11)]),
    ("abcdefghij klm", 10, [(0, 10), (10, 14)]),
    # a space at index 0 belongs to the first row, which is then one cell wide
    (" abcdefgh", 4, [(0, 1), (1, 5), (5, 9)]),
    # runs of spaces: they tile, they are never dropped, and a run at the edge
    # keeps its own row
    ("a  b", 3, [(0, 3), (3, 4)]),
    ("hello  world", 5, [(0, 5), (5, 7), (7, 12)]),
    # words are the unit: every row here ends on a space except the last
    ("the quick brown", 10, [(0, 10), (10, 15)]),
    ("abc def ghi", 7, [(0, 4), (4, 11)]),
    # one word wider than the column is hard-split; the short one keeps its row
    ("supercalifragilistic ok", 10, [(0, 10), (10, 20), (20, 23)]),
    # CJK, no spaces: break between clusters, never inside one
    ("你好世界", 4, [(0, 2), (2, 4)]),
    ("你好", 3, [(0, 1), (1, 2)]),
    ("abc你好", 4, [(0, 3), (3, 5)]),
    ("a你b", 2, [(0, 1), (1, 2), (2, 3)]),
    # emoji ZWJ family: five code points, one glyph, never split
    (FAMILY, 2, [(0, 5)]),
    (FAMILY * 2, 2, [(0, 5), (5, 10)]),
    ("a" + FAMILY + "b", 2, [(0, 1), (1, 6), (6, 7)]),
    (FAMILY, 1, [(0, 5)]),  # wider than the column: its own row, no loop
    # combining marks ride on their base
    ("e\u0301e\u0301", 1, [(0, 2), (2, 4)]),
    ("e\u0301 e\u0301er", 3, [(0, 3), (3, 7)]),
    # fifty spaces
    (" " * 50, 10, [(start, start + 10) for start in range(0, 50, 10)]),
    (
        " " * 50,
        7,
        [(start, start + 7) for start in range(0, 49, 7)] + [(49, 50)],
    ),
    # width 1 and width 0 (which behaves as 1): one cell a row, spaces included
    ("abc", 1, [(0, 1), (1, 2), (2, 3)]),
    ("a b", 1, [(0, 1), (1, 2), (2, 3)]),
    ("abc", 0, [(0, 1), (1, 2), (2, 3)]),
    ("abc", -4, [(0, 1), (1, 2), (2, 3)]),
    ("你好", 0, [(0, 1), (1, 2)]),
)


@pytest.mark.parametrize(("text", "width", "expected"), BOUNDARIES)
def test_boundary_table(text: str, width: int, expected: list[tuple[int, int]]) -> None:
    assert wrap_line(text, width) == expected


@pytest.mark.parametrize(("text", "width", "expected"), BOUNDARIES)
def test_boundary_table_tiles_and_fits(
    text: str, width: int, expected: list[tuple[int, int]]
) -> None:
    spans = assert_tiles(text, width)
    assert spans == expected
    # No row is wider than the column, except a single cluster that is.
    for start, end in spans:
        bound = max(max(1, width), widest_cluster(text, start, end))
        assert cell_len(text[start:end]) <= bound


def test_a_soft_break_is_the_last_space_in_the_row() -> None:
    # The rule is "back up to the last space at or before the width", so after
    # a soft break no later space was available in that row's fill window, and
    # a hard break only happens when the window holds no space at all.
    for width in range(2, 40):
        spans = assert_tiles(PROSE, width)
        for start, end in spans:
            if end == len(PROSE):
                continue
            if PROSE[end - 1] == " ":
                assert " " not in PROSE[end : start + width], (width, PROSE[start:end])
            else:
                assert " " not in PROSE[start:end], (width, PROSE[start:end])


def test_a_200_character_prose_line_never_splits_a_word() -> None:
    prose = (
        "one plain note sorts itself: the rail is a projection of the same lines, "
        "ordered by date and age, and nothing in it is stored twice or written back "
        "from memory after a keystroke lands anywhere in the note"
    )
    assert len(prose) >= 200
    assert len(prose) <= 210
    for width in range(1, 61):
        spans = assert_tiles(prose, width)
        for (_, end), _ in itertools.pairwise(spans):
            if prose[end - 1] == " " or prose[end] == " ":
                continue  # the break is at a word boundary
            # A break between two non-spaces is inside one word: only allowed
            # when that word alone is wider than the column.
            start = end
            while start > 0 and prose[start - 1] != " ":
                start -= 1
            stop = end
            while stop < len(prose) and prose[stop] != " ":
                stop += 1
            assert cell_len(prose[start:stop]) > width, (width, prose[start:stop])


def test_a_word_wider_than_the_column_is_hard_split_at_the_width() -> None:
    word = "x" * 70
    assert wrap_line(word, 60) == [(0, 60), (60, 70)]
    text = "short " + word
    assert wrap_line(text, 60) == [(0, 6), (6, 66), (66, 76)]
    assert [len(text[start:end]) for start, end in wrap_line(text, 60)] == [6, 60, 10]


def test_every_row_fits_the_column_in_cells() -> None:
    for text in (PROSE, FAMILY * 6, "你好" * 30, "e\u0301" * 40, " " * 33):
        for width in (1, 2, 3, 5, 8, 13, 21, 55):
            for start, end in assert_tiles(text, width):
                bound = max(width, widest_cluster(text, start, end))
                assert cell_len(text[start:end]) <= bound


def test_cjk_and_emoji_clusters_head_every_row() -> None:
    for text in ("你好世界" * 5, FAMILY * 5, "a你好b" * 4):
        for width in range(1, 12):
            for start, _ in assert_tiles(text, width):
                # A row never starts on a combining mark or a joiner: the
                # cluster at the span start is a whole cluster.
                assert unicodedata.combining(text[start]) == 0
                assert text[start] != "\u200d"


# ---------------------------------------------------------------------------
# one rule, two paths
# ---------------------------------------------------------------------------


def test_ascii_fast_path_matches_the_cluster_path() -> None:
    rng = random.Random(20261204)
    for _ in range(300):
        text = "".join(rng.choice("abc ") for _ in range(rng.randint(1, 40)))
        width = rng.randint(1, 12)
        assert _wrap_ascii(text, width) == _wrap_clusters(text, width)


def test_ascii_text_never_pays_for_a_cluster_scan(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*_: object) -> list[tuple[int, int]]:
        raise AssertionError("ASCII must take the arithmetic path")

    monkeypatch.setattr(notebuf, "_wrap_clusters", fail)
    assert wrap_line("hello world", 5) == [(0, 5), (5, 6), (6, 11)]
    assert wrap_line("word " * 40, 54)[0] == (0, 50)


def test_non_ascii_text_takes_the_cluster_path(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*_: object) -> list[tuple[int, int]]:
        raise AssertionError("a wide glyph needs the cluster path")

    monkeypatch.setattr(notebuf, "_wrap_ascii", fail)
    assert wrap_line("你好", 3) == [(0, 1), (1, 2)]
    assert wrap_line("a👨\u200d👩\u200d👦b", 2) == [(0, 1), (1, 6), (6, 7)]


def test_a_very_long_line_terminates_at_any_width() -> None:
    text = "word " * 400  # 2000 characters, prose, many spaces
    for width in (0, 1, 2, 7, 60):
        assert_tiles(text, width)
    # One cell a row, spaces included; twelve words (60 cells) a row at 60.
    assert len(wrap_line(text, 1)) == len(text)
    assert len(wrap_line(text, 60)) == 34


# ---------------------------------------------------------------------------
# row_count
# ---------------------------------------------------------------------------


def test_row_count_is_the_number_of_wrap_rows() -> None:
    for text, width in (
        ("", 10),
        ("abc", 10),
        ("abcdefghij", 5),
        (PROSE, 54),
        (PROSE, 7),
        ("你好世界", 4),
        (FAMILY * 3, 2),
        (" " * 50, 10),
    ):
        assert row_count(text, width) == len(wrap_line(text, width))


def test_row_count_is_exported() -> None:
    assert "row_count" in notebuf.__all__
    assert callable(notebuf.row_count)
    assert row_count("", 0) == 1


# ---------------------------------------------------------------------------
# the caret follows the wrapped row, not the character count
# ---------------------------------------------------------------------------


def test_a_caret_on_a_boundary_belongs_to_the_following_row() -> None:
    # Exactly-full hard rows: one past the row start is column 0 of the next.
    lines = ["x" * 10]
    assert pos_to_visual(lines, 5, Pos(0, 5)) == (1, 0)
    assert pos_to_visual(lines, 5, Pos(0, 10)) == (1, 5)

    # A word row: the caret on the space starts the space row; the caret on
    # the next word starts the row after it.
    words = ["hello world"]
    assert wrap_line(words[0], 5) == [(0, 5), (5, 6), (6, 11)]
    assert pos_to_visual(words, 5, Pos(0, 4)) == (0, 4)
    assert pos_to_visual(words, 5, Pos(0, 5)) == (1, 0)
    assert pos_to_visual(words, 5, Pos(0, 6)) == (2, 0)
    assert pos_to_visual(words, 5, Pos(0, 11)) == (2, 5)


def test_wrapped_rows_map_back_to_their_first_column() -> None:
    for width in (5, 10, 17):
        spans = wrap_line(PROSE, width)
        for row, (start, _) in enumerate(spans):
            assert visual_to_pos([PROSE], width, row, 0) == Pos(0, start)
        assert visual_to_pos([PROSE], width, len(spans) - 1, 999) == Pos(0, len(PROSE))


def test_up_and_down_stay_on_the_visual_row_of_prose() -> None:
    text = "the quick brown fox jumps"
    # width 10 -> "the quick " / "brown fox " / "jumps"
    assert wrap_line(text, 10) == [(0, 10), (10, 20), (20, 25)]
    buf = Buffer.from_lines([text], Pos(0, 0))
    buf.down(10)
    assert buf.cursor == Pos(0, 10)
    assert pos_to_visual(buf.lines, 10, buf.cursor) == (1, 0)
    buf.down(10)
    assert buf.cursor == Pos(0, 20)
    assert pos_to_visual(buf.lines, 10, buf.cursor) == (2, 0)
    buf.down(10)  # bottom row
    assert buf.cursor == Pos(0, 20)
    buf.up(10)
    assert buf.cursor == Pos(0, 10)
    assert pos_to_visual(buf.lines, 10, buf.cursor) == (1, 0)
    buf.up(10)
    assert buf.cursor == Pos(0, 0)
    buf.up(10)  # top row
    assert buf.cursor == Pos(0, 0)


def test_home_and_end_follow_a_word_wrapped_row() -> None:
    buf = Buffer.from_lines(["the quick brown fox jumps"], Pos(0, 15))
    buf.home(width=10)
    assert buf.cursor == Pos(0, 10)
    buf.end(width=10)
    assert buf.cursor == Pos(0, 20)
    # Column 20 is the third row's first cell, so home goes there, not back to
    # the row the caret came from: a boundary belongs to the following row.
    buf.home(width=10)
    assert buf.cursor == Pos(0, 20)
    buf.end(width=10)
    assert buf.cursor == Pos(0, 25)


def test_page_steps_over_word_wrapped_rows() -> None:
    buf = Buffer.from_lines([PROSE], Pos(0, 0))
    buf.page(1, 54, 4)  # a 4-row viewport pages by one row
    assert pos_to_visual(buf.lines, 54, buf.cursor) == (1, 0)
    buf.page(1, 54, 4)
    assert pos_to_visual(buf.lines, 54, buf.cursor) == (2, 0)


# ---------------------------------------------------------------------------
# randomized: tile, non-empty, and never wider than the column
# ---------------------------------------------------------------------------

ALPHABET = ("a", "b", "c", " ", " ", "你", "好", "\u0301", FAMILY, "🇬🇪", "é")


def test_random_lines_tile_and_fit() -> None:
    rng = random.Random(20261205)
    for _ in range(400):
        text = "".join(rng.choice(ALPHABET) for _ in range(rng.randint(0, 30)))
        width = rng.randint(1, 40)
        spans = assert_tiles(text, width)
        # Every span is a real slice (a lone combining mark is a zero-cell but
        # non-empty span); no row exceeds the column or its widest cluster.
        for start, end in spans:
            bound = max(width, widest_cluster(text, start, end))
            assert cell_len(text[start:end]) <= bound
        assert row_count(text, width) == len(spans)


# ---------------------------------------------------------------------------
# the caret never lands inside a grapheme cluster
# ---------------------------------------------------------------------------

FLAG = "🇬🇪"  # two regional indicators, one glyph, two cells
WAVE_TONE = "👋🏽"  # base plus a skin-tone modifier, one glyph
RAINBOW = "🏳️\u200d🌈"  # white flag, variation selector, ZWJ, rainbow
CLUSTERS = (FLAG, FAMILY, WAVE_TONE, RAINBOW, "你好世界", "e\u0301e\u0301")


def cluster_bounds(text: str) -> list[int]:
    """Every cluster boundary in ``text``, from 0 to ``len(text)``."""
    bounds = [0]
    index = 0
    while index < len(text):
        index = _cluster_end(text, index)
        bounds.append(index)
    return bounds


def test_visual_to_pos_never_lands_inside_a_flag() -> None:
    # Cell 1 is the first regional indicator; the caret stops before the glyph,
    # the same rule as the second cell of a CJK character.
    assert visual_to_pos([FLAG], 20, 0, 1) == Pos(0, 0)
    assert visual_to_pos([FLAG], 20, 0, 2) == Pos(0, 2)
    assert visual_to_pos([FLAG + "ab"], 20, 0, 1) == Pos(0, 0)
    assert visual_to_pos([FLAG + "ab"], 20, 0, 3) == Pos(0, 3)


def test_visual_to_pos_never_lands_inside_a_zwj_family() -> None:
    text = FAMILY + "2026-12-05"
    assert visual_to_pos([text], 20, 0, 3) == Pos(0, 6)
    assert visual_to_pos([FAMILY], 20, 0, 1) == Pos(0, 0)
    assert visual_to_pos([FAMILY], 20, 0, 2) == Pos(0, 5)
    assert visual_to_pos([FAMILY + "x"], 20, 0, 1) == Pos(0, 0)
    assert visual_to_pos([FAMILY + "x"], 20, 0, 2) == Pos(0, 5)


def test_visual_to_pos_never_lands_inside_a_skin_tone() -> None:
    assert visual_to_pos([WAVE_TONE], 20, 0, 1) == Pos(0, 0)
    assert visual_to_pos([WAVE_TONE], 20, 0, 2) == Pos(0, 2)
    assert visual_to_pos([WAVE_TONE + "x"], 20, 0, 2) == Pos(0, 2)


def test_visual_to_pos_stops_before_a_wide_cjk_character() -> None:
    # The v0.4.2 rule, kept: the caret stops before the glyph it cannot enter.
    assert visual_to_pos(["你好世界"], 4, 0, 1) == Pos(0, 0)
    assert visual_to_pos(["你好世界"], 4, 0, 2) == Pos(0, 1)
    assert visual_to_pos(["你好世界"], 4, 0, 3) == Pos(0, 1)
    assert visual_to_pos(["你好世界"], 4, 0, 4) == Pos(0, 2)


def test_every_visual_cell_maps_onto_a_cluster_boundary() -> None:
    for text in CLUSTERS + ("a" + FLAG + "b" + FAMILY + "你", FLAG * 3, FAMILY * 2):
        bounds = set(cluster_bounds(text))
        for width in (1, 2, 3, 5, 8, 20):
            for row, _start, _end in visual_rows([text], width):
                for display in range(max(1, width) + 1):
                    back = visual_to_pos([text], width, row, display)
                    assert back.col in bounds, (text, width, row, display, back)


def test_the_round_trip_never_splits_a_cluster() -> None:
    for text in CLUSTERS + ("a" + FLAG + "b" + FAMILY + "你" + WAVE_TONE,):
        bounds = set(cluster_bounds(text))
        for width in (1, 2, 3, 5, 8, 20):
            for col in range(len(text) + 1):
                row, display = pos_to_visual([text], width, Pos(0, col))
                back = visual_to_pos([text], width, row, display)
                assert back.col in bounds, (text, width, col, back)
                typed = text[: back.col] + "x" + text[back.col :]
                typed_bounds = set(cluster_bounds(typed))
                # The typed "x" is its own cluster: it neither joins the glyph
                # before it nor the one after it.
                assert back.col in typed_bounds and back.col + 1 in typed_bounds, (
                    text,
                    width,
                    col,
                    back,
                    typed,
                )


@pytest.mark.parametrize("wide", [FLAG, FAMILY, WAVE_TONE, "你好"])
def test_down_onto_a_wide_cluster_never_splits_it(wide: str) -> None:
    buf = Buffer.from_lines(["ab", wide], Pos(0, 1))
    buf.down(20)
    assert buf.cursor == Pos(1, 0)
    buf.insert("x")
    assert buf.lines == ["ab", "x" + wide]


@pytest.mark.parametrize("wide", [FLAG, FAMILY, WAVE_TONE, "你好"])
def test_up_onto_a_wide_cluster_never_splits_it(wide: str) -> None:
    buf = Buffer.from_lines([wide, "ab"], Pos(1, 1))
    buf.up(20)
    assert buf.cursor == Pos(0, 0)
    buf.insert("x")
    assert buf.lines == ["x" + wide, "ab"]


def test_page_onto_a_wide_cluster_never_splits_it() -> None:
    buf = Buffer.from_lines([FLAG * 3], Pos(0, 6))
    buf.page(-1, 2, 4)  # a 4-row viewport pages by one row
    # The caret's display column was the row end (2), so it lands on the end of
    # the row above, between two whole flags.
    assert buf.cursor == Pos(0, 4)
    buf.insert("x")
    assert buf.lines == [FLAG + FLAG + "x" + FLAG]


# ---------------------------------------------------------------------------
# row_count is wrap_line, counted: one rule, and no span list
# ---------------------------------------------------------------------------


def test_row_count_equals_wrap_line_for_the_boundary_table() -> None:
    for text, width, _expected in BOUNDARIES:
        assert row_count(text, width) == len(wrap_line(text, width)), (text, width)


def test_row_count_equals_wrap_line_over_a_width_sweep() -> None:
    corpus = (
        "",
        " ",
        "   ",
        " " * 50,
        PROSE,
        "word " * 30,
        "x" * 70,
        "y" * 61 + " tail",
        "a" + " " * 30 + "b",
        "你好世界",
        "你好" * 20,
        FAMILY,
        FAMILY * 3,
        FLAG,
        FLAG * 3,
        WAVE_TONE * 3,
        "e\u0301" * 9,
        RAINBOW,
        "a" + FLAG + "b" + FAMILY + "你" + WAVE_TONE,
        "- [ ] a task that wraps somewhere past the column",
        "2026-12-05 #tag 45m",
    )
    for text in corpus:
        for width in range(-2, 81):
            assert row_count(text, width) == len(wrap_line(text, width)), (text, width)


def test_row_count_equals_wrap_line_on_random_lines() -> None:
    rng = random.Random(20261206)
    alphabet = (
        "a",
        "b",
        "Z",
        "9",
        "_",
        " ",
        "  ",
        "-",
        "#tag",
        "2026-12-05",
        "你",
        "好",
        "世界",
        FAMILY,
        FLAG,
        WAVE_TONE,
        RAINBOW,
        "e\u0301",
        "x" * 40,
    )
    for _ in range(600):
        text = "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 12)))
        width = rng.randint(-2, 40)
        assert row_count(text, width) == len(wrap_line(text, width)), (text, width)


def test_row_count_does_not_materialise_the_spans(monkeypatch: pytest.MonkeyPatch) -> None:
    # The renderer calls this for every line before the caret, so going through
    # wrap_line would build a list and a tuple per line only to throw them away.
    def fail(*_: object) -> list[tuple[int, int]]:
        raise AssertionError("row_count must not build the span list")

    monkeypatch.setattr(notebuf, "wrap_line", fail)
    assert row_count("hello world", 5) == 3
    assert row_count("你好世界", 4) == 2
    assert row_count(FAMILY, 1) == 1
    assert row_count("", 0) == 1
