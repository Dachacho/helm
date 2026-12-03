"""Guards around the one file: a failed load is never written.

These are the v0.4.1 data-safety tests from ``docs/V041-CONTRACT.md`` §1. The
note is the only source of truth, so the worst thing helm can do is replace it
with an empty buffer because a read failed.

``tests/test_contract_v041.py`` reproduces the same defects end to end; these
tests are the unit-level statement of the guard.
"""

from __future__ import annotations

import os
import threading
from pathlib import Path

import pytest

from helm.note import Note, NoteChangedOnDisk

MARKER = "## thu 03 dec"


def seeded(tmp_path: Path, *lines: str) -> Path:
    path = tmp_path / "helm.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# a failed load is read-only
# ---------------------------------------------------------------------------


@pytest.mark.skipif(
    hasattr(os, "geteuid") and os.geteuid() == 0,
    reason="root can read a chmod 000 file; the guard cannot be reproduced",
)
def test_an_unreadable_note_records_the_reason_and_refuses_to_save(
    tmp_path: Path,
) -> None:
    path = seeded(tmp_path, MARKER, "- [ ] keep this line")
    before = path.read_bytes()
    path.chmod(0o000)
    try:
        note = Note.load(path)
        assert note.load_error, "a failed read must leave a reason"
        assert "\n" not in note.load_error, "the reason is one line"
        assert note.lines() == [], "a failed load never invents content"

        with pytest.raises(OSError):
            note.save([MARKER, "clobber"])
    finally:
        path.chmod(0o600)

    assert path.read_bytes() == before


def test_a_directory_is_a_load_error_not_an_empty_note(tmp_path: Path) -> None:
    note = Note.load(tmp_path)

    assert note.load_error == "is a directory"
    assert note.lines() == []
    with pytest.raises(OSError):
        note.save([MARKER, "clobber"])


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="no FIFOs on this platform")
def test_a_fifo_is_refused_without_being_opened(tmp_path: Path) -> None:
    path = tmp_path / "helm.md"
    os.mkfifo(path)

    loaded: list[Note] = []

    def load() -> None:
        loaded.append(Note.load(path))

    # A stat-based refusal returns; an open() on a writerless FIFO blocks for
    # ever. The thread turns that regression into a failure, not a hung suite.
    worker = threading.Thread(target=load, daemon=True)
    worker.start()
    worker.join(2.0)
    assert not worker.is_alive(), "Note.load must stat a FIFO, not read it"

    note = loaded[0]
    assert note.load_error == "not a regular file"
    assert note.lines() == []
    with pytest.raises(OSError):
        note.save(["clobber"])


def test_a_broken_symlink_is_a_load_error(tmp_path: Path) -> None:
    path = tmp_path / "helm.md"
    path.symlink_to(tmp_path / "gone.md")

    note = Note.load(path)

    assert note.load_error == "broken symlink"
    assert note.lines() == []
    with pytest.raises(OSError):
        note.save(["clobber"])


def test_a_missing_file_is_a_clean_new_note(tmp_path: Path) -> None:
    path = tmp_path / "notes" / "helm.md"

    note = Note.load(path)

    assert note.load_error is None
    assert note.lines() == []
    note.save([MARKER, "- [ ] first line"])
    assert path.read_text(encoding="utf-8") == f"{MARKER}\n- [ ] first line\n"


def test_a_later_load_clears_the_stale_error(tmp_path: Path) -> None:
    path = tmp_path / "helm.md"
    path.mkdir()
    broken = Note.load(path)
    assert broken.load_error

    path.rmdir()
    path.write_text(f"{MARKER}\nreadable now\n", encoding="utf-8")
    fresh = Note.load(path)

    assert fresh.load_error is None
    assert fresh.lines() == [MARKER, "readable now"]
    assert fresh.stamp is not None


# ---------------------------------------------------------------------------
# one writer: the stamp
# ---------------------------------------------------------------------------


def test_save_refuses_a_file_written_since_the_load(tmp_path: Path) -> None:
    path = seeded(tmp_path, MARKER, "- [ ] mine")
    note = Note.load(path)
    theirs = "someone else wrote a longer line\n"
    path.write_text(theirs, encoding="utf-8")

    with pytest.raises(NoteChangedOnDisk):
        note.save([MARKER, "- [ ] clobber"])

    assert path.read_text(encoding="utf-8") == theirs


def test_a_file_appearing_after_a_missing_load_is_a_change(tmp_path: Path) -> None:
    path = tmp_path / "helm.md"
    note = Note.load(path)
    assert note.stamp is None
    path.write_text("another writer was here\n", encoding="utf-8")

    with pytest.raises(NoteChangedOnDisk):
        note.save(["clobber"])

    assert path.read_text(encoding="utf-8") == "another writer was here\n"


def test_a_save_records_the_new_stamp_so_the_next_one_goes_through(
    tmp_path: Path,
) -> None:
    path = seeded(tmp_path, MARKER)
    note = Note.load(path)

    note.save([MARKER, "first"])
    note.save([MARKER, "second"])

    assert path.read_text(encoding="utf-8") == f"{MARKER}\nsecond\n"
    assert Note.load(path).lines() == [MARKER, "second"]


def test_a_failed_save_leaves_the_stamp_and_the_file_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = seeded(tmp_path, MARKER, "- [ ] original")
    note = Note.load(path)

    def boom(src: object, dst: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError) as caught:
        note.save([MARKER, "- [ ] half written"])

    assert not isinstance(caught.value, NoteChangedOnDisk)
    assert path.read_text(encoding="utf-8") == f"{MARKER}\n- [ ] original\n"
    assert sorted(entry.name for entry in tmp_path.iterdir()) == ["helm.md"]


@pytest.mark.skipif(
    hasattr(os, "geteuid") and os.geteuid() == 0,
    reason="root can write a 0444 file; the guard cannot be reproduced",
)
def test_a_read_only_note_is_not_replaced(tmp_path: Path) -> None:
    path = seeded(tmp_path, MARKER, "- [ ] keep this line")
    before = path.read_bytes()
    note = Note.load(path)
    path.chmod(0o444)
    try:
        with pytest.raises(OSError):
            note.save([MARKER, "- [ ] clobber"])
    finally:
        path.chmod(0o600)
    assert path.read_bytes() == before
