"""Tests for the helm command line: parsing, output shape, and write-back.

Every test runs against a temporary HOME, a temporary working directory, and a
temporary database, so the real ``~/.config/helm/config.toml`` and
``~/.local/share/helm/helm.db`` are never opened.
"""

from __future__ import annotations

import json
import re
import tomllib
from datetime import datetime
from pathlib import Path

import pytest
from rich.cells import cell_len

import helm.__main__ as cli
from helm.config import Config

ANSI = re.compile(r"\x1b\[")

STATE_KEYS = (
    "now",
    "events",
    "do_now",
    "then",
    "rotting",
    "momentum",
    "weather",
    "sources",
    "free_blocks",
)

SOURCE_NAMES = ("agenda", "tasks", "learning", "inbox", "commits", "weather")

NOTE_NAME = re.compile(r"\d{4}-\d{2}-\d{2}-\d{6}\.md")


@pytest.fixture
def cfg(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Config:
    """A Config pointing at tmp_path, with HOME and the cwd isolated too."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.chdir(tmp_path)

    config = Config(
        tasks_path=tmp_path / "tasks.md",
        progress_path=tmp_path / "PROGRESS.md",
        inbox_path=tmp_path / "inbox",
        db_path=tmp_path / "helm.db",
    )
    monkeypatch.setattr(cli, "load_config", lambda *args, **kwargs: config)
    return config


def test_fixture_never_touches_the_real_machine(cfg: Config, tmp_path: Path) -> None:
    assert cli.load_config() is cfg
    assert Path.home() == tmp_path / "home"
    assert cfg.db_path.is_relative_to(tmp_path)
    assert cfg.tasks_path.is_relative_to(tmp_path)
    assert cfg.db_path != Path("~/.local/share/helm/helm.db").expanduser()


# ---------------------------------------------------------------------------
# top-level flags
# ---------------------------------------------------------------------------


def test_version_exits_zero(cfg: Config, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as excinfo:
        cli.main(["--version"])

    assert excinfo.value.code == 0
    assert "helm" in capsys.readouterr().out


def test_dump_state_demo_is_valid_json(cfg: Config, capsys: pytest.CaptureFixture[str]) -> None:
    cli.main(["--dump-state", "--demo"])
    data = json.loads(capsys.readouterr().out)

    for key in STATE_KEYS:
        assert key in data, key

    # Datetimes survive json.dumps through default=str.
    assert isinstance(data["now"], str)
    assert datetime.fromisoformat(data["now"])

    assert data["events"]
    assert all(isinstance(event["start"], str) for event in data["events"])

    assert data["free_blocks"]
    assert all(isinstance(start, str) for start, _ in data["free_blocks"])

    assert data["do_now"]["id"] == "job"
    assert data["then"]
    assert all(isinstance(action["id"], str) for action in data["then"])
    assert isinstance(data["momentum"]["lessons_done"], int)
    assert set(data["sources"]) == set(SOURCE_NAMES)


def test_preview_80x24_prints_exactly_the_canvas(
    cfg: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    cli.main(["--demo", "--preview", "80x24"])
    out = capsys.readouterr().out
    lines = out.splitlines()

    assert len(lines) == 24
    assert not ANSI.search(out)
    assert max(cell_len(line) for line in lines) <= 80
    assert any("NOW" in line for line in lines)


def test_preview_60x20_prints_exactly_the_canvas(
    cfg: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    cli.main(["--demo", "--preview", "60x20"])
    out = capsys.readouterr().out
    lines = out.splitlines()

    assert len(lines) == 20
    assert not ANSI.search(out)
    assert max(cell_len(line) for line in lines) <= 60


def test_preview_no_color_is_plain_and_unchanged(
    cfg: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    cli.main(["--demo", "--preview", "80x24"])
    colored = capsys.readouterr().out

    cli.main(["--demo", "--preview", "80x24", "--no-color"])
    plain = capsys.readouterr().out

    assert not ANSI.search(plain)
    assert len(plain.splitlines()) == 24
    assert plain == colored  # stdout is not a tty here, so both are already plain


def test_preview_rejects_bad_size(cfg: Config, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as excinfo:
        cli.main(["--preview", "badsize"])

    message = str(excinfo.value.code)
    assert "bad size" in message
    assert "badsize" in message
    assert "80x24" in message
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize("argv", (["now"], ["--brief"]))
def test_brief_is_one_line_with_now(
    cfg: Config, capsys: pytest.CaptureFixture[str], argv: list[str]
) -> None:
    cli.main([*argv, "--demo"])
    lines = capsys.readouterr().out.splitlines()

    assert len(lines) == 1
    assert "NOW" in lines[0]
    assert "Check jobs" in lines[0]


def test_global_flags_are_accepted_on_either_side_of_a_command(
    cfg: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    cli.main(["now", "--demo"])
    after = capsys.readouterr().out

    cli.main(["--demo", "now"])
    before = capsys.readouterr().out

    assert after == before
    assert "NOW" in after


# ---------------------------------------------------------------------------
# plain-text write-back
# ---------------------------------------------------------------------------


def test_task_add_writes_markdown_and_list_reads_it(
    cfg: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    cli.main(["task", "add", "x"])
    assert "added task" in capsys.readouterr().out
    assert cfg.tasks_path.read_text(encoding="utf-8") == "- [ ] x\n"

    cli.main(["task", "list"])
    assert "[ ] x" in capsys.readouterr().out

    cfg.tasks_path.write_text("- [x] shipped it\n", encoding="utf-8")
    cli.main(["task", "list"])
    assert "[x] shipped it" in capsys.readouterr().out


def test_task_list_empty_state(cfg: Config, capsys: pytest.CaptureFixture[str]) -> None:
    cli.main(["task", "list"])
    assert "— no tasks" in capsys.readouterr().out


def test_note_writes_a_timestamped_markdown_file(
    cfg: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    cli.main(["note", "idea"])

    out = capsys.readouterr().out
    files = list(cfg.inbox_path.glob("*.md"))
    assert len(files) == 1

    note = files[0]
    assert NOTE_NAME.fullmatch(note.name)
    assert note.read_text(encoding="utf-8").strip() == "idea"
    assert "noted" in out
    assert str(note) in out


# ---------------------------------------------------------------------------
# local agenda
# ---------------------------------------------------------------------------


def test_cal_add_list_rm_round_trip(cfg: Config, capsys: pytest.CaptureFixture[str]) -> None:
    today = datetime.now().date()

    cli.main(["cal", "add", "Dentist", "--at", "14:00", "--for", "60"])
    out = capsys.readouterr().out
    match = re.match(r"added (\w+): (\d{4}-\d{2}-\d{2}) 14:00 Dentist \(60m\)", out)
    assert match, out
    event_id, day = match.groups()

    assert day == today.isoformat()
    assert cfg.db_path.exists()

    cli.main(["cal", "list"])
    listing = capsys.readouterr().out
    assert event_id in listing
    assert "14:00" in listing
    assert "Dentist" in listing
    assert "60m" in listing

    cli.main(["cal", "rm", event_id])
    assert capsys.readouterr().out.strip() == "removed"

    cli.main(["cal", "rm", event_id])
    assert capsys.readouterr().out.strip() == "not found"

    cli.main(["cal", "list"])
    assert "— nothing today" in capsys.readouterr().out


def test_cal_add_rejects_a_bad_time(cfg: Config, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as excinfo:
        cli.main(["cal", "add", "Dentist", "--at", "quarter past"])

    assert "bad time" in str(excinfo.value.code)


# ---------------------------------------------------------------------------
# init
# ---------------------------------------------------------------------------


def test_init_writes_a_config_with_absolute_paths(
    cfg: Config, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    target = Path.home() / ".config" / "helm" / "config.toml"
    assert not target.exists()

    cli.main(["init"])

    out = capsys.readouterr().out
    assert target.exists()
    assert "wrote" in out
    assert str(target) in out

    data = tomllib.loads(target.read_text(encoding="utf-8"))
    for key in ("tasks", "progress", "inbox", "db"):
        assert Path(data["paths"][key]).is_absolute(), key
    assert Path(data["paths"]["tasks"]) == cfg.tasks_path.resolve()
    assert Path(data["paths"]["db"]) == cfg.db_path.resolve()
    assert Path(data["paths"]["tasks"]).is_relative_to(tmp_path)
    assert data["weather"]["label"] == cfg.weather_label


def test_init_refuses_to_overwrite_without_force(
    cfg: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    target = Path.home() / ".config" / "helm" / "config.toml"

    cli.main(["init"])
    capsys.readouterr()

    target.write_text("# hand written\n", encoding="utf-8")

    with pytest.raises(SystemExit) as excinfo:
        cli.main(["init"])
    assert "already exists" in str(excinfo.value.code)
    assert "--force" in str(excinfo.value.code)
    assert target.read_text(encoding="utf-8") == "# hand written\n"

    cli.main(["init", "--force"])
    assert "wrote" in capsys.readouterr().out
    assert "# hand written" not in target.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# doctor
# ---------------------------------------------------------------------------


def test_doctor_reports_config_sources_and_now(
    cfg: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    cli.main(["--demo", "doctor"])
    out = capsys.readouterr().out

    assert re.search(r"^config\s+\S", out, re.MULTILINE)
    assert str(cfg.tasks_path) in out
    assert str(cfg.db_path) in out
    for name in SOURCE_NAMES:
        assert re.search(rf"^{name}\s+\S", out, re.MULTILINE), name
    assert re.search(r"^now\s+NOW\s+\S", out, re.MULTILINE)


# ---------------------------------------------------------------------------
# startup and failure paths
# ---------------------------------------------------------------------------


def test_bare_invocation_without_a_tty_prints_the_brief(
    cfg: Config, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "is_tty", lambda *args, **kwargs: False)

    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("the TUI must not launch without a terminal")

    monkeypatch.setattr("helm.app.HelmApp", refuse)

    cli.main([])
    lines = capsys.readouterr().out.splitlines()

    assert len(lines) == 2
    assert "NOW" in lines[0]
    assert "terminal" in lines[1]


@pytest.mark.parametrize("argv", (["bogus"], ["--nope"], ["cal", "bogus"]))
def test_parser_rejects_unknown_input(
    cfg: Config, capsys: pytest.CaptureFixture[str], argv: list[str]
) -> None:
    with pytest.raises(SystemExit) as excinfo:
        cli.main(argv)

    assert excinfo.value.code == 2
    assert capsys.readouterr().err


def test_dump_state_without_any_source_files(
    cfg: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["--dump-state"]) is None

    output = capsys.readouterr().out
    data = json.loads(output)

    assert data["events"] == []
    assert data["weather"] == "—"
    # Missing source files are an empty state, not an error. Weather is
    # genuinely unavailable until it has been fetched once.
    assert data["sources"]["tasks"]["ok"] is True
    assert data["sources"]["tasks"]["age_seconds"] is None
    assert data["sources"]["learning"]["ok"] is True
    assert data["sources"]["weather"]["ok"] is False
    assert data["sources"]["commits"]["ok"] is False

    # The daily job nudge is the only thing left to do.
    assert data["do_now"]["id"] == "job"
    assert cfg.db_path.exists()
