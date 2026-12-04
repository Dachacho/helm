"""Adversarial, deterministic fuzz for the v0.5 buffer contracts.

This is not a second spec: it tries to falsify the guarantees already written in
``docs/v05/03-contracts.md`` §1 and the P0.2/P0.3/P1.1 plan items, over inputs
no hand-written table would think of. Every generator is seeded with a fixed
``random.Random`` seed, so a failure is always reproducible, and every message
prints that seed plus the exact text/width or action sequence that broke.

What is asserted:

* ``wrap_line`` — spans tile exactly (first 0, contiguous, last ``len(text)``;
  empty is ``[(0, 0)]``), every row fits the column or its one widest cluster,
  no row starts or ends inside a grapheme cluster, and a row boundary falls
  inside a word only when that word is wider than the column.
* ``row_count`` / ``visual_rows`` — one wrap rule, no second row count.
* ``pos_to_visual`` / ``visual_to_pos`` — an exact round-trip wherever the
  visual cell identifies the code-point offset uniquely (which covers every
  wrap boundary and every single-code-point character). Inside a grapheme
  several offsets share one cell (a ZWJ family has five code points and one
  glyph), so there the mapping must stay inside that grapheme and keep the same
  visual cell, except at the very end of a wrapped row where the documented
  boundary rule hands the caret to the next row.
* Undo runs — random insert/backspace/delete/newline/movement/selection/
  replace/undo/redo sequences never raise, never lose a line, always clamp the
  caret and anchor, restore exactly the initial state when everything is
  undone, restore exactly the pre-undo state on redo, and never restore lines
  that were not observed; a typing run never merges across a movement,
  selection, structural call, or a no-op boundary.
* Word and paragraph motion — ``word_left`` then ``word_right`` never lands
  inside a word, ``home`` twice reaches column 0, and paragraph motion is
  direction-preserving, clamped, column-zero, and inverse-bounded.

One API note: contract §1 names ``Buffer.line_home`` (first non-blank, then
column 0). At this commit (08216be) the landed method is ``Buffer.home`` with
no first-non-blank memory, which is what the home test exercises; when
``line_home`` lands the same test picks it up via ``getattr`` and asserts the
toggle. The missing half is reported as a gap, not hidden.

Two strict xfails record product defects found here, never silent skips:
FUZZ-1 [minor], no-op ``replace_line``/``replace_all``/``redo`` do not close a
typing run (contract §1 P0.3); FUZZ-2 [major], ``visual_to_pos`` walks code
points and can land inside a flag or a ZWJ family, and arrow keys can reach it.
Each xfail reason names the minimal repro; the report carries the full finding.

"""

from __future__ import annotations

import collections
import copy
import itertools
import random
import unicodedata
from dataclasses import dataclass

import pytest
from rich.cells import cell_len

from helm.notebuf import (
    Buffer,
    Pos,
    _cluster_end,
    pos_to_visual,
    row_count,
    visual_rows,
    visual_to_pos,
    wrap_line,
)

# One emoji glyph made of five code points, a flag made of two regional
# indicators, a wave with a skin-tone modifier, and a base with a combining
# acute. All four are single rendered clusters that a wrap must not split.
FAMILY = "👨\u200d👩\u200d👦"
FLAG = "🇬🇪"
WAVE_TONE = "👋🏽"
COMBINING = "e\u0301"

ZWJ = "\u200d"


# ---------------------------------------------------------------------------
# shared helpers
# ---------------------------------------------------------------------------


def where(seed: int, case: int, **fields: object) -> str:
    """A failure prefix that always names the seed and the case fields."""
    extra = " ".join(f"{name}={value!r}" for name, value in fields.items())
    return f"seed={seed} case={case} {extra}".strip()


def is_word_char(ch: str) -> bool:
    """The contract's word: ASCII letters, digits and underscore."""
    return ch.isascii() and (ch.isalnum() or ch == "_")


def is_extender(ch: str) -> bool:
    """A character that rides on the one before it, so no row may start on it."""
    return (
        ch == ZWJ
        or unicodedata.combining(ch) != 0
        or unicodedata.category(ch) in ("Mn", "Me")
        or 0xFE00 <= ord(ch) <= 0xFE0F
        or 0xE0100 <= ord(ch) <= 0xE01EF
        or 0x1F3FB <= ord(ch) <= 0x1F3FF
    )


def cluster_bounds(text: str) -> list[int]:
    """Every grapheme-ish cluster boundary in ``text``, from 0 to ``len``."""
    bounds = [0]
    index = 0
    while index < len(text):
        index = _cluster_end(text, index)
        bounds.append(index)
    return bounds


def widest_cluster(text: str, start: int, end: int) -> int:
    """The widest cluster inside ``start..end``, in cells."""
    widest = 0
    index = start
    while index < end:
        following = _cluster_end(text, index)
        widest = max(widest, cell_len(text[index:following]))
        index = following
    return widest


def is_break(line: str) -> bool:
    """A paragraph boundary: a blank line or a day marker."""
    return not line.strip() or line.startswith("## ")


# ---------------------------------------------------------------------------
# wrap_line: the span invariants
# ---------------------------------------------------------------------------

