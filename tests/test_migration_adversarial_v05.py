"""Adversarial preservation of the note across the v0.5 migration.

``tests/test_migration_v05.py`` proves the migration works on the one reference
note. This file tries to lose a line: random newest-first notes, duplicate and
mistyped markers, an archive in the wrong place, a preamble, no blank
separators, CJK/emoji/trailing spaces/U+2028, a note with no final newline, a
chmod-000 note, and a file that changes between load and the migration write.
The oracle is never the product's own output: the expected non-blank order is
computed from the shape the generator built.

What is invariant, at every layer:

* every NON-BLANK line survives exactly once, byte for byte
  (``Counter(nonblank(before)) == Counter(nonblank(after))``);
* the archive slice (``## archive`` through the end) is byte-identical: in the
  shipped shape it stays last, and a pathological archive above the markers
  keeps every byte while a new today block is inserted above it;
* ``needs_reorder`` is idempotent: its own output is never reordered again;
* ``ensure_capture`` is idempotent and returns a blank line that is the last
  line of today's block;
* a note that should not be reordered comes back ``==`` the input list;
* one explicit write on open, and a second open writes nothing.

Observed blank-line policy (only blank lines are ever changed, never a
non-blank one):

* a block's leading and trailing blank lines are dropped;
* exactly one blank line separates adjacent day blocks, whether the input had
  two or none;
* a non-blank preamble is kept in order, with its trailing blanks collapsed to
  one and one blank after it; a blank-only preamble disappears;
* reorder does not put a blank between the last block and ``## archive``;
  ``ensure_capture`` then adds exactly one capture blank directly above the
  archive (and never a second on the next open);
* when today's marker already exists, its block's trailing blank lines are not
  collapsed: the capture is the last of them, and no blank is added.

Seeded: the random generators take a fixed seed. The app and the CLI read the
product's own clock, so their fixtures are built from ``datetime.now()`` the
way the product is; nothing here sleeps on wall time for a timing assertion.
"""

from __future__ import annotations

import asyncio
import os
import random
import subprocess
import sys
from collections import Counter
from collections.abc import Callable, Sequence
from datetime import date, datetime, timedelta
from itertools import pairwise
from pathlib import Path

import pytest

from helm.note import (
    Note,
    NoteChangedOnDisk,
    ensure_capture,
    needs_reorder,
    parse_marker,
    reorder_lines,
    today_marker,
    unarchive_lines,
)
from helm.noteapp import REORDER_FAILED, NoteApp

pytestmark = pytest.mark.anyio

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"

#: A fixed clock for everything pure: the migration and capture are deterministic.
NOW = datetime(2026, 12, 3, 9, 41)
TODAY = NOW.date()
MARK = today_marker(NOW)

SEED = 20261203
SEEDS = 32

#: Content the parser must not mistake for a day marker. ``test_the_corpus...``
#: proves it, so a generator can never accidentally build a block boundary.
CORPUS = (
    "- [ ] apply to one job",
    "- [x] ship the parser fix",
    "- a plain bullet, not yet a task",
    "read the attention paper, take notes",
    "中文笔记 with CJK and a trailing space ",
    "emoji 🧪🚀 line",
    "   ",
    "## not a day marker",
    "## xyz 02 dec",
    "## thu 32 dec",
    "#health #errand",
    "dentist 14:00",
    "line with U+2028 inside\u2028still one line",
)

#: Marker-shaped lines that are markers, and lines that only look like markers.
MARKERS = (
    MARK,
    "## wed 02 dec",
    "## tue 01 dec",
    "## mon 30 nov",
    "## tue 24 nov",
    "## sun 08 nov",
    "## xyz 02 dec",  # no such weekday: content
    "## wed 02 wob",  # no such month: content
    "## thu 32 dec",  # no such day: content
    "## thu 3 dec",  # a real marker with an unpadded day
)


def nonblank(lines: Sequence[str]) -> list[str]:
    return [line for line in lines if line.strip()]


def marker_for(day: date) -> str:
    return today_marker(datetime(day.year, day.month, day.day, 12, 0))


def is_archive(text: str) -> bool:
    return text.strip().lower() == "## archive"


def is_marker(text: str, today: date = TODAY) -> bool:
    return parse_marker(text, today) is not None


def today_marker_above_archive(lines: Sequence[str]) -> int | None:
    """The first today marker above ``## archive``; the archive is a hard boundary."""
    for index, text in enumerate(lines):
        if is_archive(text):
            return None
        if is_marker(text) and parse_marker(text, TODAY) == TODAY:
            return index
    return None


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


#: ``list[str]`` for a note's lines, used in the generator signatures.
Lines = list[str]


