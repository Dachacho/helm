"""helm from the shell: add, list, finish, log, receipt, one line, preview.

The TUI is the product; this module is the same product without a terminal.
Every write goes through `editor.service.Agenda`, so the CLI and the app can
never disagree about what is queued.
"""

from __future__ import annotations

import argparse
import json
import time
from collections.abc import Callable
from dataclasses import asdict
from datetime import datetime, timedelta
from pathlib import Path

from rich.console import Console

from .config import Config, load_config
from .editor.model import Item, View
from .editor.parse import format_when
from .editor.service import Agenda
from .flow import (
    build_state,
    fetch_weather,
    git_commits,
    inbox_stats,
    parse_progress,
    parse_tasks,
)
from .state import State, fake_state
from .store import Store
from .term import color_mode, is_tty
from .textutil import humanize_age

VERSION = "0.3.0"

#: One glyph per state, so a plain `helm list` reads like the screen.
STATE_BOX = {"TODO": "○", "NEXT": "◐", "WAIT": "◌", "SOMEDAY": "◌", "DONE": "✓"}

#: Demo commands must not read the real `tasks.md` even when seeding, so they get
#: config paths that cannot exist.
DEMO_CONFIG = Config(
    tasks_path=Path("/nonexistent/tasks.md"),
    progress_path=Path("/nonexistent/PROGRESS.md"),
    inbox_path=Path("/nonexistent/inbox"),
    db_path=Path(":memory:"),
)


# ---------------------------------------------------------------------------
# small parsers
# ---------------------------------------------------------------------------


def parse_when(value: str) -> datetime:
    now = datetime.now()
    for fmt in ("%Y-%m-%d %H:%M", "%H:%M"):
        try:
            parsed = datetime.strptime(value, fmt)
            if fmt == "%H:%M":
                parsed = now.replace(
                    hour=parsed.hour, minute=parsed.minute, second=0, microsecond=0
                )
            return parsed.replace(microsecond=0)
        except ValueError:
            continue
    raise SystemExit(f"bad time: {value!r} (use 'HH:MM' or 'YYYY-MM-DD HH:MM')")


def parse_size(value: str) -> tuple[int, int]:
    try:
        width, height = (int(part) for part in value.lower().split("x", 1))
        if width < 20 or height < 10:
            raise ValueError
        return width, height
    except ValueError:
        raise SystemExit(f"bad size: {value!r} (use WxH, e.g. 80x24)")


def span(minutes: int) -> str:
    hours, mins = divmod(max(0, minutes), 60)
    if hours and mins:
        return f"{hours}h{mins:02d}"
    if hours:
        return f"{hours}h"
    return f"{mins}m"


# ---------------------------------------------------------------------------
# parser
# ---------------------------------------------------------------------------

#: Flags that describe the run, not the command. Accepted before or after a subcommand,
#: so `helm now --demo` and `helm --demo now` mean the same thing.
GLOBAL_FLAGS: tuple[tuple[str, dict[str, object]], ...] = (
    (
        "--dump-state",
        {"action": "store_true", "dest": "dump_state", "help": "print the legacy State as JSON"},
    ),
    (
        "--dump-view",
        {"action": "store_true", "dest": "dump_view", "help": "print the editor View as JSON"},
    ),
    ("--demo", {"action": "store_true", "dest": "demo", "help": "run with sample data"}),
    (
        "--preview",
        {"metavar": "WxH", "dest": "preview", "help": "print the screen at a fixed size"},
    ),
    (
        "--no-color",
        {"action": "store_true", "dest": "no_color", "help": "plain text, no accent colour"},
    ),
    ("--brief", {"action": "store_true", "dest": "brief", "help": "one line for the shell prompt"}),
)


