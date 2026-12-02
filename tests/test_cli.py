"""Tests for the helm command line.

Every test runs against a temporary HOME, a temporary working directory and a
temporary database, so the real ``~/.config/helm/config.toml`` and
``~/.local/share/helm/helm.db`` are never opened. Nothing here launches the
Textual app.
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
from helm.editor.model import Item
from helm.store import Store

ANSI = re.compile(r"\x1b\[")
ADDED = re.compile(r"added (\w+): (.+)")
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


def add(capsys: pytest.CaptureFixture[str], text: str) -> Item:
    """Run `helm add` and return the created item from the real database."""
    cli.main(["add", text])
    out = capsys.readouterr().out
    match = ADDED.match(out)
    assert match, out
    item = item_by_id(Path(cli.load_config().db_path), match.group(1))
    assert item is not None
    return item


def item_by_id(db_path: Path, item_id: str) -> Item | None:
    store = Store(db_path)
    try:
        return store.get_item(item_id)
    finally:
        store.close()


def items(db_path: Path) -> list[Item]:
    store = Store(db_path)
    try:
        return store.list_items(include_done=True)
    finally:
        store.close()


def test_fixture_never_touches_the_real_machine(cfg: Config, tmp_path: Path) -> None:
    assert cli.load_config() is cfg
    assert Path.home() == tmp_path / "home"
    assert cfg.db_path.is_relative_to(tmp_path)
    assert cfg.tasks_path.is_relative_to(tmp_path)
    assert cfg.db_path != Path("~/.local/share/helm/helm.db").expanduser()


# ---------------------------------------------------------------------------
# top-level flags
# ---------------------------------------------------------------------------


def test_version_is_v03(cfg: Config, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as excinfo:
        cli.main(["--version"])

    assert excinfo.value.code == 0
    assert "helm 0.3.0" in capsys.readouterr().out


def test_dump_state_is_still_the_legacy_json(
    cfg: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    cli.main(["--dump-state", "--demo"])
    data = json.loads(capsys.readouterr().out)

    for key in ("now", "events", "do_now", "then", "sources"):
        assert key in data, key
    assert data["do_now"]["id"] == "job"


def test_dump_view_is_the_editor_view(cfg: Config, capsys: pytest.CaptureFixture[str]) -> None:
    cli.main(["--dump-view", "--demo"])
    data = json.loads(capsys.readouterr().out)

    assert {"now", "focus", "focus_candidates", "agenda", "open_rows", "receipt"} <= set(data)
    assert datetime.fromisoformat(data["now"])
    assert data["focus"]["title"] == "Apply to one job"
    assert data["agenda"], "the demo has an agenda"
    assert isinstance(data["receipt"]["days"], list)
    assert len(data["receipt"]["days"]) == 7


def test_dump_view_reads_the_real_agenda(cfg: Config, capsys: pytest.CaptureFixture[str]) -> None:
    created = add(capsys, "dentist tomorrow 14:00 45m")

    cli.main(["--dump-view"])
    data = json.loads(capsys.readouterr().out)

    titles = [row["title"] for row in (*data["agenda"], *data["open_rows"])]
    assert created.title in titles


@pytest.mark.parametrize(
    ("size", "width", "height"),
    (("80x24", 80, 24), ("120x40", 120, 40), ("60x18", 60, 18)),
)
def test_preview_renders_the_editor_view_at_three_sizes(
    cfg: Config,
    capsys: pytest.CaptureFixture[str],
    size: str,
    width: int,
    height: int,
) -> None:
    cli.main(["--demo", "--preview", size])
    out = capsys.readouterr().out
    lines = out.splitlines()

    assert len(lines) == height
    assert not ANSI.search(out)
    assert max(cell_len(line) for line in lines) == width
    assert lines[0].startswith("  helm")
    assert any("NOW" in line for line in lines)
    assert any("a add" in line for line in lines)


def test_preview_below_the_minimum_shows_the_notice(
    cfg: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    cli.main(["--demo", "--preview", "50x16"])
    out = capsys.readouterr().out

    assert "needs 60×18 · this is 50×16" in out
    assert "resize the window or press q" in out


def test_preview_rejects_bad_size(cfg: Config, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as excinfo:
        cli.main(["--preview", "badsize"])

    message = str(excinfo.value.code)
    assert "bad size" in message
    assert "badsize" in message
    assert "80x24" in message
    assert capsys.readouterr().out == ""


def test_global_flags_are_accepted_on_either_side_of_a_command(
    cfg: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    cli.main(["now", "--demo"])
    after = capsys.readouterr().out

    cli.main(["--demo", "now"])
    before = capsys.readouterr().out

    assert after == before
    assert after.startswith("NOW  ")


# ---------------------------------------------------------------------------
# add / list
# ---------------------------------------------------------------------------


def test_add_lifts_the_date_time_estimate_and_tags(
    cfg: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    cli.main(["add", "dentist tomorrow 14:00 #health 45m"])
    out = capsys.readouterr().out

    assert "dentist" in out
    assert "Tomorrow 14:00" in out
    assert "45m" in out

    item = items(cfg.db_path)[-1]
    assert item.title == "dentist"
    assert item.tags == ("health",)
    assert item.minutes == 45
    assert item.due is not None
    assert item.due.hour == 14 and item.due.minute == 0
    assert (item.due.date() - datetime.now().date()).days == 1


def test_add_rejects_empty_input(cfg: Config) -> None:
    with pytest.raises(SystemExit) as excinfo:
        cli.main(["add", ""])

    assert "nothing to add" in str(excinfo.value.code)


def test_list_shows_id_state_due_title_and_minutes_today_first(
    cfg: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    add(capsys, "later thing 30m")
    add(capsys, "dentist tomorrow 14:00")
    add(capsys, "early standup today 15m")

    cli.main(["list"])
    lines = [line for line in capsys.readouterr().out.splitlines() if line.strip()]

    # The seeded daily nudge is due today too, at 00:00, and sorts first.
    assert "Apply to one job" in lines[0]
    today_index = next(i for i, line in enumerate(lines) if "early standup" in line)
    tomorrow_index = next(i for i, line in enumerate(lines) if "dentist" in line)
    someday_index = next(i for i, line in enumerate(lines) if "later thing" in line)
    assert today_index < tomorrow_index < someday_index

    for line in lines:
        assert re.match(r"^\w{8}  [○◐◌✓!]  ", line), line
    assert any("15m" in line for line in lines)
    assert any("30m" in line for line in lines)


def test_list_hides_done_items_unless_all(cfg: Config, capsys: pytest.CaptureFixture[str]) -> None:
    add(capsys, "ship the parser 30m")
    cli.main(["done", "ship the parser"])
    capsys.readouterr()

    cli.main(["list"])
    assert "ship the parser" not in capsys.readouterr().out

    cli.main(["list", "--all"])
    out = capsys.readouterr().out
    assert "ship the parser" in out
    assert "✓" in out


# ---------------------------------------------------------------------------
# done / rm / edit / log
# ---------------------------------------------------------------------------


def test_done_matches_an_id_prefix_and_logs_the_estimate(
    cfg: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    created = add(capsys, "ship the parser 30m")

    cli.main(["done", created.id[:4]])
    out = capsys.readouterr().out

    assert "ship the parser" in out
    assert "30m logged" in out
    assert item_by_id(cfg.db_path, created.id).state == "DONE"  # type: ignore[union-attr]


def test_done_matches_a_unique_substring_and_takes_minutes(
    cfg: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    created = add(capsys, "ship the parser 30m")

    cli.main(["done", "pars", "--minutes", "12"])
    assert "12m logged" in capsys.readouterr().out
    assert item_by_id(cfg.db_path, created.id).state == "DONE"  # type: ignore[union-attr]

    store = Store(cfg.db_path)
    try:
        move = store.moves_for_day(datetime.now().date())[-1]
    finally:
        store.close()
    assert move.minutes == 12


def test_done_on_a_repeating_item_rolls_it_forward(
    cfg: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    created = add(capsys, "gym every mon,wed 18:00")

    cli.main(["done", created.id])
    out = capsys.readouterr().out

    assert "↻ next" in out
    after = item_by_id(cfg.db_path, created.id)
    assert after is not None
    assert after.state == "TODO"
    assert after.due is not None and after.due > created.due  # type: ignore[operator]


@pytest.mark.parametrize(
    ("query", "message"),
    (("nothing like this", "no match"), ("thing", "ambiguous")),
)
def test_done_explains_an_unresolved_query(
    cfg: Config, capsys: pytest.CaptureFixture[str], query: str, message: str
) -> None:
    add(capsys, "thing one")
    add(capsys, "thing two")

    with pytest.raises(SystemExit) as excinfo:
        cli.main(["done", query])

    assert message in str(excinfo.value.code)


def test_rm_removes_and_then_reports_not_found(
    cfg: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    created = add(capsys, "delete me")

    cli.main(["rm", created.id[:4]])
    assert "removed delete me" in capsys.readouterr().out
    assert item_by_id(cfg.db_path, created.id) is None

    with pytest.raises(SystemExit) as excinfo:
        cli.main(["rm", created.id])
    assert "no match" in str(excinfo.value.code)


def test_edit_keeps_a_schedule_that_was_not_retyped(
    cfg: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    created = add(capsys, "dentist tomorrow 14:00 45m")

    cli.main(["edit", created.id[:4], "tooth", "doctor", "60m"])
    assert "tooth doctor" in capsys.readouterr().out

    after = item_by_id(cfg.db_path, created.id)
    assert after is not None
    assert after.title == "tooth doctor"
    assert after.minutes == 60
    assert after.due == created.due


def test_log_writes_minutes_and_receipt_counts_them(
    cfg: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    cli.main(["log", "25", "wrote", "the", "parser"])
    assert "logged 25m · wrote the parser" in capsys.readouterr().out

    cli.main(["receipt"])
    out = capsys.readouterr().out

    assert "last 7 days" in out
    assert "1 move" in out
    assert "25m" in out
    assert f"{datetime.now():%a %d %b}" in out


def test_receipt_empty_state(cfg: Config, capsys: pytest.CaptureFixture[str]) -> None:
    cli.main(["receipt"])
    assert "nothing logged yet" in capsys.readouterr().out


def test_receipt_needs_no_colour(cfg: Config, capsys: pytest.CaptureFixture[str]) -> None:
    cli.main(["log", "30", "deep", "work"])
    capsys.readouterr()

    cli.main(["receipt"])
    out = capsys.readouterr().out

    assert not ANSI.search(out)
    assert "▁" not in out and "█" not in out


# ---------------------------------------------------------------------------
# now / focus
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("argv", (["now"], ["--brief"]))
def test_now_is_one_script_friendly_line(
    cfg: Config, capsys: pytest.CaptureFixture[str], argv: list[str]
) -> None:
    cli.main(["done", "apply"])  # the daily nudge would win focus
    capsys.readouterr()
    add(capsys, "write the spec 45m")

    cli.main(argv)
    lines = capsys.readouterr().out.splitlines()

    assert len(lines) == 1
    assert lines[0].startswith("NOW  ")
    assert "45m" in lines[0]
    assert "next in line" in lines[0]
    assert not ANSI.search(lines[0])


def test_now_names_the_next_event(cfg: Config, capsys: pytest.CaptureFixture[str]) -> None:
    cli.main(["cal", "add", "Standup", "--at", "23:59", "--for", "10"])
    capsys.readouterr()

    cli.main(["now"])
    out = capsys.readouterr().out

    if datetime.now().hour < 23:
        assert "Standup at 23:59" in out


def test_focus_prints_the_move_and_the_hint(
    cfg: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    cli.main(["done", "apply"])  # the daily nudge would win focus
    capsys.readouterr()
    add(capsys, "write the spec 45m")

    cli.main(["focus", "--for", "30"])
    lines = capsys.readouterr().out.splitlines()

    assert len(lines) == 2
    assert lines[0].startswith("FOCUS  write the spec · 30 min")
    assert "press f in helm" in lines[1]


def test_focus_empty_state(cfg: Config, capsys: pytest.CaptureFixture[str]) -> None:
    # The daily nudge is always seeded; remove it to reach the empty state.
    cli.main(["rm", "apply"])
    capsys.readouterr()

    cli.main(["focus"])
    out = capsys.readouterr().out

    assert "FOCUS  — nothing queued" in out
    assert "press f in helm" in out


# ---------------------------------------------------------------------------
# aliases: cal and task
# ---------------------------------------------------------------------------


def test_cal_add_list_rm_round_trip(cfg: Config, capsys: pytest.CaptureFixture[str]) -> None:
    today = datetime.now().date()

    cli.main(["cal", "add", "Dentist", "--at", "14:00", "--for", "60"])
    out = capsys.readouterr().out
    match = re.match(r"added (\w+): (\d{4}-\d{2}-\d{2}) 14:00 Dentist \(60m\)", out)
    assert match, out
    event_id, day = match.groups()
    assert day == today.isoformat()

    event = item_by_id(cfg.db_path, event_id)
    assert event is not None
    assert event.kind == "event"
    assert event.minutes == 60
    assert event.due is not None
    assert event.due.hour == 14 and event.due.date() == today

    cli.main(["cal", "list"])
    listing = capsys.readouterr().out
    assert event_id in listing and "14:00" in listing and "Dentist" in listing

    cli.main(["cal", "rm", event_id])
    assert "removed Dentist" in capsys.readouterr().out
    assert item_by_id(cfg.db_path, event_id) is None


def test_cal_add_rejects_a_bad_time(cfg: Config) -> None:
    with pytest.raises(SystemExit) as excinfo:
        cli.main(["cal", "add", "Dentist", "--at", "quarter past"])

    assert "bad time" in str(excinfo.value.code)


def test_task_add_list_are_aliases_onto_the_agenda(
    cfg: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    cli.main(["task", "add", "ship", "the", "weather", "pane"])
    assert "ship the weather pane" in capsys.readouterr().out

    cli.main(["task", "list"])
    assert "ship the weather pane" in capsys.readouterr().out

    # No markdown is written: the agenda is the source of truth now.
    assert not cfg.tasks_path.exists()


# ---------------------------------------------------------------------------
# note / init
# ---------------------------------------------------------------------------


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
    assert str(note) in out


def test_init_writes_a_config_with_absolute_paths(
    cfg: Config, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    target = Path.home() / ".config" / "helm" / "config.toml"
    assert not target.exists()

    cli.main(["init"])
    out = capsys.readouterr().out

    assert target.exists()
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


def test_doctor_reports_paths_database_and_source_health(
    cfg: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    cfg.tasks_path.write_text("- [ ] one\n- [x] two\n", encoding="utf-8")
    cfg.progress_path.write_text("| [x] | 0.1 | intro |\n", encoding="utf-8")

    cli.main(["doctor"])
    out = capsys.readouterr().out

    assert re.search(r"^config\s+\S", out, re.MULTILINE)
    assert re.search(r"^database\s+\S", out, re.MULTILINE)
    assert str(cfg.db_path) in out
    for name in ("tasks", "learning", "inbox", "git", "weather"):
        assert re.search(rf"^{name}\s+\S", out, re.MULTILINE), name
    assert "1 open · 1 done" in out
    assert "1/1 lessons" in out


def test_doctor_does_not_open_the_tui(
    cfg: Config, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("doctor must not launch the TUI")

    monkeypatch.setattr("helm.app.HelmApp", refuse)
    cli.main(["doctor"])
    assert "database" in capsys.readouterr().out


# ---------------------------------------------------------------------------
# startup and failure paths
# ---------------------------------------------------------------------------


def test_bare_invocation_without_a_tty_prints_now_and_a_hint(
    cfg: Config, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "is_tty", lambda *args, **kwargs: False)

    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("the TUI must not launch without a terminal")

    monkeypatch.setattr("helm.app.HelmApp", refuse)

    cli.main([])
    lines = capsys.readouterr().out.splitlines()

    assert len(lines) == 2
    assert lines[0].startswith("NOW  ")
    assert "terminal" in lines[1]


def test_demo_never_writes_the_real_database(
    cfg: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    cli.main(["--demo", "add", "sample thing 20m"])
    assert "sample thing" in capsys.readouterr().out
    assert not cfg.db_path.exists()

    cli.main(["--demo", "list"])
    out = capsys.readouterr().out
    assert "sample thing" not in out  # a fresh in-memory store per run


@pytest.mark.parametrize("argv", (["bogus"], ["--nope"], ["bogus", "list"]))
def test_parser_rejects_unknown_input(
    cfg: Config, capsys: pytest.CaptureFixture[str], argv: list[str]
) -> None:
    with pytest.raises(SystemExit) as excinfo:
        cli.main(argv)

    assert excinfo.value.code == 2
    assert capsys.readouterr().err