def newest_first_note(rng: random.Random) -> tuple[Lines, Lines, list[tuple[str, Lines]], Lines]:
    """A v0.4 note: newest day block first, today possibly among them.

    Returns ``(lines, preamble, blocks, archive)``. ``blocks`` is in file order
    (newest first) and each block's content is in the v0.4 in-block order.
    """
    nblocks = rng.randint(2, 6)
    offsets = rng.sample(range(61), nblocks)  # distinct days, today allowed
    days = sorted((TODAY - timedelta(days=offset) for offset in offsets), reverse=True)

    preamble: Lines = []
    if rng.random() < 0.5:
        preamble = [rng.choice(CORPUS) for _ in range(rng.randint(1, 3))]
        if rng.random() < 0.5:
            preamble.append("")

    lines: Lines = list(preamble)
    blocks: list[tuple[str, Lines]] = []
    for position, day in enumerate(days):
        marker = marker_for(day)
        content = [
            rng.choice(CORPUS) if rng.random() < 0.8 else ""
            for _ in range(rng.randint(0, 12))
        ]
        blocks.append((marker, content))
        lines.append(marker)
        lines.extend(content)
        if position != len(days) - 1 and rng.random() < 0.75:
            lines.extend([""] * rng.randint(1, 2))

    archive: Lines = []
    if rng.random() < 0.7:
        archive = ["## archive"] + [rng.choice(CORPUS) for _ in range(rng.randint(0, 4))]
        lines.extend(archive)
    return lines, preamble, blocks, archive


def chronological_note(rng: random.Random) -> Lines:
    """A note that is already v0.5: oldest block first, one capture blank last."""
    nblocks = rng.randint(0, 5)
    offsets = sorted(rng.sample(range(1, 61), nblocks), reverse=True)
    lines: Lines = []
    for day in (TODAY - timedelta(days=offset) for offset in offsets):
        lines.append(marker_for(day))
        lines.extend(
            rng.choice(CORPUS) if rng.random() < 0.8 else ""
            for _ in range(rng.randint(0, 4))
        )
        if rng.random() < 0.6:
            lines.append("")
    lines.append("")
    return lines


def expected_order(
    preamble: Sequence[str],
    blocks: Sequence[tuple[str, Sequence[str]]],
    archive: Sequence[str],
) -> list[str]:
    """The non-blank order the documented policy asks for, without the product."""
    ordered = list(nonblank(preamble))
    for marker, content in reversed(blocks):
        ordered.append(marker)
        ordered.extend(reversed(nonblank(content)))
    ordered.extend(nonblank(archive))
    return ordered


# ---------------------------------------------------------------------------
# 1. text preservation over random newest-first notes
# ---------------------------------------------------------------------------


def test_the_corpus_never_contains_a_day_marker() -> None:
    for text in CORPUS:
        assert parse_marker(text, TODAY) is None, f"corpus line is a marker: {text!r}"


@pytest.mark.parametrize("case", range(SEEDS))
def test_reorder_keeps_every_nonblank_line_once_in_written_order(case: int) -> None:
    rng = random.Random(SEED + case)
    lines, preamble, blocks, archive = newest_first_note(rng)

    assert needs_reorder(lines, NOW), f"generator did not build newest-first: {lines!r}"
    out = reorder_lines(lines, NOW)

    assert Counter(nonblank(out)) == Counter(nonblank(lines)), (
        f"a line was lost or gained\nbefore={lines!r}\nafter={out!r}"
    )
    assert nonblank(out) == expected_order(preamble, blocks, archive), (
        f"order is not blocks-reversed, lines-reversed\nbefore={lines!r}\nafter={out!r}"
    )
    if archive:
        assert out[-len(archive) :] == list(archive), "the archive tail changed"
    assert needs_reorder(out, NOW) is False, f"reorder is not idempotent: {out!r}"


# ---------------------------------------------------------------------------
# 2. shapes that must not be reordered, and shapes that must not lose a line
# ---------------------------------------------------------------------------


def test_zero_and_one_marker_notes_are_untouched() -> None:
    rng = random.Random(SEED + 100)
    for _ in range(40):
        lines = [rng.choice(CORPUS) for _ in range(rng.randint(0, 12))]
        if rng.random() < 0.5:
            lines.insert(rng.randint(0, len(lines)), rng.choice(MARKERS[:1]))
        assert needs_reorder(lines, NOW) is False, f"a marker count < 2 reordered: {lines!r}"
        assert reorder_lines(lines, NOW) == lines, f"an untouched note changed: {lines!r}"


def test_a_single_day_note_keeps_its_v04_line_order() -> None:
    single = [MARK, "- [ ] newest line", "- [ ] oldest line", ""]
    assert needs_reorder(single, NOW) is False
    assert reorder_lines(single, NOW) == single


def test_duplicate_markers_are_reordered_without_loss() -> None:
    duplicate_today = [
        MARK,
        "- [ ] n",
        MARK,
        "- [ ] m",
        "## tue 24 nov",
        "- [ ] o",
    ]
    assert needs_reorder(duplicate_today, NOW) is True
    out = reorder_lines(duplicate_today, NOW)
    assert out == [
        "## tue 24 nov",
        "- [ ] o",
        "",
        MARK,
        "- [ ] m",
        "",
        MARK,
        "- [ ] n",
    ]
    assert Counter(nonblank(out)) == Counter(nonblank(duplicate_today))
    assert needs_reorder(out, NOW) is False

    # Equal markers have no strict descent: nothing to reverse, nothing lost.
    equal = [MARK, "- [ ] n", MARK, "- [ ] m"]
    assert needs_reorder(equal, NOW) is False
    assert reorder_lines(equal, NOW) == equal