#: Text fragments that exercise spaces, wide glyphs, clusters and punctuation.
ATOMS: tuple[str, ...] = (
    "a",
    "b",
    "Z",
    "word",
    "_x",
    "9",
    "-",
    "#tag",
    "2026-12-05",
    " ",
    "  ",
    "   ",
    "你",
    "好",
    "世界",
    "café",
    COMBINING,
    FAMILY,
    FLAG,
    "👋",
    WAVE_TONE,
    "x" * 40,
)

#: Hand-picked nasty lines: leading/trailing/repeated spaces, one cell, no
#: spaces, a 300+ character token, and every cluster above.
NASTY: tuple[str, ...] = (
    "",
    " ",
    "   ",
    "a",
    "  ab",
    "ab  ",
    "  ab  cd  ",
    "a" + " " * 30 + "b",
    "你好世界",
    "你好" * 20,
    FAMILY,
    FAMILY * 2,
    FLAG,
    "🇬🇪🇬🇪🇬🇪",
    WAVE_TONE * 3,
    COMBINING * 5,
    "word " * 30,
    "x" * 305,
    "y" * 301 + " tail",
    "  你 好  ",
    ("ab 你🎉 " * 20).rstrip(),
)

WRAP_SEEDS: tuple[int, ...] = (20261204, 7, 991, 4242)
WRAP_CASES = 120


def gen_text(rng: random.Random) -> str:
    """One random line; occasionally a long token or a run of spaces."""
    parts = [rng.choice(ATOMS) for _ in range(rng.randint(0, 9))]
    text = "".join(parts)
    roll = rng.random()
    if roll < 0.06:
        return "y" * rng.randint(300, 620)
    if roll < 0.12:
        return " " * rng.randint(20, 60) + text + " " * rng.randint(0, 10)
    if roll < 0.18:
        return text + " " * rng.randint(1, 10)
    return text


def assert_spans_tile(text: str, width: int, seed: int, case: int) -> list[tuple[int, int]]:
    """The tiling contract, with a message that reproduces the input."""
    spans = wrap_line(text, width)
    label = where(seed, case, width=width, text=text)
    assert spans, f"{label}: wrap_line returned no spans"
    if not text:
        assert spans == [(0, 0)], f"{label}: an empty line is one empty span"
        return spans
    assert spans[0][0] == 0, f"{label}: first span does not start at 0 ({spans})"
    assert spans[-1][1] == len(text), f"{label}: last span does not end at len ({spans})"
    for start, end in spans:
        assert 0 <= start < end <= len(text), f"{label}: bad span {(start, end)} in {spans}"
    for (_, end), (start, _) in itertools.pairwise(spans):
        assert end == start, f"{label}: gap/overlap between spans ({spans})"
    return spans


def assert_rows_fit(
    text: str, width: int, spans: list[tuple[int, int]], seed: int, case: int
) -> None:
    """No row is wider than the column, except one indivisible wide cluster."""
    column = max(1, width)  # a non-positive width behaves like one cell
    label = where(seed, case, width=width, text=text)
    for start, end in spans:
        cells = cell_len(text[start:end])
        bound = max(column, widest_cluster(text, start, end))
        assert cells <= bound, (
            f"{label}: row {text[start:end]!r} is {cells} cells, "
            f"wider than max(width={column}, widest cluster={bound})"
        )


def assert_no_cluster_split(
    text: str, spans: list[tuple[int, int]], seed: int, case: int
) -> None:
    """No span boundary inside a cluster, and no row starts on an extender."""
    label = where(seed, case, text=text)
    bounds = set(cluster_bounds(text))
    starts = {start for start, _ in spans}
    for start, end in spans:
        assert start in bounds, f"{label}: row start {start} is inside a cluster"
        assert end in bounds, f"{label}: row end {end} is inside a cluster"
    for boundary in starts - {0}:
        left, right = text[boundary - 1], text[boundary]
        assert right != ZWJ and left != ZWJ, (
            f"{label}: a row boundary at {boundary} splits a ZWJ sequence "
            f"({text[max(0, boundary - 2) : boundary + 2]!r})"
        )
        assert not is_extender(right), (
            f"{label}: a row starts on the extender {right!r} at {boundary}"
        )
    # Every literal occurrence of a known multi-code-point cluster survives the
    # wrap whole. This does not lean on _cluster_end for the cluster's shape.
    for cluster in (FAMILY, FLAG, WAVE_TONE, COMBINING):
        search = 0
        while True:
            found = text.find(cluster, search)
            if found < 0:
                break
            for inside in range(found + 1, found + len(cluster)):
                assert inside not in starts, (
                    f"{label}: the cluster {cluster!r} at {found} is split at {inside}"
                )
            search = found + 1


