"""The keys card teaches the v0.5 keys at every reference size.

The 60x18 card has 13 body rows: one title and twelve double-column rows, so
twenty-four slots. The card combines the fallback spellings into the row of the
chord that owns the action (``ctrl-g`` names ``alt-r``, ``ctrl-z ctrl-y`` names
``alt-z``) and shortens labels rather than dropping a key. Every required token
is painted as written at 60, 80 and 120, every frame row is exactly the width,
and no label is truncated to nothing.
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

#: Every token the card must show, as written.
REQUIRED = (
    "ctrl-d",
    "ctrl-r",
    "ctrl-g",
    "ctrl-z",
    "ctrl-f",
    "ctrl-t",
    "ctrl-n",
    "ctrl-a",
    "alt-a",
    "ctrl-c",
    "ctrl-x",
    "ctrl-v",
    "ctrl-←/→",
    "ctrl-backspace",
    "ctrl-delete",
    "ctrl-↑/↓",
    "shift-arrow",
    "home/end",
    "pgup/pgdn",
    "ctrl-s",
    "ctrl-l",
    "ctrl-o",
    "ctrl-q",
    "ctrl-/",
    "esc",
    "alt-↑/↓",
    "enter",
    "tab",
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


def test_every_required_token_is_painted_at_every_size():
    for width, height in SIZES:
        text = card_text(width, height)
        for token in REQUIRED:
            assert token in text, (width, token)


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
