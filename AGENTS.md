# AGENTS.md

Project instructions for coding agents working on **helm** — a terminal note that
sorts itself. One plain-text note is the app; the rail is a read-only projection
of the same lines.

**Read `docs/DESIGN-BRIEF.md` and `docs/v04/01-07` before changing product
behaviour. They are authoritative for v0.4. `docs/SPEC.md` and `README.md` still
describe v0.3 and are being replaced; do not follow them for new work.**

During the v0.4 build, if this file and the design brief disagree, the design
brief wins. Tell the orchestrator instead of guessing.

## Commands (v0.4 target)

```bash
python3 -m venv .venv
.venv/bin/pip install -e .
.venv/bin/helm                                  # the note
.venv/bin/helm add "dentist fri 14:00 #health"  # optional; same line as the TUI
.venv/bin/helm --demo --preview 60x18           # a real frame, no TTY
.venv/bin/helm --demo --preview 80x24
.venv/bin/helm --demo --preview 120x40
.venv/bin/helm --dump-note                      # the note model as JSON
```

Tests: `PYTHONPATH=src .venv/bin/python -m pytest -q`.
Lint: `.venv/bin/ruff check src tests scripts`.
Real terminal: `PYTHONPATH=src .venv/bin/python scripts/tty_check.py 60x18 80x24 120x40`.
50k bench: `PYTHONPATH=src .venv/bin/python scripts/bench_note.py --lines 50000`.

The v0.3 commands (`list`, `done`, `receipt`, `focus`, `now`, `cal`, `task`,
`weather`, `doctor`) are being removed. Do not extend them.

## Architecture

v0.4 target:

```text
src/helm/
├── note.py       Note, NoteLine, parse adapter, load/save, day markers, @done
├── notebuf.py    modeless buffer: cursor, selection, undo, capture line
├── noterail.py   rail projection, stale ages, rescue, archive, next occurrence
├── noteui.py     render_note() -> exact 60x18 / 80x24 / 120x40 frames
├── noteapp.py    Textual shell: keys, autosave, clock, worker, terminal restore
├── __main__.py   helm, add, --demo, --preview, --dump-note
├── config.py     note_path (default ~/helm.md)
├── theme.py      the palette (one accent, five grays)
├── textutil.py   cell width and truncation
└── editor/
    └── parse.py  the surviving plain-language parser
```

Legacy v0.3, delete as v0.4 lands and do not extend: `app.py`, `ui.py`,
`store.py`, `flow.py`, `render.py`, `state.py`,
`editor/{focus,service,commands,demo,rows,plan}.py`. `editor/edit.py` may be
reused for cursor primitives.

Data flow: **Note (`~/helm.md`) → Buffer + Rail → `noteui.render_note()` →
`noteapp.py`**. `Note` is the only writer; the rail is pure; no SQLite in the
v0.4 path; no network.

## The product

- **One screen.** Header, sticky day marker, note, rail, footer. No tabs,
  pages, navigation, or settings. Search and the keys card are transients.
- **One note, one writer.** `~/helm.md` is the source of truth. The rail is a
  projection, never editable in place, never a second store.
- **Modeless.** Printable keys type; actions are `ctrl`/`alt` chords. `d` types
  `d`. No insert/normal/command mode, no `:` prompt.
- **Append at top.** The cursor opens in the capture line; `enter` commits and
  opens a new line above; `ctrl-t` returns from anywhere.
- **Dates become reminders, checkboxes become tasks.** `every mon,wed`,
  `daily`, `weekly`, `monthly`, `#tag`, `45m` parse through the v0.3 parser.
  Repeating lines return via `@done YYYY-MM-DD`.
- **No timer, coach, dashboard, modes, counts, streaks, weather, palette, or
  receipt.** Staleness is dim text plus an age, never a red badge.
- **Search in memory.** FTS5 is an escape hatch only when the note outgrows it.
- **One accent, no boxes.** 60×18 minimum; exact 60×18, 80×24, 120×40 frames.

## Rules

1. **The UI never blocks.** No file/network/git I/O on the UI thread. Paint the
   note first; build the rail in a worker and patch it in.
2. **No new dependencies** unless the stdlib cannot do it. Runtime: `textual`.
   `httpx` becomes unused once weather is cut; do not add anything.
3. **One accent colour.** Palette in `theme.py`. No boxes inside boxes. Align
   columns. Dim metadata, bold content. Design every empty state.
4. **`Note` is the only writer.** Every mutation is undoable. The rail and the
   renderer never write. Do not write SQLite from the v0.4 path.
5. **Under 60×18** the layout is abandoned for the resize notice. At 60×18,
   80×24 and 120×40 the frame is complete: exact line count, no overflow.
6. **Type hints everywhere.** `from __future__ import annotations`. Frozen
   dataclasses over dicts. Pure functions where possible.
7. **Small commits.** One behaviour per commit. Update `docs/DESIGN-BRIEF.md`,
   `docs/SPEC.md`, `docs/ROADMAP.md` and `README.md` when behaviour changes.
8. **No job tracker, habit streaks, 20-metric dashboard, second capture
   surface, backlinks, or graph.** One note, one place to look.

## Code style

- Python 3.12+, `ruff` line length 100.
- No `print` in library code. CLI output belongs in `__main__.py`.
- Handle missing files, empty data, and a broken source without exceptions.
- Terminal width is cells, not characters: use `rich.cells.cell_len` and test
  CJK/emoji titles.

## Definition of done

- `helm` opens `~/helm.md` with the cursor in the capture line; typing and
  `enter` append at the top.
- `ctrl-d` completes/uncompletes and promotes a plain line; `ctrl-r` rescues;
  `alt-r` archives; `ctrl-f` searches; `ctrl-t` today; `ctrl-n` next; `ctrl-z`
  undo; `ctrl-q` quits.
- `helm --demo --preview 60x18`, `80x24`, `120x40` are complete frames, with no
  line wider than the terminal.
- `helm --dump-note` prints valid JSON.
- `scripts/tty_check.py` passes in a real pty at all three sizes.
- 50k-line compose < 3 ms p95; open < 350 ms wall; RSS < 80 MB.
- Unicode/CJK/emoji safe; terminal restored on every exit path.
- `pytest` and `ruff check` pass; no v0.3 timer/receipt/weather/palette left.

## Do not

- Add a custom `/goal` command, a custom orchestrator, or agent definition files.
- Add a web server, Electron, Docker, Postgres, Redis, accounts, sync, telemetry,
  plugins, or AI.
- Add a timer, coach, dashboard, receipt, streak, count, weather pane, command
  palette, or modes.
- Commit `config.toml`, `.venv/`, `lab/runs/`, secrets, or a real `~/helm.md`.
- Weaken, skip, or delete a test to go green. Fake a frame or a benchmark.
