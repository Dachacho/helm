# helm — Spec (v0.3)

## What it is

helm is the terminal tab you open before Twitter. It is an editable agenda that
picks **one move** for right now, starts a timer for it, logs what you finish,
and shows a seven-day receipt. One screen, no tabs, no navigation.

It is not a calendar app, a job tracker, a note editor, a habit tracker, or a
metrics dashboard. It is the ten-second decision surface on top of your day.

v0.3 is editor-first: the agenda is yours to type into, in plain language.
`helm add "dentist tomorrow 14:00 #health 45m"` is the whole data entry story.

---

## The screen

Real output of `helm --demo --preview 80x24` (each line is padded to 80 cells;
the trailing padding is trimmed here):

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
   ○ 15:00  Draft the README                              Tomorrow 15:00 · 45m

  THIS WEEK
   ○ 09:00  Review the parser tests                            Sun 09:00 · 30m

  ────────────────────────────────────────────────────────────────────────────
  last 7 days  ▆▂·▅▃█▅  19 moves · 8h55                         today 3 · 1h40
  a add  ⏎ edit  d done  f focus  u undo  : cmd  ? help  q quit
```

### Sections

**Header.** `helm` bold left. Right: the clock in muted
(`thu 03 dec · 09:41`, lowercase), then ` · ` and the weather — the temperature
in accent, the condition muted. `weather —` when the cache is empty. A
full-width faint `─` rule underneath.

**NOW (the hero).** A sticky block with an accent `▌` in column one and the
panel background. The label `NOW` in accent bold, right-aligned `f focus` (or
`f pause` / `f resume` while a timer exists). Then the focus title, bold. Then
one meta line: `20 min` in accent, the reason in muted, and the day context:
`Standup at 10:00`, `Standup until 10:30`, or `no commitments left · the day is
yours`. At 34+ rows the hero gains a blank line at the top and bottom.

If nothing is queued: `Nothing queued`, then `a add something · : commands`.

If a timer exists, the hero becomes `FOCUS` and shows the timer's title,
`mm:ss` right-aligned, a `▓▓▓░░` progress bar, and `in focus` / `paused` with
`· 25m block`. At zero it logs the block and the hero returns to `NOW`.

**Agenda.** One row per item, grouped by due date and labelled in uppercase
muted: `OVERDUE`, `TODAY`, `TOMORROW`, `THIS WEEK`, `LATER`, `SOMEDAY`.

```text
  ▌○        Apply to one job                          ↻ daily · 20m
   ○ 14:00  Dentist  #health                                60m
```

- Column 1: `▌` accent on the selected row, a space otherwise.
- Column 2: a state box — `○` todo, `◐` next, `◌` waiting/someday, `✓` done,
  `!` overdue.
- `HH:MM` accent for today, muted for other days, blanks for all-day items.
- Title in the body colour; bold when selected; struck through when done; tags
  appended as `#tag` in faint.
- Right side: `↻ daily · 20m`, `Tomorrow 10:00 · 60m`, `12 Dec`, `3d over`, or
  `someday`.

**Receipt line.** `last 7 days`, a seven-cell sparkline of minutes
(`▁▂▃▄▅▆▇█`, `·` for a day with nothing), `19 moves · 8h55`, and on the right
`today 3 · 1h40`. Empty: `last 7 days  ·  nothing logged yet — f starts a timer`.

**Footer.** Keys in accent bold with muted labels:
`a add  ⏎ edit  d done  f focus  u undo  : cmd  ? help  q quit`.
Below 58 content columns the list shortens to
`a add  ⏎ edit  d done  f focus  : cmd  ? help`. The right side is empty or a
flash. At 30+ terminal rows a faint rule separates the footer from the body.

### Wide layout

At content width ≥ 92 and height ≥ 30 (terminal 96+ columns, 30+ rows) the
body splits: agenda on the left (~56%), a faint `│` divider, and a receipt
panel on the right. The panel is, in order: `RECEIPT`, seven day rows
(`fri  ███████···  4  1h50`), a blank, `THIS WEEK` with `19 moves · 8h55` and
`best wed · 2h40`, a blank, a seven-column minutes chart with day labels, a
blank, and `UP NEXT` with the next event and `10:00 · in 19m`.

Below that width the same content stacks: hero, agenda, receipt line. At 34+
rows, if there is room under the agenda, a compact `OPEN` block lists today's
free windows (`10:30 → 14:00   3h30`).

### Editing

The selected row becomes an inline editor:

```text
  ▌ dentist tomorrow 14:00▏                      ⏎ save  esc cancel
  → Tomorrow 14:00  #health  45m
```

The preview line shows exactly what the parser lifted out. With no date or tag
it reads `→ no date or tag · save keeps what it had`.