def test_a_mistyped_weekday_is_content_and_never_loses_a_line() -> None:
    descending = [
        "## xyz 05 dec",
        "- [ ] heading prose",
        MARK,
        "- [ ] today line",
        "## tue 24 nov",
        "- [ ] old line",
    ]
    assert needs_reorder(descending, NOW) is True
    out = reorder_lines(descending, NOW)
    assert Counter(nonblank(out)) == Counter(nonblank(descending))
    assert out.count("## xyz 05 dec") == 1
    # An undatable heading is not a block boundary, so it stays in the preamble.
    assert out[:2] == ["## xyz 05 dec", "- [ ] heading prose"]
    assert out.index("## tue 24 nov") < out.index(MARK)
    assert needs_reorder(out, NOW) is False

    ascending = [
        "## xyz 05 dec",
        "- [ ] heading prose",
        "## tue 24 nov",
        "- [ ] old line",
        MARK,
        "- [ ] today line",
    ]
    assert needs_reorder(ascending, NOW) is False
    assert reorder_lines(ascending, NOW) == ascending


def test_reorder_does_not_touch_an_archive_before_the_markers() -> None:
    """The migration scans markers above the archive only; capture is a separate row."""
    malformed = [
        "## archive",
        "- [ ] archived",
        MARK,
        "- [ ] today line",
        "## tue 24 nov",
        "- [ ] old line",
    ]
    assert needs_reorder(malformed, NOW) is False
    assert reorder_lines(malformed, NOW) == malformed
    assert Counter(nonblank(reorder_lines(malformed, NOW))) == Counter(nonblank(malformed))


def test_an_unordered_note_is_left_alone() -> None:
    mixed = [
        "## tue 24 nov",
        "- a",
        MARK,
        "- b",
        "## wed 02 dec",
        "- c",
    ]
    assert needs_reorder(mixed, NOW) is False
    assert reorder_lines(mixed, NOW) == mixed


@pytest.mark.parametrize("case", range(SEEDS))
def test_an_already_chronological_note_is_returned_unchanged(case: int) -> None:
    rng = random.Random(SEED + 200 + case)
    lines = chronological_note(rng)
    assert needs_reorder(lines, NOW) is False, f"a chronological note was flagged: {lines!r}"
    assert reorder_lines(lines, NOW) == lines, f"a chronological note was rewritten: {lines!r}"


def test_no_blank_separator_between_blocks_still_reorders() -> None:
    packed = [MARK, "- [ ] b", "## tue 24 nov", "- [ ] a"]
    assert needs_reorder(packed, NOW) is True
    assert reorder_lines(packed, NOW) == [
        "## tue 24 nov",
        "- [ ] a",
        "",
        MARK,
        "- [ ] b",
    ]


def test_reorder_normalises_only_blank_separators() -> None:
    """The observed separator policy: only blank lines change, never a line's text."""
    old, new = "## tue 24 nov", MARK

    two_blanks = [new, "- [ ] b", "", "", old, "- [ ] a"]
    assert reorder_lines(two_blanks, NOW) == [old, "- [ ] a", "", new, "- [ ] b"]

    blank_edges = [new, "", "  ", "- [ ] b", old, "- [ ] a"]
    assert reorder_lines(blank_edges, NOW) == [old, "- [ ] a", "", new, "- [ ] b"]

    preamble = ["# inbox", "note", "", "", new, "- [ ] b", "", old, "- [ ] a"]
    assert reorder_lines(preamble, NOW) == [
        "# inbox",
        "note",
        "",
        old,
        "- [ ] a",
        "",
        new,
        "- [ ] b",
    ]

    blank_preamble = ["", "   ", new, "- [ ] b", "", old, "- [ ] a"]
    assert reorder_lines(blank_preamble, NOW) == [old, "- [ ] a", "", new, "- [ ] b"]

    # Reorder leaves no blank before the archive; the capture blank is the only
    # one, and only ensure_capture adds it (once).
    archived = [new, "- [ ] b", old, "- [ ] a", "## archive", "- [ ] walked"]
    reordered = reorder_lines(archived, NOW)
    assert reordered == [
        old,
        "- [ ] a",
        "",
        new,
        "- [ ] b",
        "## archive",
        "- [ ] walked",
    ]
    captured, capture = ensure_capture(reordered, NOW)
    assert captured == [
        old,
        "- [ ] a",
        "",
        new,
        "- [ ] b",
        "",
        "## archive",
        "- [ ] walked",
    ]
    assert capture == 5
    assert ensure_capture(captured, NOW) == (captured, capture)


