"""The v0.4 gate: the CLI contract, the frames, and the absence of v0.3.

Every test here runs a real subprocess or reads the tree, the way the gate in
``docs/SPEC.md`` runs. Nothing is mocked, and nothing here takes longer than a
second or two: the 50,000-line bench is run by hand, not by pytest.

The v0.4.1 gate adds the boundary assertions from the four human reviews: exact
cell widths (not merely "not wider"), no ESC in a frame, the new ghost and rail
words, a failed load that is never written, a bad ``add`` path, the release
version, and a cached 1000-line keystroke budget. The 50k last-line number stays
in ``scripts/bench_note.py``.
"""

from __future__ import annotations

import ast
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest
from rich.cells import cell_len

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
BENCH = ROOT / "scripts" / "bench_note.py"

SIZES = {
    "60x18": (60, 18),
    "80x24": (80, 24),
    "120x40": (120, 40),
}

#: v0.4.1 copy: the ghost names where the line goes, not what typing does.
GHOST = "type here"

#: The chrome clock is unpadded: `thu 3 dec · 16:49`. The note's own marker is
#: `## thu 03 dec` and keeps the bytes the user typed.
HEADER_RE = re.compile(
    r"^\s*helm\s+(?P<weekday>[a-z]{3}) (?P<day>\d{1,2}) (?P<month>[a-z]{3}) · "
    r"(?P<clock>\d{2}:\d{2})\s*$"
)
MARKER_RE = re.compile(
    r"^\s*## (?P<weekday>[a-z]{3}) (?P<day>\d{2}) (?P<month>[a-z]{3})(?=\s|$)"
)

#: Rail rows say `when` in words: `3d late`, `all day`, `9d`.
RAIL_WORDS = {
    "60x18": ("3d late", "14:00"),
    "80x24": ("3d late", "14:00", "all day", "9d"),
    "120x40": ("OVERDUE", "3d late", "TODAY", "all day", "NEXT", "LATER", "STALE", "9d"),
}

#: The v0.3 product tree. These files were deleted, not parked.
CUT_MODULES = (
    "src/helm/app.py",
    "src/helm/ui.py",
    "src/helm/store.py",
    "src/helm/flow.py",
    "src/helm/render.py",
    "src/helm/state.py",
    "src/helm/term.py",
    "src/helm/editor/focus.py",
    "src/helm/editor/service.py",
    "src/helm/editor/commands.py",
    "src/helm/editor/demo.py",
    "src/helm/editor/rows.py",
    "src/helm/editor/plan.py",
    "src/helm/editor/edit.py",
    "src/helm/modules/base.py",
    "scripts/bench.py",
)

#: The v0.3 tests for those modules.
CUT_TESTS = (
    "tests/test_app.py",
    "tests/test_ui.py",
    "tests/test_render.py",
    "tests/test_flow.py",
    "tests/test_focus.py",
    "tests/test_service.py",
    "tests/test_perf.py",
    "tests/test_perf_v2.py",
    "tests/test_v2_integration.py",
    "tests/test_edit.py",
    "tests/test_term.py",
    "tests/_snap.py",
)

#: Imports no v0.4 source file may make.
BANNED_IMPORTS = frozenset(
    {
        "httpx",
        "app",
        "ui",
        "store",
        "flow",
        "render",
        "state",
        "term",
        "modules",
        "editor.focus",
        "editor.service",
        "editor.commands",
        "editor.demo",
        "editor.rows",
        "editor.plan",
        "editor.edit",
    }
)

#: Commands the v0.3 CLI had and v0.4 refuses.
CUT_COMMANDS = (
    "helm list",
    "helm done",
    "helm rm ",
    "helm edit",
    "helm log",
    "helm receipt",
    "helm focus",
    "helm now",
    "helm doctor",
    "helm weather",
    "helm init",
    "helm note ",
    "helm cal",
    "helm task",
    "helm --brief",
    "--dump-view",
    "--dump-state",
)