def assert_word_split(
    text: str, width: int, spans: list[tuple[int, int]], seed: int, case: int
) -> None:
    """A boundary may fall inside a word only when that word is wider than the column."""
    column = max(1, width)
    label = where(seed, case, width=width, text=text)
    for _, end in spans[:-1]:
        if text[end - 1] == " " or text[end] == " ":
            continue  # the break is at a word boundary
        start = end
        while start > 0 and text[start - 1] != " ":
            start -= 1
        stop = end
        while stop < len(text) and text[stop] != " ":
            stop += 1
        word = text[start:stop]
        assert cell_len(word) > column, (
            f"{label}: the boundary at {end} splits the word {word!r}, "
            f"{cell_len(word)} cells in a {column}-cell column"
        )


def assert_wrap_invariants(text: str, width: int, seed: int, case: int) -> None:
    """The whole wrapping contract for one line at one width."""
    label = where(seed, case, width=width, text=text)
    spans = assert_spans_tile(text, width, seed, case)
    assert_rows_fit(text, width, spans, seed, case)
    assert_no_cluster_split(text, spans, seed, case)
    assert_word_split(text, width, spans, seed, case)
    assert row_count(text, width) == len(spans), (
        f"{label}: row_count is {row_count(text, width)}, wrap_line has {len(spans)}"
    )
    assert visual_rows([text], width) == [
        (0, start, end) for start, end in spans
    ], f"{label}: visual_rows disagrees with wrap_line ({spans})"


@pytest.mark.parametrize("text", NASTY)
def test_wrap_known_nasty_lines(text: str) -> None:
    for width in (0, 1, 2, 3, 4, 5, 7, 10, 17, 50):
        assert_wrap_invariants(text, width, seed=-1, case=0)


@pytest.mark.parametrize("seed", WRAP_SEEDS)
def test_wrap_random_lines_tile_and_never_split(seed: int) -> None:
    rng = random.Random(seed)
    for case in range(WRAP_CASES):
        text = gen_text(rng)
        width = rng.randint(0, 50)
        assert_wrap_invariants(text, width, seed, case)


def test_visual_rows_concatenate_every_line() -> None:
    lines = ["hello world", "", "你好世界", FAMILY, "a b c " * 5]
    for width in (0, 1, 2, 3, 5, 8, 20):
        expected = [
            (number, start, end)
            for number, text in enumerate(lines)
            for start, end in wrap_line(text, width)
        ]
        assert visual_rows(lines, width) == expected, f"width={width} lines={lines!r}"


# ---------------------------------------------------------------------------
# caret <-> visual round-trip
# ---------------------------------------------------------------------------

RT_SEEDS: tuple[int, ...] = (11, 2026)
RT_CASES = 60

#: Text without the multi-code-point wide clusters that FINDING FUZZ-2 breaks:
#: single-code-point glyphs, a skin-tone sequence and a combining mark are safe.
SAFE_ATOMS: tuple[str, ...] = tuple(
    atom for atom in ATOMS if atom not in (FAMILY, FLAG)
)


def assert_caret_round_trip(text: str, width: int, seed: int, case: int) -> None:
    """Every code-point offset survives ``pos_to_visual`` -> ``visual_to_pos``.

    The round-trip is exact wherever the visual cell identifies the offset
    uniquely. Inside one grapheme several offsets share a cell (a ZWJ family
    has one glyph and five code points), so there the caret may come back at
    another offset of the *same* cluster, and it must keep the same visual
    cell — except at the last cluster of a wrapped row, where the documented
    boundary rule puts a caret on the row end into the following row.
    """
    spans = wrap_line(text, width)
    bounds = cluster_bounds(text)
    bound_set = set(bounds)
    places = [pos_to_visual([text], width, Pos(0, col)) for col in range(len(text) + 1)]
    shared = collections.Counter(places)
    label_base = where(seed, case, width=width, text=text)
    for col, (row, display) in enumerate(places):
        label = f"{label_base} col={col}"
        assert 0 <= row < len(spans), f"{label}: visual row {row} outside {len(spans)}"
        start, end = spans[row]
        assert display == cell_len(text[start:col]), (
            f"{label}: display column {display} is not the cell width of "
            f"{text[start:col]!r}"
        )
        back = visual_to_pos([text], width, row, display)
        assert back.line == 0, f"{label}: mapped back onto another line {back}"
        assert 0 <= back.col <= len(text), f"{label}: mapped back out of range {back}"
        # The caret may stay in the grapheme it came from, or cross into the
        # adjacent grapheme when it started on a boundary.
        if col in bound_set:
            left = max((bound for bound in bounds if bound < col), default=0)
            right = min((bound for bound in bounds if bound > col), default=len(text))
        else:
            left = max(bound for bound in bounds if bound <= col)
            right = min(bound for bound in bounds if bound > col)
        assert left <= back.col <= right, (
            f"{label}: mapped back to {back.col}, outside the grapheme "
            f"{left}..{right} the caret was in"
        )
        back_row, back_display = places[back.col]
        moved = (back_row, back_display) != (row, display)
        if moved:
            # The one documented exception: inside the row's last cluster, the
            # visual cell is the row end, and a caret there belongs to the next
            # row.
            assert col not in bound_set and back.col == end and right == end, (
                f"{label}: mapped back to {back.col}, whose visual cell is "
                f"({back_row}, {back_display}) instead of ({row}, {display}), and "
                f"it is not the row's last cluster"
            )
            if row + 1 < len(spans):
                assert spans[row + 1][0] == end, f"{label}: the spans do not tile at {end}"
                assert (back_row, back_display) == (row + 1, 0), (
                    f"{label}: the row's end did not hand the caret to the next row "
                    f"({back_row}, {back_display})"
                )
        if shared[(row, display)] == 1:
            assert back.col == col or (moved and back.col == end), (
                f"{label}: the unique visual cell ({row}, {display}) did not "
                f"round-trip (back at {back.col})"
            )


