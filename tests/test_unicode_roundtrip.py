"""Unicode that must survive the round trip — and bytes that must not.

A note is user text, not a terminal stream: a family emoji is one glyph, a
Persian word keeps its zero-width non-joiner, U+2028 is a character inside a
line (``str.splitlines`` would call it a line break and rewrite the file), a
combining sequence stays one cluster, and a UTF-8 BOM from another editor is
file furniture rather than the first character of the first line. Control bytes
— ESC, BEL, NUL, C1 — are dropped on the way in and on the way out.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from helm.note import Note, ensure_capture, parse_line
from helm.textutil import sanitize_text

FAMILY = "👨\u200d👩\u200d👧\u200d👦"  # ZWJ family: one glyph, four people
PERSIAN = "می\u200cخواهم"  # ZWNJ inside "I want"
LINE_SEP = "before\u2028after"  # U+2028 is text, not a line break
PARA_SEP = "one\u2029two"  # U+2029 too
COMBINING = "e\u0301"  # e + combining acute
MARKER = "## thu 03 dec"
TEXT_LINES = [FAMILY, PERSIAN, LINE_SEP, PARA_SEP, COMBINING]
NOW = datetime(2026, 12, 3, 9, 41)  # the day the brief was written


def test_joiners_and_separators_round_trip_through_the_note(tmp_path: Path) -> None:
    path = tmp_path / "helm.md"
    path.write_text("\n".join([MARKER, *TEXT_LINES]) + "\n", encoding="utf-8")

    note = Note.load(path)
    assert note.load_error is None
    assert note.lines() == [MARKER, *TEXT_LINES]

    note.save(note.lines())
    assert path.read_bytes() == ("\n".join([MARKER, *TEXT_LINES]) + "\n").encode("utf-8")


def test_a_separator_inside_a_written_line_never_becomes_two_lines(
    tmp_path: Path,
) -> None:
    path = tmp_path / "helm.md"
    note = Note(path)
    note.save([LINE_SEP, PARA_SEP])

    assert path.read_text(encoding="utf-8") == f"{LINE_SEP}\n{PARA_SEP}\n"
    assert Note.load(path).lines() == [LINE_SEP, PARA_SEP]
    assert len(Note.load(path).lines()) == 2


def test_crlf_and_lone_cr_are_still_line_breaks(tmp_path: Path) -> None:
    path = tmp_path / "helm.md"
    path.write_bytes(b"one\r\ntwo\rthree\nfour\r\n")

    assert Note.load(path).lines() == ["one", "two", "three", "four"]


def test_a_clean_load_and_save_is_byte_identical(tmp_path: Path) -> None:
    body = "\n".join([MARKER, *TEXT_LINES]) + "\n"
    path = tmp_path / "helm.md"
    path.write_text(body, encoding="utf-8")

    note = Note.load(path)
    note.save(note.lines())

    assert path.read_text(encoding="utf-8") == body


# ---------------------------------------------------------------------------
# a BOM is file furniture, not the first character of the note
# ---------------------------------------------------------------------------


def test_a_utf8_bom_is_not_part_of_the_first_line(tmp_path: Path) -> None:
    path = tmp_path / "helm.md"
    body = f"{MARKER}\n- [ ] dentist today 14:00\n"
    path.write_bytes(b"\xef\xbb\xbf" + body.encode("utf-8"))

    note = Note.load(path)

    assert note.lines()[0] == MARKER, "the BOM must not hide today's marker"
    assert parse_line(note.lines()[0], NOW).kind == "marker"
    assert note.lines() == [MARKER, "- [ ] dentist today 14:00"]

    lines, capture = ensure_capture(note.lines(), NOW)
    assert capture == 2
    assert lines == [MARKER, "- [ ] dentist today 14:00", ""], "no duplicate marker"

    note.save(note.lines())
    assert path.read_bytes() == body.encode("utf-8"), "the save writes plain UTF-8"


def test_a_bom_inside_a_line_is_still_text(tmp_path: Path) -> None:
    path = tmp_path / "helm.md"
    path.write_text("zero\u200bwidth, not\ufeffa marker\n", encoding="utf-8")

    assert Note.load(path).lines() == ["zero\u200bwidth, not\ufeffa marker"]


# ---------------------------------------------------------------------------
# the sanitiser
# ---------------------------------------------------------------------------


def test_the_sanitiser_keeps_text_and_joiners() -> None:
    for text in (FAMILY, PERSIAN, LINE_SEP, PARA_SEP, COMBINING):
        assert sanitize_text(text) == text
    assert sanitize_text("a\u200bb\u200ec") == "a\u200bb\u200ec"


def test_the_sanitiser_returns_the_same_object_when_clean() -> None:
    """A clean line is not copied: saving 50k lines costs pointers, not strings."""
    clean = "prose with 日本語 and 🧠, no controls"
    assert sanitize_text(clean) is clean
    assert sanitize_text(clean, keep_newlines=False) is clean
    joiner = "a\u200db"
    assert sanitize_text(joiner) is joiner
    kept_newline = "a\nb"
    assert sanitize_text(kept_newline) is kept_newline
    dirty = "tab\there"
    assert sanitize_text(dirty) == "tab  here"


def test_the_sanitiser_drops_controls_and_expands_tabs() -> None:
    assert sanitize_text("wipe\x1b[2Jthis") == "wipe[2Jthis"
    assert sanitize_text("bell\x07") == "bell"
    assert sanitize_text("nul\x00del\x7f") == "nuldel"
    assert sanitize_text("c1\x85 text") == "c1 text"
    assert sanitize_text("tab\there") == "tab  here"


def test_the_sanitiser_keeps_newlines_only_when_asked() -> None:
    assert sanitize_text("a\nb") == "a\nb"
    assert sanitize_text("a\nb", keep_newlines=False) == "ab"
    assert sanitize_text("") == ""


def test_loading_strips_controls_and_expands_tabs(tmp_path: Path) -> None:
    path = tmp_path / "helm.md"
    path.write_bytes(b"leave\x1b[?1049lthe alt screen\ntab\there\nbell\x07\n")

    note = Note.load(path)

    assert note.lines() == ["leave[?1049lthe alt screen", "tab  here", "bell"]
    assert note.load_error is None


def test_saving_strips_controls_an_editor_could_have_injected(
    tmp_path: Path,
) -> None:
    path = tmp_path / "helm.md"
    note = Note(path)
    note.save(["erase\x1b[2Jthe screen", "tab\there"])

    assert path.read_text(encoding="utf-8") == "erase[2Jthe screen\ntab  here\n"
    assert b"\x1b" not in path.read_bytes()