#: The v0.3 panels and keys. A doc may name one only while saying it is gone.
CUT_WORDS = ("timer", "receipt", "weather", "command palette")
CUT_MARKERS = (
    "no ",
    "not ",
    "never",
    "cut",
    "gone",
    "deleted",
    "retire",
    "refus",
    "removed",
    "without",
    "nothing",
    "cannot",
)


def cli_env(note: Path | None = None) -> dict[str, str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(SRC)
    if note is not None:
        env["HELM_NOTE"] = str(note)
    return env


def run_helm(*args: str, note: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "helm", *args],
        cwd=str(ROOT),
        env=cli_env(note),
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


# --------------------------------------------------------------------------- frames


@pytest.mark.parametrize("size", list(SIZES))
def test_preview_is_exact_at_every_reference_size(size: str) -> None:
    width, height = SIZES[size]
    result = run_helm("--demo", "--preview", size)
    assert result.returncode == 0, result.stderr

    lines = result.stdout.splitlines()
    assert len(lines) == height, f"{size} printed {len(lines)} lines"
    for number, line in enumerate(lines, start=1):
        assert cell_len(line) == width, (
            f"{size} line {number} is {cell_len(line)} cells, not {width}: {line!r}"
        )
    assert "\x1b" not in result.stdout, "the plain preview must not contain ANSI"

    frame = "\n".join(lines)
    assert "helm" in lines[0]
    # v0.4.2: the ghost is `type here`; both old sentences are gone.
    assert f"▌ {GHOST}" in frame, f"{size} lost the v0.4.1 ghost line"
    assert "type a line" not in frame

    # The chrome date is unpadded; the note's own marker keeps its zero pad.
    # At 60x18 today's block is longer than the body, so its marker has scrolled
    # into the sticky row instead of being a note line; 80 and 120 must still
    # paint the note's own `## ` row.
    header = HEADER_RE.match(lines[0])
    assert header is not None, f"{size} header does not match: {lines[0]!r}"
    assert header["day"] == str(int(header["day"])), f"{size} zero-pads the chrome day"
    marker_day = f"{int(header['day']):02d}"
    markers = [line for line in lines if MARKER_RE.match(line)]
    if size == "60x18":
        assert "ctrl-t today" in lines[2], f"{size} lost the day marker and its sticky row"
    else:
        assert markers, f"{size} lost the note's day marker row"
        assert any(MARKER_RE.match(marker)["day"] == marker_day for marker in markers), (
            f"{size} rewrote today's marker: {markers!r} vs {lines[0]!r}"
        )

    # v0.4.1 rail words: an age in words, an all-day row, a stale age.
    for word in RAIL_WORDS[size]:
        assert word in frame, f"{size} lost the v0.4.1 rail word {word!r}"
    assert "! 3d" not in frame, f"{size} still paints the old `! 3d` badge"

    # One rule under the header and one above the footer, at every size, and no
    # footer glyph past the rule it sits under.
    rules = [line for line in lines if "─" in line]
    assert len(rules) == 2, f"{size} has {len(rules)} rules, not 2"
    rule_end = max(cell_len(line.rstrip()) for line in rules)
    footers = lines[-2:] if size == "60x18" else lines[-1:]
    for footer in footers:
        assert cell_len(footer.rstrip()) <= rule_end, (
            f"{size} footer overhangs its rule: {footer!r}"
        )

    # v0.4.1: at 120 no body cell touches the divider; the gutter is two cells.
    if size == "120x40":
        for number, line in enumerate(lines, start=1):
            if "│" not in line:
                continue
            before = line[: line.index("│")]
            assert before.endswith("  "), (
                f"{size} line {number} touches the divider: {line!r}"
            )

    for cut in ("NOW", "receipt", "weather", "palette"):
        assert cut not in frame


def test_the_three_sizes_come_from_the_same_note() -> None:
    rendered = {}
    for size in SIZES:
        result = run_helm("--demo", "--preview", size)
        assert result.returncode == 0, result.stderr
        rendered[size] = result.stdout
    for size, text in rendered.items():
        assert "apply to one job" in text, f"{size} lost the note body"
        assert "NEXT" in text, f"{size} lost the rail"
        assert GHOST in text, f"{size} lost the capture ghost"
        if size == "60x18":
            # The note marker has scrolled away; exactly one sticky hint replaces it.
            assert text.count("ctrl-t today") == 1, (
                f"{size} lost or duplicated the sticky day hint"
            )
        else:
            # The hint is always present; it cannot stand in for the note's marker.
            assert any(MARKER_RE.match(line) for line in text.splitlines()), (
                f"{size} lost the note's day marker row"
            )


def test_an_empty_strip_has_no_label_and_insets_its_message(tmp_path: Path) -> None:
    """v0.4.1: an empty NEXT strip drops its label and starts at the note's cell."""
    note = tmp_path / "helm.md"
    note.write_text("read the attention paper, take notes\n", encoding="utf-8")

    result = run_helm("--preview", "80x24", note=note)
    assert result.returncode == 0, result.stderr
    lines = result.stdout.splitlines()
    assert len(lines) == 24
    for line in lines:
        assert cell_len(line) == 80

    assert "NEXT" not in result.stdout, "an empty strip must not be labelled NEXT"
    message = "no dates — ctrl-d makes a task"
    row = next((line for line in lines if message in line), None)
    assert row is not None, result.stdout
    assert row.startswith("    " + message), f"the message is out of column: {row!r}"


# --------------------------------------------------------------------------- dump


def test_dump_note_is_json_with_path_and_lines(tmp_path: Path) -> None:
    note = tmp_path / "helm.md"
    note.write_text("## thu 03 dec\n- [ ] dentist fri 14:00\nprose\n", encoding="utf-8")

    result = run_helm("--dump-note", note=note)
    assert result.returncode == 0, result.stderr

    payload = json.loads(result.stdout)
    assert payload["path"] == str(note)
    assert isinstance(payload["lines"], list)
    assert [line["text"] for line in payload["lines"]] == [
        "## thu 03 dec",
        "- [ ] dentist fri 14:00",
        "prose",
    ]
    assert payload["lines"][0]["kind"] == "marker"
    assert payload["lines"][1]["kind"] == "task"
    assert payload["lines"][2]["kind"] == "prose"


# --------------------------------------------------------------------------- add


def test_add_writes_one_marker_and_both_lines(tmp_path: Path) -> None:
    note = tmp_path / "helm.md"

    first = run_helm("add", "dentist tomorrow 14:00 #health", note=note)
    assert first.returncode == 0, first.stderr
    second = run_helm("add", "- [ ] ship the note", note=note)
    assert second.returncode == 0, second.stderr

    lines = note.read_text(encoding="utf-8").splitlines()
    assert "dentist tomorrow 14:00 #health" in lines
    assert "- [ ] ship the note" in lines
    assert sum(1 for line in lines if line.startswith("## ")) == 1
    marker = next(index for index, line in enumerate(lines) if line.startswith("## "))
    assert lines[marker + 1] == "dentist tomorrow 14:00 #health"
    assert lines[marker + 2] == "- [ ] ship the note", "the newer line sits below the older one"


def test_add_without_text_fails_loudly(tmp_path: Path) -> None:
    result = run_helm("add", note=tmp_path / "helm.md")
    assert result.returncode == 2
    assert "nothing to add" in result.stderr


def test_an_unknown_command_is_refused(tmp_path: Path) -> None:
    result = run_helm("receipt", note=tmp_path / "helm.md")
    assert result.returncode == 2
    assert "unknown command" in result.stderr


def test_add_on_a_directory_exits_2_with_one_line(tmp_path: Path) -> None:
    """v0.4.1: a bad note path is a CLI error, not an ``IsADirectoryError``."""
    directory = tmp_path / "a-directory"
    directory.mkdir()

    result = run_helm("add", "one line", note=directory)
    assert result.returncode == 2
    assert result.stdout == ""
    errors = [line for line in result.stderr.splitlines() if line.strip()]
    assert len(errors) == 1, f"expected one stderr line, got {errors!r}"
    assert "cannot write" in errors[0]
    assert str(directory) in errors[0]
    assert "Traceback" not in result.stderr
    assert directory.is_dir()
    assert list(directory.iterdir()) == [], "a failed add wrote something"


#: The load/save guard, exercised in a fresh interpreter exactly as a shell would.
UNREADABLE_PROBE = """
import sys
from pathlib import Path

from helm.note import Note

note = Note.load(Path(sys.argv[1]))
print("load_error", note.load_error is not None)
try:
    note.save(["clobber the unreadable note"])
except OSError as exc:
    print("save_refused", type(exc).__name__)
else:
    print("save_refused False")
"""


def test_a_chmod_000_note_is_never_written(tmp_path: Path) -> None:
    """v0.4.1 P0: an unreadable note is refused, not replaced by an empty one."""
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        pytest.skip("root can read a chmod 000 file; the guard cannot be reproduced")

    note = tmp_path / "helm.md"
    note.write_text("## thu 03 dec\n- [ ] keep this line\n", encoding="utf-8")
    before = note.read_bytes()
    note.chmod(0o000)
    try:
        probe = subprocess.run(
            [sys.executable, "-c", UNREADABLE_PROBE, str(note)],
            cwd=str(ROOT),
            env=cli_env(note),
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        assert probe.returncode == 0, probe.stderr
        assert probe.stdout.splitlines() == ["load_error True", "save_refused OSError"]

        added = run_helm("add", "clobber the unreadable note", note=note)
        assert added.returncode == 2
        assert added.stdout == ""
        assert "Traceback" not in added.stderr
        assert len([line for line in added.stderr.splitlines() if line.strip()]) == 1
        assert "cannot write" in added.stderr
    finally:
        note.chmod(0o600)

    assert note.read_bytes() == before, "an unreadable note was replaced"


def test_version_is_the_v050_release(tmp_path: Path) -> None:
    result = run_helm("--version", note=tmp_path / "helm.md")
    assert result.returncode == 0
    assert result.stdout.strip() == "helm 0.5.0"


# --------------------------------------------------------------------------- tree


@pytest.mark.parametrize("relative", CUT_MODULES + CUT_TESTS)
def test_the_v03_tree_is_gone(relative: str) -> None:
    assert not (ROOT / relative).exists(), f"{relative} should have been deleted"


def test_no_snapshots_or_v03_script_remain() -> None:
    assert not (ROOT / "tests" / "snapshots").exists()
    assert (ROOT / "scripts" / "bench_note.py").exists()
    assert (ROOT / "scripts" / "tty_check.py").exists()


def _imported_modules(path: Path) -> set[str]:
    """Every dotted import a file makes, normalised to ``package.module``."""
    found: set[str] = set()
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if node.level == 0:
                parts = module.split(".") if module else []
                if parts and parts[0] == "helm":
                    parts = parts[1:]
                    if len(parts) >= 2 and parts[0] == "editor":
                        found.add(f"editor.{parts[1]}")
                    elif parts:
                        found.add(parts[0])
                elif parts:
                    found.add(parts[0])
                continue
            if node.level == 1:
                if module:
                    parts = module.split(".")
                    if parts and parts[0] == "editor" and len(parts) > 1:
                        found.add(f"editor.{parts[1]}")
                    else:
                        found.add(parts[0])
                else:
                    # ``from . import x`` names the sibling module itself.
                    for alias in node.names:
                        found.add(alias.name)
    return found


def test_v04_sources_import_nothing_from_v03() -> None:
    offenders: list[str] = []
    for path in sorted((SRC / "helm").rglob("*.py")):
        for module in _imported_modules(path) & BANNED_IMPORTS:
            offenders.append(f"{path.relative_to(ROOT)} imports {module}")
    assert not offenders, "\n".join(offenders)


def test_the_surviving_parser_and_model_are_trimmed() -> None:
    assert (SRC / "helm" / "editor" / "parse.py").exists()
    model = (SRC / "helm" / "editor" / "model.py").read_text(encoding="utf-8")
    tree = ast.parse(model)
    classes = [node.name for node in tree.body if isinstance(node, ast.ClassDef)]
    assert classes == ["Parsed"], classes


# --------------------------------------------------------------------------- docs


def test_docs_describe_v04_and_not_v03() -> None:
    docs = {
        "README.md": (ROOT / "README.md").read_text(encoding="utf-8"),
        "docs/SPEC.md": (ROOT / "docs" / "SPEC.md").read_text(encoding="utf-8"),
        "docs/ROADMAP.md": (ROOT / "docs" / "ROADMAP.md").read_text(encoding="utf-8"),
    }
    for name, text in docs.items():
        assert "v0.4" in text, f"{name} does not mention v0.4"
        for command in CUT_COMMANDS:
            assert command not in text, f"{name} still advertises {command!r}"

    for name, text in docs.items():
        for number, line in enumerate(text.splitlines(), start=1):
            lowered = line.lower()
            for word in CUT_WORDS:
                if word in lowered:
                    assert any(marker in lowered for marker in CUT_MARKERS), (
                        f"{name}:{number} presents the cut v0.3 feature {word!r}: {line!r}"
                    )


def test_readme_documents_the_real_surface() -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for expected in (
        "helm add",
        "--dump-note",
        "--demo --preview 60x18",
        "--demo --preview 80x24",
        "--demo --preview 120x40",
        "tty_check.py",
        "bench_note.py",
    ):
        assert expected in readme, f"README is missing {expected!r}"
    assert "httpx" not in readme


# --------------------------------------------------------------------------- bench


def test_the_small_bench_runs_and_reports_every_phase(tmp_path: Path) -> None:
    result = subprocess.run(
        [sys.executable, str(BENCH), "--lines", "200"],
        cwd=str(ROOT),
        env=cli_env(tmp_path / "helm.md"),
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stderr

    payload = json.loads(result.stdout)
    assert payload["lines"] == 200
    for key in ("open_ms", "rail_ms", "compose_p95_ms"):
        assert key in payload, f"the bench does not report {key}"
    assert payload["compose_p95_ms"] < 3.0

    # The 50k last-line budget is the one that decides the release, at the
    # strip size and at the panel size the grinder used.
    for key in (
        "keystroke_p95_ms",
        "keystroke_last_p95_ms",
        "keystroke_panel_p95_ms",
        "keystroke_panel_last_p95_ms",
    ):
        assert key in payload, f"the bench does not report {key}"
        assert payload[key] < 16.7, f"{key} is {payload[key]} ms"


def test_a_thousand_line_note_types_under_the_keystroke_budget() -> None:
    """The small, fast version of the 50k bench: no scan, in-process, p95 only."""
    from datetime import datetime as clock

    from helm.note import today_marker
    from helm.notebuf import Buffer, Pos
    from helm.noterail import build_rail
    from helm.noteui import GUTTER, PAD, RenderCache, render_frame

    width, height = SIZES["80x24"]
    now = clock.now().replace(second=0, microsecond=0)
    lines = [today_marker(now), ""] + [
        f"line {index:04d} of a thousand-line note, the rail is a projection"
        for index in range(1000)
    ]
    buffer = Buffer.from_lines(lines, Pos(1, 0))
    rail = build_rail(buffer.lines, now)
    text_width = width - 2 * PAD - GUTTER
    cache = RenderCache.build(buffer.lines, now, text_width)
    assert cache.fits(buffer.lines, text_width)

    for label, cursor in (
        ("line 1", Pos(1, 0)),
        ("last line", Pos(len(buffer.lines) - 1, 0)),
    ):
        render_frame(
            buffer.lines,
            cursor,
            None,
            rail,
            now,
            width,
            height,
            cache=cache,
            show_caret=True,
        )
        samples: list[float] = []
        for _ in range(40):
            started = time.perf_counter_ns()
            frame = render_frame(
                buffer.lines,
                cursor,
                None,
                rail,
                now,
                width,
                height,
                cache=cache,
                show_caret=True,
            )
            samples.append((time.perf_counter_ns() - started) / 1_000_000)
        samples.sort()
        p95 = samples[int(len(samples) * 0.95) - 1]
        assert len(frame.lines) == height
        for line in frame.lines:
            assert cell_len(line.plain) == width
        assert p95 < 16.7, f"{label}: p95 {p95:.2f} ms"
