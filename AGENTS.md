# AGENTS.md

Project instructions for coding agents working on **helm** — the terminal tab you
open before Twitter: an editable agenda that picks one move, starts the timer,
logs it, and shows a seven-day receipt.

**Read `docs/SPEC.md` before changing product behavior.** It is the authoritative
product and data-flow spec. This file covers commands, architecture, and rules.

## Commands

```bash
python3 -m venv .venv
.venv/bin/pip install -e .
.venv/bin/helm                                  # the screen
.venv/bin/helm add "dentist tomorrow 14:00 #health 45m"
.venv/bin/helm list
.venv/bin/helm done dentist
.venv/bin/helm receipt
.venv/bin/helm now                              # one line, script-friendly
.venv/bin/helm --demo --preview 80x24           # a real frame, no TTY
.venv/bin/helm --demo --preview 120x40
.venv/bin/helm --dump-view                      # the editor View as JSON
.venv/bin/helm doctor
.venv/bin/helm cal list --today
.venv/bin/helm weather
```

Tests: `PYTHONPATH=src .venv/bin/python -m pytest -q`. Lint: `.venv/bin/ruff check src tests scripts`.
Real terminal: `PYTHONPATH=src .venv/bin/python scripts/tty_check.py 80x24 120x40`
(drives the app in a pty and snapshots it under `lab/runs/tty/`, which is gitignored).

Dev tools are `pytest` and `ruff` (not runtime dependencies). Add or update tests
for `editor/parse.py`, `editor/focus.py`, `editor/service.py` and `ui.py` before
changing their behaviour.

## Architecture

```text
src/helm/
├── __main__.py      CLI: run, add, list, done, rm, edit, log, receipt, focus,
│                    now, cal, task, note, weather, doctor, init, dump-view
├── app.py           Textual shell: modes, cursor, timer, palette, workers
├── ui.py            pure View + size + UI state -> Rich Text
├── theme.py         the palette (one accent, five grays)
├── store.py         SQLite: items, moves, events, cache, legacy tables
├── config.py        ~/.config/helm/config.toml
├── flow.py          legacy v0 sources + weather fetch (reused by the CLI)
├── editor/
│   ├── model.py     frozen dataclasses: Item, Row, Focus, View, Receipt, …
│   ├── parse.py     plain language -> date, repeat, tags, estimate
│   ├── rows.py      items -> agenda rows, overdue rules, grouping facts
│   ├── focus.py     deterministic focus scores, receipt, timer math
│   ├── service.py   Agenda: the only writer; every mutation is undoable
│   ├── edit.py      pure one-line text buffer (cursor, kill word, window)
│   ├── commands.py  the command-palette catalogue
│   └── demo.py      a rich fixed View for previews and design work
├── render.py        legacy v0 dashboard renderer (kept only for old tests)
└── state.py         legacy v0 State
```

Data flow: **Store → `Agenda` → `View` → `ui.render_view()` → `app.py`**.
The UI must never read files or the network directly. The view is built before
the app starts; `r` and the timer rebuild it with a fresh SQLite connection in a
worker thread. Writes are tiny local rows on the UI thread; refreshes are not.

## The product

- **One screen.** Header, the NOW hero, the editable agenda, the receipt, keys.
  No tabs, pages, navigation, or settings screens. `?` and `:` are overlays.
- **Editor-first.** The agenda is the interface. `a` captures a line at the top,
  `enter` edits the selected line, `d` finishes it, `f` starts a focus block.
- **Plain language, no syntax.** `dentist tomorrow 14:00 #health 45m`,
  `every mon,wed gym 18:00`, `write the spec 1h30`. Editing merges: retyping the
  title keeps the schedule you did not touch.
- **One deterministic move.** Overdue 90, prep 80, daily apply 60, due today 55,
  NEXT 50, next lesson 40, open backlog 30. Future items are not candidates
  unless marked NEXT. Ties by key. No LLM in v0.3.
- **The timer logs.** `f` starts it, `d` finishes and logs elapsed minutes; zero
  auto-logs the full block. `esc` cancels without logging.
- **The receipt is honest.** One row in `moves` per finished item or timed block.
  Seven days, today last. No streaks, targets, or guilt.

## Rules

1. **The UI never blocks.** No file/network/git reads on the UI thread. Weather
   is the only network call, cached in SQLite, refreshed in a worker.
2. **No new dependencies** unless the stdlib cannot do it. Current: `textual`,
   `httpx`. Dev: `pytest`, `ruff`.
3. **One accent colour.** Palette in `theme.py`. No boxes inside boxes. Align
   columns. Dim metadata, bold content. Design every empty state.
4. **`Agenda` is the only writer.** Every mutation pushes an undo record. Do not
   write SQLite from the renderer, app, or CLI directly.
5. **Under 60×18** the layout is abandoned for the resize notice. At 60×18,
   80×24 and 120×40 the frame is complete: exact line count, no overflow.
6. **Type hints everywhere.** `from __future__ import annotations`. Frozen
   dataclasses over dicts. Pure functions where possible.
7. **Small commits.** One behaviour per commit. Update `docs/SPEC.md` and
   `docs/ROADMAP.md` when behaviour changes.
8. **No job tracker, note editor, habit streaks, or 20-metric dashboard.**

## Code style

- Python 3.12+, `ruff` line length 100.
- No `print` in library code. CLI output belongs in `__main__.py`.
- Handle missing files, empty data, and a broken source without exceptions.
- Terminal width is cells, not characters: use `rich.cells.cell_len` and test
  CJK/emoji titles.

## Definition of done

- `.venv/bin/helm --dump-view` prints valid JSON.
- `.venv/bin/helm --demo --preview 60x18`, `80x24`, `120x40` are complete frames,
  with no line wider than the terminal.
- `scripts/tty_check.py` passes in a real pty at 80×24 and 120×40.
- `q` quits, `r` refreshes, `a` adds, `enter` edits, `d` completes and the queue
  moves up, `u` undoes, `f` starts a timer that logs.
- No blocking network I/O in `app.py`.
- The "do now" decision is explainable from the score table.
- `pytest` and `ruff check` pass.

## Do not

- Add a web server, Electron, Docker, Postgres, or Redis.
- Add accounts, sync, or telemetry.
- Commit `config.toml`, `.venv/`, or `lab/runs/`.
