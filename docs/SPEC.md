# helm — Spec

## What it is

A terminal cockpit that answers three questions every morning:

1. **What's today?** Events, time until the next commitment, weather.
2. **What now?** One action, a reason, two next.
3. **What's slipping?** Stalled learning, stale inbox, too many open tasks.

Plus four momentum numbers. One screen. No navigation.

Not a calendar app, job tracker, note editor, habit tracker, or metrics dashboard.

---

## The screen

Real output of `helm --demo --preview 80x24`:

```text
  helm                                         Wed 2 Dec · 10:04 · 3° overcast
  ────────────────────────────────────────────────────────────────────────────

  ▌ DO THIS NOW                                                    d mark done
  ▌ Check jobs — LinkedIn, jobs.ge
  ▌ 15 min · daily nudge · not done today
  ▌ 3h56 free before Dentist at 14:00

  UP NEXT
  ○ Lesson 0.2 — matmul & broadcasting                                     40m
  ○ Wire the weather pane

  TODAY                                                             next 14:00
    09:00  Standup                                                         30m
  ▸ 14:00  Dentist                                                         60m
  no rain today

  ATTENTION
  ! tinygpt idle 4d · 1 inbox item > 7 days

  PROGRESS
  8/32 lessons   14 commits this week   6 tasks done   12 days active

  a add   n note   d mark done   u undo   ? guide   q quit     refreshed 10:04
```

### Sections

**Header.** `helm` bold left. `Wed 2 Dec · 10:04` muted right, then ` · ` and the
weather (`3° overcast`, temperature in accent, condition muted). A full-width
`─` rule underneath. Weather older than two hours appends `· 3h old`.

**DO THIS NOW.** The only hero. One full-width row with an accent `▌` in the first
column and a dim panel background, containing:

- `DO THIS NOW` in accent bold, with `d mark done` right-aligned when an action exists.
- The action title, bold.
- `15 min · you apply daily · not done today` — minutes in accent, reason muted.
- A day-context line in muted: `3h56 free before Dentist at 14:00`, or
  `Standup until 09:30`, or `no more commitments today · the day is yours`.

Empty state: `NOTHING QUEUED`, `Add the next thing:`, and four bracketed
actions — `[a] add a task`, `[n] note`, `[u] undo`, `[?] guide`.

**UP NEXT.** Up to two actions after DO THIS NOW (`○ title` with trailing minutes), which
is what `build_state` supplies. The renderer accepts up to three rows (the
`--demo` fixture fills two) and one row below 24 terminal rows. When empty it
shows `— nothing queued` (nothing to do) or `— nothing after this` (the current
item is the last one), unless the layout is too tight to spare the rows.

**TODAY.** A window around the next commitment, not the first N of the day: `1` event below 24 rows, `2` at 80×24, `5` at 34+ rows. Format:
`HH:MM  Title` with duration right-aligned. The next event is prefixed `▸` and
its time is accent; past events are muted. The right side of the label is
`next 14:00`, `● Standup until 09:30` for an ongoing event, or `open day`.
A summary line follows with conditions (`no rain today`, `rain 16:00`) or the
current event; free time lives in the DO THIS NOW context, which already answers the
same question. Empty state: `— nothing on the agenda`.

**ATTENTION.** `!` in accent, then up to three strings joined by ` · `. Empty
state: `— nothing stale`.

**PROGRESS.** Four `value label` pairs, three spaces apart:
`8/32 lessons   14 commits this week   6 tasks done   12 days active`.
`lessons` shows `—` when `PROGRESS.md` has no rows. `day active` is singular
at one.

**Day strip** (34+ rows and 96+ cols). A one-line map from 08:00 to 22:00,
widened to cover any event outside that range. `▓` accent for upcoming/ongoing
events, `▓` faint for finished ones, `│` bright for now (only on a free cell,
so it never hides an event), `─` faint elsewhere. Hidden when there are no
events.

**OPEN TIME** (34+ rows, and either 96+ cols or 40+ rows). Open windows of at least
15 minutes from now until `day.end` (default 23:00), events removed. Max three
rows:
`10:04 → 14:00` left, span right in accent. Header right shows the last end
time.