def _add_global_flags(parser: argparse.ArgumentParser, *, inherit: bool = False) -> None:
    """Add the run flags. Subparsers use SUPPRESS so they never clobber the outer value."""
    for flags, kwargs in GLOBAL_FLAGS:
        extra = {"default": argparse.SUPPRESS} if inherit else {}
        parser.add_argument(flags, **{**kwargs, **extra})


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="helm",
        description="The terminal tab you open before Twitter.",
    )
    parser.add_argument("--version", action="version", version=f"helm {VERSION}")
    _add_global_flags(parser)
    sub = parser.add_subparsers(dest="cmd")

    trailing = argparse.ArgumentParser(add_help=False)
    _add_global_flags(trailing, inherit=True)

    def command(
        container: argparse._SubParsersAction, name: str, **kwargs: object
    ) -> argparse.ArgumentParser:
        return container.add_parser(name, parents=[trailing], **kwargs)

    command(sub, "now", help="one line: the move, minutes, reason, next event")

    add = command(sub, "add", help="add from plain language")
    add.add_argument("text", nargs="+", metavar="text")

    listing = command(sub, "list", help="the agenda: id, state, due, title, minutes")
    listing.add_argument("--all", action="store_true", help="include finished items")

    done = command(sub, "done", help="finish an item and log its minutes")
    done.add_argument("query", help="id prefix, exact title, or part of a title")
    done.add_argument(
        "-m", "--minutes", type=int, default=None, help="minutes spent (default: the estimate)"
    )

    rm = command(sub, "rm", help="delete an item")
    rm.add_argument("query")

    edit = command(sub, "edit", help="retitle or reschedule an item")
    edit.add_argument("query")
    edit.add_argument("text", nargs="+", metavar="text")

    log = command(sub, "log", help="log minutes without an item")
    log.add_argument("minutes", type=int)
    log.add_argument("title", nargs="+")

    command(sub, "receipt", help="the last seven days: moves and minutes")

    focus = command(sub, "focus", help="the one move, without the screen")
    focus.add_argument("--for", dest="minutes", type=int, default=None, help="minutes to show")

    cal = command(sub, "cal", help="agenda alias: add/list/rm")
    cal_sub = cal.add_subparsers(dest="cal_cmd")
    cal_add = command(cal_sub, "add")
    cal_add.add_argument("title")
    cal_add.add_argument("--at", required=True)
    cal_add.add_argument("--for", dest="duration", type=int, default=30)
    cal_list = command(cal_sub, "list")
    cal_list.add_argument("--today", action="store_true", help="today only (the default)")
    cal_rm = command(cal_sub, "rm")
    cal_rm.add_argument("query")

    task = command(sub, "task", help="agenda alias: add/list")
    task_sub = task.add_subparsers(dest="task_cmd")
    task_add = command(task_sub, "add")
    task_add.add_argument("title", nargs="+", metavar="text")
    command(task_sub, "list")

    note = command(sub, "note", help="write to the inbox")
    note.add_argument("note", metavar="text", help="the note to write")

    init = command(sub, "init", help="write a config with absolute paths")
    init.add_argument("--force", action="store_true", help="overwrite an existing config")

    command(sub, "doctor", help="show config paths, the database and source health")
    command(sub, "weather", help="fetch and cache the weather")

    return parser


# ---------------------------------------------------------------------------
# entry
# ---------------------------------------------------------------------------


def _open(argv: list[str] | None) -> tuple[argparse.Namespace, Config, Store]:
    args = build_parser().parse_args(argv)
    cfg = load_config()
    # Demo mode must never touch the real database or source files.
    store = Store(Path(":memory:")) if args.demo else Store(cfg.db_path)
    return args, cfg, store


def main(argv: list[str] | None = None) -> None:
    args, cfg, store = _open(argv)
    try:
        _run(args, cfg, store)
    finally:
        store.close()


def _run(args: argparse.Namespace, cfg: Config, store: Store) -> None:
    if args.dump_state:
        print(json.dumps(asdict(_legacy_state(args, cfg, store)), indent=2, default=str))
        return

    if args.dump_view:
        print(json.dumps(asdict(_view(args, cfg, store)), indent=2, default=str))
        return

    # Commands that do not touch the agenda must not seed or read it.
    if args.cmd == "weather":
        current, detail = fetch_weather(cfg)
        if current != "—":
            store.cache_set("weather.current", current)
            store.cache_set("weather.detail", detail)
        print(f"{current} · {detail}")
        return
    if args.cmd == "note":
        from .flow import add_note

        print(f"noted {add_note(cfg.inbox_path, args.note)}")
        return
    if args.cmd == "init":
        _init(args, cfg)
        return
    if args.cmd == "doctor":
        _doctor(DEMO_CONFIG if args.demo else cfg, store, demo=args.demo)
        return

    agenda = _agenda(args, cfg, store)

    if args.cmd == "add":
        _add(agenda, " ".join(args.text))
        return
    if args.cmd == "list":
        _list(agenda, now=datetime.now(), include_done=args.all)
        return
    if args.cmd == "done":
        _done(agenda, args.query, args.minutes)
        return
    if args.cmd == "rm":
        _rm(agenda, args.query)
        return
    if args.cmd == "edit":
        _edit(agenda, args.query, " ".join(args.text))
        return
    if args.cmd == "log":
        _log(agenda, args.minutes, " ".join(args.title))
        return
    if args.cmd == "receipt":
        _receipt(agenda)
        return
    if args.cmd == "focus":
        _focus(agenda, args.minutes)
        return
    if args.cmd == "cal":
        _cal(args, agenda)
        return
    if args.cmd == "task":
        _task(args, agenda)
        return

    if args.cmd == "now" or args.brief:
        print(_now_line(agenda))
        return

    if args.preview:
        _preview(args, agenda)
        return

    if not is_tty() and not args.demo:
        print(_now_line(agenda))
        print("(helm needs a terminal for the full screen)")
        return

    from .app import HelmApp
    from .render import MONO

    # The lead owns app.py; it takes (state, config, store) as it does today.
    # `state` is gone in v2, so the app builds its own View from the store.
    tui = HelmApp(None, None, None) if args.demo else HelmApp(None, cfg, store)
    if args.no_color:
        tui.palette = MONO
    tui.run()


