"""The keys card teaches every action at every reference size.

The 60x18 card has 13 body rows: one title and twelve double-column rows, so
twenty-four slots. The card combines the fallback spellings into the row of the
chord that owns the action (``ctrl-g`` names ``alt-r``, ``ctrl-z ctrl-y`` names
``alt-z``) and shortens labels rather than dropping a key. This file derives
what the card must teach from an explicit action list -- one entry per action
the shell wires, grouped the way the card groups them -- so a row that
disappears, a token that stops being printed, or a row that teaches something
outside the list fails here rather than in a manual pass.
"""

from __future__ import annotations

from datetime import datetime

from rich.cells import cell_len

from helm.notebuf import Pos
from helm.noterail import Rail
from helm.noteui import (
    _KEYS_CARD,
    CARD_TWO_COLUMN_MIN,
    GUTTER,
    KEY_COLUMN_COMPACT,
    KEY_COLUMN_TWO,
    PAD,
    PANEL_MIN_WIDTH,
    PANEL_WIDTH,
    render_frame,
)

NOW = datetime(2026, 12, 3, 9, 41)
SIZES = ((60, 18), (80, 24), (120, 40))

#: Every action the shell wires, grouped the way the card groups it. Each tuple
#: is one action and its tokens are the spellings the card must print for it.
#: The shifted extend keys (``shift-home``/``shift-end``, ``ctrl-shift-*``) have
#: no row of their own: ``shift-arrow`` is the one row that covers them.
ACTIONS: tuple[tuple[str, ...], ...] = (
    ("ctrl-d",),  # done, and again to reopen
    ("ctrl-r",),  # rescue: move the line to today
    ("ctrl-g",),  # archive (alt-r is named in the label)
    ("ctrl-z", "ctrl-y"),  # undo / redo (alt-z is named in the label)
    ("ctrl-f",),  # find in the note
    ("ctrl-t",),  # today's capture line
    ("ctrl-n",),  # next rail row
    ("ctrl-a", "alt-a"),  # select the whole note / the logical line
    ("ctrl-c", "ctrl-x", "ctrl-v"),  # copy / cut / paste
    ("ctrl-←/→",),  # word motion
    ("ctrl-backspace", "ctrl-delete"),  # delete the word left / right
    ("ctrl-↑/↓",),  # paragraph motion
    ("shift-arrow",),  # extend the selection (and the shifted variants)
    # Line ends, and the same action over the whole note: `ctrl-home/end` is a
    # standard key with no row of its own (SPEC), so `home/end` carries it.
    ("home/end",),
    ("pgup/pgdn",),  # one screen
    ("alt-↑/↓",),  # six lines
    ("enter", "tab"),  # new line / two spaces
    ("↑ ↓ ← →",),  # move
    ("ctrl-s", "ctrl-l", "ctrl-o"),  # save / reload / overwrite
    ("ctrl-q",),  # quit
    ("ctrl-/", "esc"),  # the card / close
)


def card(width: int, height: int):
    return render_frame([""], Pos(0, 0), None, Rail(()), NOW, width, height, card=True)


def card_text(width: int, height: int) -> str:
    return "\n".join(row.plain for row in card(width, height).lines)


def card_width(width: int) -> int:
    """The card's own width, mirroring the renderer's budget."""
    content = width - 2 * PAD
    if width >= PANEL_MIN_WIDTH:
        content -= PANEL_WIDTH + 1 + 2
    return content


def columns(width: int) -> tuple[int, int, int]:
    """``(key column, first entry start, second entry start)`` in the card body."""
    card_cells = card_width(width)
    column = (card_cells - GUTTER) // 2
    return (
        KEY_COLUMN_COMPACT if width < CARD_TWO_COLUMN_MIN else KEY_COLUMN_TWO,
        0,
        column + GUTTER,
    )


def entry_rows(width: int, height: int) -> list[str]:
    """The card's twelve entry rows, padding and rail cut away."""
    rows = [row.plain.split("│")[0][PAD:] for row in card(width, height).lines]
    start = next(index for index, row in enumerate(rows) if row.startswith("KEYS")) + 1
    return rows[start : start + 12]


def entry_texts(width: int) -> list[str]:
    """Each row as ``key label``, with the label the card shows at ``width``."""
    compact = width < CARD_TWO_COLUMN_MIN
    return [f"{key} {short if compact else label}" for key, label, short in _KEYS_CARD]