@pytest.mark.parametrize("seed", RT_SEEDS)
def test_caret_and_visual_round_trip(seed: int) -> None:
    """The round-trip over text without multi-code-point wide clusters."""
    rng = random.Random(seed)
    for case in range(RT_CASES):
        text = "".join(rng.choice(SAFE_ATOMS) for _ in range(rng.randint(0, 7)))
        width = rng.randint(0, 20)
        assert_caret_round_trip(text, width, seed, case)


@pytest.mark.parametrize("seed", RT_SEEDS)
@pytest.mark.xfail(
    strict=True,
    reason=(
        "FINDING FUZZ-2 [major]: visual_to_pos walks code points, not clusters. "
        "After an emoji ZWJ family (or a flag) it can return an offset inside "
        "that glyph. Minimal: text='👨\\u200d👩\\u200d👦2026-12-05'; "
        "pos_to_visual(..., col=6) == (0, 3), visual_to_pos(0, 3) == Pos(0, 2), "
        "inside the family instead of Pos(0, 6). Also "
        "visual_to_pos(['🇬🇪'], 20, 0, 1) == Pos(0, 1), inside the flag; the "
        "documented rule is 'never lands inside a wide glyph' (_pos_in_span), "
        "and arrow keys reach it: down(20) onto the flag line lands at (1, 1), "
        "and typing there splits the flag."
    ),
)
def test_caret_round_trip_across_zwj_clusters(seed: int) -> None:
    """The same contract the task asks for, with ZWJ families and flags in play."""
    rng = random.Random(seed)
    for case in range(RT_CASES):
        text = "".join(rng.choice(ATOMS) for _ in range(rng.randint(0, 7)))
        width = rng.randint(0, 20)
        assert_caret_round_trip(text, width, seed, case)



@pytest.mark.parametrize("seed", RT_SEEDS)
@pytest.mark.xfail(
    strict=True,
    reason=(
        "FINDING FUZZ-2 [major]: _pos_in_span walks code points, not clusters, "
        "so visual_to_pos can land inside a multi-code-point grapheme. Minimal: "
        "visual_to_pos(['🇬🇪'], 20, 0, 1) == Pos(0, 1), inside the flag; expected "
        "Pos(0, 0) (stops before the glyph) or Pos(0, 2) (after it). Reachable "
        "with arrow keys: Buffer.from_lines(['ab', '🇬🇪'], Pos(0, 1)).down(20) "
        "puts the caret at Pos(1, 1), and typing there splits the flag. The same "
        "cell misses on an emoji ZWJ family and on a rainbow flag."
    ),
)
def test_visual_to_pos_never_lands_inside_a_grapheme(seed: int) -> None:
    rng = random.Random(seed)
    for case in range(RT_CASES):
        text = "".join(rng.choice(ATOMS) for _ in range(rng.randint(1, 6)))
        width = rng.randint(1, 20)
        bounds = set(cluster_bounds(text))
        for row, start, end in visual_rows([text], width):
            for display in range(max(1, width) + 1):
                back = visual_to_pos([text], width, row, display)
                assert back.col in bounds, (
                    f"{where(seed, case, width=width, text=text)} row={row} "
                    f"display={display} {text[start:end]!r}: visual_to_pos landed "
                    f"inside the grapheme at {back!r} (cluster boundaries are "
                    f"{sorted(bounds)})"
                )



# ---------------------------------------------------------------------------
# undo runs and the buffer's invariants under random edit sequences
# ---------------------------------------------------------------------------

UNDO_SEEDS: tuple[int, ...] = (1, 2, 3, 4)
UNDO_CASES = 30

INSERT_TEXTS: tuple[str, ...] = (
    "a",
    "b",
    "Z",
    "_",
    "9",
    "ab",
    " ",
    "  ",
    "#",
    "-",
    ". ",
    "你",
    "🎉",
    COMBINING,
    "x y",
    "abc def",
    "12-05",
    "a\nb",
    FAMILY,
    WAVE_TONE,
)

DOC_LINES: tuple[str, ...] = (
    "",
    " ",
    "hello world",
    "  indented",
    "## thu 03 dec",
    "- [ ] task one",
    "你a🎉",
    COMBINING + " x",
    "   ",
    "  mixed 中文 text ",
)


@dataclass(frozen=True)
class Action:
    """One concrete call, with concrete arguments so a replay is exact."""

    kind: str
    args: tuple[object, ...] = ()


def fmt(actions: list[Action] | tuple[Action, ...]) -> str:
    """A copy-pasteable action sequence for a failure message."""
    return " ; ".join(
        f"{action.kind}(" + ", ".join(repr(arg) for arg in action.args) + ")"
        for action in actions
    )