### Palette and help

`:` opens a bottom band: a warm rule, `: query▏`, and up to six matching
commands with `▸` on the selected one. No box.

`?` replaces the body with keys, `TYPE LIKE YOU TALK` examples and their parse,
and a note that every timed block lands in the receipt.

### Too small

Below 60×18 the layout is abandoned:

```text
  helm
  needs 60×18 · this is 50×16
  resize the window or press q
```

---

## Keys

| Key | Behaviour |
|---|---|
| `a` | New item: an empty inline editor at the top of the agenda |
| `⏎` | Edit the selected item |
| `d` | Finish the selected item; it logs one move at its estimate |
| `f` | Start the focus timer; press again to pause, again to resume |
| `space` | Pause and resume the timer |
| `u` | Undo the last change (in this session) |
| `↑` `↓` `j` `k` | Move the selection |
| `g` `G` | Jump to the top / bottom |
| `:` | Command palette |
| `?` | Help |
| `r` | Rebuild the view from the store |
| `q` | Quit |
| `esc` | Cancel the editor, the palette, or the timer |

While the inline editor is open, every global key except `enter` (save), `esc`
(cancel) and the text-editing keys is suspended. While the palette is open,
only typing, `↑`/`↓`, `enter` and `esc` are handled.

---

## Typing like you talk

One parser turns a line into an item. Nothing is required; whatever it cannot
find stays in the title.

| You type | helm lifts out |
|---|---|
| `dentist tomorrow 14:00` | title `dentist`, tomorrow 14:00 |
| `standup today 9am` | title `standup`, today 09:00 |
| `read csapp mon` | title `read csapp`, next Monday (all day) |
| `renew passport 12 dec` | title `renew passport`, 12 December (all day) |
| `taxes 2027-03-01` | title `taxes`, 1 March 2027 |
| `gym every mon,wed 18:00` | title `gym`, repeats Mon and Wed at 18:00 |
| `water plants weekly` | title `water plants`, repeats weekly |
| `write the spec 45m` | title `write the spec`, 45-minute estimate |
| `deep work 1h30` | title `deep work`, 90-minute estimate |
| `clean the desk ~2h` | title `clean the desk`, 120-minute estimate |
| `dentist tomorrow 14:00 #health` | the same item, tagged `health` |

Rules, in words:

- Date words: `today`, `tomorrow`, weekday names (the next one, never today),
  `12 dec` / `dec 12`, `YYYY-MM-DD`. No other formats.
- Times: `14:00`, `9am`, `6pm`, or a bare hour (0–23) **only when a date word
  is also present**, so `Lesson 3.3` never becomes 03:00.
- Repeats: `daily`, `weekly`, `monthly`, `every mon,wed` (any weekday list).
  A repeating item never disappears when finished; its due date advances
  (`next_due`) and it returns to `TODO`.
- Estimates: `45m`, `45min`, `1h`, `1h30`, optional `~` or `about`.
- Tags: `#word` or `#with-dashes`, anywhere, de-duplicated.
- Whatever remains, whitespace-collapsed, is the title.

Editing merges instead of replacing: a title edit keeps the schedule, tags and
estimate you did not retype.

---

## How the focus is chosen

Deterministic integer scores, computed by `editor/focus.py` from the items and
the next unlearned lesson. No model, no randomness.

| Candidate | Score | Reason |
|---|---:|---|
| overdue item, soonest first | **90** | `2d overdue`, `overdue · 09:00` |
| prep for an event 0–2 days out whose title contains quiz/exam/interview/test/midterm/final | **80** | `prepare for Interview · tomorrow` |
| daily apply nudge, due today | **60** | `daily nudge · not done today` |
| item due today, time not past | **55** | `due 14:00` |
| item in `NEXT` state | **50** | `next in line` |
| next unchecked TinyGPT lesson | **40** | `next lesson` |
| open backlog (no due date) | **30** | `open` |

- A future item is not a candidate until its day arrives, unless it is marked
  `NEXT`. That is how a finished daily nudge steps aside: its due date advances
  to tomorrow and it leaves the focus list.
- The list is sorted by score descending, then by key ascending
  (`item:<id>`, `prep:<id>`, `lesson:<id>`). An overdue item always wins; the
  lesson at 40 beats open backlog at 30 and loses to `NEXT` at 50.
- Candidates are de-duplicated by key, so an overdue item is not listed twice.
- `Focus.minutes` is the item's estimate, or 20 for a task, 25 for a prep or a
  lesson. `helm focus --for N` overrides the displayed block only.
- The focus is the first candidate. The hero never guesses: every line of the
  meta row comes from the `Focus` object plus the next event on the agenda.