# ---------------------------------------------------------------------------
# every action is taught
# ---------------------------------------------------------------------------


def test_every_action_has_a_card_row_at_every_size():
    """Each action's spellings are painted, and one of them is a key."""
    for width, height in SIZES:
        painted = card_text(width, height)
        keys = [key for key, _, _ in _KEYS_CARD]
        for action in ACTIONS:
            for token in action:
                assert token in painted, (width, action, token)
            assert any(any(token in key for key in keys) for token in action), (
                width,
                action,
            )


def test_the_card_teaches_nothing_outside_the_action_list():
    """A row for an action nobody listed is a row that drifted in."""
    known = {token for action in ACTIONS for token in action}
    for key, _, _ in _KEYS_CARD:
        assert key in known or all(part in known for part in key.split()), key


def test_standard_keys_have_no_row_of_their_own():
    """SPEC: `backspace`, `delete`, `ctrl-home` and `ctrl-end` are standard keys.

    They are taught by the keyboard, not the card; the word deletes
    (`ctrl-backspace`, `ctrl-delete`) do have rows because they are helm's own
    chords.
    """
    keys = {key for key, _, _ in _KEYS_CARD}
    for standard in ("backspace", "delete", "ctrl-home", "ctrl-end", "ctrl-home/end"):
        assert standard not in keys, standard
    assert "ctrl-backspace" in keys and "ctrl-delete" in keys


def test_shift_arrow_is_the_only_row_that_covers_the_shifted_variants():
    """The shifted extend keys have no row; shift-arrow is the one row for them."""
    assert [action for action in ACTIONS if action == ("shift-arrow",)]
    text = " ".join(f"{key} {label} {short}" for key, label, short in _KEYS_CARD)
    for shifted in ("shift-home", "shift-end", "ctrl-shift"):
        assert shifted not in text, shifted
    extenders = [
        entry
        for entry in _KEYS_CARD
        if any("extend" in cell for cell in entry)
    ]
    assert extenders == [("shift-arrow", "extend selection", "extend")]


def test_the_card_has_one_row_for_each_key_group():
    """Twenty-four entries, both columns full, nothing pushed off the card."""
    assert len(_KEYS_CARD) == 24
    for width, height in SIZES:
        rows = entry_rows(width, height)
        assert len(rows) == 12, (width, rows)
        text = " ".join(rows)
        for key, label, short in _KEYS_CARD:
            assert key in text, (width, key)
            assert (short if width < CARD_TWO_COLUMN_MIN else label) in text, (width, label)


# ---------------------------------------------------------------------------
# it fits, exactly
# ---------------------------------------------------------------------------


def test_every_frame_row_is_exactly_the_width_and_nothing_is_truncated():
    for width, height in SIZES:
        result = card(width, height)
        assert len(result.lines) == height
        for index, row in enumerate(result.lines):
            assert cell_len(row.plain) == width, (width, index, cell_len(row.plain))
            assert "…" not in row.plain, (width, index, row.plain)
        assert result.rows == ()


def test_the_label_column_is_the_same_cell_in_every_row():
    for width, height in SIZES:
        key_column, first, second = columns(width)
        rows = entry_rows(width, height)
        compact = width < CARD_TWO_COLUMN_MIN
        for index, (key, label, short) in enumerate(_KEYS_CARD):
            row = rows[index % 12]
            start = first if index < 12 else second
            text = short if compact else label
            assert row[start : start + len(key)] == key, (width, index, row, key)
            # `_card_entry` puts the label one cell past the key when the key
            # fills the column, otherwise exactly at the key column.
            label_at = start + max(key_column, len(key) + 1)
            assert row[label_at : label_at + len(text)] == text, (
                width,
                index,
                row,
                text,
            )


def test_every_entry_is_visible_in_the_compact_card():
    """At 60 the card is two columns of twelve: twenty-four slots, all used."""
    rows = entry_rows(60, 18)
    assert len(rows) == 12
    for row in rows:
        assert row[:KEY_COLUMN_COMPACT].strip(), row
        assert row[KEY_COLUMN_COMPACT:].strip(), row


def test_the_card_still_replaces_the_note_body_at_every_size():
    for width, height in SIZES:
        text = card_text(width, height)
        assert "KEYS" in text
        assert "any key closes" in text
        assert "type here" not in text
        assert "apply to one job" not in text