**Footer.** Keys are accent bold, labels muted. Three tiers keep it stable:

- **88+ columns:** `a add   n note   d mark done   u undo   r refresh   ? guide   q quit`
- **72–87 columns:** drop `r refresh`; the guide still lists it.
- **60–71 columns:** `d done` and `? help` shorten the labels.

Right side is `refreshed HH:MM`, a compact `HH:MM`, `partial` when any source
is unavailable, a flash, or a hint. A flash never changes the key positions.
When the terminal is 34+ rows tall, a second `─` rule separates the footer from
the body.

**Too small.** Below 60×18 the layout is abandoned for a short notice. It starts
with:

```text
  helm
  needs 60×18 · this is 50×16
  resize the window or press q
```

---

## Data flow

```text
sources → flow.build_state() → State → render.render_screen() → app.py
```

- `flow.py` reads the sources, scores candidates, and returns a `State`. Each
  source is parsed by a small function that takes a path and returns data
  (`parse_tasks`, `parse_progress`, `inbox_stats`, `git_commits`).
- `render.py` is pure: `State + (width, height) → Rich Text`. No file reads, no
  network, no widgets. `render_help()` draws the `?` screen the same way.
  Tests render it headlessly at fixed sizes.
- `app.py` is the Textual shell. It paints `render_screen` / `render_help`,
  handles keys and the inline prompt, and owns the refresh timers. The initial
  `State` is built before the app starts, so first paint is immediate.
- `store.py` owns SQLite: `events`, `completions`, `opens`, `cache`.

The weather fetch is the only network call. It runs in a worker thread
(`asyncio.to_thread`) when the cache is missing or older than 30 minutes, then
patches the `State` and repaints. Refreshes also rebuild the `State` off the UI
thread with their own SQLite connection. The UI thread never waits on I/O.

---

## Sources

| Source | Path / origin | Age |
|---|---|---|
| Events | SQLite `events` (`store.py`) | always fresh |
| Tasks | `tasks.md`, `- [ ]` / `- [x]` lines | file mtime |
| Learning | `PROGRESS.md`, `\| [x] \| 0.2 \| title \|` rows | file mtime |
| Inbox | `inbox/`, recursive file count + oldest mtime | oldest file age |
| Commits | `git log --since=7.days` in `tasks.md`'s directory | read now, `unavailable` outside a repo |
| Weather | Open-Meteo, cached in SQLite | cache age |
| Days active | SQLite `opens`, one row per day | — |

Age formatting: `< 60s` → `fresh`, then `Nm old`, `Nh old`, `Nd old`.

Every source is wrapped in its own `try` in `build_state`. A failure marks that
source `ok=False` (with an error string when an exception was caught), contributes
empty data, and never raises. `?` lists each source with its age or its error;
`helm doctor` prints the same health without opening the TUI.

All paths are configurable in `~/.config/helm/config.toml`. Relative paths
resolve from the current working directory; `helm init` writes absolute paths
derived from the directory it was run in.

---

## Ranker (deterministic, v0)

| Candidate | Score |
|---|---:|
| daily job nudge, not done today | +60 |
| task at open position *n* | 50 − 5 × min(*n*, 5) |
| next learning lesson | +40 |
| next lesson, ≥ 40 free minutes before the next event | +20 |

- Task scores are therefore `50, 45, 40, 35, 30, 25`, then `25` for every later
  open task. Only open tasks take a position; done tasks are skipped.
- The free window runs from now — or from the end of the current event — to the
  next event's start. No next event means no bonus.
- **Do now** = highest score.
- **Next** = the following two actions in rank order.
- Ties break by action ID, ascending (`job` < `lesson:0.2` < `task:7`). A
  boosted lesson at 60 therefore loses to the job nudge at 60.
- Reason strings are fixed per kind: `daily nudge · not done today`,
  `next in line`, `next TinyGPT lesson`, and
  `next TinyGPT lesson · fits before 14:00` for the bonus case.

**Slipping** is separate from the score:

| Signal | Threshold | Text |
|---|---|---|
| learning idle | `PROGRESS.md` untouched ≥ 3 days | `tinygpt idle 4d` |
| stale inbox | oldest item ≥ 7 days | `1 inbox item > 7 days` |
| task pile-up | ≥ 8 open tasks | `11 open tasks` |

Capped at three entries.

No LLM in v0. If the decision can't be explained, the ranker is wrong.

---

## First run

The first launch shows a one-page welcome instead of the cockpit. It explains,
in plain words:

```text
WELCOME TO HELM
helm reads your files and tells you one thing to do next.

1  Read DO THIS NOW — that is the one thing.
2  Press d when it is done — the next thing moves up.
3  Press a to add a task, or n to write a note.
4  Press u to undo the last completion.
5  Press ? anytime for the full guide.

READING
tasks.md · PROGRESS.md · inbox/ · agenda · git

Press any key to start.
```

Any key dismisses it and writes `seen_welcome` to the SQLite cache, so it does
not return. `?` dismisses it and opens the guide. It is skipped in `--demo` and
in `--preview`.

---

## Interaction

Single keys, no chords, no mouse.

| Key | Behaviour |
|---|---|
| `a` | Open the inline prompt, labelled `+ task`; `enter` appends `- [ ] …` to `tasks.md` |
| `n` | Open the inline prompt, labelled `+ note`; `enter` writes `inbox/YYYY-MM-DD-HHMMSS.md` |
| `d` | Mark the DO THIS NOW action done (see below) |
| `u` | Undo the last completion and put it back in the queue |
| `r` | Rebuild the `State` from every source |
| `?` | Toggle the guide; any key closes it |
| `q` | Quit |
| `esc` | Cancel the inline prompt |

The prompt is a row at the bottom of the screen with a label, an `Input`, and
the hint `enter saves · esc cancels`. Empty input is a no-op. While the prompt
is open, the global keys are suspended; only `enter` and `esc` are handled.

`d` acts on DO THIS NOW only:

- **job** → writes a `completions` row for today; the nudge returns tomorrow.
- **task** → ticks `[x]` on that exact line of `tasks.md`, falling back to a
  title match if the line moved.
- **lesson** → ticks the matching row in `PROGRESS.md` by lesson number.

After any completion the app rebuilds the `State`, so the next item moves into
DO THIS NOW, and shows `✓ done` in the footer for four seconds. A failure shows
`not found` in danger colour.

Two safety rails keep a held key from clearing the queue:

- a second `d` within one second is ignored;
- after four completions in ten seconds, `d` pauses with `paused · u undo`.

`u` walks back through this session’s completions one at a time. It removes the
`completions` row for the job nudge, or puts the exact task line / lesson row
back to `[ ]`, then rebuilds the `State`. The footer shows `u undo` at every
width. The welcome screen teaches it on first launch.

Timers: the clock and free window update every 15 seconds; a full source
rebuild runs every `refresh.seconds` (default 300, clamped to at least 60). A
date change during the tick triggers a rebuild. Resize repaints at the new size.

---

## Layout and resize

- Outer padding: 2 columns. Content width is `width − 4`.
- Minimum drawable canvas: **60×18**. Below it, the replacement screen is drawn.
- **80×24** is the reference size: one column, two UP NEXT rows, two events,
  full footer.
- **120×40** is the reference large size: two columns, two UP NEXT rows, up to
  five events, day strip, free windows, framed footer.
- Two columns when content width is ≥ 92 (terminal ≥ 96): UP NEXT on the left
  (~52%), TODAY on the right, gutter 4. Otherwise stacked, UP NEXT above TODAY.
- Roomy at 34+ rows: blank line inside the hero, day strip and OPEN TIME when there
  is width, bottom rule. Gap between blocks becomes 2 rows at 38+.
- Tight below 24 rows: one UP NEXT row, one event, no gap between UP NEXT and TODAY,
  and ATTENTION / PROGRESS collapse to one line each with their labels inline.
- No horizontal scrolling. Text truncates with an ellipsis.