def test_reorder_is_idempotent_and_loss_free_over_adversarial_shapes() -> None:
    rng = random.Random(SEED + 300)
    reordered = 0
    for case in range(250):
        lines: Lines = []
        for _ in range(rng.randint(0, 22)):
            roll = rng.random()
            if roll < 0.45:
                lines.append(rng.choice(CORPUS))
            elif roll < 0.7:
                lines.append(rng.choice(MARKERS))
            else:
                lines.append("")
        if rng.random() < 0.3:
            position = rng.randint(0, len(lines))
            lines[position:position] = ["## archive"] + [
                rng.choice(CORPUS) for _ in range(rng.randint(0, 3))
            ]

        out = reorder_lines(lines, NOW)
        assert Counter(nonblank(out)) == Counter(nonblank(lines)), (
            f"case {case}: line lost or gained\nbefore={lines!r}\nafter={out!r}"
        )
        if needs_reorder(lines, NOW):
            reordered += 1
            assert needs_reorder(out, NOW) is False, (
                f"case {case}: reorder is not idempotent\nbefore={lines!r}\nafter={out!r}"
            )
        else:
            assert out == lines, f"case {case}: a note that needed nothing changed: {lines!r}"
    assert reordered > 20, f"the generator stopped producing newest-first notes: {reordered}"


# ---------------------------------------------------------------------------
# 3. ensure_capture: the last line of today's block, idempotently
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "lines", "expected", "index"),
    [
        ("empty note", [], [MARK, ""], 1),
        ("one blank line", [""], [MARK, ""], 1),
        ("one whitespace line", ["   "], [MARK, ""], 1),
        ("archive first line", ["## archive"], [MARK, "", "## archive"], 1),
        (
            "archive first line with content",
            ["## archive", "- [ ] old"],
            [MARK, "", "## archive", "- [ ] old"],
            1,
        ),
        ("today marker only", [MARK], [MARK, ""], 1),
        ("today marker already blank", [MARK, ""], [MARK, ""], 1),
        ("today marker with a line", [MARK, "- [ ] x"], [MARK, "- [ ] x", ""], 2),
        (
            "today marker, blank then a line",
            [MARK, "", "- [ ] later"],
            [MARK, "", "- [ ] later", ""],
            3,
        ),
        (
            "today marker not last",
            [MARK, "- [ ] today line", "## fri 04 dec", "- [ ] other"],
            [MARK, "- [ ] today line", "", "## fri 04 dec", "- [ ] other"],
            2,
        ),
        (
            "today marker not last, block already blank",
            [MARK, "- [ ] t", "", "## fri 04 dec", "- [ ] f"],
            [MARK, "- [ ] t", "", "## fri 04 dec", "- [ ] f"],
            2,
        ),
        (
            "duplicate today markers",
            [MARK, "- [ ] a", MARK, "- [ ] b"],
            [MARK, "- [ ] a", MARK, "- [ ] b", ""],
            4,
        ),
        (
            "no today marker",
            ["## tue 24 nov", "- [ ] a"],
            ["## tue 24 nov", "- [ ] a", "", MARK, ""],
            4,
        ),
        (
            "no today marker, archive below",
            ["## tue 24 nov", "- [ ] a", "## archive", "- [ ] old"],
            ["## tue 24 nov", "- [ ] a", "", MARK, "", "## archive", "- [ ] old"],
            4,
        ),
        (
            "no today marker, trailing blanks",
            ["## tue 24 nov", "- [ ] a", "", "", ""],
            ["## tue 24 nov", "- [ ] a", "", MARK, ""],
            4,
        ),
        (
            "today marker, trailing blanks are kept",
            [MARK, "- [ ] x", "", "", ""],
            [MARK, "- [ ] x", "", "", ""],
            4,
        ),
        (
            "today marker, two blanks before the archive",
            [MARK, "- [ ] x", "", "", "## archive"],
            [MARK, "- [ ] x", "", "", "## archive"],
            3,
        ),
        (
            "today marker below the archive is not today's block",
            ["## archive", "- [ ] old", MARK, "- [ ] today line", "## tue 24 nov", "- [ ] x"],
            [
                MARK,
                "",
                "## archive",
                "- [ ] old",
                MARK,
                "- [ ] today line",
                "## tue 24 nov",
                "- [ ] x",
            ],
            1,
        ),
    ],
)
def test_ensure_capture_table(
    name: str, lines: Lines, expected: Lines, index: int
) -> None:
    out, capture = ensure_capture(lines, NOW)
    assert out == expected, f"{name}: {out!r}"
    assert capture == index, f"{name}: capture {capture} is not {index}"
    assert capture_is_last(out, capture)
    # Idempotent: opening the note a second time never grows it.
    again, again_capture = ensure_capture(out, NOW)
    assert (again, again_capture) == (out, capture), f"{name}: not idempotent"


def capture_is_last(lines: Sequence[str], index: int) -> bool:
    """True when ``index`` is blank and the next non-blank is a marker/archive."""
    if not (0 <= index < len(lines)) or lines[index].strip():
        return False
    for text in lines[index + 1 :]:
        if not text.strip():
            continue
        return is_archive(text) or is_marker(text)
    return True


