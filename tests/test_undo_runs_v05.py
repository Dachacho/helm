"""v0.5 P0.3 — undo by typed run, not by character.

The contract (`docs/v05/03-contracts.md` §1):

* ``run=False`` (the default) takes one snapshot per call: a paste, ``tab``,
  ``ctrl-d``, archive, reload, and every other structural edit.
* ``run=True`` merges with the previous ``run=True`` insert/delete only while
  the caret has not moved, nothing is selected, nothing has been undone or
  redone, and the characters on both sides of the seam are ASCII word
  characters ``[A-Za-z0-9_]``.
* Whitespace, punctuation, newlines, CJK, emoji and accented characters each
  start a new step; a combining mark, variation selector, skin tone or ZWJ
  extends the current step. The seam alone decides — no clock, no timer.
* Any movement, selection change, undo/redo or structural mutation closes the
  run.

The seam is the pair of characters the new edit would join: the character the
last run edit left on the left and the character this edit puts on the right
(for ``insert``), or the two characters deleted in sequence (for
``backspace``/``delete``). The matrix in ``SEAM`` below is the whole rule.
"""

from __future__ import annotations

import time

import pytest

from helm.notebuf import Buffer, Pos

FAMILY = "👨\u200d👩\u200d👦"


def type_run(buf: Buffer, text: str) -> None:
    """Type ``text`` the way the shell does: one ``run=True`` insert a key."""
    for char in text:
        buf.insert(char, run=True)


def snapshots(buf: Buffer) -> int:
    """How many undo steps the buffer holds (white box, like the budget test)."""
    return len(buf._undo)


# ---------------------------------------------------------------------------
# the seam matrix
# ---------------------------------------------------------------------------

#: (first typed character, second typed character, undo steps after both)
SEAM: tuple[tuple[str, str, int], ...] = (
    # two ASCII word characters join into one step
    ("a", "b", 1),
    ("a", "Z", 1),
    ("9", "0", 1),
    ("_", "a", 1),
    # whitespace and punctuation break the run
    ("a", " ", 2),
    ("a", ".", 2),
    ("a", "-", 2),
    (" ", "b", 2),
    (".", "b", 2),
    # CJK, emoji and accented letters are not word characters
    ("a", "你", 2),
    ("你", "好", 2),
    ("a", "é", 2),
    ("a", "🎉", 2),
    # extenders ride on the character before them
    ("a", "\u0301", 1),  # combining acute
    ("a", "\ufe0f", 1),  # variation selector
    ("a", "\U0001f3fb", 1),  # skin tone
    (" ", "\u0301", 1),  # even after a space: it still extends
    # a ZWJ extends, and the base it is waiting for joins too
    ("a", "\u200d", 1),
    ("\u200d", "b", 1),
    ("👨", "\u200d", 1),
    # a mark on the left is not a word character: the next base starts a step
    ("\u0301", "b", 2),
)


@pytest.mark.parametrize(("first", "second", "steps"), SEAM)
def test_the_seam_matrix(first: str, second: str, steps: int) -> None:
    buf = Buffer.from_lines([""], Pos(0, 0))
    type_run(buf, first)
    type_run(buf, second)
    assert buf.text() == first + second
    assert snapshots(buf) == steps
    # The merge is real, not a coincidence of counting: one undo per step.
    for _ in range(steps):
        buf.undo()
    assert buf.text() == ""
    assert buf.cursor == Pos(0, 0)


def test_a_multi_character_run_insert_joins_by_its_first_character() -> None:
    # The shell types one character at a time; a caller that passes a word with
    # run=True still follows the seam rule.
    buf = Buffer.from_lines([""], Pos(0, 0))
    type_run(buf, "a")
    buf.insert("bc", run=True)
    assert buf.text() == "abc"
    assert snapshots(buf) == 1


# ---------------------------------------------------------------------------
# the plan's acceptance
# ---------------------------------------------------------------------------


