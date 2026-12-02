# helm v2 — build contract (frozen for the swarm)

This is the interface every workstream builds against. Do not change these
signatures without updating this file; the app, the CLI and the tests all lean
on them.

## The product in one paragraph

helm is the terminal tab you open before Twitter. It shows an editable agenda,
picks **one move** for right now, starts a timer for it, logs what you finish,
and shows a seven-day receipt. You type the way you talk (`dentist tomorrow
14:00`, `every mon,wed gym 18:00`, `write the spec 45m`) and helm lifts out the
date, repeat, estimate and tags. Editor-first; `:` is the escape hatch for
everything without a key. One screen, no tabs, no boxes, one warm accent.

## Layers

```
Store (SQLite) -> Agenda (editor/service.py) -> View (editor/model.py)
                                                   |
                                ui.render_view(View, size, ...) -> Rich Text
                                                   |
                                          app.py (Textual shell)
```

`ui.py` is pure: no store, no clock, no network. `app.py` owns time and I/O.

## Module ownership

| Area | Files | Owner |
|---|---|---|
| model, parser | `editor/model.py`, `editor/parse.py` | parser |
| inline editor | `editor/edit.py` | editor |
| screen, overlays | `ui.py` | render |
| focus, timer, receipt | `editor/focus.py` | focus |
| app shell | `app.py`, `theme.tcss` | lead |
| CLI, docs | `__main__.py`, `docs/SPEC.md`, `README.md` | cli/docs |
| perf | `scripts/bench.py`, `tests/test_perf_v2.py` | perf |
| adversarial review | `docs/REVIEW-V2.md` | review |

New tests go in the owner's file (`tests/test_parse.py`, `test_edit.py`,
`test_ui.py`, `test_focus.py`, `test_v2_integration.py`, `test_perf_v2.py`).
Snapshots are `tests/snapshots/v2-80x24.txt`, `v2-120x40.txt`, `v2-60x18.txt`.

## Frozen data model (`editor/model.py`)

`Item(id, title, state, kind, due, repeat, tags, minutes, all_day,
created_at, done_at)` — `state` in `TODO|NEXT|WAIT|SOMEDAY|DONE`, `kind` in
`task|event|apply|lesson`. Frozen dataclass.

`Row(item_id, title, state, kind, due, all_day, repeat, tags, when, meta,
section, overdue, minutes)` — what the renderer draws. `when` is a human label
(`Tomorrow 14:00`, `12 Dec`, `someday`).

`Focus(key, title, reason, kind, minutes, item_id, lesson_id, source_title,
score)` — the one move. `reason` is a short human phrase.

`TimerState(title, total, remaining, kind, item_id, lesson_id, running, done)`
— seconds, not minutes.

`View(now, focus, focus_candidates, agenda, open_rows, next_row, tracker,
receipt, weather, weather_detail)`. `rows` is agenda + open.

`Receipt(days: tuple[ReceiptDay], moves, minutes, today_moves,
today_minutes, best)` with `ReceiptDay(label, iso, moves, minutes, active)`.

## Frozen functions

```python
# editor/parse.py
parse_quick_add(text: str, now: datetime) -> Parsed
parse_when(text, now) -> tuple[datetime|None, bool, str|None, str]
parse_estimate(text) -> tuple[int|None, str]
format_when(due, all_day, now) -> str
next_due(due, repeat, now) -> datetime|None

# editor/focus.py
focus_candidates(items, lessons, now) -> tuple[Focus, ...]
build_receipt(moves, now, days=7) -> Receipt
sparkline(receipt) -> str                    # 7 cells
start_timer(focus, minutes=None) -> TimerState
tick_timer(timer, seconds=1) -> TimerState
pause_timer(timer) / resume_timer(timer) -> TimerState
timer_label(seconds) -> str                  # "24:59"
elapsed_minutes(timer) -> int

# editor/edit.py  (new)
Cursor(buffer: str, pos: int)                # frozen
insert/backspace/delete/move_left/move_right/home/end/kill_word -> Cursor
window(buffer, pos, width) -> tuple[str, int]   # visible text, caret column

# editor/service.py
Agenda(store, cfg)
  .view(now=None, focus_index=0, weather=None, weather_detail=None) -> View
  .items() / .get(id) / .add(text) / .update(id, text)
  .set_state(id, state) / .delete(id) / .complete(id, minutes=None)
  .toggle(id) / .complete_focus(focus, minutes=None) / .log(title, minutes)
  .undo() -> str|None / .receipt(now=None)

# ui.py
render_view(view, width, height, *, cursor=0, edit=None, timer=None,
            flash=None, flash_kind="ok", palette=DARK, overlay=None,
            offset=0) -> Text
render_help(view, width, height, palette=DARK) -> Text
Overlay(query, items: tuple[OverlayItem, ...], selected=0)
OverlayItem(key, title, note="")
```