def test_ensure_capture_is_idempotent_and_loss_free_over_random_notes() -> None:
    rng = random.Random(SEED + 400)
    for case in range(300):
        lines: Lines = []
        for _ in range(rng.randint(0, 16)):
            roll = rng.random()
            if roll < 0.45:
                lines.append(rng.choice(CORPUS))
            elif roll < 0.7:
                lines.append(rng.choice(MARKERS))
            else:
                lines.append("")
        if rng.random() < 0.25:
            position = rng.randint(0, len(lines))
            lines[position:position] = ["## archive"] + [
                rng.choice(CORPUS) for _ in range(rng.randint(0, 2))
            ]

        out, capture = ensure_capture(lines, NOW)
        again, again_capture = ensure_capture(out, NOW)
        assert (again, again_capture) == (out, capture), (
            f"case {case}: not idempotent\nbefore={lines!r}\nonce={out!r}\ntwice={again!r}"
        )
        assert 0 <= capture < len(out), f"case {case}: bad capture index {capture}"
        assert capture_is_last(out, capture), (
            f"case {case}: capture is not the last line of its block: {out!r}"
        )

        lost = Counter(nonblank(lines)) - Counter(nonblank(out))
        added = Counter(nonblank(out)) - Counter(nonblank(lines))
        assert not lost, f"case {case}: capture lost a line: {dict(lost)!r}\n{lines!r}"
        assert added - Counter({MARK: 1}) == Counter(), (
            f"case {case}: capture invented a line: {dict(added)!r}\n{lines!r}"
        )
        # A marker below the archive is archived, so it cannot be today's block:
        # the fix either finds a marker above the archive or inserts one there.
        if today_marker_above_archive(lines) is None:
            assert added == Counter({MARK: 1}), (
                f"case {case}: no today marker was added above the archive "
                f"(added={dict(added)!r})\n{lines!r}"
            )
        else:
            assert not added, f"case {case}: a second today marker was added: {out!r}"

        first_archive = next((index for index, text in enumerate(out) if is_archive(text)), None)
        if first_archive is not None:
            # The archive is a hard boundary: the capture line never lives under it.
            assert capture < first_archive, (
                f"case {case}: the capture landed in the archive: {out!r}"
            )


def test_capture_after_a_note_read_without_a_final_newline(tmp_path: Path) -> None:
    path = tmp_path / "helm.md"
    path.write_bytes(f"## tue 24 nov\n- [ ] old line\n{MARK}\n- [ ] today line".encode())
    before = Note.load(path)
    assert before.load_error is None
    assert before.lines()[-1] == "- [ ] today line"

    out, capture = ensure_capture(before.lines(), NOW)
    assert out[-1] == ""
    assert capture == len(out) - 1
    assert Counter(nonblank(out)) == Counter(nonblank(before.lines()))
    assert ensure_capture(out, NOW) == (out, capture)


def test_migration_of_a_note_without_a_final_newline_keeps_every_line(
    tmp_path: Path,
) -> None:
    path = tmp_path / "helm.md"
    body = [MARK, "- [ ] newest line", "", "## tue 24 nov", "- [ ] old line"]
    path.write_bytes("\n".join(body).encode("utf-8"))
    loaded = Note.load(path).lines()
    assert needs_reorder(loaded, NOW) is True

    out = reorder_lines(loaded, NOW)
    assert Counter(nonblank(out)) == Counter(nonblank(body))
    assert nonblank(out) == [
        "## tue 24 nov",
        "- [ ] old line",
        MARK,
        "- [ ] newest line",
    ]


def test_unarchive_keeps_every_line_and_the_capture_last() -> None:
    rng = random.Random(SEED + 500)
    for case in range(150):
        lines: Lines = []
        for _ in range(rng.randint(1, 12)):
            roll = rng.random()
            if roll < 0.5:
                lines.append(rng.choice(CORPUS))
            elif roll < 0.7:
                lines.append(rng.choice(MARKERS))
            else:
                lines.append("")
        lines.extend(["## archive", "- [ ] archived one", "- [ ] archived two"])
        lines, _ = ensure_capture(lines, NOW)
        candidates = [
            index
            for index, text in enumerate(lines)
            if text.strip() and not text.lstrip().startswith("#")
        ]
        if not candidates:
            continue
        index = rng.choice(candidates)
        out, target = unarchive_lines(lines, index, NOW)

        lost = Counter(nonblank(lines)) - Counter(nonblank(out))
        added = Counter(nonblank(out)) - Counter(nonblank(lines))
        assert not lost, f"case {case}: unarchive lost {dict(lost)!r}\n{lines!r}"
        assert added - Counter({MARK: 1}) == Counter(), (
            f"case {case}: unarchive invented {dict(added)!r}\n{out!r}"
        )
        assert out[target] == lines[index], f"case {case}: the moved line is not at {target}"
        out_capture, capture = ensure_capture(out, NOW)
        assert capture_is_last(out_capture, capture), (
            f"case {case}: unarchive broke the capture line: {out!r}"
        )