def test_typing_hello_is_one_undo_step() -> None:
    buf = Buffer.from_lines([""], Pos(0, 0))
    type_run(buf, "hello")
    assert buf.text() == "hello"
    assert buf.cursor == Pos(0, 5)
    assert snapshots(buf) == 1

    buf.undo()
    assert buf.lines == [""]
    assert buf.cursor == Pos(0, 0)
    buf.redo()
    assert buf.lines == ["hello"]
    assert buf.cursor == Pos(0, 5)


def test_hello_world_is_three_steps_with_exact_redo() -> None:
    buf = Buffer.from_lines([""], Pos(0, 0))
    type_run(buf, "hello world")
    assert snapshots(buf) == 3

    buf.undo()
    assert buf.lines == ["hello "]
    assert buf.cursor == Pos(0, 6)
    buf.undo()
    assert buf.lines == ["hello"]
    assert buf.cursor == Pos(0, 5)
    buf.undo()
    assert buf.lines == [""]
    assert buf.cursor == Pos(0, 0)
    buf.undo()  # nothing left
    assert buf.lines == [""]

    buf.redo()
    assert buf.lines == ["hello"]
    assert buf.cursor == Pos(0, 5)
    buf.redo()
    assert buf.lines == ["hello "]
    assert buf.cursor == Pos(0, 6)
    buf.redo()
    assert buf.lines == ["hello world"]
    assert buf.cursor == Pos(0, 11)
    buf.redo()  # nothing left
    assert buf.lines == ["hello world"]


def test_type_move_type_is_two_steps() -> None:
    buf = Buffer.from_lines([""], Pos(0, 0))
    type_run(buf, "ab")
    buf.left()
    type_run(buf, "cd")
    assert buf.lines == ["acdb"]
    assert snapshots(buf) == 2

    buf.undo()
    assert buf.lines == ["ab"]
    assert buf.cursor == Pos(0, 1)
    buf.undo()
    assert buf.lines == [""]
    assert buf.cursor == Pos(0, 0)


def test_a_backspace_run_deletes_the_word_in_one_step() -> None:
    buf = Buffer.from_lines(["hello"], Pos(0, 5))
    for _ in range(5):
        buf.backspace(run=True)
    assert buf.lines == [""]
    assert buf.cursor == Pos(0, 0)
    assert snapshots(buf) == 1

    buf.undo()
    assert buf.lines == ["hello"]
    assert buf.cursor == Pos(0, 5)


def test_a_backspace_run_stops_at_punctuation_and_whitespace() -> None:
    buf = Buffer.from_lines(["hi there"], Pos(0, 8))
    for _ in range(5):  # "there"
        buf.backspace(run=True)
    for _ in range(1):  # the space
        buf.backspace(run=True)
    for _ in range(2):  # "ih", one run
        buf.backspace(run=True)
    assert buf.lines == [""]
    assert snapshots(buf) == 3

    buf.undo()
    assert buf.lines == ["hi"]
    assert buf.cursor == Pos(0, 2)
    buf.undo()
    assert buf.lines == ["hi "]
    assert buf.cursor == Pos(0, 3)
    buf.undo()
    assert buf.lines == ["hi there"]
    assert buf.cursor == Pos(0, 8)


def test_a_forward_delete_run_deletes_the_word_in_one_step() -> None:
    buf = Buffer.from_lines(["hello"], Pos(0, 0))
    for _ in range(5):
        buf.delete(run=True)
    assert buf.lines == [""]
    assert buf.cursor == Pos(0, 0)
    assert snapshots(buf) == 1

    buf.undo()
    assert buf.lines == ["hello"]
    assert buf.cursor == Pos(0, 0)


def test_a_line_join_is_always_its_own_step() -> None:
    buf = Buffer.from_lines(["ab", "cd"], Pos(1, 0))
    buf.backspace(run=True)  # joins the lines
    assert buf.lines == ["abcd"]
    assert buf.cursor == Pos(0, 2)
    assert snapshots(buf) == 1
    buf.backspace(run=True)  # deletes "b" as a fresh step
    assert buf.lines == ["acd"]
    assert snapshots(buf) == 2

    forward = Buffer.from_lines(["ab", "cd"], Pos(0, 2))
    forward.delete(run=True)  # joins the lines
    assert forward.lines == ["abcd"]
    assert forward.cursor == Pos(0, 2)
    assert snapshots(forward) == 1
    forward.delete(run=True)  # deletes "c" as a fresh step
    assert forward.lines == ["abd"]
    assert snapshots(forward) == 2