## Screen contract

- 80×24: header, rule, blank, hero (3 rows), blank, agenda list with group
  labels (`OVERDUE`, `TODAY`, `TOMORROW`, `THIS WEEK`, `LATER`, `SOMEDAY`),
  blank, one `last 7 days` receipt line, footer keys. Exactly 24 lines.
- 120×40: same header + hero, then two columns: agenda left, receipt right
  (seven day rows, `THIS WEEK` totals, a seven-column minutes chart, `UP NEXT`).
  Faint `│` divider, 3-cell gutters. Bottom rule + footer.
- 60×18: still complete. Fewer agenda rows, shorter footer, receipt line.
- Below 60×18: `helm / needs 60×18 · this is WxH / resize the window or press q`.
- Selected row: accent `▌` gutter, title bold. Other rows quiet.
- Editing: selected row becomes `▌ <buffer>▏` with `⏎ save  esc cancel` and a
  parsed preview line (`→ Tomorrow 14:00  #health  45m`).
- Timer active: hero shows title, `mm:ss`, a `▓▓▓░░` progress bar, `in focus` /
  `paused`; `f` pauses, `d` finishes and logs.
- Empty agenda: `— nothing queued · a adds the first thing`.
- Empty receipt: `last 7 days  ·  nothing logged yet — f starts a timer`.
- Palette: bottom band, warm rule, `: query`, up to six matching commands,
  `▸` on the selected one. No box.
- Help: keys, `TYPE LIKE YOU TALK` examples with their parse, receipt note.
- No color: same layout, structure survives without hue.

## Keys

`a` add · `⏎` edit · `d` done · `f` start/pause focus · `space` pause/resume ·
`u` undo · `↑/↓` or `j/k` select · `g/G` top/bottom · `:` commands · `?` help ·
`r` refresh · `q` quit · `esc` cancel edit/palette/timer.

While editing, all global keys are suspended except `enter` (save), `esc`
(cancel) and text-editing keys. While the palette is open, only typing,
`↑/↓`, `enter`, `esc` are handled.

## CLI contract

`helm` opens the screen. `helm add "dentist tomorrow 14:00"`, `helm list`,
`helm done <id|title>`, `helm rm <id>`, `helm log 25 "wrote the parser"`,
`helm receipt`, `helm now`, `helm focus`, `helm --demo --preview 80x24`,
`helm --dump-view`, `helm doctor`, `helm init`, `helm weather`.
Legacy `cal add/list/rm` and `task add/list` remain as aliases onto the agenda.

## Invariants

1. `render_view` never raises for `width>=60, height>=18`; output is exactly
   `height` lines and no line exceeds `width` cells.
2. Every write goes through `Agenda`; every `Agenda` mutation is undoable.
3. The UI thread never reads a file or the network. Weather stays background.
4. A repeated item advances its due date instead of disappearing.
5. A finished item logs exactly one move; a timer logs its elapsed minutes.
6. The focus is explainable: score, then key, ties broken deterministically.
7. No new runtime dependencies. Python 3.12, `textual`, `httpx` only.
8. No boxes. One accent. Faint is decoration; live text uses `muted` or brighter.