---

## Local agenda

An agenda, not a calendar app.

- Event: title, date, start, duration.
- Today: next events, the current event, free time until the next commitment.
- Add / delete via CLI (`helm cal add/list/rm`).
- No recurrence, invites, attendees, time zones, month/week views.

Storage: one SQLite table, local time ISO strings. See `store.py`.

```bash
helm cal add "Dentist" --at "14:00" --for 60
helm cal list
helm cal rm <id>
```

`--at` accepts `HH:MM` (today) or `YYYY-MM-DD HH:MM`. `--for` defaults to 30.
`cal list` shows today only, with the ID needed for `rm`.

Sync later, not now: `helm export --ics` (v1), read-only ICS import (v1.1).

---

## Momentum

Four positive numbers, no streaks, no guilt:

| Metric | Source |
|---|---|
| lessons done / total | `PROGRESS.md` row count |
| commits this week | `git log --since=7.days` |
| tasks done | `- [x]` lines in `tasks.md` |
| days active | count of rows in SQLite `opens` |

If a metric starts feeling like guilt, delete it.

---

## AI layer (v1, optional, zero cost)

- Provider: shell out to the **OpenCode CLI** (existing subscription, no API bill).
- Input: compact `State` + candidate actions (IDs only).
- Output: strict JSON — `do_now`, `then`, `ignore_today`, `rotting`, `note`.
- Validation: every ID must exist; unknown IDs dropped; bad output → deterministic ranker.
- One call per morning, cached; timeout; manual regenerate.
- The app works with the AI disabled.

The model may have an opinion. It may not have facts you didn't give it.

---

## Performance

- Cache-first: the `State` is built before the TUI starts, so first paint does
  not wait on a source. Weather is served from SQLite and refreshed in the
  background.
- First paint target < 150 ms.
- One failing source never crashes the app; each is contained.
- Git is read with a 2-second timeout; HTTP with a 5-second timeout.
- Idle ~0% CPU, < 80 MB RAM. On-demand process, not a daemon.

---

## Design

- Near-black background, one warm accent, everything else grayscale.
- No boxes inside boxes. Thin rules and whitespace.
- Align columns. Dim metadata, bold content.
- Design every empty state (`— nothing today`, `— nothing stale`).
- No animations, no spinners. Data swaps in place.
- Keyboard-first: `a` add, `n` note, `d` done, `r` refresh, `?` help, `q` quit.

Palette: bg `#0B0C0E`, panel `#14171C`, text `#E8E8E3`, muted `#9A9FA8`,
faint `#4A4F57`, accent `#E5B567`, danger `#E06C75`, success `#8FBF7F`.
`NO_COLOR` (or a non-colour terminal) switches to a mono palette with the same
layout. Live metadata uses `muted`; `faint` is reserved for rules and decoration.

---

## Scope

**v0 (shipped):** the screen above, real sources, deterministic ranker, `a`/`n`/`d`/`r`/`?`/`q`,
inline prompt, local agenda, weather cache + background refresh, day strip and
free windows at large sizes, `helm now` / `--brief`, `--preview`, `--demo`,
`--no-color`, `--dump-state`, `helm doctor`, `helm init`, tests for `flow.py`.

**v1:** evening review, 10:00 `launchd` notification, command palette, AI
synthesizer via OpenCode CLI, optional phone brief, ICS export.

**Never:** note editor, planner with projects/tags/priorities, habit streaks,
20-metric dashboard, accounts, sync, plugins, native/web/mobile app.

Every feature must pass: *does this help me decide what to do next, this
morning, in under 10 seconds?*

---

## Definition of done

- `helm --dump-state` prints valid JSON.
- `helm` renders at 80×24 and 120×40.
- `helm --demo --preview 60x18` shows a complete screen, not a broken one.
- `q` quits, `r` refreshes, `d` completes the current action and the queue
  moves up.
- `a` and `n` write to the right files; `enter` saves, `esc` cancels.
- `?` shows every source with a real age or error.
- No blocking network I/O in `app.py`.
- The "do now" decision is explainable from the score table.