# ---------------------------------------------------------------------------
# views
# ---------------------------------------------------------------------------


def _agenda(args: argparse.Namespace, cfg: Config, store: Store) -> Agenda:
    return Agenda(store, DEMO_CONFIG if args.demo else cfg)


def _legacy_state(args: argparse.Namespace, cfg: Config, store: Store) -> State:
    return fake_state() if args.demo else build_state(cfg, store)


def _view(args: argparse.Namespace, cfg: Config, store: Store) -> View:
    if args.demo:
        from .editor.demo import demo_view

        return demo_view()
    return Agenda(store, cfg).view()


def _next_event(view: View) -> str | None:
    for row in view.agenda:
        if row.kind != "event" or row.due is None:
            continue
        end = row.due + timedelta(minutes=row.minutes or 30)
        if end <= view.now:
            continue
        if row.due <= view.now:
            return f"{row.title} until {end:%H:%M}"
        return f"{row.title} at {row.due:%H:%M}"
    return None


def _now_line(agenda: Agenda) -> str:
    view = agenda.view()
    focus = view.focus
    if focus is None:
        return 'NOW  — nothing queued · add one: helm add "…"'
    parts = [f"NOW  {focus.title}", f"{focus.minutes}m", focus.reason]
    nxt = _next_event(view)
    if nxt:
        parts.append(nxt)
    return " · ".join(parts)


# ---------------------------------------------------------------------------
# lookup
# ---------------------------------------------------------------------------


def _resolve(agenda: Agenda, query: str) -> Item:
    """id prefix first, then exact title, then a unique substring."""
    items = agenda.items()
    needle = query.strip().lower()
    attempts = (
        [item for item in items if item.id.lower().startswith(needle)],
        [item for item in items if item.title.lower() == needle],
        [item for item in items if needle and needle in item.title.lower()],
    )
    for matches in attempts:
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            listing = "\n  ".join(f"{item.id}  {item.title}" for item in matches[:8])
            raise SystemExit(f"ambiguous {query!r} · {len(matches)} match:\n  {listing}")
    raise SystemExit(f"no match for {query!r} · try: helm list")


# ---------------------------------------------------------------------------
# commands
# ---------------------------------------------------------------------------


def _add(agenda: Agenda, text: str) -> None:
    item = agenda.add(text)
    if item is None:
        raise SystemExit("nothing to add")
    when = format_when(item.due, item.all_day, datetime.now())
    extra = f" · {item.minutes}m" if item.minutes else ""
    print(f"added {item.id}: {item.title} · {when}{extra}")


def _list(agenda: Agenda, *, now: datetime, include_done: bool = False) -> None:
    items = agenda.store.list_items(include_done=include_done)
    if not items:
        print('— nothing queued · add one: helm add "…"')
        return
    for item in sorted(items, key=lambda item: _list_key(item, now)):
        box = STATE_BOX.get(item.state, "○")
        if item.due is not None and item.due < now and item.state != "DONE" and not item.all_day:
            box = "!"
        when = format_when(item.due, item.all_day, now)
        line = f"{item.id}  {box}  {when:<16}  {item.title}"
        for tag in item.tags:
            line += f"  #{tag}"
        if item.minutes:
            line += f"  {item.minutes}m"
        print(line)