---

## Timer

`f` starts a block for the focus, `focus.minutes` long (or `--for` on the CLI,
which does not start anything — the CLI never owns a clock).

`TimerState(title, total, remaining, kind, item_id, lesson_id, running, done)`
counts **seconds**. The label is `mm:ss`. `tick_timer` subtracts one second;
`pause_timer` / `resume_timer` flip `running`; `space` does both.

- The bar fills as the block elapses: `▓` accent for done time, `░` faint for
  remaining.
- When the timer reaches zero it logs the full block, clears the hero, and
  flashes `✓ 25m logged · u undo`. The receipt moves at the same moment.
- `d` while a timer is running finishes the block early and logs
  `max(1, round(elapsed))` minutes — a finish is never logged as zero.
- `esc` cancels the timer without logging.
- Finishing the focus logs the move through `Agenda`, so the receipt and the
  agenda agree.

---

## Receipt

The last seven days, today last. Every finished item and every timed block is
one `move` with a title and minutes.

- `build_receipt(moves, now, days=7)` returns seven `ReceiptDay`s with `label`
  (`thu`), `iso`, `moves`, `minutes` and an `active` property, plus totals,
  today's numbers, and the best day (None when the week is empty).
- The screen shows a sparkline (`▌`-free, minutes scaled to `▁▂▃▄▅▆▇█`, `·` for
  zero), the move and minute totals, `today`, `best`, and at 120×40 a
  seven-column bar chart.
- No streaks, no guilt, no targets. A day with nothing is a `·`, not a failure.

---

## Data model and storage

Frozen dataclasses in `editor/model.py`:

```python
Item(id, title, state, kind, due, repeat, tags, minutes, all_day,
     created_at, done_at)
# state: TODO | NEXT | WAIT | SOMEDAY | DONE
# kind:  task | event | apply | lesson

Row(item_id, title, state, kind, due, all_day, repeat, tags, when, meta,
    section, overdue, minutes)

Focus(key, title, reason, kind, minutes, item_id, lesson_id, source_title, score)

TimerState(title, total, remaining, kind, item_id, lesson_id, running, done)

View(now, focus, focus_candidates, agenda, open_rows, next_row, tracker,
     receipt, weather, weather_detail)
# view.rows = agenda + open_rows

Receipt(days, moves, minutes, today_moves, today_minutes, best)
ReceiptDay(label, iso, moves, minutes)
```

SQLite, one file, WAL mode, at `~/.local/share/helm/helm.db` by default:

| Table | Columns | Purpose |
|---|---|---|
| `items` | `id, title, state, kind, due, repeat, tags, minutes, all_day, created_at, done_at` | the agenda |
| `moves` | `id, item_id, day, kind, title, minutes, at` | the receipt |
| `events` | legacy agenda events | imported into `items` on first seed |
| `cache` | `key, value, updated_at` | weather, `items_seeded` |
| `completions`, `opens` | day-keyed rows | legacy v0 data, kept readable |

- `Agenda` is the only writer. Every mutation (`add`, `update`, `complete`,
  `delete`, `log`, `set_state`, `undo`) goes through it and pushes an undo
  record. The undo stack lives in the process; the CLI is one-shot and does not
  persist it.
- First run seeds `items_seeded`: unfinished `tasks.md` lines become items, and
  one `Apply to one job` item is created (`kind=apply`, daily, 20 minutes,
  all day) unless something titled "apply" already exists.
- Due dates are local-time ISO strings. `repeat` is `daily`, `weekly`,
  `monthly` or a weekday list (`mon,wed`).
- `helm --dump-view` prints the whole `View` as JSON (`dataclasses.asdict`,
  datetimes as ISO strings). `helm --dump-state` keeps the legacy v0 `State`
  for older scripts.

---

## CLI

The TUI is the product. Every command below is the same product without a
terminal; all writes go through `Agenda`.