def gen_doc(rng: random.Random) -> list[str]:
    return [
        rng.choice(DOC_LINES)
        if rng.random() < 0.75
        else "".join(rng.choice(ATOMS) for _ in range(rng.randint(0, 8)))
        for _ in range(rng.randint(1, 4))
    ]


def gen_cursor(rng: random.Random, lines: list[str]) -> Pos:
    line = rng.randint(0, len(lines) - 1)
    return Pos(line, rng.randint(0, len(lines[line]) + 2))


def gen_actions(rng: random.Random, count: int) -> list[Action]:
    """A sequence that starts with a snapshot, so undo-all must reach the start."""
    actions = [Action("insert", (rng.choice(INSERT_TEXTS), False))]
    kinds = (
        "insert",
        "insert",
        "insert",
        "backspace",
        "backspace",
        "delete",
        "delete",
        "newline",
        "newline",
        "left",
        "right",
        "up",
        "down",
        "word_left",
        "word_right",
        "paragraph_up",
        "paragraph_down",
        "home",
        "end",
        "goto",
        "select_all",
        "select_line",
        "clear",
        "replace_line",
        "replace_all",
        "undo",
        "redo",
    )
    for _ in range(count - 1):
        kind = rng.choice(kinds)
        if kind == "insert":
            actions.append(Action("insert", (rng.choice(INSERT_TEXTS), rng.random() < 0.6)))
        elif kind in ("backspace", "delete"):
            actions.append(Action(kind, (rng.random() < 0.6,)))
        elif kind == "newline":
            actions.append(Action(kind, (rng.random() < 0.7,)))
        elif kind in ("up", "down"):
            actions.append(Action(kind, (rng.randint(1, 20),)))
        elif kind == "goto":
            actions.append(Action(kind, (rng.randint(0, 5), rng.randint(0, 12))))
        elif kind == "replace_line":
            actions.append(
                Action(
                    kind,
                    (
                        rng.randint(0, 5),
                        rng.choice(("", "x", "hello", "你a🎉", "  ", COMBINING)),
                        None if rng.random() < 0.5 else rng.randint(0, 8),
                    ),
                )
            )
        elif kind == "replace_all":
            lines = [
                "".join(rng.choice(ATOMS) for _ in range(rng.randint(0, 6)))
                for _ in range(rng.randint(1, 4))
            ]
            actions.append(Action(kind, (tuple(lines),)))
        else:
            actions.append(Action(kind))
    return actions


def apply_action(buf: Buffer, action: Action) -> bool:
    """Apply one action; ``False`` means the sequence's precondition skipped it."""
    kind, args = action.kind, action.args
    if kind == "insert":
        buf.insert(args[0], run=bool(args[1]))
    elif kind == "backspace":
        buf.backspace(run=bool(args[0]))
    elif kind == "delete":
        buf.delete(run=bool(args[0]))
    elif kind == "newline":
        buf.newline(indent=bool(args[0]))
    elif kind == "left":
        buf.left()
    elif kind == "right":
        buf.right()
    elif kind == "up":
        buf.up(int(args[0]))
    elif kind == "down":
        buf.down(int(args[0]))
    elif kind == "word_left":
        buf.word_left()
    elif kind == "word_right":
        buf.word_right()
    elif kind == "paragraph_up":
        buf.paragraph_up()
    elif kind == "paragraph_down":
        buf.paragraph_down()
    elif kind == "home":
        buf.home()
    elif kind == "end":
        buf.end()
    elif kind == "goto":
        buf.goto(Pos(int(args[0]), int(args[1])))
    elif kind == "select_all":
        buf.select_all()
    elif kind == "select_line":
        buf.select_line()
    elif kind == "clear":
        buf.clear_selection()
    elif kind == "replace_line":
        index, text, caret = args
        buf.replace_line(int(index), str(text), None if caret is None else int(caret))
    elif kind == "replace_all":
        buf.replace_all(list(args[0]))
    elif kind == "undo":
        if len(buf._undo) <= 1:
            # Keep the very first snapshot at the bottom, so "undo everything"
            # has an exact initial state to land on (the contract, not a trim).
            return False
        buf.undo()
    elif kind == "redo":
        buf.redo()
    else:  # pragma: no cover - a typo in the generator is a test bug
        raise AssertionError(f"unknown action {kind!r}")
    return True


def check_buffer(buf: Buffer, seed: int, case: int, trail: list[Action]) -> None:
    """Structural invariants that hold after every single call."""
    label = f"seed={seed} case={case} trail={fmt(trail)}"
    assert buf.lines, f"{label}: the buffer lost every line"
    assert all("\n" not in line for line in buf.lines), f"{label}: a line holds a newline"
    assert 0 <= buf.cursor.line < len(buf.lines), f"{label}: caret line out of range"
    assert 0 <= buf.cursor.col <= len(buf.lines[buf.cursor.line]), (
        f"{label}: caret column {buf.cursor.col} past {buf.lines[buf.cursor.line]!r}"
    )
    if buf.anchor is not None:
        assert 0 <= buf.anchor.line < len(buf.lines), f"{label}: anchor line out of range"
        assert 0 <= buf.anchor.col <= len(buf.lines[buf.anchor.line]), (
            f"{label}: anchor column {buf.anchor.col} past "
            f"{buf.lines[buf.anchor.line]!r}"
        )
    selected = buf.selection()
    if selected is not None:
        start, end = selected
        assert start < end, f"{label}: selection is not ordered ({start}, {end})"
        assert buf.selected_text() != "", f"{label}: a non-empty selection is empty text"
    assert buf.text() == "\n".join(buf.lines), f"{label}: text() disagrees with lines"


