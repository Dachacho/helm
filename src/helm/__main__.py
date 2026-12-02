from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from .app import HelmApp
from .config import load_config
from .flow import build_state, fetch_weather
from .store import Store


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


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="helm")
    parser.add_argument("--dump-state", action="store_true", help="print State as JSON")
    sub = parser.add_subparsers(dest="cmd")

    cal = sub.add_parser("cal", help="local agenda")
    cal_sub = cal.add_subparsers(dest="cal_cmd")
    add = cal_sub.add_parser("add")
    add.add_argument("title")
    add.add_argument("--at", required=True)
    add.add_argument("--for", dest="duration", type=int, default=30)
    list_parser = cal_sub.add_parser("list")
    list_parser.add_argument("--today", action="store_true")
    rm = cal_sub.add_parser("rm")
    rm.add_argument("id")

    sub.add_parser("weather", help="fetch and cache the weather")

    task = sub.add_parser("task", help="tasks.md")
    task_sub = task.add_subparsers(dest="task_cmd")
    task_add = task_sub.add_parser("add")
    task_add.add_argument("title")

    note = sub.add_parser("note", help="write to the inbox")
    note.add_argument("text")

    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    cfg = load_config()
    store = Store(cfg.db_path)

    if args.dump_state:
        state = build_state(cfg, store)
        print(json.dumps(asdict(state), indent=2, default=str))
        return

    if args.cmd == "cal":
        if args.cal_cmd == "add":
            start = parse_when(args.at)
            event_id = store.add_event(args.title, start, args.duration)
            print(f"added {event_id}: {start:%Y-%m-%d %H:%M} {args.title}")
        elif args.cal_cmd == "list":
            for event in store.events_for_day(datetime.now().date()):
                print(f"{event.id}  {event.start:%H:%M}  {event.title}  {event.duration_min}m")
        elif args.cal_cmd == "rm":
            print("removed" if store.delete_event(args.id) else "not found")
        else:
            print("usage: helm cal {add,list,rm}")
        return

    if args.cmd == "weather":
        current, detail = fetch_weather(cfg)
        store.cache_set("weather.current", current)
        store.cache_set("weather.detail", detail)
        print(f"{current} · {detail}")
        return

    if args.cmd == "task":
        if args.task_cmd == "add":
            cfg.tasks_path.parent.mkdir(parents=True, exist_ok=True)
            with cfg.tasks_path.open("a", encoding="utf-8") as handle:
                handle.write(f"- [ ] {args.title}\n")
            print("added task")
        else:
            print("usage: helm task add <title>")
        return

    if args.cmd == "note":
        cfg.inbox_path.mkdir(parents=True, exist_ok=True)
        filename = Path(cfg.inbox_path) / f"{datetime.now():%Y-%m-%d-%H%M%S}.md"
        filename.write_text(args.text + "\n", encoding="utf-8")
        print(f"noted {filename}")
        return

    state = build_state(cfg, store)
    HelmApp(state, cfg, store).run()


if __name__ == "__main__":
    main()
