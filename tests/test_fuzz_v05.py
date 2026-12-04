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
* ``pos_to_visual`` / ``visual_to_pos`` — exact at every grapheme-cluster and
  wrap boundary. Inside a grapheme several offsets share one visual cell (a ZWJ
  family has five code points and one glyph), so an interior offset may come
  back at **any offset of the same cluster**: the caret is a code-point
  position, the cell is not. Every visual cell of every row must map back to a
  cluster boundary, never into the middle of a glyph.
* Undo runs — random insert/backspace/delete/newline/movement/selection/
  replace/undo/redo sequences never raise, never lose a line, always clamp the
  caret and anchor, restore exactly the initial state when everything is
  undone, restore exactly the pre-undo state on redo, and never restore lines
  that were not observed; a typing run never merges across a movement,
  selection, structural call, or a no-op boundary.
* Word select — ``select_word`` selects exactly the word under the caret: the
  maximal ASCII letter/digit/underscore run or one non-ASCII letter, with the
  cluster tail folded in, never an empty range, and no selection on whitespace,
  punctuation, symbols or emoji.
* Word and paragraph motion, and logical home/end — ``word_left`` then
  ``word_right`` never lands inside a word, ``line_home`` toggles first
  non-blank → column 0 → first non-blank, ``line_end`` is the logical line end,
  both stay clamped, and paragraph motion is direction-preserving, clamped,
  column-zero, and inverse-bounded.

Both findings the previous round filed are fixed on main (``618b159`` cluster
safe ``_pos_in_span``, ``4300fec`` no-op run boundaries, ``3b6bde9`` logical
home/end); the fuzz now asserts them directly, with no ``xfail`` and no skip.