def state(buf: Buffer) -> tuple[tuple[str, ...], Pos, Pos | None]:
    return tuple(buf.lines), buf.cursor, buf.anchor


MOTIONS: frozenset[str] = frozenset(
    {
        "left",
        "right",
        "up",
        "down",
        "word_left",
        "word_right",
        "paragraph_up",
        "paragraph_down",
        "home",
        "end",
        "goto",
        "select_all",
        "select_line",
        "clear",
    }
)


def run_sequence(lines: list[str], cursor: Pos, actions: list[Action], seed: int) -> None:
    """Replay one sequence and assert every undo/redo invariant it must hold."""
    buf = Buffer.from_lines(lines, cursor)
    initial = state(buf)
    seen: set[tuple[str, ...]] = {initial[0]}
    for index, action in enumerate(actions):
        before = state(buf)
        if not apply_action(buf, action):
            continue
        trail = actions[: index + 1]
        check_buffer(buf, seed, 0, trail)
        after = state(buf)
        if action.kind in MOTIONS:
            assert after[0] == before[0], (
                f"seed={seed} trail={fmt(trail)}: the movement {action.kind} "
                f"changed the note text ({before[0]!r} -> {after[0]!r})"
            )
        if action.kind in ("undo", "redo"):
            assert after[0] in seen, (
                f"seed={seed} trail={fmt(trail)}: {action.kind} restored lines that "
                f"were never observed: {after[0]!r}"
            )
        seen.add(after[0])
        if action.kind == "undo" and after != before:
            clone = copy.deepcopy(buf)
            clone.redo()
            assert state(clone) == before, (
                f"seed={seed} trail={fmt(trail)}: redo after undo did not restore "
                f"{before!r}, got {state(clone)!r}"
            )
    while buf._undo:
        buf.undo()
    assert state(buf) == initial, (
        f"seed={seed} initial={initial!r} actions={fmt(actions)}: undoing everything "
        f"left {state(buf)!r}"
    )


def sequence_fails(
    lines: list[str], cursor: Pos, actions: list[Action], seed: int
) -> bool:
    try:
        run_sequence(lines, cursor, actions, seed)
    except AssertionError:
        return True
    return False


def shrink(
    lines: list[str], cursor: Pos, actions: list[Action], seed: int
) -> list[Action]:
    """Greedily remove actions while the same failure still reproduces."""
    best = list(actions)
    progress = True
    while progress:
        progress = False
        for index in range(1, len(best)):
            candidate = best[:index] + best[index + 1 :]
            if sequence_fails(lines, cursor, candidate, seed):
                best = candidate
                progress = True
                break
    return best


@pytest.mark.parametrize("seed", UNDO_SEEDS)
def test_undo_sequences_never_lose_or_corrupt_state(seed: int) -> None:
    rng = random.Random(seed)
    for case in range(UNDO_CASES):
        lines = gen_doc(rng)
        cursor = gen_cursor(rng, lines)
        actions = gen_actions(rng, rng.randint(6, 18))
        try:
            run_sequence(lines, cursor, actions, seed)
        except AssertionError as exc:
            minimal = shrink(lines, cursor, actions, seed)
            raise AssertionError(
                f"seed={seed} case={case} initial={lines!r} cursor={cursor!r} "
                f"minimal_actions={fmt(minimal)}: {exc}"
            ) from None


# ---------------------------------------------------------------------------
# a run never merges across a boundary
# ---------------------------------------------------------------------------


def typed_ab() -> Buffer:
    buf = Buffer.from_lines([""], Pos(0, 0))
    buf.insert("a", run=True)
    buf.insert("b", run=True)
    assert buf.lines == ["ab"], f"the run fixture is broken: {buf.lines!r}"
    return buf


#: (name, call) — every one of these is a boundary in the frozen contract, so
#: the next ``run=True`` insert must take a fresh snapshot.
BOUNDARIES: tuple[tuple[str, object], ...] = (
    ("left", lambda buf: buf.left()),
    ("right", lambda buf: buf.right()),
    ("up", lambda buf: buf.up(10)),
    ("down", lambda buf: buf.down(10)),
    ("word_left", lambda buf: buf.word_left()),
    ("word_right", lambda buf: buf.word_right()),
    ("paragraph_up", lambda buf: buf.paragraph_up()),
    ("paragraph_down", lambda buf: buf.paragraph_down()),
    ("home", lambda buf: buf.home()),
    ("end", lambda buf: buf.end()),
    ("goto", lambda buf: buf.goto(Pos(0, 1))),
    ("select_all", lambda buf: buf.select_all()),
    ("select_line", lambda buf: buf.select_line()),
    ("clear_selection", lambda buf: buf.clear_selection()),
    ("newline", lambda buf: buf.newline()),
    ("newline indent", lambda buf: buf.newline(indent=True)),
    ("replace_line changed", lambda buf: buf.replace_line(0, "xy")),
    ("replace_all changed", lambda buf: buf.replace_all(["xy"])),
    ("delete_word_left", lambda buf: buf.delete_word_left()),
    ("delete_word_right", lambda buf: buf.delete_word_right()),
    ("undo", lambda buf: buf.undo()),
)