def _list_key(item: Item, now: datetime) -> tuple[int, datetime, str]:
    """Today first, then overdue, then ahead, then someday; finished last."""
    if item.state == "DONE":
        return (4, item.due or datetime.max, item.title.lower())
    if item.due is None:
        return (3, datetime.max, item.title.lower())
    day = item.due.date()
    if day == now.date():
        return (0, item.due, item.title.lower())
    if day < now.date():
        return (1, item.due, item.title.lower())
    return (2, item.due, item.title.lower())


def _done(agenda: Agenda, query: str, minutes: int | None) -> None:
    item = _resolve(agenda, query)
    logged = item.minutes if minutes is None else minutes
    agenda.complete(item.id, minutes)
    print(f"done {item.title} · {max(0, logged or 0)}m logged")
    after = agenda.get(item.id)
    if after is not None and after.state != "DONE":
        print(f"↻ next {format_when(after.due, after.all_day, datetime.now()).lower()}")


def _rm(agenda: Agenda, query: str) -> None:
    item = _resolve(agenda, query)
    if agenda.delete(item.id):
        print(f"removed {item.title}")
    else:
        raise SystemExit(f"not found: {query!r}")


def _edit(agenda: Agenda, query: str, text: str) -> None:
    item = _resolve(agenda, query)
    updated = agenda.update(item.id, text)
    if updated is None:
        raise SystemExit(f"not found: {query!r}")
    when = format_when(updated.due, updated.all_day, datetime.now())
    print(f"updated {updated.id}: {updated.title} · {when}")


def _log(agenda: Agenda, minutes: int, title: str) -> None:
    if minutes < 0:
        raise SystemExit("minutes cannot be negative")
    agenda.log(title, minutes)
    print(f"logged {minutes}m · {title}")


def _receipt(agenda: Agenda) -> None:
    receipt = agenda.receipt()
    if receipt.moves == 0:
        print("last 7 days  ·  nothing logged yet — f starts a timer")
        return
    print("last 7 days")
    today = datetime.now().date().isoformat()
    for cell in receipt.days:
        day = datetime.fromisoformat(cell.iso)
        mark = "today" if cell.iso == today else ""
        if cell.moves:
            moves = f"{cell.moves} move" if cell.moves == 1 else f"{cell.moves} moves"
            body = f"{moves:<9} {span(cell.minutes):>6}"
        else:
            body = "—"
        print(f"  {day:%a %d %b}   {body}   {mark}".rstrip())
    total = f"{receipt.moves} move" if receipt.moves == 1 else f"{receipt.moves} moves"
    print(f"total          {total} · {span(receipt.minutes)}")
    if receipt.best is not None:
        best = datetime.fromisoformat(receipt.best.iso)
        print(f"best           {best:%a %d %b} · {span(receipt.best.minutes)}")


def _focus(agenda: Agenda, minutes: int | None) -> None:
    view = agenda.view()
    focus = view.focus
    if focus is None:
        print('FOCUS  — nothing queued · add one: helm add "…"')
    else:
        block = minutes or focus.minutes
        print(f"FOCUS  {focus.title} · {block} min · {focus.reason}")
    print("       press f in helm to start the timer")


def _cal(args: argparse.Namespace, agenda: Agenda) -> None:
    if args.cal_cmd == "add":
        start = parse_when(args.at)
        item = _add_event(agenda, args.title, start, args.duration)
        print(
            f"added {item.id}: {start:%Y-%m-%d %H:%M} {item.title} ({args.duration}m)"
        )
        return
    if args.cal_cmd == "rm":
        _rm(agenda, args.query)
        return
    _list(agenda, now=datetime.now())


def _add_event(agenda: Agenda, title: str, start: datetime, minutes: int) -> Item:
    """An event has an exact start, so it is added by clock, not by prose.

    It still goes through `Agenda.add`, which parses the explicit date and
    estimate back out and records the undo entry; only `kind` needs setting.
    """
    item = agenda.add(f"{title} {start:%Y-%m-%d %H:%M} {minutes}m")
    if item is None:
        raise SystemExit("nothing to add")
    agenda.store.update_item(item.id, kind="event")
    return agenda.get(item.id) or item


def _task(args: argparse.Namespace, agenda: Agenda) -> None:
    if args.task_cmd == "add":
        _add(agenda, " ".join(args.title))
        return
    _list(agenda, now=datetime.now())