"""

from __future__ import annotations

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
WRAP_CASES = 90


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
RT_CASES = 40


def assert_caret_round_trip(text: str, width: int, seed: int, case: int) -> None:
    """Every code-point offset survives ``pos_to_visual`` -> ``visual_to_pos``.

    A cluster or wrap boundary round-trips exactly. Inside one grapheme several
    offsets share a visual cell (a ZWJ family has five code points and one
    2-cell glyph), so an interior offset may come back at **any offset of the
    same cluster** — the product's cluster-safe rule stops on a boundary, and
    the cell can never identify which interior offset was meant.
    """
    spans = wrap_line(text, width)
    bounds = cluster_bounds(text)
    bound_set = set(bounds)
    label_base = where(seed, case, width=width, text=text)
    for col in range(len(text) + 1):
        row, display = pos_to_visual([text], width, Pos(0, col))
        label = f"{label_base} col={col}"
        assert 0 <= row < len(spans), f"{label}: visual row {row} outside {len(spans)}"
        start, _end = spans[row]
        assert display == cell_len(text[start:col]), (
            f"{label}: display column {display} is not the cell width of "
            f"{text[start:col]!r}"
        )
        back = visual_to_pos([text], width, row, display)
        assert back.line == 0, f"{label}: mapped back onto another line {back}"
        assert 0 <= back.col <= len(text), f"{label}: mapped back out of range {back}"
        if col in bound_set:
            assert back.col == col, (
                f"{label}: a cluster/wrap boundary did not round-trip "
                f"({row}, {display}) -> {back.col}"
            )
            continue
        left = max(bound for bound in bounds if bound < col)
        right = min(bound for bound in bounds if bound > col)
        assert left <= back.col <= right, (
            f"{label}: mapped back to {back.col}, outside the grapheme "
            f"{left}..{right} the caret was in"
        )


@pytest.mark.parametrize("seed", RT_SEEDS)
def test_caret_round_trip_across_zwj_clusters(seed: int) -> None:
    """The full round-trip, with flags and ZWJ families in play."""
    rng = random.Random(seed)
    for case in range(RT_CASES):
        text = "".join(rng.choice(ATOMS) for _ in range(rng.randint(0, 7)))
        width = rng.randint(0, 20)
        assert_caret_round_trip(text, width, seed, case)


#: Every visual cell of these rows must resolve to a cluster boundary, at every
#: width; a mouse click or an up/down must never land inside a glyph.
CELL_TEXTS: tuple[str, ...] = (
    FLAG,
    FLAG * 3,
    FAMILY,
    FAMILY * 2,
    "a" + FAMILY + "b",
    FAMILY + "2026-12-05",
    WAVE_TONE + "x",
    COMBINING + "abc",
    "🏳️\u200d🌈",
    "你好世界",
    "a b c " * 4,
)


def test_every_visual_cell_of_a_known_line_is_a_cluster_boundary() -> None:
    """Every visual cell of every row, for every known line and several widths."""
    for text in CELL_TEXTS:
        bounds = set(cluster_bounds(text))
        for width in (1, 2, 3, 4, 5, 6, 8, 10, 13, 20):
            for row, start, end in visual_rows([text], width):
                for display in range(cell_len(text[start:end]) + 1):
                    back = visual_to_pos([text], width, row, display)
                    assert back.col in bounds, (
                        f"width={width} text={text!r} row={row} display={display} "
                        f"{text[start:end]!r}: visual_to_pos landed inside the "
                        f"grapheme at {back!r} (cluster boundaries are "
                        f"{sorted(bounds)})"
                    )


@pytest.mark.parametrize("seed", RT_SEEDS)
def test_visual_to_pos_never_lands_inside_a_grapheme(seed: int) -> None:
    """Every visual cell of every generated row, not a sample."""
    rng = random.Random(seed)
    for case in range(RT_CASES):
        text = "".join(rng.choice(ATOMS) for _ in range(rng.randint(1, 6)))
        width = rng.randint(1, 20)
        bounds = set(cluster_bounds(text))
        for row, start, end in visual_rows([text], width):
            for display in range(cell_len(text[start:end]) + 1):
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
UNDO_CASES = 24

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


def run_sequence(
    lines: list[str], cursor: Pos, actions: list[Action], seed: int, case: int
) -> None:
    """Replay one sequence and assert every undo/redo invariant it must hold."""
    buf = Buffer.from_lines(lines, cursor)
    initial = state(buf)
    seen: set[tuple[str, ...]] = {initial[0]}
    for index, action in enumerate(actions):
        before = state(buf)
        if not apply_action(buf, action):
            continue
        trail = actions[: index + 1]
        check_buffer(buf, seed, case, trail)
        after = state(buf)
        if action.kind in MOTIONS:
            assert after[0] == before[0], (
                f"seed={seed} case={case} trail={fmt(trail)}: the movement "
                f"{action.kind} changed the note text ({before[0]!r} -> {after[0]!r})"
            )
        if action.kind in ("undo", "redo"):
            assert after[0] in seen, (
                f"seed={seed} case={case} trail={fmt(trail)}: {action.kind} restored "
                f"lines that were never observed: {after[0]!r}"
            )
        seen.add(after[0])
        if action.kind == "undo" and after != before:
            clone = copy.deepcopy(buf)
            clone.redo()
            assert state(clone) == before, (
                f"seed={seed} case={case} trail={fmt(trail)}: redo after undo did "
                f"not restore {before!r}, got {state(clone)!r}"
            )
    while buf._undo:
        buf.undo()
    assert state(buf) == initial, (
        f"seed={seed} case={case} initial={initial!r} actions={fmt(actions)}: "
        f"undoing everything left {state(buf)!r}"
    )


def sequence_fails(
    lines: list[str], cursor: Pos, actions: list[Action], seed: int, case: int
) -> bool:
    try:
        run_sequence(lines, cursor, actions, seed, case)
    except AssertionError:
        return True
    return False


def shrink(
    lines: list[str], cursor: Pos, actions: list[Action], seed: int, case: int
) -> list[Action]:
    """Greedily remove actions while the same failure still reproduces."""
    best = list(actions)
    progress = True
    while progress:
        progress = False
        for index in range(1, len(best)):
            candidate = best[:index] + best[index + 1 :]
            if sequence_fails(lines, cursor, candidate, seed, case):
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
            run_sequence(lines, cursor, actions, seed, case)
        except AssertionError as exc:
            minimal = shrink(lines, cursor, actions, seed, case)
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


def test_a_run_never_merges_across_a_boundary() -> None:
    """Every key from the contract's boundary list starts a fresh undo step."""
    for name, call in BOUNDARIES:
        buf = typed_ab()
        call(buf)  # type: ignore[operator]
        after_boundary = len(buf._undo)
        buf.insert("c", run=True)
        assert len(buf._undo) == after_boundary + 1, (
            f"{name}: typing after the boundary merged into the previous undo step "
            f"({len(buf._undo)} snapshots, expected {after_boundary + 1}); "
            f"lines={buf.lines!r}"
        )


#: No-op boundaries the contract still calls boundaries: the fixes on main
#: (``4300fec``) close the run before every early return.
NOOP_BOUNDARIES: tuple[tuple[str, object], ...] = (
    ("redo with an empty redo stack", lambda buf: buf.redo()),
    ("replace_line with the same text", lambda buf: buf.replace_line(0, "ab")),
    ("replace_all with the same lines", lambda buf: buf.replace_all(["ab"])),
    ("replace_line outside the document", lambda buf: buf.replace_line(9, "xy")),
)


def test_a_noop_boundary_still_closes_the_run() -> None:
    """A no-op redo/replace is still a boundary, not a merge point."""
    for name, call in NOOP_BOUNDARIES:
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
MOTION_CASES = 100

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


# ---------------------------------------------------------------------------
# select_word: exactly the word under the caret
# ---------------------------------------------------------------------------