@pytest.mark.parametrize(("name", "call"), BOUNDARIES, ids=[name for name, _ in BOUNDARIES])
def test_a_run_never_merges_across_a_boundary(name: str, call: object) -> None:
    buf = typed_ab()
    call(buf)  # type: ignore[operator]
    after_boundary = len(buf._undo)
    buf.insert("c", run=True)
    assert len(buf._undo) == after_boundary + 1, (
        f"{name}: typing after the boundary merged into the previous undo step "
        f"({len(buf._undo)} snapshots, expected {after_boundary + 1}); "
        f"lines={buf.lines!r}"
    )


#: No-op boundaries the contract still calls boundaries. All of these early-
#: return before ``_close_run`` at 08216be.
NOOP_BOUNDARIES: tuple[tuple[str, object], ...] = (
    ("redo with an empty redo stack", lambda buf: buf.redo()),
    ("replace_line with the same text", lambda buf: buf.replace_line(0, "ab")),
    ("replace_all with the same lines", lambda buf: buf.replace_all(["ab"])),
    ("replace_line outside the document", lambda buf: buf.replace_line(9, "xy")),
)


@pytest.mark.parametrize(
    ("name", "call"), NOOP_BOUNDARIES, ids=[name for name, _ in NOOP_BOUNDARIES]
)
@pytest.mark.xfail(
    strict=True,
    reason=(
        "FINDING FUZZ-1 [minor]: contract §1 P0.3 says replace_line, replace_all "
        "and redo close a typing run. Buffer.redo() returns before _close_run() "
        "when the redo stack is empty, and replace_line()/replace_all() return "
        "before it when the call is a no-op, so the next run=True insert merges "
        "across a boundary (e.g. type 'ab', press ctrl-y with nothing to redo, "
        "type 'c': one undo removes 'abc')."
    ),
)
def test_a_noop_boundary_still_closes_the_run(name: str, call: object) -> None:
    buf = typed_ab()
    call(buf)  # type: ignore[operator]
    after_boundary = len(buf._undo)
    buf.insert("c", run=True)
    assert len(buf._undo) == after_boundary + 1, (
        f"{name}: typing after a no-op boundary merged into the previous undo "
        f"step ({len(buf._undo)} snapshots, expected {after_boundary + 1}); "
        f"lines={buf.lines!r}"
    )


# ---------------------------------------------------------------------------
# word, home and paragraph motion
# ---------------------------------------------------------------------------

MOTION_SEEDS: tuple[int, ...] = (5, 20261204)
MOTION_CASES = 150

MOTION_ATOMS: tuple[str, ...] = (
    "a",
    "b",
    "Z",
    "9",
    "_id",
    "-",
    "#tag",
    "2026-12-05",
    " ",
    "  ",
    "你",
    "好",
    "café",
    COMBINING,
    FAMILY,
    "🎉",
    WAVE_TONE,
    "[ ]",
)


def gen_motion_doc(rng: random.Random) -> list[str]:
    lines: list[str] = []
    for _ in range(rng.randint(1, 5)):
        if rng.random() < 0.25:
            lines.append(rng.choice(("", "   ", "## thu 03 dec", "## archive")))
        else:
            lines.append("".join(rng.choice(MOTION_ATOMS) for _ in range(rng.randint(0, 8))))
    return lines


def clamped(buf: Buffer, seed: int, case: int) -> None:
    label = f"seed={seed} case={case} lines={buf.lines!r} cursor={buf.cursor!r}"
    assert 0 <= buf.cursor.line < len(buf.lines), f"{label}: caret line out of range"
    assert 0 <= buf.cursor.col <= len(buf.lines[buf.cursor.line]), (
        f"{label}: caret column out of range"
    )


@pytest.mark.parametrize("seed", MOTION_SEEDS)
def test_word_motion_never_lands_inside_a_word(seed: int) -> None:
    rng = random.Random(seed)
    for case in range(MOTION_CASES):
        lines = gen_motion_doc(rng)
        cursor = gen_cursor(rng, lines)
        buf = Buffer.from_lines(lines, cursor)
        start = buf.cursor  # the buffer clamps the generated caret
        buf.word_left()
        middle = buf.cursor
        clamped(buf, seed, case)
        assert middle <= start, (
            f"seed={seed} case={case} lines={lines!r} start={start!r}: "
            f"word_left moved forward to {middle!r}"
        )
        buf.word_right()
        end = buf.cursor
        clamped(buf, seed, case)
        assert end >= middle, (
            f"seed={seed} case={case} lines={lines!r} middle={middle!r}: "
            f"word_right moved backward to {end!r}"
        )
        text = lines[end.line]
        if 0 < end.col < len(text) and is_word_char(text[end.col - 1]) and is_word_char(
            text[end.col]
        ):
            raise AssertionError(
                f"seed={seed} case={case} lines={lines!r} start={start!r}: "
                f"word_left then word_right landed inside the word at {end!r} "
                f"({text!r})"
            )


