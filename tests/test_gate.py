"""The v0.4 gate: the CLI contract, the frames, and the absence of v0.3.

Every test here runs a real subprocess or reads the tree, the way the gate in
``docs/SPEC.md`` runs. Nothing is mocked, and nothing here takes longer than a
second or two: the 50,000-line bench is run by hand, not by pytest.
"""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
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
        assert cell_len(line) <= width, f"{size} line {number} is {cell_len(line)} cells"
    assert "\x1b" not in result.stdout, "the plain preview must not contain ANSI"

    frame = "\n".join(lines)
    assert "helm" in lines[0]
    assert "type a line" in frame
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
    assert lines[marker + 1] == "- [ ] ship the note", "the newest line sits under the marker"


def test_add_without_text_fails_loudly(tmp_path: Path) -> None:
    result = run_helm("add", note=tmp_path / "helm.md")
    assert result.returncode == 2
    assert "nothing to add" in result.stderr


def test_an_unknown_command_is_refused(tmp_path: Path) -> None:
    result = run_helm("receipt", note=tmp_path / "helm.md")
    assert result.returncode == 2
    assert "unknown command" in result.stderr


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