| Command | Effect |
|---|---|
| `helm` | Open the screen. Without a TTY, print the `now` line and a hint |
| `helm add "dentist tomorrow 14:00 #health"` | Parse and add. Prints `added <id>: <title> · <when>` |
| `helm list [--all]` | `id  box  due  title  #tags  minutes`, today first, done only with `--all` |
| `helm done <id\|title> [-m N]` | Finish, log the estimate or `N` minutes, print `done … · Nm logged` |
| `helm rm <id\|title>` | Delete |
| `helm edit <id\|title> "new text"` | Retitle/reschedule, keeping what was not retyped |
| `helm log <minutes> <title>` | Log time without an item |
| `helm receipt` | Seven day rows with moves and minutes, totals, best day |
| `helm now` / `helm --brief` | One line: `NOW  title · 20m · reason · Standup at 10:00` |
| `helm focus [--for N]` | The one move and `press f in helm`, no screen |
| `helm doctor` | Config path, database path and item count, health of tasks/learning/inbox/git/weather |
| `helm weather` | Fetch and cache conditions (the only network call) |
| `helm note "text"` | Write `inbox/YYYY-MM-DD-HHMMSS.md` |
| `helm init [--force]` | Write `~/.config/helm/config.toml` with absolute paths |
| `helm --demo` | Sample data, in-memory store, never touches real files |
| `helm --preview WxH` | Render `View` at a fixed size and exit |
| `helm --no-color` | Mono palette (`NO_COLOR=1` does the same) |
| `helm --dump-view` | The editor `View` as JSON |
| `helm --dump-state` | The legacy `State` as JSON |

Matching rules for `<id|title>`: an id prefix first, then an exact
case-insensitive title, then a unique substring. No match exits 1 with
`no match for '…' · try: helm list`; several matches exit 1 with the candidate
ids and titles.

`helm cal add "Dentist" --at "14:00" --for 60` creates an item with
`kind=event` due today at 14:00 for 60 minutes; `--at` also accepts
`"YYYY-MM-DD HH:MM"`. `helm cal list`, `helm cal rm`, `helm task add` and
`helm task list` are aliases onto the same agenda. They do not touch
`tasks.md` any more — the database is the agenda.

`helm --demo --preview 80x24` builds the sample `View` through the real
`Agenda` against an in-memory database and renders it with `ui.render_view`.
State flags (`--demo`, `--no-color`, `--preview`, `--dump-*`, `--brief`) are
accepted before or after the subcommand.

---

## Layout and resize

- Outer padding: 2 columns. Content width is `width − 4`.
- Minimum canvas: **60×18**. Below it, the notice screen is drawn.
- **80×24** is the reference: single column, hero, agenda with groups, receipt
  line, full footer.
- **120×40** is the reference large size: two columns, receipt panel with the
  week chart, framed footer.
- Two columns at content width ≥ 92 **and** 30+ rows; stacked otherwise.
- Roomy at 34+ rows: blank lines around the hero.
- Tight sizes lose agenda rows and the receipt panel, never the hero or the
  footer.
- The agenda window keeps the selected row visible and starts at a group label
  when it can.
- No horizontal scrolling. Every row is truncated with an ellipsis, never
  wrapped.

---

## Empty and error states

| Situation | What you see |
|---|---|
| empty agenda | `— nothing queued · a adds the first thing` |
| no focus | hero says `Nothing queued` and `a add something · : commands` |
| empty receipt | `last 7 days  ·  nothing logged yet — f starts a timer` |
| no weather cached | `weather —` in the header |
| no next event | `no commitments left · the day is yours` |
| no `tasks.md` / `PROGRESS.md` | no imported items, no lesson; everything else renders |
| not a git repo | `helm doctor` says `unavailable · not a git repo`; nothing else breaks |
| weather fetch fails | the old cache stays, or `weather unavailable`; the screen renders |
| below 60×18 | the resize notice |

Every source failure is contained. `helm doctor` reports the truth per source,
with real ages or the error that made it unavailable. Nothing is presented as
fresher than it is.

---

## Performance

- First paint target < 150 ms. The initial `View` is built before the app
  starts where possible; the store is local SQLite.
- The UI thread never reads a file, git, or the network. Weather is fetched in
  a worker (`asyncio.to_thread`) when the cache is missing or older than 30
  minutes, then patched in and repainted.
- Git is read with a 2-second timeout; HTTP with 5 seconds.
- Idle ~0% CPU, < 80 MB RAM. On-demand process, not a daemon.
- `render_view` never raises for width ≥ 60 and height ≥ 18, returns exactly
  `height` lines, and no line exceeds `width` cells.
- No new runtime dependencies: Python 3.12, `textual`, `httpx`.

---

## Scope

**v0.3 (this release):** the editor-first screen, plain-language add, inline
edit, focus + timer, receipt, undo, palette, help, agenda in SQLite, CLI for
everything without a TUI, `--preview` / `--demo` / `--dump-view`, doctor,
config, tests for parser, editor, focus, UI and CLI.

**Next:** evening review, 10:00 notification, ICS export, optional AI layer
through the OpenCode CLI (IDs only, validated, deterministic fallback), optional
phone brief.

**Never:** a job tracker or feed, note editor, planner with projects/tags/
priorities, habit streaks, twenty-metric dashboard, accounts, sync, telemetry,
plugins, native/web/mobile app.

Every feature must pass: *does this help me decide what to do next, this
morning, in under 10 seconds?*