def first_non_blank(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


@pytest.mark.parametrize("seed", MOTION_SEEDS)
def test_home_twice_reaches_column_zero(seed: int) -> None:
    rng = random.Random(seed)
    line_home = getattr(Buffer, "line_home", None)
    for case in range(MOTION_CASES):
        lines = gen_motion_doc(rng)
        cursor = gen_cursor(rng, lines)
        buf = Buffer.from_lines(lines, cursor)
        if line_home is None:
            # Contract §1 names line_home; at 08216be only home() is landed.
            buf.home()
            assert buf.cursor.col == 0, (
                f"seed={seed} case={case} lines={lines!r} cursor={cursor!r}: "
                f"home did not reach column 0 ({buf.cursor!r})"
            )
            buf.home()
            assert buf.cursor.col == 0
        else:
            line = buf.lines[buf.cursor.line]
            first = first_non_blank(line)
            buf.line_home()  # type: ignore[attr-defined]
            landed = buf.cursor.col
            if line.strip():
                assert landed == first, (
                    f"seed={seed} case={case} lines={lines!r} cursor={cursor!r}: "
                    f"line_home did not land on the first non-blank ({buf.cursor!r})"
                )
            buf.line_home()  # type: ignore[attr-defined]
            assert buf.cursor.col == 0, (
                f"seed={seed} case={case} lines={lines!r} cursor={cursor!r}: "
                f"a second line_home did not reach column 0 ({buf.cursor!r})"
            )
            if line.strip():
                buf.line_home()  # type: ignore[attr-defined]
                assert buf.cursor.col == first, (
                    f"seed={seed} case={case} lines={lines!r} cursor={cursor!r}: "
                    f"line_home does not toggle back to the first non-blank"
                )
        # Row home is idempotent and lands on a real wrap boundary.
        width = rng.randint(1, 12)
        buf.goto(cursor)
        buf.home(width=width)
        start = buf.cursor
        assert start.col in {s for s, _ in wrap_line(lines[start.line], width)}, (
            f"seed={seed} case={case} lines={lines!r} width={width}: row home "
            f"landed outside a wrap boundary ({start!r})"
        )
        buf.home(width=width)
        assert buf.cursor == start, (
            f"seed={seed} case={case} lines={lines!r} width={width}: row home is "
            f"not idempotent ({start!r} then {buf.cursor!r})"
        )


@pytest.mark.parametrize("seed", MOTION_SEEDS)
def test_paragraph_motion_is_clamped_and_monotone(seed: int) -> None:
    rng = random.Random(seed)
    for case in range(MOTION_CASES):
        lines = gen_motion_doc(rng)
        breaks = [index for index, line in enumerate(lines) if is_break(line)]
        last = len(lines) - 1
        for _ in range(6):
            start = gen_cursor(rng, lines)
            label = f"seed={seed} case={case} lines={lines!r} start={start!r}"

            down = Buffer.from_lines(lines, start)
            down.paragraph_down()
            target = down.cursor
            clamped(down, seed, case)
            assert target.line >= start.line, f"{label}: paragraph_down moved up to {target!r}"
            if target.line == start.line:
                assert start.line == last, f"{label}: paragraph_down stayed on a middle line"
            else:
                assert target.col == 0, f"{label}: paragraph_down did not land in column 0"
                below = [index for index in breaks if index > start.line]
                expected = below[0] if below else last
                assert target.line == expected, (
                    f"{label}: paragraph_down landed on {target.line}, expected "
                    f"{expected} (breaks={breaks})"
                )

            up = Buffer.from_lines(lines, start)
            up.paragraph_up()
            target = up.cursor
            clamped(up, seed, case)
            assert target.line <= start.line, f"{label}: paragraph_up moved down to {target!r}"
            if target.line == start.line:
                assert start.line == 0, f"{label}: paragraph_up stayed on a middle line"
            else:
                assert target.col == 0, f"{label}: paragraph_up did not land in column 0"
                above = [index for index in breaks if index < start.line]
                expected = above[-1] if above else 0
                assert target.line == expected, (
                    f"{label}: paragraph_up landed on {target.line}, expected "
                    f"{expected} (breaks={breaks})"
                )

            inverse = Buffer.from_lines(lines, start)
            inverse.paragraph_down()
            inverse.paragraph_up()
            assert inverse.cursor.line <= start.line, (
                f"{label}: up(down(caret)) landed below the start ({inverse.cursor!r})"
            )
            inverse.goto(start)
            inverse.paragraph_up()
            inverse.paragraph_down()
            assert inverse.cursor.line >= start.line, (
                f"{label}: down(up(caret)) landed above the start ({inverse.cursor!r})"
            )
