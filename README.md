# helm

helm is a terminal agenda that picks one move for right now, runs a timer for
it, logs what you finish, and shows the last seven days. One screen, keyboard
only, one warm accent, no boxes.

It exists because the plan is never the problem — the decision is. Calendars,
notes and task lists store state; helm makes the call, in the ten seconds before
you open something else.

## Install

```bash
python3 -m venv .venv
.venv/bin/pip install -e .
.venv/bin/helm init      # write ~/.config/helm/config.toml
.venv/bin/helm
```

Python 3.12+. The only dependencies are `textual` and `httpx`. `helm init` writes
absolute paths derived from the directory you run it in; `--force` overwrites.

## Ten seconds

1. **Type like you talk.** Press `a`, type `dentist tomorrow 14:00 #health`,
   press `⏎`. helm lifts out the date, tag and estimate; the title is what is
   left.
2. **Read `NOW`.** One item, its estimate, the reason it won, and what is next
   on the calendar.
3. **Press `f`.** A timer starts for that block. `space` pauses, `f` resumes.
4. **Press `d`.** It is done, one move is logged with its minutes.
5. **The receipt grows.** `last 7 days ▆▂·▅▃█▅ 19 moves · 8h55` — no streaks, no
   targets, no guilt.
6. `:` is the escape hatch, `?` is the guide, `q` quits.

The daily nudge — `Apply to one job`, 20 minutes — is seeded on first run so
the first morning has something real in it.

## What it looks like

At 80×24, real output of `helm --demo --preview 80x24`:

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

At 120×40, real output of `helm --demo --preview 120x40` — agenda left, receipt
right, week chart, `UP NEXT`:

```text
  helm                                                                                   thu 03 dec · 09:41 · 7° clear
  ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

  ▌
  ▌ NOW                                                                                                        f focus
  ▌ Apply to one job
  ▌ 20 min · daily nudge · not done today · Standup at 10:00
  ▌

  TODAY                                                              │ RECEIPT
  ▌○        Apply to one job                           ↻ daily · 20m │
   ○ 10:00  Standup                                              30m │ fri  ████████████░░░░░░                4   1h50
   ○ 11:00  Read CSAPP chapter 3                                 45m │ sat  ███░░░░░░░░░░░░░░░                1    25m
   ○ 14:00  Dentist  #health                                     60m │ sun  ░░░░░░░░░░░░░░░░░░                ·      —
   ○ 16:00  Ship helm v0.3                                       90m │ mon  ██████████░░░░░░░░                3   1h30
                                                                     │ tue  ██████░░░░░░░░░░░░                2    50m
  TOMORROW                                                           │ wed  ██████████████████                6   2h40
   ○ 10:00  Coffee with Nika                    Tomorrow 10:00 · 60m │ thu  ███████████░░░░░░░                3   1h40
   ○ 15:00  Draft the README                    Tomorrow 15:00 · 45m │
                                                                     │ THIS WEEK
  THIS WEEK                                                          │ 19 moves  ·  8h55
   ○ 09:00  Review the parser tests                  Sun 09:00 · 30m │ best wed  ·  2h40
                                                                     │
  LATER                                                              │ MINUTES
   ○        Renew passport                                    12 Dec │                     ██
   ○        Book a dentist follow-up                          17 Dec │                     ██
                                                                     │ ██                  ██
  SOMEDAY                                                            │ ██          ██      ██  ██
   ◌        Inbox zero                                          wait │ ██          ██      ██  ██
   ◌        Read Deep Learning ch. 5                         someday │ ██          ██  ██  ██  ██
   ◌        Learn vim macros                                 someday │ ██  ██      ██  ██  ██  ██
                                                                     │ fri sat sun mon tue wed thu
  OPEN                                                               │
  10:30 → 14:00                                                 3h30 │ UP NEXT
  15:00 → 22:00                                                   7h │ 10:00  Standup                           in 19m
                                                                     │ 14:00  Dentist                          in 4h19


  ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
  a add  ⏎ edit  d done  f focus  u undo  : cmd  ? help  q quit
```

Both are generated from the same `View` and renderer the app paints, not
mockups. At 60×18 the screen still has the header, the hero, a shorter agenda,
the receipt line and a shorter footer; below 60×18 it prints a resize notice
instead.

## Keys

| Key | What it does |
|---|---|
| `a` | New item — an inline editor at the top of the agenda |
| `⏎` | Edit the selected item; the preview line shows the parse |
| `d` | Finish it; logs one move at its estimate (0 if it has none) |
| `f` | Start the focus timer; again to pause, again to resume |
| `space` | Pause / resume the timer |
| `u` | Undo the last change in this session |
| `↑ ↓ j k` | Select |
| `g G` | Top / bottom |
| `:` | Command palette |
| `?` | Help: keys, parse examples, receipt |
| `r` | Rebuild from the database |
| `q` | Quit |
| `esc` | Cancel the editor, palette or timer |

While editing, only `enter` (save), `esc` (cancel) and text keys work. While the
palette is open, only typing, arrows, `enter` and `esc` work.

## Type like you talk

| You type | helm lifts out |
|---|---|
| `dentist tomorrow 14:00` | tomorrow 14:00 |
| `standup today 9am` | today 09:00 |
| `read csapp mon` | next Monday, all day |
| `renew passport 12 dec` | 12 December, all day |
| `taxes 2027-03-01` | 1 March 2027 |
| `gym every mon,wed 18:00` | repeats Monday and Wednesday |
| `water plants weekly` | repeats weekly |
| `write the spec 45m` | 45-minute estimate |
| `deep work 1h30` | 90-minute estimate |
| `dentist tomorrow 14:00 #health` | tagged `health` |