WORD_ATOMS: tuple[str, ...] = MOTION_ATOMS + (
    "abc",
    "a\u0301",
    "x\u200d👩",
    "2026-12-05",
    "café",
)


def is_own_word(ch: str) -> bool:
    """A non-ASCII letter or digit: one word on its own (contract §1)."""
    return not ch.isascii() and unicodedata.category(ch)[0] in ("L", "N")


def is_word_start(ch: str) -> bool:
    return is_word_char(ch) or is_own_word(ch)


def word_span_at(text: str, index: int) -> tuple[int, int]:
    """The word containing ``index``, with its cluster tail folded in."""
    if is_word_char(text[index]):
        start = index
        while start > 0 and is_word_char(text[start - 1]):
            start -= 1
        end = index + 1
        while end < len(text) and is_word_char(text[end]):
            end += 1
        return start, _cluster_end(text, end - 1)
    return index, _cluster_end(text, index)


def expected_word_span(text: str, col: int) -> tuple[int, int] | None:
    """The word ``select_word`` must select for a caret at ``col``, or None.

    A caret at a word's end belongs to that word; otherwise the word starting
    at the caret is taken. A cluster tail immediately before the caret is
    stepped over to its base first, so a word never ends inside a glyph.
    """
    if col > 0:
        index = col - 1
        while index > 0 and is_extender(text[index]):
            index -= 1
        if is_word_start(text[index]):
            return word_span_at(text, index)
    if col < len(text) and is_word_start(text[col]):
        return word_span_at(text, col)
    return None


def assert_select_word(buf: Buffer, line: int, col: int, label: str) -> None:
    """Assert one ``select_word`` result against the documented word rule."""
    text = buf.lines[line]
    col = max(0, min(col, len(text)))
    expected = expected_word_span(text, col)
    buf.select_word(Pos(line, col))
    selected = buf.selection()
    if expected is None:
        assert selected is None and buf.anchor is None, (
            f"{label}: no word at {Pos(line, col)!r} ({text!r}), but select_word "
            f"left {selected!r}"
        )
        return
    start, end = expected
    assert start < end, f"{label}: the expected word at {col} is empty ({text!r})"
    assert selected == (Pos(line, start), Pos(line, end)), (
        f"{label}: select_word at {col} selected {selected!r}, expected "
        f"{(Pos(line, start), Pos(line, end))!r} ({text!r})"
    )
    assert buf.anchor == Pos(line, start) and buf.cursor == Pos(line, end), (
        f"{label}: caret/anchor are not the word's ends "
        f"(anchor={buf.anchor!r}, caret={buf.cursor!r})"
    )
    assert buf.selected_text() == text[start:end], (
        f"{label}: the selected text is not the word {text[start:end]!r}"
    )
    assert is_word_start(text[start]), (
        f"{label}: the selection starts on a non-word {text[start]!r} ({text!r})"
    )
    bounds = set(cluster_bounds(text))
    assert start in bounds and end in bounds, (
        f"{label}: the selection {start}..{end} splits a grapheme in {text!r}"
    )


SELECT_CASES: tuple[tuple[str, int, tuple[int, int] | None], ...] = (
    ("the quick brown", 4, (4, 9)),  # inside a word
    ("the quick brown", 9, (4, 9)),  # at its end: that word, not the next
    ("the quick brown", 10, (10, 15)),  # at a word's start
    ("the quick brown", 3, (0, 3)),  # on the space: the word before it
    ("the quick brown", 15, (10, 15)),  # at the end of the line
    ("#tag 2026-12-05", 1, (1, 4)),  # punctuation splits; "#" is not a word
    ("#tag 2026-12-05", 6, (5, 9)),  # "2026" before the dash
    ("你好世界", 2, (1, 2)),  # caret after "好": that character, not the next
    ("café", 4, (3, 4)),  # a non-ASCII letter is its own word
    ("a\u0301bc", 2, (0, 2)),  # the combining mark rides on "a"
    ("  x", 3, (2, 3)),
    ("abc🎉", 3, (0, 3)),  # an emoji is not a word
    ("abc🎉", 4, None),
    (FAMILY, 5, None),
    ("   ", 1, None),
    ("", 0, None),
)


def test_select_word_known_words() -> None:
    """The table is the whole word rule: splits, ends, CJK, tails and misses."""
    for text, col, expected in SELECT_CASES:
        buf = Buffer.from_lines([text], Pos(0, 0))
        buf.select_word(Pos(0, col))
        assert buf.selection() == (
            None if expected is None else (Pos(0, expected[0]), Pos(0, expected[1]))
        ), f"text={text!r} col={col}: got {buf.selection()!r}, expected {expected!r}"