# ---------------------------------------------------------------------------
# structural edits stay one step and close the run
# ---------------------------------------------------------------------------


def test_a_paste_is_one_step_and_closes_the_run() -> None:
    buf = Buffer.from_lines([""], Pos(0, 0))
    type_run(buf, "ab")
    buf.insert("cd\nef")  # a paste: run=False by default
    assert buf.lines == ["abcd", "ef"]
    assert snapshots(buf) == 2
    type_run(buf, "x")  # a new run: it does not join the paste's step
    assert snapshots(buf) == 3
    assert buf.lines == ["abcd", "efx"]


def test_a_tab_and_a_replace_line_stay_one_step_each() -> None:
    buf = Buffer.from_lines(["ship the par"], Pos(0, 12))
    buf.insert("  ")  # tab types two spaces, one action
    assert buf.lines == ["ship the par  "]
    assert snapshots(buf) == 1

    buf.replace_line(0, "- [ ] ship the par  ", 14)  # ctrl-d
    assert snapshots(buf) == 2
    type_run(buf, "x")  # replace_line closed the run
    assert snapshots(buf) == 3

    buf.undo()
    assert buf.lines == ["- [ ] ship the par  "]
    buf.undo()
    assert buf.lines == ["ship the par  "]
    buf.undo()
    assert buf.lines == ["ship the par"]


def test_insert_block_is_one_step_and_closes_the_run() -> None:
    buf = Buffer.from_lines(["", "## archive"], Pos(0, 0))
    buf.insert_block("one\ntwo")
    # The block lands under a fresh blank line above it, as one undo step.
    assert buf.lines == ["", "one", "two", "## archive"]
    assert buf.cursor == Pos(0, 0)
    assert snapshots(buf) == 1
    type_run(buf, "x")  # a fresh run, not a merge with the block
    assert snapshots(buf) == 2
    assert buf.lines == ["x", "one", "two", "## archive"]


def test_a_newline_closes_the_run() -> None:
    buf = Buffer.from_lines([""], Pos(0, 0))
    type_run(buf, "ab")
    buf.newline()
    type_run(buf, "cd")
    assert buf.lines == ["ab", "cd"]
    assert snapshots(buf) == 3

    buf.undo()
    assert buf.lines == ["ab", ""]
    buf.undo()
    assert buf.lines == ["ab"]
    buf.undo()
    assert buf.lines == [""]


@pytest.mark.parametrize("move", ["left", "right", "up", "down", "page", "goto", "home", "end"])
def test_every_movement_closes_the_run(move: str) -> None:
    buf = Buffer.from_lines(["ab", "cd"], Pos(1, 1))
    buf.insert("x", run=True)
    assert snapshots(buf) == 1

    if move == "page":
        buf.page(1, 80, 4)
    elif move == "goto":
        buf.goto(Pos(1, 2))
    elif move in ("home", "end"):
        getattr(buf, move)()
    else:
        getattr(buf, move)(80) if move in ("up", "down") else getattr(buf, move)()

    buf.insert("y", run=True)
    assert snapshots(buf) == 2


def test_a_selection_change_closes_the_run() -> None:
    buf = Buffer.from_lines(["ab"], Pos(0, 1))
    buf.insert("x", run=True)
    assert snapshots(buf) == 1

    buf.select_line()  # or select_all / clear_selection / goto(extend)
    assert buf.selection() is not None
    buf.insert("y", run=True)
    assert snapshots(buf) == 2


def test_undo_and_redo_close_the_run() -> None:
    buf = Buffer.from_lines([""], Pos(0, 0))
    type_run(buf, "ab")
    buf.undo()
    # Undo closed the run: this key is a step of its own, not a merge into the
    # step that was just undone.
    type_run(buf, "a")
    assert buf.text() == "a"
    assert snapshots(buf) == 1
    buf.undo()
    assert buf.lines == [""]

    buf.redo()  # "a", with the run closed behind it
    buf.insert("b", run=True)
    assert buf.text() == "ab"
    assert snapshots(buf) == 2
    buf.undo()
    assert buf.text() == "a"