# ---------------------------------------------------------------------------
# 4. end to end: open, migrate once, then never again; CLI never lies
# ---------------------------------------------------------------------------


def app_note(now: datetime) -> tuple[Lines, list[tuple[str, Lines]], Lines]:
    """A newest-first note with today, two older days, CJK/emoji and an archive."""
    today = today_marker(now)
    older = today_marker(now - timedelta(days=10))
    oldest = today_marker(now - timedelta(days=20))
    blocks = [
        (
            today,
            [
                "- [ ] today newer",
                "- [ ] today older",
                "中文笔记 with CJK and a trailing space ",
                "emoji 🧪🚀 line",
                "line with U+2028 inside\u2028still one line",
            ],
        ),
        (older, ["- [ ] old newer", "- [x] old done"]),
        (oldest, ["the oldest prose line"]),
    ]
    archive = ["## archive", "- [ ] archived one", "- [ ] archived two"]

    lines: Lines = []
    for position, (marker, content) in enumerate(blocks):
        lines.append(marker)
        lines.extend(content)
        if position != len(blocks) - 1:
            lines.append("")
    lines.extend(archive)
    return lines, blocks, archive


def temp_files(directory: Path) -> list[Path]:
    return [path for path in directory.iterdir() if path.name.endswith(".tmp")]


async def until[T](check: Callable[[], T], message: str, timeout: float = 3.0) -> T:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while loop.time() < deadline:
        value = check()
        if value:
            return value
        await asyncio.sleep(0.01)
    raise AssertionError(message)


async def test_app_migrates_once_and_a_second_open_changes_no_byte(tmp_path: Path) -> None:
    now = datetime.now()
    lines, blocks, archive = app_note(now)
    path = tmp_path / "helm.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    loaded = Note.load(path).lines()
    assert loaded == lines, "the fixture did not round-trip through Note.load"
    assert needs_reorder(loaded, now) is True

    first_lines: Lines = []
    first_capture = -1
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        expected_text = "\n".join(app.buffer.lines) + "\n"
        await until(
            lambda: path.read_bytes() == expected_text.encode("utf-8"),
            "the chronological note never reached the disk",
        )

        after = path.read_text(encoding="utf-8").split("\n")
        assert after[-1] == ""
        after = after[:-1]
        assert after == app.buffer.lines, "the file and the buffer disagree"

        # Every non-blank line exactly once, in written order across blocks.
        assert Counter(nonblank(after)) == Counter(nonblank(lines))
        assert nonblank(after) == expected_order([], blocks, archive)

        # Markers ascend; today is the last block; the archive is the last block.
        resolved = [
            parse_marker(text, date.today()) for text in after if is_marker(text, date.today())
        ]
        assert resolved == sorted(resolved), f"markers are not chronological: {after!r}"
        assert is_archive(after[-3]), f"the archive is not last: {after!r}"
        assert after[-3:] == ["## archive", "- [ ] archived one", "- [ ] archived two"]

        # Blanks: one between the three day blocks and one capture blank.
        assert after.count("") == 3, f"blank-line policy drifted: {after!r}"
        assert not any(not first.strip() and not second.strip() for first, second in pairwise(after))

        # The capture is the blank directly above the archive, last in today.
        first_capture = app.capture
        assert app.buffer.lines[first_capture] == ""
        assert first_capture == after.index("## archive") - 1
        assert app.buffer.cursor.line == first_capture
        first_lines = list(app.buffer.lines)
        assert temp_files(tmp_path) == []

    bytes_after_first = path.read_bytes()

    # A second open finds a chronological note: no message, no worker, no write.
    again = NoteApp(path)
    async with again.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        assert again._reorder_pending is False, "a second open queued another migration"
        assert again.message is None, f"a second open announced {again.message!r}"
        assert list(again.buffer.lines) == first_lines, "a second open grew the note"
        assert again.capture == first_capture

    assert path.read_bytes() == bytes_after_first, "a second open rewrote the note"
    assert temp_files(tmp_path) == []


