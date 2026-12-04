"""The v0.4 command surface, tested the way a shell uses it: subprocesses.

Nothing here imports the renderer directly. Each test runs ``python -m helm``
with ``PYTHONPATH=src`` and ``HELM_NOTE`` pointing into a temp directory, then
asserts on the bytes the process wrote. That is the contract the rest of the
build (the TTY check, the bench, a human) relies on.

The preview tests are the only ones that need ``helm.noteui``; the render stream
lands in parallel. Until it does they are reported as skipped, never faked.
"""

from __future__ import annotations

import importlib.util
import io
import json
import os
import subprocess
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from helm.note import Note, parse_marker, today_marker
from helm.textutil import cell_width

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
BENCH = ROOT / "scripts" / "bench_note.py"

SIZES = {
    "60x18": (60, 18),
    "80x24": (80, 24),
    "120x40": (120, 40),
}

HAS_RENDER = importlib.util.find_spec("helm.noteui") is not None

needs_render = pytest.mark.skipif(
    not HAS_RENDER,
    reason="helm.noteui has not landed in this worktree yet",
)

# ``Note`` gained ``load_error`` in v0.4.1 (data stream, same release). The CLI
# refuses to write a note it could not read; until that field exists the guard
# cannot be reproduced here, so the test reports itself rather than passing on a
# different code path.
HAS_LOAD_ERROR = hasattr(Note, "load_error")

needs_load_error = pytest.mark.skipif(
    not HAS_LOAD_ERROR,
    reason="helm.note does not record load_error yet (data stream, same release)",
)


