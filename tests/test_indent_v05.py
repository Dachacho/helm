"""v0.5 P1.5 — `enter` continues the indent, as one undo step.

The contract (`docs/v05/03-contracts.md` §1):

    newline(self, indent: bool = False)

``indent=False`` (the default, and every existing caller) is the plain split:
the caret starts the new line in column 0. ``indent=True`` copies the split
line's **leading spaces** onto the new line and puts the caret after them. Only
spaces are copied — a tab is two spaces by the time the buffer sees it, and no
text is ever invented. The split and the indent are one undo step.

A blank line copies nothing (that is the capture line: a new thought starts in
column 0), and a line with no leading spaces copies nothing.
"""

from __future__ import annotations

from helm.notebuf import Buffer, Pos


def buf(line: str, col: int) -> Buffer:
    return Buffer.from_lines([line], Pos(0, col))


def test_enter_on_an_indented_line_continues_the_indent() -> None:
    buffer = buf("    item one", 12)
    buffer.newline(indent=True)
    assert buffer.lines == ["    item one", "    "]
    assert buffer.cursor == Pos(1, 4)


def test_enter_after_the_indent_copies_it_exactly_once() -> None:
    buffer = buf("    abc", 6)  # between "b" and "c"
    buffer.newline(indent=True)
    assert buffer.lines == ["    ab", "    c"]
    assert buffer.cursor == Pos(1, 4)


def test_enter_just_after_the_indent_puts_the_caret_at_the_indent() -> None:
    buffer = buf("  task", 2)
    buffer.newline(indent=True)
    assert buffer.lines == ["  ", "  task"]
    assert buffer.cursor == Pos(1, 2)


def test_enter_before_the_indent_still_starts_with_it() -> None:
    # Splitting at the very start of an indented line keeps every character and
    # the new line still begins with the line's leading spaces (the same rule as
    # an editor's newline-and-indent: the indent is copied, not merged).
    buffer = buf("    abc", 0)
    buffer.newline(indent=True)
    assert buffer.lines == ["", "        abc"]
    assert buffer.cursor == Pos(1, 4)


def test_enter_inside_the_indent_still_starts_with_it() -> None:
    buffer = buf("    abc", 2)
    buffer.newline(indent=True)
    assert buffer.lines == ["  ", "      abc"]
    assert buffer.cursor == Pos(1, 4)


def test_a_blank_line_copies_nothing() -> None:
    # The capture line: a new thought starts in column 0, not under the last
    # task's indent.
    buffer = Buffer.from_lines(["  parent", ""], Pos(1, 0))
    buffer.newline(indent=True)
    assert buffer.lines == ["  parent", "", ""]
    assert buffer.cursor == Pos(2, 0)


def test_a_line_without_an_indent_copies_nothing() -> None:
    buffer = buf("prose without an indent", 10)
    buffer.newline(indent=True)
    assert buffer.lines == ["prose with", "out an indent"]
    assert buffer.cursor == Pos(1, 0)


def test_only_spaces_are_copied_never_a_tab() -> None:
    # Tabs can only reach a line through a directly built buffer; the buffer
    # still refuses to treat one as an indent.
    buffer = Buffer.from_lines(["\tindented by a tab"], Pos(0, 5))
    buffer.newline(indent=True)
    assert buffer.lines == ["\tinde", "nted by a tab"]
    assert buffer.cursor == Pos(1, 0)


def test_the_split_and_the_indent_are_one_undo_step() -> None:
    buffer = buf("    item one", 12)
    buffer.newline(indent=True)
    assert len(buffer._undo) == 1

    buffer.undo()
    assert buffer.lines == ["    item one"]
    assert buffer.cursor == Pos(0, 12)
    assert buffer._undo == []

    buffer.redo()
    assert buffer.lines == ["    item one", "    "]
    assert buffer.cursor == Pos(1, 4)


def test_a_second_enter_continues_the_same_indent() -> None:
    buffer = buf("  - [ ] a task", 14)
    buffer.newline(indent=True)
    buffer.insert("- [ ] another", run=True)
    buffer.newline(indent=True)
    assert buffer.lines == ["  - [ ] a task", "  - [ ] another", "  "]
    assert buffer.cursor == Pos(2, 2)


def test_the_default_is_unchanged() -> None:
    # Every existing caller passes no keyword: the caret starts at column 0 and
    # nothing is copied.
    buffer = buf("    indented", 12)
    buffer.newline()
    assert buffer.lines == ["    indented", ""]
    assert buffer.cursor == Pos(1, 0)

    plain = buf("    abc", 4)
    plain.newline()
    assert plain.lines == ["    ", "abc"]
    assert plain.cursor == Pos(1, 0)


def test_enter_with_a_selection_replaces_it_and_indents_in_one_step() -> None:
    buffer = buf("    abcdef", 5)
    buffer.goto(Pos(0, 7), extend=True)  # selects "bc"
    buffer.newline(indent=True)
    # The selection goes ("    adef"), then the split at column 5 copies the
    # four spaces onto the new line.
    assert buffer.lines == ["    a", "    def"]
    assert buffer.cursor == Pos(1, 4)
    assert len(buffer._undo) == 1

    buffer.undo()
    assert buffer.lines == ["    abcdef"]
    assert buffer.selection() == (Pos(0, 5), Pos(0, 7))


def test_enter_closes_the_typing_run() -> None:
    buffer = buf("", 0)
    buffer.insert("ab", run=True)
    buffer.newline(indent=True)
    buffer.insert("c", run=True)
    assert buffer.lines == ["ab", "c"]
    assert len(buffer._undo) == 3