No syntax to learn: a bare number is only a time when a date word is present,
so `Lesson 3.3` stays a title. Repeating items never vanish — finishing one
advances its due date.

## How the focus is chosen

Integer scores, no model, no randomness:

| Candidate | Score |
|---|---:|
| overdue, soonest first | 90 |
| prep for an exam/interview/quiz 0–2 days out | 80 |
| daily apply nudge, due today | 60 |
| item due today, time not past | 55 |
| `NEXT` | 50 |
| next TinyGPT lesson | 40 |
| open backlog (no due date) | 30 |

A future item is not a candidate until its day arrives, unless it is marked
`NEXT`. That is how a finished daily nudge steps aside: its due date advances to
tomorrow and it leaves the focus list. Highest wins; ties break by key
ascending. The hero prints the winning reason (`2d overdue`, `daily nudge · not
done today`, `due 14:00`, `next in line`, `next lesson`, `open`), so the
decision is always explainable.

## Receipt

Every finished item and every timed block is one move with a title and minutes.
The last seven days show as a sparkline on the 80×24 screen and as a seven-day
bar chart plus totals at 120×40. `helm receipt` prints the same numbers without
a terminal. Nothing is a streak; a day with nothing is a `·`.

## Where the data lives

| What | Where |
|---|---|
| Config | `~/.config/helm/config.toml` (paths, coordinates, day start/end, refresh) |
| Agenda + receipt | `~/.local/share/helm/helm.db` (SQLite, WAL) — `items` and `moves` |
| Weather | the same database, cached for 30 minutes |
| Notes | `inbox/YYYY-MM-DD-HHMMSS.md` via `helm note` or the palette |
| Tasks | `tasks.md` is imported into the agenda once; after that the database is the source of truth |
| Learning | `PROGRESS.md` is still read for the next lesson and ticked when you finish a lesson focus |

All paths are configurable. Relative paths resolve from the current working
directory; `helm init` writes absolute ones. `helm --demo` uses an in-memory
database and never touches the real files.

## CLI

The same product without the screen. Every write goes through the same `Agenda`
the TUI uses.

```bash
helm add "dentist tomorrow 14:00 #health 45m"   # added 3f9a1c2b: dentist · Tomorrow 14:00 · 45m
helm list                                       # id  box  due  title  #tags  minutes
helm list --all                                 # include finished
helm done dentist                               # id prefix, exact title, or unique substring
helm done 3f9a -m 55                            # override the logged minutes
helm edit dentist "tooth doctor 30m"            # keep what you did not retype
helm rm dentist
helm log 25 "wrote the parser"                  # time without an item
helm receipt                                    # last 7 days, totals, best day
helm now                                        # NOW  <one move> · 45m · due 14:00 · Standup at 10:00
helm focus --for 30                             # FOCUS  <one move> · 30 min · <reason>
helm doctor                                     # config, database, source health
helm weather                                    # the only network call
helm init                                       # write a config with absolute paths
helm --demo --preview 80x24                     # a fixed frame, no terminal
helm --dump-view                                # the whole View as JSON
```

`helm cal add "Dentist" --at "14:00" --for 60`, `helm cal list`, `helm cal rm`,
`helm task add` and `helm task list` are aliases onto the agenda. `helm` with no
arguments outside a terminal prints the `now` line plus a hint instead of
launching the TUI.

## Design notes

- Near-black background (`#0B0C0E`), one warm accent (`#E5B567`), five grays,
  nothing else. `danger` and `success` exist for errors and completions.
- No boxes inside boxes. Thin `─` rules, one `▌` bar for the selected move, one
  `│` divider at wide sizes.
- Metadata is muted; content is bright; rules are faint. Uppercase only for
  section labels.
- Every empty state is written: `— nothing queued`, `nothing logged yet — f
  starts a timer`, `weather —`, `no commitments left · the day is yours`.
- No animations and no spinners. Data swaps in place.
- `NO_COLOR=1` or `helm --no-color` uses the mono palette; the layout is
  identical.
- UTF-8 glyphs are assumed (`─ ▌ ⏎ ○ ◐ ◌ ✓ ▓ ░ ▁▂▃▄▅▆▇█`). There is no ASCII
  fallback yet.

## Development

```bash
python3 -m venv .venv
.venv/bin/pip install -e . pytest ruff
PYTHONPATH=src .venv/bin/python -m pytest -q
PYTHONPATH=src .venv/bin/helm --demo --preview 80x24
.venv/bin/ruff check src tests scripts
```

`editor/model.py` holds the frozen dataclasses; `editor/parse.py` is the
plain-language parser; `editor/focus.py` scores the move, builds the receipt and
runs the timer; `editor/service.py` is the only writer (`Agenda`); `ui.py` is
pure `View + size -> Rich Text`; `app.py` owns time, keys and the terminal;
`__main__.py` is the CLI. `docs/SPEC.md` is the authoritative behaviour spec.

## Limits

- No recurrence beyond daily/weekly/monthly/weekday lists, no invites,
  attendees, time zones, or month/week views.
- No accounts, sync, telemetry, plugins, or AI.
- No mouse support.
- Weather is current temperature and condition only.
- `helm --dump-state` is the legacy v0 JSON kept for older scripts; new
  integrations should use `--dump-view`.