def cli_env(note: Path) -> dict[str, str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(SRC)
    env["HELM_NOTE"] = str(note)
    return env


def run_cli(
    *args: str, note: Path, term: str | None = None
) -> subprocess.CompletedProcess[str]:
    env = cli_env(note)
    if term is not None:
        env["TERM"] = term
    return subprocess.run(
        [sys.executable, "-m", "helm", *args],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


# ---------------------------------------------------------------------------
# preview: a real frame, exact at all three sizes
# ---------------------------------------------------------------------------


@needs_render
@pytest.mark.parametrize("size", sorted(SIZES))
def test_demo_preview_is_an_exact_frame(tmp_path: Path, size: str) -> None:
    note = tmp_path / "helm.md"
    result = run_cli("--demo", "--preview", size, note=note)
    assert result.returncode == 0, result.stderr
    assert "\x1b" not in result.stdout

    width, height = SIZES[size]
    lines = result.stdout.splitlines()
    assert len(lines) == height
    assert all(cell_width(line) <= width for line in lines)
    # a demo must never create, read or write the real note
    assert not note.exists()


@needs_render
def test_preview_of_an_unreadable_note_is_the_error_body(tmp_path: Path) -> None:
    directory = tmp_path / "a-directory"
    directory.mkdir()
    result = run_cli("--preview", "80x24", note=directory)
    assert result.returncode == 0, result.stderr
    assert len(result.stdout.splitlines()) == 24
    assert "note unavailable · ctrl-l retry" in result.stdout
    assert "type — it goes on top" not in result.stdout
    assert "type here" not in result.stdout, "a read-only note has no ghost"
    assert "\x1b" not in result.stdout


@needs_render
def test_flags_are_accepted_after_the_command(tmp_path: Path) -> None:
    note = tmp_path / "helm.md"
    before = run_cli("--demo", "--preview", "80x24", note=note)
    after = run_cli("--preview", "80x24", "--demo", note=note)
    assert before.returncode == after.returncode == 0
    assert before.stdout == after.stdout


@needs_render
def test_no_color_is_accepted_and_stays_plain(tmp_path: Path) -> None:
    note = tmp_path / "helm.md"
    result = run_cli("--demo", "--no-color", "--preview", "60x18", note=note)
    assert result.returncode == 0, result.stderr
    assert "\x1b" not in result.stdout
    assert len(result.stdout.splitlines()) == 18


def test_a_dumb_terminal_gets_the_path_not_escape_codes(tmp_path: Path) -> None:
    note = tmp_path / "helm.md"
    result = run_cli(note=note, term="dumb")
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    assert result.stdout.splitlines() == [
        f"helm · {note}",
        "helm needs a terminal · try: helm --demo --preview 80x24",
    ]
    assert "\x1b" not in result.stdout
    assert not note.exists()


class _Tty(io.StringIO):
    """A stream that claims to be a terminal, so ``open_app`` takes a TTY path."""

    def isatty(self) -> bool:
        return True


def test_open_app_takes_the_dumb_door_even_at_a_real_tty(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from helm.__main__ import open_app

    note = tmp_path / "helm.md"
    monkeypatch.setenv("TERM", "DUMB")
    monkeypatch.setattr(sys, "stdin", _Tty())
    out = _Tty()
    monkeypatch.setattr(sys, "stdout", out)

    open_app(note, demo=False)

    assert out.getvalue().splitlines() == [
        f"helm · {note}",
        "helm needs a terminal · try: helm --demo --preview 80x24",
    ]
    assert not note.exists()


@needs_render
def test_a_preview_still_works_under_a_dumb_terminal(tmp_path: Path) -> None:
    note = tmp_path / "helm.md"
    result = run_cli("--demo", "--preview", "60x18", note=note, term="dumb")
    assert result.returncode == 0, result.stderr
    assert len(result.stdout.splitlines()) == 18
    assert "\x1b" not in result.stdout
    assert not note.exists()


# ---------------------------------------------------------------------------
# dump: the note model as JSON
# ---------------------------------------------------------------------------


def test_dump_note_is_valid_json_with_parsed_fields(tmp_path: Path) -> None:
    note = tmp_path / "helm.md"
    marker = today_marker(datetime.now())
    raw = [
        marker,
        "- [ ] dentist tomorrow 14:00 #health",
        "read the attention paper, take notes",
        "",
    ]
    # Note.save writes one final newline after the last line, so a trailing
    # blank capture line is two newlines on disk. Match that shape exactly.
    note.write_text("\n".join(raw) + "\n", encoding="utf-8")

    result = run_cli("--dump-note", note=note)
    assert result.returncode == 0, result.stderr

    payload = json.loads(result.stdout)
    assert payload["path"] == str(note)
    lines = payload["lines"]
    assert [line["text"] for line in lines] == raw

    task = lines[1]
    assert task["kind"] == "task"
    assert task["title"] == "dentist"
    assert task["all_day"] is False
    assert task["repeat"] is None
    assert task["tags"] == ["health"]
    assert task["minutes"] is None
    assert task["done"] is None
    assert task["checked"] is False
    assert task["due"] is not None  # ISO string, decoded by json only as text

    assert lines[2]["kind"] == "prose"
    assert lines[0]["kind"] == "marker"
    assert lines[3]["kind"] == "blank"


def test_dump_note_of_a_missing_file_is_empty_json(tmp_path: Path) -> None:
    note = tmp_path / "nested" / "helm.md"
    result = run_cli("--dump-note", note=note)
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload == {"path": str(note), "lines": []}
    assert not note.exists()


def test_demo_dump_reads_the_demo_and_never_the_note(tmp_path: Path) -> None:
    note = tmp_path / "helm.md"
    result = run_cli("--demo", "--dump-note", note=note)
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["path"] == str(note)
    texts = [line["text"] for line in payload["lines"]]
    assert any(text == "## archive" for text in texts)
    assert not note.exists()


# ---------------------------------------------------------------------------
# add: one line, under today's marker, atomically
# ---------------------------------------------------------------------------


def test_add_writes_the_line_under_todays_marker(tmp_path: Path) -> None:
    note = tmp_path / "nested" / "helm.md"
    first = run_cli("add", "dentist fri 14:00 #health", note=note)
    assert first.returncode == 0, first.stderr
    assert f"added · {note}" in first.stdout

    second = run_cli("add", "call nika about the referral", note=note)
    assert second.returncode == 0, second.stderr

    lines = note.read_text(encoding="utf-8").splitlines()
    marker = lines[0]
    assert marker.startswith("## ")
    today = date.today()
    assert parse_marker(marker, today) in {today, today - timedelta(days=1)}
    assert lines.count(marker) == 1

    # chronological: the first line written stays first, the new one goes below
    assert lines[1] == "dentist fri 14:00 #health"
    assert lines[2] == "call nika about the referral"


def test_add_is_idempotent_about_the_capture_scaffolding(tmp_path: Path) -> None:
    note = tmp_path / "helm.md"
    for _ in range(3):
        result = run_cli("add", "same line, typed three times", note=note)
        assert result.returncode == 0, result.stderr

    lines = note.read_text(encoding="utf-8").splitlines()
    today = date.today()
    markers = [line for line in lines if parse_marker(line, today) == today]
    assert len(markers) == 1
    assert lines == [markers[0]] + ["same line, typed three times"] * 3


def test_add_on_a_marker_below_the_archive_still_writes_above_it(tmp_path: Path) -> None:
    """A day marker under ``## archive`` is archived, not a place for new lines."""
    note = tmp_path / "helm.md"
    marker = today_marker(datetime.now())
    before = [
        "## archive",
        "- [ ] archived one",
        marker,
        "- [ ] today line",
        "## tue 24 nov",
        "- [ ] old line",
    ]
    note.write_text("\n".join(before) + "\n", encoding="utf-8")

    result = run_cli("add", "- [ ] x", note=note)
    assert result.returncode == 0, result.stderr

    lines = note.read_text(encoding="utf-8").splitlines()
    archive = lines.index("## archive")
    assert lines.index("- [ ] x") < archive
    assert lines[0] == marker
    assert lines[1] == "- [ ] x"
    # The archive section, including the stray marker below it, is untouched.
    assert lines[archive:] == before


def test_add_rejects_an_empty_line(tmp_path: Path) -> None:
    note = tmp_path / "helm.md"
    result = run_cli("add", note=note)
    assert result.returncode == 2
    assert result.stdout == ""
    assert "nothing to add" in result.stderr
    assert not note.exists()


def assert_cli_failure(result: subprocess.CompletedProcess[str]) -> None:
    """The failure shape the contract names: exit 2, one line, nothing else."""
    assert result.returncode == 2
    assert result.stdout == ""
    assert "Traceback" not in result.stderr
    assert "cannot write" in result.stderr
    assert len([line for line in result.stderr.splitlines() if line.strip()]) == 1


def test_add_on_a_directory_fails_like_a_cli(tmp_path: Path) -> None:
    directory = tmp_path / "a-directory"
    directory.mkdir()
    result = run_cli("add", "one line", note=directory)
    assert_cli_failure(result)
    assert str(directory) in result.stderr
    # nothing was written: no temp file, no note, still a directory
    assert directory.is_dir()
    assert list(directory.iterdir()) == []


@needs_load_error
def test_add_on_an_unreadable_note_fails_and_leaves_the_bytes(tmp_path: Path) -> None:
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        pytest.skip("root can read a chmod 000 file; the guard cannot be reproduced")
    note = tmp_path / "helm.md"
    note.write_text("## thu 03 dec\n- [ ] keep this line\n", encoding="utf-8")
    before = note.read_bytes()
    note.chmod(0o000)
    try:
        result = run_cli("add", "clobber the unreadable note", note=note)
        assert_cli_failure(result)
    finally:
        note.chmod(0o600)
    # the unreadable note is never replaced by an empty one
    assert note.read_bytes() == before


def test_add_writes_at_the_end_of_todays_block(tmp_path: Path) -> None:
    """A clean write is still quiet on stderr and lands above the archive."""
    note = tmp_path / "helm.md"
    result = run_cli("add", "newest line first", note=note)
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    assert result.stdout.splitlines() == [f"added · {note}"]

    lines = note.read_text(encoding="utf-8").splitlines()
    assert lines[0].startswith("## ")
    assert lines[1] == "newest line first"
    assert lines[-1] == "newest line first"  # the only line of today's block


# ---------------------------------------------------------------------------
# version
# ---------------------------------------------------------------------------


def test_version_is_the_v050_release(tmp_path: Path) -> None:
    import helm

    note = tmp_path / "helm.md"
    result = run_cli("--version", note=note)
    assert result.returncode == 0
    assert result.stdout.strip() == "helm 0.5.0"
    assert helm.__version__ == "0.5.0"
    assert not note.exists()


# ---------------------------------------------------------------------------
# the old surface is gone
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "command",
    ["list", "done", "rm", "edit", "log", "receipt", "focus", "now", "cal", "task", "weather"],
)
def test_old_commands_are_rejected(tmp_path: Path, command: str) -> None:
    note = tmp_path / "helm.md"
    result = run_cli(command, note=note)
    assert result.returncode == 2
    assert result.stdout == ""
    assert "unknown command" in result.stderr
    assert len(result.stderr.strip().splitlines()) == 1
    assert not note.exists()


def test_help_lists_only_the_note_surface(tmp_path: Path) -> None:
    result = run_cli("--help", note=tmp_path / "helm.md")
    assert result.returncode == 0
    assert "add" in result.stdout
    assert "--preview" in result.stdout
    assert "--dump-note" in result.stdout
    assert "receipt" not in result.stdout
    assert "focus" not in result.stdout


# ---------------------------------------------------------------------------
# bench
# ---------------------------------------------------------------------------


@needs_render
def test_bench_measures_a_small_note(tmp_path: Path) -> None:
    env = cli_env(tmp_path / "helm.md")
    result = subprocess.run(
        [sys.executable, str(BENCH), "--lines", "200"],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stderr

    payload = json.loads(result.stdout)
    assert set(payload) == {
        "lines",
        "open_ms",
        "rail_ms",
        "compose_p50_ms",
        "compose_p95_ms",
        "rss_mb",
        "keystroke_p50_ms",
        "keystroke_p95_ms",
        "keystroke_last_p50_ms",
        "keystroke_last_p95_ms",
        "keystroke_panel_p50_ms",
        "keystroke_panel_p95_ms",
        "keystroke_panel_last_p50_ms",
        "keystroke_panel_last_p95_ms",
        "cache_ms",
        "panel_cache_ms",
    }
    assert payload["lines"] == 200
    assert payload["rail_ms"] >= 0
    assert payload["compose_p95_ms"] < 3.0
    assert payload["rss_mb"] > 0
    # the bench is a fixture, not a second note
    assert not (tmp_path / "helm.md").exists()