# ---------------------------------------------------------------------------
# preview
# ---------------------------------------------------------------------------


def _preview(args: argparse.Namespace, agenda: Agenda) -> None:
    from .theme import DARK, MONO
    from .ui import render_view

    width, height = parse_size(args.preview)
    view = _view(args, agenda.cfg, agenda.store)
    palette = MONO if args.no_color or color_mode().value == "none" else DARK
    console = Console(
        width=width, height=height, color_system=None if palette is MONO else "auto"
    )
    console.print(render_view(view, width, height, palette=palette))


# ---------------------------------------------------------------------------
# config, doctor
# ---------------------------------------------------------------------------


def _init(args: argparse.Namespace, cfg: Config) -> None:
    path = Path.home() / ".config" / "helm" / "config.toml"
    if path.exists() and not args.force:
        raise SystemExit(f"config already exists: {path} (use --force to overwrite)")
    path.parent.mkdir(parents=True, exist_ok=True)
    base = Path.cwd()
    body = f"""[weather]
latitude = {cfg.latitude}
longitude = {cfg.longitude}
label = "{cfg.weather_label}"

[day]
start = "{cfg.day_start}"
end = "{cfg.day_end}"

[paths]
tasks = "{(base / "tasks.md").resolve()}"
progress = "{(base / "PROGRESS.md").resolve()}"
inbox = "{(base / "inbox").resolve()}"
db = "{cfg.db_path.expanduser().resolve()}"

[refresh]
seconds = {cfg.refresh_seconds}
"""
    path.write_text(body, encoding="utf-8")
    print(f"wrote {path}")


def _age(path: Path) -> str:
    if not path.exists():
        return "missing"
    return f"{humanize_age(time.time() - path.stat().st_mtime)} old"


def _health(name: str, where: str, describe: Callable[[], str]) -> None:
    try:
        detail = describe()
    except Exception as exc:  # noqa: BLE001 - one bad source must not hide the rest
        detail = f"unavailable · {exc}"
    print(f"{name:<10} {where}  · {detail}")


def _doctor(cfg: Config, store: Store, *, demo: bool) -> None:
    config_path = Path.home() / ".config" / "helm" / "config.toml"
    tail = "" if config_path.exists() else "  (missing · defaults)"
    database = "(in memory · demo)" if demo else str(cfg.db_path)
    count = store.item_count()
    print(f"config     {config_path}{tail}")
    print(f"database   {database}  · {count} {'item' if count == 1 else 'items'}")
    print()

    def tasks() -> str:
        rows = parse_tasks(cfg.tasks_path)
        if not cfg.tasks_path.exists():
            return "missing · empty queue"
        open_count = sum(1 for task in rows if not task.done)
        if not rows:
            return f"ok · no tasks · {_age(cfg.tasks_path)}"
        return f"ok · {open_count} open · {len(rows) - open_count} done · {_age(cfg.tasks_path)}"

    def learning() -> str:
        progress = parse_progress(cfg.progress_path)
        if not cfg.progress_path.exists():
            return "missing · no lessons"
        if not progress.total:
            return f"ok · no rows · {_age(cfg.progress_path)}"
        nxt = f" · next {progress.next_id}" if progress.next_id else ""
        return f"ok · {progress.done}/{progress.total} lessons{nxt} · {_age(cfg.progress_path)}"

    def inbox() -> str:
        if not cfg.inbox_path.exists():
            return "missing · empty"
        stats = inbox_stats(cfg.inbox_path)
        if not stats.count:
            return f"ok · empty · {_age(cfg.inbox_path)}"
        return f"ok · {stats.count} items · oldest {stats.oldest_days}d · {_age(cfg.inbox_path)}"

    def commits() -> str:
        repo = cfg.tasks_path.parent
        count = git_commits(repo)
        if count is None:
            return "unavailable · not a git repo"
        return f"ok · {count} commits this week · {repo}"

    def weather() -> str:
        current = store.cache_get("weather.current")
        if not current:
            return "unavailable · run helm weather"
        age = store.cache_age_seconds("weather.current")
        return f"ok · {current} · {humanize_age(age or 0)} old"

    _health("tasks", str(cfg.tasks_path), tasks)
    _health("learning", str(cfg.progress_path), learning)
    _health("inbox", str(cfg.inbox_path), inbox)
    _health("git", str(cfg.tasks_path.parent), commits)
    _health("weather", "cache", weather)


if __name__ == "__main__":
    main()
