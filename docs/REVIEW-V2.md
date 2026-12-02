# helm v2 — adversarial review

Pinned revision: `c8d36a8` ("freeze the v2 editor model, parser, focus, service and
static frame") in `worktree/70e1bc/review`. Everything below was measured on that
tree, not read off a spec.

**Revision note, read this first.** This worktree is a branch point. The lead's
tree has since gained the app wiring, `editor/edit.py`, `editor/commands.py`, the
v2 CLI and the v2 test suites, and `docs/SPEC.md` / `AGENTS.md` / `ROADMAP.md` now
describe them as shipped. As pinned, none of that existed here: `ui.render_view`
was orphaned and the CLI was still v0. So P0-1 below is a fact about this commit,
not about the merged product, and the "keyboard" score is the pinned one. The
parser, `service.undo`, event overdue and the `rows` cutoff were already being
fixed in the lead's diff — marked **[in flight]**. Re-run every repro against the
merged tree; that is cheaper than trusting this list.

Method: `pytest` (310 pass), `ruff check` (2 errors), a fuzz harness over
`60..140 × 16..60` with 8 view shapes, 6 timers, 8 edit states, 5 overlays, both
palettes (61,692 frames), plus direct `Agenda`/`Store` scripts. Invariant 1 held in
every frame: exactly `height` lines, no line over `width` cells, no exception.

## Post-integration addendum

The merged tree (`a19b007` + the scheduling fix) fixes every P0 above:

| P0 | Now |
|---|---|
| no entry point | `helm` runs `HelmApp`; `--preview`, `--dump-view`, TTY check all exercised |
| empty save wrote `Untitled` | `merge_edit`/`update` keep the old title |
| ISO date eaten as a time | parser extracts the date first; `taxes 2027-03-01` test passes |
| `1d over` for 41 minutes | same-day lateness reads `41m late` |
| undo of add/edit did nothing | distinct `add`/`edit`/`delete` records restore or remove |
| >30-day items invisible | `agenda_rows` has no cutoff |

P1 fixes: capture line at the top, palette renders title and note, cursor is
clamped, footer drops whole keycaps and keeps the flash inside its room, the
edit hint fits, the receipt is pinned in a band, the wide rail keeps `UP NEXT`,
past events are dim, weather shows its age, seeding is idempotent, a second
complete on a repeating item is ignored, and the timer uses a wall-clock
deadline. The 200-row stress frame is now 2.5/6.5 ms p95 at 80×24/120×40
(`scripts/bench.py`), inside the 8 ms budget.

Still open: a window that starts mid-group loses that group's label (the `↑ N
above` marker only appears when there is a spare row); the rail can end with
two blank rows at 40 rows tall; `done_at` is only set on state changes, not on
every completion path. None are truth bugs. Re-score against the merged tree
before quoting the 31/50.
That is the good news. The bad news is below, worst first.

**Verdict, as pinned: 31 / 50.** The frame is honest and fast. The product around
it was not wired, and four of the ten-second answers were false in the code as
reviewed. On the merged tree the wiring exists and the score should recover most
of the keyboard column; the truth defects need re-running, not re-reading.

---

## 0. The finding that contains the others

**P0-1 (snapshot) — at `c8d36a8` the v2 screen had no entry point. No user could
see any of it.**

```bash
$ helm --preview 80x24        # renders the v0 cockpit (render_screen), not render_view
$ helm add "dentist tomorrow 14:00"
helm: error: argument cmd: invalid choice: 'add'
$ grep -rn "render_view\|demo_view" --include=*.py src
src/helm/ui.py:667:def render_view(...)      # definition only
src/helm/editor/demo.py:20:def demo_view()   # definition only
```

- `app.py` is still the v0 shell: it imports `render_screen`/`State`, has no
  selection cursor, no inline editor, no timer, no palette. Keys are
  `a n d r u ? q`; `f`, `space`, `↑/↓`, `j/k`, `g/G`, `:` and `⏎` do nothing.
- `__main__.py` has `now, cal, weather, task, note, init, doctor` only. The v0.3
  CLI (`add/list/done/rm/edit/log/receipt/focus/--dump-view`) does not exist.
- `editor/edit.py` (`Cursor`, `insert`, `backspace`, `window`) does not exist.
  `ui.py` carries a private `window_buffer` instead.
- No tests for the new layer: `tests/test_parse.py`, `test_edit.py`, `test_ui.py`,
  `test_focus.py`, `test_v2_integration.py`, `test_perf_v2.py` are all absent.
  310 tests pass because they all cover v0.
- `docs/SPEC.md` (v0.3) documents the screen, the keys, the CLI and
  `helm --demo --preview 80x24` as shipped. It is not.

Consequence: every P0/P1 below is a defect in the code as reviewed. The merged
tree supplies the wiring and the tests that were missing here, so the first three
bullets are historical; the remaining findings are pure-layer and were measured
directly, independent of wiring. Do not read P0-1 as "the shipped app is broken" —
read it as "this commit was a library drop, and the frame had never been driven
end to end when it was frozen."

---

## 1. P0 — the screen can lie, lose data, or the item is gone

### P0-2 — saving an empty edit renames the item to `Untitled`
`service.py:36-47 merge_edit`, `service.py:111-129 update`.

```python
item = ag.add("write the spec 45m", now=NOW)   # title 'write the spec'
ag.update(item.id, "", now=NOW)                # user opens ⏎, saves nothing
ag.get(item.id).title                          # -> 'Untitled'
```

Actual: `Untitled`. Expected: unchanged. The editor's own preview line says
`→ no date or tag · save keeps what it had` (`ui.py:437`) — the UI promises the
one thing the code does not do. `merge_edit` substitutes `parse_quick_add("").title`,
which is `"Untitled"`, and `if not updated.title` is never true. **[in flight]**

### P0-3 — `taxes 2027-03-01` becomes `taxes 2027-03`, due tomorrow at 01:00
`parse.py:87-102` (trailing bare hour) runs before `parse.py:113` (explicit date).

```python
parse_quick_add("taxes 2027-03-01", NOW)  # NOW = Thu 3 Dec 2026 09:41
# title='taxes 2027-03'  due=2026-12-04 01:00  all_day=False
```

Actual frame after typing the spec's own example:

```text
  TOMORROW
  ▌○ 01:00  taxes 2027-03                                       Tomorrow 01:00
```

Expected: title `taxes`, due 1 March 2027, all day. The trailing `01` matches the
bare-hour regex, `date_hint` is true because `\d{4}-\d{2}-\d{2}` is present, and
the date branch then runs on a string that no longer contains the date. Every
`YYYY-MM-DD` input ends in a number, so every one of them is mangled. This is the
strongest evidence that the parser's example table is not a test.

### P0-4 — a task 41 minutes late is labelled `1d over`
`ui.py:291` — `days = max(1, (now.date() - entry.due.date()).days)`.

```text
  TODAY
  ▌! 09:00  Standup notes                                              1d over

  ▌ 20 min · overdue · today 09:00 · no commitments left · the day is yours
```

At 09:41, a 09:00 item renders `1d over` under the `TODAY` heading (the two
labels contradict each other), and the hero reason repeats `today 09:00`. `max(1, 0)`
invents the day. Expected: `41m over`, or move the row to `OVERDUE` and say
`today 09:00`. Any timed item late by less than a day shows this.

### P0-5 — `u` after add/edit says it undid, and changes nothing
`service.py:194-211`; `kind` is `"item"` for both add and update, and the branch
restores only when the row is missing, which it never is.

```python
ag.add("write the spec 45m")  -> undo() -> 'added write the spec'
ag.items()                    -> [('5a73c910', 'write the spec')]   # still there
ag.update(id, "write the spec 90m") -> undo() -> 'edited write the spec'
ag.items()                    -> [('write the spec', 90)]           # still 90
```

The contract (invariant 2) says every mutation is undoable; the UI prints
`↶ undone · back` in v0 and `u undo` sits in every footer. A user who adds the
wrong line and presses `u` loses the chance to remove it. **[in flight]**

### P0-6 — anything due more than 30 days out disappears completely
`rows.py:50-58` — `agenda_rows(..., days=30)` drops it, and `open_rows` only takes
`due is None`. There is no count, no LATER row, no hint.

```python
ag.store.add_item("Renew passport", due=datetime(2027,3,1), all_day=True)
len(ag.view(now=NOW).rows)   # -> 0, items in db = 1
```

Expected: the `LATER` group the spec lists. Actual: the item the user typed is
invisible on every screen and only findable in SQLite. Combined with P0-3 this is
how "renew passport 12 dec" works today and "renew passport 2027-03-01" vanishes.

---

## 2. P1 — visible breakage

### P1-1 — the agenda window collapses to one row at the bottom
`ui.py:371-384`. `start = cursor_entry - capacity//2`, then a branch sets
`start = cursor_entry` when the row above is a row; the "selected at the bottom"
fix-up (`cursor_entry >= start + capacity`) can no longer fire.

```text
  80x24, 30 items, cursor on the last row:

  ▌○ 00:11  task 29                                             Tomorrow 00:11

  last 7 days  ·  nothing logged yet — f starts a timer
  (17 blank lines)
```

Expected: 14 rows ending on the selection, and the `TOMORROW` label. Actual: one
row, no group label, 17 dead rows. The same code drops the group label whenever
the window starts mid-group (cursor 10 of 30 starts on `task 10` with no `TODAY`
above it).

### P1-2 — a flash eats the footer keys, at 80×24, for 4 seconds
`ui.py:155-157`. When `flash` is present the key row is truncated mid-keycap.

```text
  a add  ⏎ edit  d done  f focus  u undo  : cmd  ? help  q…  ✓ added · 12 open
```

`helm add` then `d` both produce that frame. Broken widths with an 18-cell flash:
60–83 (all of 60,64,72,80). At 60–61 the same happens with `: cm…`. Expected: the
flash yields to the keys, or the key list shortens whole items. Actual: a dangling
`q…` that looks like a rendering bug, on the reference size.

### P1-3 — the edit hint is cut at every width, and editing hides the receipt
`ui.py:402` — `body_width = width - hint - 2`, then the line adds two more cells.

```text
  80x24:  ▌ den▏tist tomorrow 14:00          ⏎ save  esc can…
  120x40: ⏎ save  esc can…            (same)
```

The hint is 18 cells; the arithmetic is two cells short, so `cancel` never renders.
Separately, `_stacked` reserves `capacity` rows but an edit emits two
(`ui.py:730`): editing the first of 30 rows at 80×24 pushes the receipt line off
the bottom — `last 7 days … today 3 · 1h40` disappears while the editor is open.

### P1-4 — help is clipped at the minimum supported size
`help_screen` emits 19+ lines; `screen()` slices to `height` (`ui.py:608`).

At 60×18 the last line is the half-cut sentence
`every timed block and finished thing lands in the wee…`; `? or any key closes`
is gone. 64×20 and up are fine. 60×18 is in the definition of done.

### P1-5 — the wide receipt panel truncates at 96×30 and 100×32
`_wide` computes `main_height = height - hero - 6` and slices the panel with no
notice. At 100×32 the last body line is the `UP NEXT` header with nothing under
it; at 96×30 the whole block is missing (the chart labels end the column). A
section header with no content is worse than an omitted section.

### P1-6 — a finished timer says `paused` and offers `f resume`
`ui.py:233` checks `not running` before `done`; `tick_timer` sets
`running=False, done=True` at zero.

```text
  ▌ NOW                                                               f resume
  ▌ Apply to one job                                                      0:00
  ▌ ▓▓▓▓…▓▓▓▓
  ▌ paused · 20m block
```

Expected per the current SPEC: at zero the block logs itself, clears the hero and
flashes `✓ 20m logged · u undo`. The code as reviewed cannot render `time is up`
either — `done` is checked second — so the one moment the timer should speak it
says the block is paused and invites you to resume a zero timer. Whatever the
rule, `paused` is wrong.

### P1-7 — a past appointment is DO THIS NOW
`focus.py:61` — the overdue list has no `kind` or `state` filter.

At 15:30 with `Dentist` 14:00–15:00: focus `Dentist`, reason
`overdue · today 14:00`, score 90, hero sells a 60-minute block for an
appointment that ended. Marking it done is the only exit; `d` then logs 60
minutes of "dentist". **[in flight: events excluded from overdue]**

### P1-8 — tomorrow's event is announced as today's
`ui.py:165-188 next_event` takes the first event whose end is in the future,
including tomorrow, and `context()` never prints a day.

```text
  ▌ 20 min · daily nudge · not done today · 24h clear before Coffee with Nika…
```

`24h clear before` is not a thing, and the row below says `Tomorrow 09:41`.
Expected: `tomorrow 10:00` or no mention in the day context.

### P1-9 — the palette never draws the item title
`ui.py:581-588` renders `item.key` and `item.note`; `OverlayItem.title` is dead.

```text
  : a▏
    add
  ▸ done
```

Every command is a bare id. With `selected` out of range the palette shows the
query line and nothing else (no clamp, no "no matches"); with zero items there is
also no empty state. Filtering itself has no implementation to review.

### P1-10 — a double finish logs two moves and skips a repeat day
`Agenda.complete` does not check `state`; `d` twice on a daily item:

```python
after d #1: due=2026-12-04 09:41  state=TODO
after d #2: due=2026-12-05 09:41  state=TODO
moves: [('apply daily', 20), ('apply daily', 20)]
```

40 minutes logged for one 20-minute item, and Friday is skipped. Invariant 5 says
a finished item logs exactly one move; the v0 app had a 1-second debounce, v2 has
no key layer at all.

### P1-11 — first run can duplicate the seed
`plan.py:163-190` inserts item by item (each `add_item` commits) and only then
writes `items_seeded`. Ctrl-C during the first launch, a crash, or two tabs on day
one → the next run seeds again:

```text
titles after reseed: ['Standup', 'write the parser', 'Apply to one job',
                      'Standup', 'write the parser']
```

The flag and the inserts need one transaction, or an existence check per item.

### P1-12 — stale weather looks fresh
`ui.py:94-105` draws `view.weather` and nothing else; `View.weather_detail` is
never rendered and there is no age. AGENTS rule 5 (never fake freshness) and the
v0 header's `· 3h old` are both gone. A cache from last week reads exactly like
this morning's.

### P1-13 — faint is used for live text at 2.86:1
Measured (WCAG, sRGB): `#555B66` on `#0B0C0E` = **2.86**, on panel `#16181D` =
**2.60**. Below 3:1, let alone 4.5:1. It is applied to `#health` tags, the
`· 60m` minutes, `Tomorrow 10:00`, chart day labels, and the receipt separators.
Contract invariant 8: "Faint is decoration; live text uses muted or brighter."

### P1-14 — an out-of-range cursor removes the selection
`ui.py:371` falls back to entry 0 but still compares `index == cursor`, so after
deleting the last row (or any stale cursor) no row carries `▌`, and `d`/`f` have
no target. No clamp, no error.

---

## 3. P2 — polish worth naming, not blocking

- Timer bar is `52 / 72 / 112` cells wide at 60/80/120 (`ui.py:227`); the spec shows
  five. It reads as a progress rule, not a block remaining.
- `last 7 days  ▁▁▁▁▁▁▁  1 moves · 0m` — a finished item with no estimate logs
  `0` minutes, so the sparkline shows a flat week and the copy says `1 moves`.
  Singular never handled (`receipt_line`, `receipt_panel`).
- `Focus.minutes` invents `20` for an item with no estimate and the hero prints
  `20 min` as fact.
- `focus_candidates` is O(n²): a linear `next(...)` per open row
  (`focus.py:108-111`) — 0.66 ms / 4.66 ms / 22.72 ms at 100 / 400 / 1000 items.
- A corrupt `due` string in `items` raises `ValueError` out of `Agenda.view`
  (`store._item_from_row`); one bad row kills the screen. SPEC: every source
  failure is contained.
- `DONE` items are focus candidates when the caller passes them (score 90,
  `overdue · 2d overdue`) — latent, because `list_items()` filters them today.
- Help examples mislabel the parse: `every mon,wed gym 18:00 → repeats mon,wed`
  hides the Monday 18:00; `read csapp #study → a tag` is not a value.
- `render.py` has two unused imports; `ruff check src tests` fails (AGENTS step 4).
- No ASCII fallback: `supports_unicode()` exists and is unused, and
  `PYTHONIOENCODING=ascii` raises `UnicodeEncodeError` on `·` at cell 60.
- Roomy/wide frames leave 4 dead rows at 80×24 and 120×40 (spec-consistent, but
  it is where a second receipt line or the timer could live).
- `checked` in `agenda_line`, `Palette.done`, `Tracker`, `DayCell`, `week_chart`'s
  `levels` and `overlay_block`'s `height` are unreachable or unused.

---

## 4. Size matrix (demo view, `c8d36a8`)

| size | layout | lines | footer | receipt | UP NEXT | dead rows | help |
|---|---|---|---|---|---|---|---|
| 60×18 | stack | 18 | drops `u undo`, `q quit` | line | — | 0 | **clipped**, last line lost |
| 64×20 | stack | 20 | `q…` clipped when a flash is present | line | — | 0 | ok |
| 72×24 | stack | 24 | `q quit` | line | — | 4 | ok |
| 80×24 | stack | 24 | `q quit`; **`q…` with a flash** | line | — | 4 | ok |
| 88×24 | stack | 24 | `q quit` | line | — | 4 | ok |
| 96×30 | wide | 30 | `q quit` | panel | **missing** | 0 | ok |
| 100×32 | wide | 32 | `q quit` | panel | **header only** | 0 | ok |
| 120×40 | wide | 40 | `q quit` | panel | full | 0 | ok |
| 140×60 | wide | 60 | `q quit` | panel | full | 0 | ok |

Edit-line hint: `esc can…` at 60, 64, 72, 80, 120 — every width.
Help last line: `? or any key closes` at 64+; absent at 60×18.
Fuzz: 61,692 frames over 60–140 × 16–60, 8 view shapes, 6 timers, 8 edit states,
5 overlays, DARK and MONO — 0 exceptions, 0 wrong line counts, 0 over-wide lines.

---

## 5. Truth table

| Claim the screen makes | Source | Verdict |
|---|---|---|
| `taxes 2027-03` due tomorrow 01:00 | parser + agenda | **false** — typed date becomes a time (P0-3) |
| `1d over` under `TODAY` | `entry_right` | **false** — 41 minutes is not a day (P0-4) |
| `undo` of add/edit succeeded | `Agenda.undo` | **false** — nothing changed (P0-5) |
| `save keeps what it had` | `edit_preview` | **false** — title becomes `Untitled` (P0-2) |
| the item I typed is on the screen | `agenda_rows` | **false** beyond 30 days (P0-6) |
| `TODAY` count / `today 3 · 1h40` | `build_receipt` | **true** — checked against 6 days of moves |
| seven-day sparkline shape | `sparkline` | **true** for minutes; **misleading** for 0-minute moves |
| `time is up` at zero | hero | **false** — says `paused` (P1-6) |
| `paused` at zero / `f resume` | hero | **false** — the block is over (P1-6) |
| next commitment in the hero | `context` | **false** for tomorrow's events (P1-8) |
| the focus is doable now | `focus_candidates` | **false** for finished appointments (P1-7) |
| every finish = one move | `complete_item` | **false** on a second `d` (P1-10) |
| weather is current | header | **unverifiable** — no age is drawn (P1-12) |
| first run seeds once | `ensure_seeded` | **false** on interrupt/race (P1-11) |
| `?` is complete at 60×18 | `help_screen` | **false** — last lines cut (P1-4) |
| v0 database keeps working | `Store` schema | **true** — `items`/`moves` added, events/completions/cache readable |

Migration check, for the record: a hand-built v0 db (`events`, `completions`,
`opens`, `cache`) opens, gains `items`/`moves`, reads its legacy weather and
`job` completion, seeds 3 items and leaves the old tables intact. Tags round-trip
as a CSV string into a tuple; due times are naive local ISO; repeats advance
(`daily/weekly/monthly/mon,wed`) and undo restores the previous due.

---

## 6. Performance (measured, 200 dated + 200 open items)

| operation | median |
|---|---|
| `render_view` 60×18 | 0.65 ms |
| `render_view` 80×24 | 0.89 ms |
| `render_view` 120×40 | 2.26 ms |
| `demo_view()` (store + seed + view) | 1.3 ms |
| `focus_candidates` 100 items | 0.66 ms |
| `focus_candidates` 400 items | 4.66 ms |
| `focus_candidates` 1000 items | 22.72 ms |

The renderer is comfortably inside the 150 ms first-paint budget and has no
per-row store reads. The only super-linear cost is `focus_candidates`, which is
quadratic and will matter at a thousand open items, not at a hundred.

---

## 7. Accessibility

- Contrast on the near-black background: text 15.81, accent 10.38, muted 7.44,
  danger 6.12, success 9.25 — all fine. **faint 2.86** (2.60 on the panel) is not,
  and it is carrying live metadata (P1-13).
- The mono palette keeps every structural cue: `▌` is bold, the selected title is
  bold, group labels are bold uppercase, the timer bar is glyph + words, the
  receipt bars are `█`/`·`. Losing colour costs emphasis on times and the
  sparkline, not meaning.
- Glyphs only: no ASCII path. `supports_unicode()` exists but nothing calls it, so
  a non-UTF-8 locale crashes on `·`/`▌`/`▓`.
- Selection is never colour-only (bar + bold), overdue is never colour-only
  (`!` + `1d over`), done carries `✓` + strikethrough.

---

## 8. Top five fixes, in order

1. **Drive the merged v2 end to end, then re-run this list on it.** In the merged
   tree `app.py`, `editor/edit.py`, `editor/commands.py`, the CLI and the six test
   suites now exist; this review never exercised them. Confirm the keys, the
   inline editor, the palette, `--dump-view` and `tty_check.py` at 80×24 / 120×40,
   and re-check P0-2…P1-14 there — several are already touched by the lead's diff.
   The pure-layer fixes below stand on their own.
2. **`service.py`: make undo mean what it says, and never write `Untitled`.**
   Distinguish `add` (delete), `edit` (restore before), `delete`/`state`
   (restore), `log` (delete that `move_id`); guard empty/whitespace input in
   `update`; clamp `merge_edit`'s title.
3. **`parse.py`: parse the explicit date before the trailing bare hour.** Run
   `YYYY-MM-DD` (and `12 dec`) first, or require the bare hour not to be part of a
   date token. Add the spec's example table as parametrised cases — including
   `taxes 2027-03-01`, which fails today.
4. **`ui.py`: stop inventing time and stop truncating the footer.** `entry_right`
   must say minutes/hours late (or move the row to `OVERDUE`); `context` must say
   `tomorrow`; the footer must drop whole keycaps, never split one, and a test
   should assert no footer line contains `…` at 60–120 with a flash; reserve the
   edit preview line in `capacity`.
5. **Fix the agenda window and the finished-timer copy.** Clamp `cursor` to
   `rows`, size the window to `capacity` (keep the selection centred, keep the
   group label above it), and test the last-row case; make the timer check `done`
   before `running` so `time is up` can render.

Then: give weather an age, use `muted` for live metadata, log exactly one move
per finish, add the palette empty state and title, and transact the seed.

---

## 9. Score /50

| Category | Score | Why |
|---|---:|---|
| Hierarchy | 4 | Hero, agenda, receipt read in the right order at every size; duplicate "nothing queued" copy in hero + agenda. |
| Spacing | 3 | Group gaps and hero padding are right; 4 dead rows at the reference sizes, 17 at the last row. |
| Alignment | 4 | Times, durations, receipt columns and the `│` divider line up; the edit hint and a split keycap break it. |
| Colour | 3 | One accent holds; faint used as live text at 2.86:1, accent on every footer key and every time. |
| Typography | 4 | Weight/dim hierarchy is disciplined; `1 moves`, `q…`, `esc can…`, lowercase clock (spec'd). |
| States | 3 | Empty agenda/hero/receipt designed; no palette empty state, no no-match state, wrong timer state. |
| Keyboard | 1 | As pinned, no v2 key handling existed in this tree (the merged tree implements it; not exercised here). |
| Resize | 3 | 80/120 are clean; 60×18 help clipped, footer clipped to 83, wide panel truncates at 96/100. |
| Accessibility | 2 | Faint below AA/AAA, no ASCII fallback, but no meaning is carried by colour alone. |
| Paint | 4 | Pure, fast, invariant verified in 61k frames; renders a screen nobody can open. |
| **Total** | **31/50** | |

The renderer is a 40/50 artefact. It is attached to a product that is still 40%
built, and the 60% that exists says four false things.

---

## Appendix — the 80×24 frames

Reference frame (matches `SPEC.md` line for line; no visible defect in this state):

```text
  helm                                           thu 03 dec · 09:41 · 7° clear
  ────────────────────────────────────────────────────────────────────────────

  ▌ NOW                                                                f focus
  ▌ Apply to one job
  ▌ 20 min · daily nudge · not done today · Standup at 10:00

  TODAY
  ▌○        Apply to one job                                     ↻ daily · 20m
   ○ 10:00  Standup                                                        30m
   ○ 11:00  Read CSAPP chapter 3                                           45m
   ○ 14:00  Dentist  #health                                               60m
   ○ 16:00  Ship helm v0.3                                                 90m
  TOMORROW
   ○ 10:00  Coffee with Nika                              Tomorrow 10:00 · 60m
  LATER
   ○        Renew passport                                              12 Dec

  last 7 days  ▆▂·▅▃█▅  19 moves · 8h55                         today 3 · 1h40




  a add  ⏎ edit  d done  f focus  u undo  : cmd  ? help  q quit
```

The same frame the moment anything happens (flash from `a`/`d`):

```text
  a add  ⏎ edit  d done  f focus  u undo  : cmd  ? help  q…  ✓ added · 12 open
```

Editing the first row (receipt line pushed off, hint cut at every width):

```text
  ▌ apply▏to two jobs                                         ⏎ save  esc can…
  → no date or tag · save keeps what it had
  …
  (no `last 7 days` line; the footer follows the last agenda row)
```

Timer at zero:

```text
  ▌ NOW                                                               f resume
  ▌ Apply to one job                                                      0:00
  ▌ ▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓
  ▌ paused · 20m block
```

Last row selected (30 items):

```text
  ▌○ 00:11  task 29                                             Tomorrow 00:11

  last 7 days  ·  nothing logged yet — f starts a timer
  (17 blank lines)
  a add  ⏎ edit  d done  f focus  u undo  : cmd  ? help  q quit
```

What `taxes 2027-03-01` looks like after the parser:

```text
  ▌ NOW                                                                f focus
  ▌ Nothing queued
  ▌ a add something · : commands

  TOMORROW
  ▌○ 01:00  taxes 2027-03                                       Tomorrow 01:00
```

---

### Could not verify

The merged tree's `app.py`, `editor/edit.py`, `editor/commands.py`, the v2 CLI,
`--dump-view`, the v2 test suites and `scripts/tty_check.py` all postdate this
worktree and were not exercised. That includes the app-level semantics listed in
the brief: held-key behaviour, edit-mode key isolation, palette filtering and
selection, undo across a refresh, selection after delete, and add-with-empty-text
in the shell. The pure layers were tested directly; the shell here was the v0 one.

Also unverified: the `[in flight]` fixes in the lead's diff (undo kinds, event
overdue, 30-day cutoff, parser) — I saw the diff, I did not run it.