@pytest.mark.parametrize("seed", MOTION_SEEDS)
def test_select_word_selects_the_word_under_the_caret(seed: int) -> None:
    """Random text and positions: exactly the word, never an empty range."""
    rng = random.Random(seed)
    for case in range(MOTION_CASES):
        lines = [
            "".join(rng.choice(WORD_ATOMS) for _ in range(rng.randint(0, 8)))
            for _ in range(rng.randint(1, 3))
        ]
        start = gen_cursor(rng, lines)
        buf = Buffer.from_lines(lines, start)
        caret = buf.cursor
        label = f"seed={seed} case={case} lines={lines!r} caret={caret!r}"
        assert_select_word(buf, caret.line, caret.col, label)
        # The explicit position argument must select the same word a caret
        # there would, on whatever line it names, without moving to the caret.
        line = rng.randint(0, len(lines) - 1)
        col = rng.randint(0, len(lines[line]) + 1)
        assert_select_word(buf, line, col, f"{label} pos={Pos(line, col)!r}")


def first_non_blank(line: str) -> int:
    """The first character that is not a space; the line end for all spaces."""
    return len(line) - len(line.lstrip(" "))


@pytest.mark.parametrize("seed", MOTION_SEEDS)
def test_line_home_and_line_end_toggle_and_clamp(seed: int) -> None:
    """``line_home`` toggles first-non-blank/0, ``line_end`` is the line end."""
    rng = random.Random(seed)
    for case in range(MOTION_CASES):
        lines = gen_motion_doc(rng)
        cursor = gen_cursor(rng, lines)
        label = f"seed={seed} case={case} lines={lines!r} cursor={cursor!r}"

        home = Buffer.from_lines(lines, cursor)
        line = home.lines[home.cursor.line]
        first = first_non_blank(line)
        home.line_home()
        assert home.cursor.line == cursor.line, f"{label}: line_home changed the line"
        assert home.cursor.col == first, (
            f"{label}: line_home did not land on the first non-blank "
            f"({home.cursor!r}, expected {first})"
        )
        home.line_home()
        assert home.cursor.col == 0, (
            f"{label}: a second line_home did not reach column 0 ({home.cursor!r})"
        )
        home.line_home()
        assert home.cursor.col == first, (
            f"{label}: line_home did not toggle back to the first non-blank "
            f"({home.cursor!r}, expected {first})"
        )

        end = Buffer.from_lines(lines, cursor)
        line = end.lines[end.cursor.line]
        end.line_end()
        assert end.cursor.line == cursor.line, f"{label}: line_end changed the line"
        assert end.cursor.col == len(line), (
            f"{label}: line_end did not reach the logical line end "
            f"({end.cursor!r}, expected {len(line)})"
        )
        end.line_end()
        assert end.cursor.col == len(line), f"{label}: line_end is not idempotent"
        end.line_home()
        assert end.cursor.col == first_non_blank(line), (
            f"{label}: line_home from the line end did not reach the first non-blank"
        )
        assert 0 <= end.cursor.col <= len(line), f"{label}: line_home left the line"

        # The logical methods ignore wrapping; the width-taking row methods
        # follow the row the caret is on. The width is what makes them differ.
        width = rng.randint(1, 12)
        line = lines[cursor.line]
        spans = wrap_line(line, width)
        logical = Buffer.from_lines(lines, cursor)
        logical.line_end()
        assert logical.cursor.col == len(line), (
            f"{label} width={width}: line_end followed the wrapped row, not the line"
        )
        logical.goto(cursor)
        logical.line_home()
        assert logical.cursor.col == first_non_blank(line), (
            f"{label} width={width}: line_home followed the wrapped row, not the line"
        )

        visual = Buffer.from_lines(lines, cursor)
        row_index = max(
            index for index, (start, _) in enumerate(spans) if start <= visual.cursor.col
        )
        visual.end(width=width)
        assert visual.cursor.col == spans[row_index][1], (
            f"{label} width={width}: end(width) did not stop at the caret row's end "
            f"({visual.cursor!r}, expected {spans[row_index][1]})"
        )
        visual.goto(cursor)
        visual.home(width=width)
        assert visual.cursor.col == spans[row_index][0], (
            f"{label} width={width}: home(width) did not stop at the caret row's "
            f"start ({visual.cursor!r}, expected {spans[row_index][0]})"
        )

        # The v0.4 row home is still idempotent and lands on a wrap boundary.
        row = Buffer.from_lines(lines, cursor)
        row.home(width=width)
        start = row.cursor
        assert start.col in {s for s, _ in wrap_line(lines[start.line], width)}, (
            f"{label} width={width}: row home landed outside a wrap boundary "
            f"({start!r})"
        )
        row.home(width=width)
        assert row.cursor == start, (
            f"{label} width={width}: row home is not idempotent "
            f"({start!r} then {row.cursor!r})"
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