def test_undo_after_a_run_restores_the_caret_and_the_anchor() -> None:
    buf = Buffer.from_lines(["one two"], Pos(0, 4))
    buf.goto(Pos(0, 7), extend=True)
    type_run(buf, "xy")
    assert buf.lines == ["one xy"]
    assert buf.selection() is None
    assert snapshots(buf) == 1

    buf.undo()
    assert buf.lines == ["one two"]
    assert buf.cursor == Pos(0, 7)
    assert buf.anchor == Pos(0, 4)


def test_a_run_over_a_selection_is_one_step_per_word() -> None:
    buf = Buffer.from_lines(["one two"], Pos(0, 4))
    buf.goto(Pos(0, 7), extend=True)
    type_run(buf, "xy z")
    # "xy" is one step, the space another, "z" another.
    assert buf.lines == ["one xy z"]
    assert snapshots(buf) == 3
    buf.undo()
    assert buf.lines == ["one xy "]
    buf.undo()
    assert buf.lines == ["one xy"]
    buf.undo()
    assert buf.lines == ["one two"]
    assert buf.selection() == (Pos(0, 4), Pos(0, 7))


def test_cjk_characters_each_start_a_step() -> None:
    buf = Buffer.from_lines([""], Pos(0, 0))
    type_run(buf, "你好")
    assert snapshots(buf) == 2
    buf.undo()
    assert buf.lines == ["你"]
    buf.undo()
    assert buf.lines == [""]


def test_an_emoji_typed_as_one_cluster_is_one_step() -> None:
    buf = Buffer.from_lines([""], Pos(0, 0))
    buf.insert(FAMILY, run=True)
    assert buf.lines == [FAMILY]
    assert snapshots(buf) == 1
    buf.undo()
    assert buf.lines == [""]


def test_fifty_thousand_lines_keep_the_run_inside_the_budget() -> None:
    lines = [f"- [ ] line {index} with a little prose" for index in range(50_000)]
    buf = Buffer.from_lines(lines, Pos(25_000, 6))
    started = time.perf_counter()
    for _ in range(200):
        buf.insert("x", run=True)
    elapsed = time.perf_counter() - started

    assert buf.lines[25_000].startswith("- [ ] " + "x" * 200)
    assert snapshots(buf) == 1
    assert snapshots(buf) <= buf._undo_limit()
    assert elapsed < 2.0

    buf.undo()
    assert buf.lines[25_000] == lines[25_000]
    assert buf.cursor == Pos(25_000, 6)


# ---------------------------------------------------------------------------
# a no-op is still a boundary
# ---------------------------------------------------------------------------

def typed_ab() -> Buffer:
    """A buffer with "ab" typed as one open run: one snapshot, caret at 2."""
    buffer = Buffer.from_lines([""], Pos(0, 0))
    type_run(buffer, "ab")
    assert buffer.lines == ["ab"]
    return buffer


#: Every one of these returns early on a no-op, and every one of them still
#: closes the run: the next typed character is a step of its own (contract §1).
NOOP_BOUNDARIES: tuple[tuple[str, object], ...] = (
    ("redo with an empty redo stack", lambda buf: buf.redo()),
    ("replace_line with the same text", lambda buf: buf.replace_line(0, "ab")),
    ("replace_all with the same lines", lambda buf: buf.replace_all(["ab"])),
    ("replace_line outside the document", lambda buf: buf.replace_line(9, "xy")),
    ("replace_line before the document", lambda buf: buf.replace_line(-1, "xy")),
    ("insert_block with nothing", lambda buf: buf.insert_block("")),
    ("page by zero", lambda buf: buf.page(0, 80, 10)),
    ("goto the same place", lambda buf: buf.goto(Pos(0, 2))),
)


