# AGENTS.md

Project instructions for coding agents working on **helm** — a terminal note that
sorts itself. One plain-text note is the app; the rail is a read-only projection
of the same lines.

**Read `docs/SPEC.md` for the behaviour that ships and `docs/DESIGN-BRIEF.md`
for the v0.4 record. The v0.5 plan and its frozen contract are
`docs/v05/01-editor-feel-plan.md` and `docs/v05/03-contracts.md`. The note is
chronological: oldest day first, today's block last, the capture line the last
line of today's block.**

If this file and the design brief disagree outside the model (which v0.5
superseded), the brief wins. Tell the orchestrator instead of guessing.

## Commands (v0.5)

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
`weather`, `doctor`) are gone. Do not add them back.

## Architecture

v0.5 target:

```text
src/helm/
├── note.py       chronological note, ensure_capture, reorder migration, @done
├── notebuf.py    modeless buffer: cursor, selection, undo, capture index
├── noterail.py   rail projection, stale ages, rescue, archive, next occurrence
├── noteui.py     render_frame() -> exact 60x18 / 80x24 / 120x40 frames
├── noteapp.py    Textual shell: keys, autosave, clock, worker, terminal restore
├── __main__.py   helm, add, --demo, --preview, --dump-note
├── config.py     note_path (default ~/helm.md)
├── theme.py      the palette (one accent, five grays)
├── textutil.py   cell width and truncation
└── editor/
    ├── parse.py  the surviving plain-language parser
    └── model.py  the one dataclass the parser returns
```

The v0.3 tree (`app.py`, `ui.py`, `store.py`, `flow.py`, `render.py`,
`state.py`, `editor/{focus,service,commands,demo,rows,plan}.py`) is deleted; do
not reintroduce it.

Data flow: **Note (`~/helm.md`, oldest day first, today last) → Buffer + Rail →
`noteui.render_frame()` → `noteapp.py`**. The capture index is the last line of
today's block; a newest-first note is reordered once on open. `Note` is the only
writer; the rail is pure; no SQLite in the v0.5 path; no network.

## The product

- **One screen.** Header, sticky day marker, note, rail, footer. No tabs,
  pages, navigation, or settings. Search and the keys card are transients.
- **One note, one writer.** `~/helm.md` is the source of truth. The rail is a
  projection, never editable in place, never a second store.
- **Modeless.** Printable keys type; actions are `ctrl`/`alt` chords. `d` types
  `d`. No insert/normal/command mode, no `:` prompt.
- **Write at the end.** The note is chronological: oldest day first, today's
  block last, the capture line the last line of that block, `## archive` at the
  very bottom. `enter` is a newline below the caret everywhere; `ctrl-t` returns
  to today's capture line from anywhere.
- **Dates become reminders, checkboxes become tasks.** `every mon,wed`,
  `daily`, `weekly`, `monthly`, `#tag`, `45m` parse through the surviving
  parser. Repeating lines return via `@done YYYY-MM-DD`.
- **No timer, coach, dashboard, modes, counts, streaks, weather, palette, or
  receipt.** Staleness is muted text plus an age, never a red badge.
- **Search in memory.** FTS5 is an escape hatch only when the note outgrows it.
- **One accent, no boxes.** 60×18 minimum; exact 60×18, 80×24, 120×40 frames.

## The editor (v0.5, do not break)

- **One wrap.** `notebuf.wrap_line` is the only wrap. The caret row, the visible
  window, `RenderCache` counts, `Frame.rows` and any future mouse map call it; a
  second wrap is a bug, because the caret and the screen then disagree.
- **Selection is state, not a mode.** The `anchor` lives in the buffer; there is
  no mode, no second caret, and `esc` clears it without touching text. The slab
  is `Palette.select` (graphite) behind the text; `▌` keeps the accent.
- **Undo is by typed run.** The seam rule in `notebuf._run_continues` (same
  kind, unmoved caret, no selection, ASCII word characters on both sides) is the
  whole rule. No clock and no time grouping; structural edits and paste are one
  step each.
- **The clipboard never blocks.** Slot first, then OSC 52 through the driver,
  then a native writer in a worker with a timeout. No paint awaits it and no
  new dependency is allowed.
- **Every action has a key.** The mouse ships as a shortcut — click, drag,
  double-click, shift-click, wheel — and every one of them repeats a key. Nothing
  may become mouse-only, and no action is reachable only through a shifted `ctrl`
  chord; a shifted chord may be a faster spelling of an action the ordinary keys
  already perform. The mouse is inert while the search band, the keys card, a
  read-only note or the resize notice owns the screen; `shift+drag` stays the
  terminal's own selection.
- **The scroll margin is part of the feel.** `_scroll_margin()` asks for two rows
  on the ten-row body at 60×18, three at 80×24 and 120×40, and none for the
  read-only note or the card; the frame clamps it to the last full window so it
  collapses at the ends. Do not pass `margin=0` from the shell.
- **The keys card names every action at every size.** It cannot name every
  chord: extend is one action (`shift-arrow` covers shift-home/end and the
  ctrl-shift word and paragraph extends), and `backspace`, `delete`,
  `ctrl-home` and `ctrl-end` are standard keys with no row of their own. Shorten
  a label before dropping a row.

## Rules

1. **The UI never blocks.** No file/network/git I/O on the UI thread. Paint the
   note first; build the rail in a worker and patch it in.
2. **No new dependencies** unless the stdlib cannot do it. Runtime: `textual`.
   `httpx` becomes unused once weather is cut; do not add anything.
3. **One accent colour.** Palette in `theme.py`. No boxes inside boxes. Align
   columns. Dim metadata, bold content. Design every empty state.
4. **`Note` is the only writer.** Every mutation is undoable. The rail and the
   renderer never write. Do not write SQLite from the v0.5 path.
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

- `helm` opens `~/helm.md` with the cursor on today's capture line; typing and
  `enter` write downward, the newest line last in today's block.
- A v0.4 newest-first note is reordered once on open and saved once; a second
  open never rewrites it.
- `ctrl-d` completes/uncompletes and promotes a plain line; `ctrl-r` rescues;
  `alt-r` archives; `ctrl-f` searches; `ctrl-t` today; `ctrl-n` next; `ctrl-z`
  undo; `ctrl-q` quits.
- The editor keys work: `ctrl-←/→` by word, `ctrl-backspace` deletes one,
  `ctrl-↑/↓` by paragraph, `home` first-non-blank then column 0, `end` the
  logical line end, `ctrl-a` select all, `alt-a` select the line, `enter`
  continues an indent, `ctrl-c`/`ctrl-x`/`ctrl-v` round-trip a selection through
  the slot and OSC 52 without blocking a paint.
- Typing `hello` then `ctrl-z` restores the line; a structural edit, a paste and
  a word delete are one step each; `ctrl-y` redoes the run.
- A selected range is painted behind the text and `▌` keeps the accent; with no
  selection the frame is byte-identical to the same frame without the slab.
- The mouse ships at 60×18, 80×24 and 120×40: click places the caret, drag
  selects, double-click selects the word, shift-click extends, the wheel moves
  three rows; `shift+drag` leaves helm's selection alone; it is inert in a
  read-only note, the card, search and the resize notice.
- The scroll margin keeps the caret two rows off the edge on the ten-row body
  and three on the taller ones, and collapses at the first and last line.
- No action is mouse-only or reachable only through a shifted `ctrl` chord at
  60×18; the keys card names every action at every size.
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