def cli_env(note: Path) -> dict[str, str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(SRC)
    env["HELM_NOTE"] = str(note)
    return env


def run_helm(*args: str, note: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "helm", *args],
        cwd=str(ROOT),
        env=cli_env(note),
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


def test_helm_add_migrates_and_writes_downward_at_the_capture_line(
    tmp_path: Path,
) -> None:
    path = tmp_path / "helm.md"
    before_lines = [
        "## wed 02 dec",
        "- [ ] newer block b",
        "- [ ] newer block a",
        "",
        "## tue 01 dec",
        "- [ ] oldest block b",
        "- [ ] oldest block a",
        "## archive",
        "- [ ] archived",
    ]
    path.write_text("\n".join(before_lines) + "\n", encoding="utf-8")
    before = path.read_bytes()

    first = run_helm("add", "- [ ] one new line 中文 🧪", note=path)
    assert first.returncode == 0, first.stderr
    assert "added ·" in first.stdout

    after = path.read_text(encoding="utf-8").split("\n")
    assert after[-1] == ""
    after = after[:-1]

    lost = Counter(nonblank(before_lines)) - Counter(nonblank(after))
    added = Counter(nonblank(after)) - Counter(nonblank(before_lines))
    assert not lost, f"helm add lost {dict(lost)!r}"
    today_text = next(
        text
        for text in after
        if is_marker(text) and parse_marker(text, date.today()) == date.today()
    )
    assert added == Counter({"- [ ] one new line 中文 🧪": 1, today_text: 1}), (
        f"helm add added something else: {dict(added)!r}\n{after!r}"
    )

    # Chronological: oldest block first, then the newer past block, then today.
    resolved = [
        parse_marker(text, date.today()) for text in after if is_marker(text, date.today())
    ]
    assert resolved == sorted(resolved)
    assert after.index("## tue 01 dec") < after.index("## wed 02 dec") < after.index(today_text)
    assert nonblank(after)[:6] == [
        "## tue 01 dec",
        "- [ ] oldest block a",
        "- [ ] oldest block b",
        "## wed 02 dec",
        "- [ ] newer block a",
        "- [ ] newer block b",
    ]

    # The line is the last non-blank of today's block, directly above the archive.
    assert after[after.index(today_text) + 1] == "- [ ] one new line 中文 🧪"
    assert after[after.index("- [ ] one new line 中文 🧪") + 1] == "## archive"
    assert is_archive(after[-2]) and after[-1] == "- [ ] archived"
    assert after.count("") == 2, f"helm add grew the note's blank lines: {after!r}"
    assert temp_files(tmp_path) == []
    assert path.read_bytes() != before

    second = run_helm("add", "- [ ] two new line", note=path)
    assert second.returncode == 0, second.stderr
    twice = path.read_text(encoding="utf-8").split("\n")
    assert twice[-1] == ""
    twice = twice[:-1]
    assert twice.index("- [ ] two new line") == twice.index("- [ ] one new line 中文 🧪") + 1
    assert twice[twice.index("- [ ] two new line") + 1] == "## archive"
    assert twice.count("") == 2, f"the second add grew the note's blank lines: {twice!r}"
    assert Counter(nonblank(twice)) - Counter(nonblank(after)) == Counter(
        {"- [ ] two new line": 1}
    )
    assert temp_files(tmp_path) == []


def test_add_under_a_malformed_archive_writes_above_it(tmp_path: Path) -> None:
    """A today marker below ``## archive`` is archived, so the line goes above it."""
    path = tmp_path / "helm.md"
    now = datetime.now()
    today = today_marker(now)
    older = today_marker(now - timedelta(days=10))
    before_lines = [
        "## archive",
        "- [ ] archived one",
        today,
        "- [ ] today line",
        older,
        "- [ ] old line",
    ]
    path.write_text("\n".join(before_lines) + "\n", encoding="utf-8")

    result = run_helm("add", "- [ ] added line", note=path)
    assert result.returncode == 0, result.stderr
    after = path.read_text(encoding="utf-8").split("\n")
    assert after[-1] == ""
    after = after[:-1]

    # A fresh today block above the archive, with the line at its capture row.
    assert after[0] == today
    assert after[1] == "- [ ] added line"
    assert after[2] == "## archive"
    # The archive slice is byte-identical, stray marker below it included.
    assert after[2:] == before_lines, "the archive slice changed"
    assert after.count("## archive") == 1
    assert after.count("- [ ] archived one") == 1
    assert after.count(today) == 2, "the stray marker below the archive did not survive"

    assert Counter(nonblank(before_lines)) - Counter(nonblank(after)) == Counter()
    assert Counter(nonblank(after)) - Counter(nonblank(before_lines)) == Counter(
        {"- [ ] added line": 1, today: 1}
    )
    assert after.count("") == 0, f"helm add grew the note's blank lines: {after!r}"
    assert temp_files(tmp_path) == []


def test_two_adds_on_a_malformed_archive_both_land_above_it(tmp_path: Path) -> None:
    """The second add finds the first today block above the archive, not the stray."""
    path = tmp_path / "helm.md"
    now = datetime.now()
    today = today_marker(now)
    older = today_marker(now - timedelta(days=10))
    before_lines = [
        "## archive",
        "- [ ] archived one",
        today,
        "- [ ] today line",
        older,
        "- [ ] old line",
    ]
    path.write_text("\n".join(before_lines) + "\n", encoding="utf-8")

    for text in ("- [ ] first added", "- [ ] second added"):
        result = run_helm("add", text, note=path)
        assert result.returncode == 0, result.stderr

    after = path.read_text(encoding="utf-8").split("\n")
    assert after[-1] == ""
    after = after[:-1]

    assert after[:4] == [today, "- [ ] first added", "- [ ] second added", "## archive"]
    assert after[3:] == before_lines, "the archive slice changed under a second add"
    assert after.count(today) == 2
    assert after.count("") == 0, f"the second add grew the note's blank lines: {after!r}"
    assert len(after) == len(before_lines) + 3, f"unexpected growth: {after!r}"

    assert Counter(nonblank(before_lines)) - Counter(nonblank(after)) == Counter()
    assert Counter(nonblank(after)) - Counter(nonblank(before_lines)) == Counter(
        {today: 1, "- [ ] first added": 1, "- [ ] second added": 1}
    )
    assert temp_files(tmp_path) == []


def test_preview_reads_chronologically_and_never_writes(tmp_path: Path) -> None:
    path = tmp_path / "helm.md"
    before_lines = [
        "## wed 02 dec",
        "- [ ] only in the newer block",
        "",
        "## tue 01 dec",
        "- [ ] only in the oldest block",
        "## archive",
        "- [ ] archived",
    ]
    path.write_text("\n".join(before_lines) + "\n", encoding="utf-8")
    before = path.read_bytes()

    result = run_helm("--preview", "80x24", note=path)
    assert result.returncode == 0, result.stderr
    assert len(result.stdout.splitlines()) == 24
    assert path.read_bytes() == before, "the preview rewrote the note"
    assert temp_files(tmp_path) == []

    frame = result.stdout
    assert "only in the oldest block" in frame
    assert "only in the newer block" in frame
    assert frame.index("only in the oldest block") < frame.index("only in the newer block"), (
        "the preview painted the note newest-first"
    )


# ---------------------------------------------------------------------------
# 5. failure honesty: an unreadable or changed note is never replaced
# ---------------------------------------------------------------------------


@pytest.mark.skipif(
    hasattr(os, "geteuid") and os.geteuid() == 0,
    reason="root can read a chmod 000 file; the guard cannot be reproduced",
)
async def test_a_chmod_000_newest_first_note_is_never_reordered_or_written(
    tmp_path: Path,
) -> None:
    now = datetime.now()
    lines, _blocks, _archive = app_note(now)
    path = tmp_path / "helm.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    before = path.read_bytes()
    path.chmod(0o000)
    try:
        app = NoteApp(path)
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            assert app.read_only is True
            assert app._reorder_pending is False
            assert app.note.load_error is not None
            await asyncio.sleep(0.1)

        added = run_helm("add", "- [ ] clobber", note=path)
        assert added.returncode == 2
        assert added.stdout == ""
        assert "Traceback" not in added.stderr
        assert len([line for line in added.stderr.splitlines() if line.strip()]) == 1
    finally:
        path.chmod(0o600)

    assert path.read_bytes() == before, "an unreadable note was reordered or written"


def test_a_note_changed_between_load_and_the_migration_write_is_refused(
    tmp_path: Path,
) -> None:
    path = tmp_path / "helm.md"
    lines = [MARK, "- [ ] today line", "## tue 24 nov", "- [ ] old line"]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    note = Note.load(path)
    assert note.load_error is None
    assert needs_reorder(note.lines(), NOW) is True

    other = "## a second writer\n- [ ] their line, not yours\n"
    path.write_text(other, encoding="utf-8")
    with pytest.raises(NoteChangedOnDisk) as refused:
        note.save(reorder_lines(note.lines(), NOW))
    assert "changed on disk" in str(refused.value)

    assert path.read_text(encoding="utf-8") == other, "the other writer's bytes changed"
    assert temp_files(tmp_path) == []


def test_a_same_size_change_is_refused_by_the_mtime_half_of_the_stamp(
    tmp_path: Path,
) -> None:
    path = tmp_path / "helm.md"
    first = "## aaa\n- [ ] their line\n"
    second = "## bbb\n- [ ] their line\n"
    assert len(first) == len(second)
    path.write_text(first, encoding="utf-8")
    note = Note.load(path)
    assert note.stamp is not None
    path.write_text(second, encoding="utf-8")
    # Same byte count, same path: only the mtime can tell the versions apart.
    moved = note.stamp[0] + 1_000_000_000
    os.utime(path, ns=(moved, moved))

    with pytest.raises(NoteChangedOnDisk):
        note.save(note.lines())

    assert path.read_text(encoding="utf-8") == second
    assert temp_files(tmp_path) == []


async def test_the_app_reports_a_refused_migration_without_crashing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = datetime.now()
    lines, _blocks, _archive = app_note(now)
    path = tmp_path / "helm.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    before = path.read_bytes()

    def refuse(self: Note, lines: object, *, force: bool = False) -> None:
        raise NoteChangedOnDisk(f"note changed on disk · {self.path} · reload before saving")

    monkeypatch.setattr(Note, "save", refuse)
    app = NoteApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        await until(
            lambda: app.message == REORDER_FAILED,
            "a refused migration was silent",
        )
        assert "note reordered in memory · not saved" in app.painted()
        assert Counter(nonblank(app.buffer.lines)) == Counter(nonblank(lines))
        assert is_marker(app.buffer.lines[0]), "the buffer is not chronological after a refusal"

    assert path.read_bytes() == before, "a refused migration still wrote the file"
    assert temp_files(tmp_path) == []
