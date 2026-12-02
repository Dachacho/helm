from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from rich.console import Console

from .config import Config, load_config
from .flow import build_state, fetch_weather
from .state import State, fake_state
from .store import Store
from .term import color_mode, is_tty
from .textutil import humanize_age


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


#: Flags that describe the run, not the command. Accepted before or after a subcommand,
#: so `helm now --demo` and `helm --demo now` mean the same thing.
GLOBAL_FLAGS: tuple[tuple[str, dict[str, object]], ...] = (
    (
        "--dump-state",
        {"action": "store_true", "dest": "dump_state", "help": "print State as JSON"},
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
        description="A terminal cockpit for the day: now, next, today.",
    )
    parser.add_argument("--version", action="version", version="helm 0.2.1")
    _add_global_flags(parser)
    sub = parser.add_subparsers(dest="cmd")

    trailing = argparse.ArgumentParser(add_help=False)
    _add_global_flags(trailing, inherit=True)

    def command(
        container: argparse._SubParsersAction, name: str, **kwargs: object
    ) -> argparse.ArgumentParser:
        return container.add_parser(name, parents=[trailing], **kwargs)

    command(sub, "now", help="one-line answer for mid-day")

    cal = command(sub, "cal", help="local agenda")
    cal_sub = cal.add_subparsers(dest="cal_cmd")
    add = command(cal_sub, "add")
    add.add_argument("title")
    add.add_argument("--at", required=True)
    add.add_argument("--for", dest="duration", type=int, default=30)
    list_parser = command(cal_sub, "list")
    list_parser.add_argument("--today", action="store_true", help="today only (the default)")
    rm = command(cal_sub, "rm")
    rm.add_argument("id")

    command(sub, "weather", help="fetch and cache the weather")

    task = command(sub, "task", help="tasks.md")
    task_sub = task.add_subparsers(dest="task_cmd")
    task_add = command(task_sub, "add")
    task_add.add_argument("title")
    command(task_sub, "list")

    note = command(sub, "note", help="write to the inbox")
    note.add_argument("note", metavar="text", help="the note to write")

    init = command(sub, "init", help="write a config with absolute paths")
    init.add_argument("--force", action="store_true", help="overwrite an existing config")

    command(sub, "doctor", help="show where every source comes from")

    return parser


def _open(argv: list[str] | None) -> tuple[argparse.Namespace, Config, Store]:
    args = build_parser().parse_args(argv)
    cfg = load_config()
    # Demo mode must never touch the real database or source files.
    store = Store(Path(":memory:")) if args.demo else Store(cfg.db_path)
    return args, cfg, store


def main(argv: list[str] | None = None) -> None:
    args, cfg, store = _open(argv)
    state: State | None = None

    def get_state() -> State:
        nonlocal state
        if state is None:
            state = fake_state() if args.demo else build_state(cfg, store)
        return state

    if args.dump_state:
        print(json.dumps(asdict(get_state()), indent=2, default=str))
        store.close()
        return

    if args.cmd == "cal":
        _cal(args, store)
        store.close()
        return

    if args.cmd == "weather":
        current, detail = fetch_weather(cfg)
        if current != "—":
            store.cache_set("weather.current", current)
            store.cache_set("weather.detail", detail)
        print(f"{current} · {detail}")
        store.close()
        return

    if args.cmd == "task":
        _task(args, cfg)
        store.close()
        return

    if args.cmd == "note":
        from .flow import add_note

        path = add_note(cfg.inbox_path, args.note)
        print(f"noted {path}")
        store.close()
        return

    if args.cmd == "init":
        _init(args, cfg)
        store.close()
        return

    if args.cmd == "doctor":
        _doctor(cfg, get_state())
        store.close()
        return

    if args.cmd == "now" or args.brief:
        print(_brief_line(get_state()))
        store.close()
        return

    if args.preview:
        _preview(args, get_state())
        store.close()
        return

    if not is_tty() and not args.demo:
        print(_brief_line(get_state()))
        print("(helm needs a terminal for the full screen)")
        store.close()
        return

    from .app import HelmApp
    from .render import MONO

    if args.demo:
        tui = HelmApp(get_state(), None, None)
    else:
        tui = HelmApp(get_state(), cfg, store)
    if args.no_color:
        tui.palette = MONO
    tui.run()


def _brief_line(state: State) -> str:
    action = state.do_now
    if action is None:
        return 'NOW  — nothing pending · add one: helm task add "…"'
    parts = [f"NOW  {action.title}"]
    if action.minutes:
        parts.append(f"{action.minutes}m")
    parts.append(action.reason)
    if state.current_event:
        parts.append(f"{state.current_event.title} until {state.current_event.end:%H:%M}")
    return " · ".join(parts)


def _preview(args: argparse.Namespace, state: State) -> None:
    from .render import DARK, MONO, render_screen

    width, height = parse_size(args.preview)
    palette = MONO if args.no_color or color_mode().value == "none" else DARK
    console = Console(width=width, height=height, color_system=None if palette is MONO else "auto")
    console.print(render_screen(state, width, height, palette=palette))


def _cal(args: argparse.Namespace, store: Store) -> None:
    if args.cal_cmd == "add":
        start = parse_when(args.at)
        event_id = store.add_event(args.title, start, args.duration)
        print(f"added {event_id}: {start:%Y-%m-%d %H:%M} {args.title} ({args.duration}m)")
        return
    if args.cal_cmd == "rm":
        print("removed" if store.delete_event(args.id) else "not found")
        return
    today = datetime.now().date()
    events = store.events_for_day(today)
    if not events:
        print("— nothing today")
        return
    for event in events:
        print(f"{event.id}  {event.start:%H:%M}  {event.title}  {event.duration_min}m")


def _task(args: argparse.Namespace, cfg: Config) -> None:
    from .flow import add_task, parse_tasks

    if args.task_cmd == "add":
        add_task(cfg.tasks_path, args.title)
        print("added task")
        return
    tasks = parse_tasks(cfg.tasks_path)
    if not tasks:
        print("— no tasks")
        return
    for task in tasks:
        box = "x" if task.done else " "
        print(f"[{box}] {task.title}")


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


def _doctor(cfg: Config, state: State) -> None:
    path = Path.home() / ".config" / "helm" / "config.toml"
    print(f"config     {path}{'' if path.exists() else '  (missing · defaults)'}")
    print(f"tasks      {cfg.tasks_path}")
    print(f"learning   {cfg.progress_path}")
    print(f"inbox      {cfg.inbox_path}")
    print(f"database   {cfg.db_path}")
    print()
    for name in ("agenda", "tasks", "learning", "inbox", "commits", "weather"):
        source = state.sources.get(name)
        if source is None:
            print(f"{name:<10} unknown")
            continue
        if source.ok:
            age = "fresh" if source.age_seconds in (None, 0) else humanize_age(source.age_seconds)
            print(f"{name:<10} ok · {age}")
        else:
            print(f"{name:<10} unavailable · {source.error or 'error'}")
    print()
    print(f"now        {_brief_line(state)}")


if __name__ == "__main__":
    main()