@pytest.mark.parametrize(
    ("name", "call"), NOOP_BOUNDARIES, ids=[name for name, _ in NOOP_BOUNDARIES]
)
def test_a_noop_boundary_still_closes_the_run(name: str, call: object) -> None:
    buffer = typed_ab()
    call(buffer)  # type: ignore[operator]
    assert buffer.lines == ["ab"], f"{name}: the no-op changed the text"
    assert snapshots(buffer) == 1, f"{name}: the no-op took an undo snapshot"
    buffer.insert("c", run=True)
    assert snapshots(buffer) == 2, (
        f"{name}: typing after a no-op boundary merged into the previous undo "
        f"step (lines={buffer.lines!r})"
    )
    buffer.undo()
    assert buffer.lines == ["ab"], f"{name}: undo removed more than the typed 'c'"


def test_an_empty_undo_and_redo_are_boundaries_too() -> None:
    buffer = Buffer.from_lines(["ab"], Pos(0, 2))
    buffer.undo()  # nothing to undo
    buffer.insert("c", run=True)
    assert snapshots(buffer) == 1

    buffer.redo()  # nothing to redo
    buffer.insert("d", run=True)
    assert snapshots(buffer) == 2
    assert buffer.lines == ["abcd"]


def test_the_fuzzer_repro_keeps_two_steps() -> None:
    # insert a, insert b, redo (empty), insert c: two steps, undo -> "ab".
    buffer = Buffer.from_lines([""], Pos(0, 0))
    buffer.insert("a", run=True)
    buffer.insert("b", run=True)
    buffer.redo()
    buffer.insert("c", run=True)
    assert snapshots(buffer) == 2
    buffer.undo()
    assert buffer.lines == ["ab"]
    buffer.undo()
    assert buffer.lines == [""]


# ---------------------------------------------------------------------------
# the undo stack is bounded by memory, not by a count
#
# SPEC, "Undo by typed run": at most 1000 snapshots, at least 20, and
# 2,000,000 / lines in between — so a short note keeps a long history and a
# 50k-line note keeps a short one. These pin all three edges, counting
# snapshots instead of walking a 50k stack, so they stay fast.
# ---------------------------------------------------------------------------


def test_a_short_note_keeps_the_newest_thousand_snapshots() -> None:
    buf = Buffer.from_lines(["", ""], Pos(0, 0))
    assert buf._undo_limit() == 1000  # min(1000, 2_000_000 // 2)

    for index in range(1500):
        buf.replace_line(0, f"line {index}")
    assert snapshots(buf) == 1000

    # The 500 oldest steps are gone, not merely hidden: undoing every kept step
    # stops on the state before edit 500, and one more undo does nothing.
    for _ in range(1000):
        buf.undo()
    assert buf.lines[0] == "line 499"
    buf.undo()
    assert buf.lines[0] == "line 499"

    # Redo walks the same 1000 steps back to the newest state.
    for _ in range(1000):
        buf.redo()
    assert buf.lines[0] == "line 1499"
    buf.redo()
    assert buf.lines[0] == "line 1499"


def test_a_50000_line_note_keeps_forty_snapshots() -> None:
    lines = [f"line {index}" for index in range(50_000)]
    buf = Buffer.from_lines(lines, Pos(0, 0))
    assert buf._undo_limit() == 40  # 2_000_000 // 50_000

    for index in range(200):
        buf.replace_line(0, f"edit {index}")
    assert snapshots(buf) == 40

    # The newest snapshot is the real one: a single undo is all this test walks.
    buf.undo()
    assert buf.lines[0] == "edit 198"


def test_a_note_too_large_for_the_budget_keeps_the_minimum_twenty() -> None:
    # 2_000_000 / 100_001 is 19, so the floor of 20 holds.
    buf = Buffer.from_lines([""] * 100_001, Pos(0, 0))
    assert buf._undo_limit() == 20

    for index in range(25):
        buf.replace_line(0, f"line {index}")
    assert snapshots(buf) == 20

    for _ in range(20):
        buf.undo()
    assert buf.lines[0] == "line 4"
    buf.undo()  # the oldest five steps were trimmed
    assert buf.lines[0] == "line 4"
