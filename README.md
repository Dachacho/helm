# helm

helm is a terminal cockpit for the day. One screen answers three questions — **what's today?** (agenda, time until the next commitment, weather), **what now?** (one action, the reason it won, two queued behind it), and **what's slipping?** (stalled learning, a stale inbox, too many open tasks) — plus four momentum numbers: lessons done, commits this week, tasks done, days active.

It reads the files you already keep (`tasks.md`, `PROGRESS.md`, `inbox/`), a local SQLite agenda, and your git log. There is no second system to maintain: no accounts, no sync, no AI, no job tracker. One screen, keyboard only.

## Use it in 10 seconds

1. Read **DO THIS NOW**. That is the one thing, with the reason it won.
2. Press **d** when it is done. The next thing moves up.
3. Press **a** to add a task, **n** to write a note, **u** to undo the last completion.
4. Press **?** for the full guide. Press **q** to quit.

The first launch shows a one-page welcome with those same five steps.

## What it looks like

At 80×24 — single column, two events, the six main keys:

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

At 120×40 — two columns, up to five events, a day strip, and the free windows:

```text
  helm                                                                                 Wed 2 Dec · 10:04 · 3° overcast
  ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

  ▌ DO THIS NOW                                                                                            d mark done
  ▌
  ▌ Check jobs — LinkedIn, jobs.ge
  ▌ 15 min · daily nudge · not done today
  ▌ 3h56 free before Dentist at 14:00
  ▌


  UP NEXT                                                       TODAY                                       next 14:00
  ○ Lesson 0.2 — matmul & broadcasting                   40m      09:00  Standup                                   30m
  ○ Wire the weather pane                                       ▸ 14:00  Dentist                                   60m
                                                                  19:00  Deep work block                           90m
                                                                no rain today


  08:00 ───────▓▓▓▓────│────────────────────────────▓▓▓▓▓▓▓──────────────────────────────▓▓▓▓▓▓▓▓▓▓▓─────────── 22:00


  OPEN TIME                                                                                                until 22:00
    10:04 → 14:00                                                                                                 3h56
    15:00 → 19:00                                                                                                 4h00
    20:30 → 22:00                                                                                                 1h30


  ATTENTION
  ! tinygpt idle 4d · 1 inbox item > 7 days


  PROGRESS
  8/32 lessons   14 commits this week   6 tasks done   12 days active





  ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
  a add   n note   d mark done   u undo   r refresh   ? guide   q quit                                 refreshed 10:04
```

Both are real output from `helm --demo --preview 80x24` and `helm --demo --preview 120x40`, not mockups.

## Requirements

- Python 3.12 or newer.
- A UTF-8 terminal that can draw `─ ▌ ▸ ○ ▓ │ ·`. No ASCII fallback yet.
- At least **60×18** cells. **80×24** is the recommended size; 96×34 and up adds the two-column layout and day strip, and 80×40 or 96×34 adds free windows. Below 60×18 helm prints a "needs 60×18" screen instead of a broken layout.
- Keyboard-first. There is no mouse support and no mouse fallback.

## Install

```bash
python3 -m venv .venv
.venv/bin/pip install -e .
.venv/bin/helm
```

To run helm from any directory, write a config with absolute paths:

```bash
cd ~/notes          # the directory holding tasks.md, PROGRESS.md, inbox/
/path/to/helm/.venv/bin/helm init
```

`helm init` writes `~/.config/helm/config.toml` with absolute paths for `tasks.md`, `PROGRESS.md`, `inbox/`, and the SQLite database. Without a config, relative paths resolve from the current working directory. `helm init --force` overwrites an existing config.

## Quick start

helm reads plain files. Create the three it looks for:

| File | Format | Used for |
|---|---|---|
| `tasks.md` | `- [ ] title` / `- [x] title` | the task queue and tasks-done count |
| `PROGRESS.md` | table rows: `\| [x] \| 0.2 \| Lesson title \| ... \|` | lessons done / total, and the next unchecked lesson |
| `inbox/` | any files | inbox count and the age of the oldest item; `n` writes `YYYY-MM-DD-HHMMSS.md` |

Events live in SQLite (`~/.local/share/helm/helm.db`) and are added with `helm cal add`. Commits are counted with `git log --since=7.days` in the directory that holds `tasks.md`; outside a git repo the metric shows `—` rather than a fake zero.

**The daily job nudge.** helm injects one built-in action, "Check jobs — LinkedIn, jobs.ge". It is worth 60 points, so it leads until you press `d`. That marks it done for today only; it comes back at midnight. It is a nudge, not a tracker — no links, no feed, no application log.

**Weather.** `helm weather` fetches current conditions from Open-Meteo and caches them in the SQLite database. The TUI also fetches in the background when the cache is missing or older than 30 minutes, so first paint never waits on the network. A cache older than two hours is labelled (`3h old`); a failed fetch shows `weather unavailable` and leaves the rest of the screen alone.

## Keys

| Key | Action |
|---|---|
| `a` | Add a task: opens an inline prompt, appends `- [ ] …` to `tasks.md` |
| `n` | Note: opens an inline prompt, writes a timestamped file to `inbox/` |
| `d` | Mark the current item done — job nudge, task, or lesson |
| `u` | Undo the last completion and put it back in the queue |
| `r` | Re-read every source and rebuild the screen |
| `?` | Guide: keys, screen legend, and each source with its real age |
| `q` | Quit |
| `enter` | Save the inline `a` / `n` prompt |
| `esc` | Cancel the inline prompt |

`d` acts only on the DO THIS NOW item. For a job nudge it records today's completion. For a task it ticks `[x]` on that exact line in `tasks.md` (line index first, title as fallback, so a moved line still completes). For a lesson it ticks the matching row in `PROGRESS.md`. The screen then rebuilds, the next item moves into DO THIS NOW, and the footer says `✓ done`. `u` reverses the last completion, one step at a time.

Two safety rails: `d` ignores a second press within one second, and it pauses after four completions in ten seconds (`paused · u undo`). That prevents a held key from clearing the queue.

The screen refreshes itself every 15 seconds for the clock and free window, and does a full source rebuild every `refresh.seconds` (default 300, never less than 60). Resizing repaints; no state is lost.

## CLI

| Command | What it does |
|---|---|
| `helm` | The TUI. In a non-TTY (without `--demo`) it prints the one-line brief instead |
| `helm now` | One line: current action, minutes, reason, current event |
| `helm --brief` | Same one-liner (for shell prompts) |
| `helm --dump-state` | Print the whole `State` as JSON |
| `helm --preview 80x24` | Render the screen at a fixed size and exit (below 60×18 it prints the size notice) |
| `helm --demo` | Use the built-in sample state instead of real sources |
| `helm --no-color` | Switch the TUI and `--preview` to the mono palette (also `NO_COLOR=1`) |
| `helm cal add "Dentist" --at "14:00" --for 60` | Add an event today, or pass `"YYYY-MM-DD HH:MM"` |
| `helm cal list` | List today's events with IDs |
| `helm cal rm <id>` | Delete an event |
| `helm task add "Ship the weather pane"` | Append a task to `tasks.md` |
| `helm task list` | Print tasks as `[ ]` / `[x]` |
| `helm note "an idea"` | Write a timestamped note to `inbox/` |
| `helm weather` | Fetch and cache current conditions |
| `helm doctor` | Show the config path, every source path, source health, and the current decision |
| `helm init [--force]` | Write `~/.config/helm/config.toml` with absolute paths |
| `helm --version` | Print the version |

## How it decides

Deterministic, integer scores. No model, no randomness, no hidden weights.

| Candidate | Score | Reason string |
|---|---:|---|
| daily job nudge, not done today | **60** | `daily nudge · not done today` |
| task, open position *n* (0-based) | **50 − 5 × min(n, 5)** → 50, 45, 40, 35, 30, 25, then 25 | `next in line` |
| next unchecked lesson | **40** | `next TinyGPT lesson` |
| next lesson, when at least 40 free minutes remain before the next event | **60** (40 + 20) | `next TinyGPT lesson · fits before 14:00` |

- **DO THIS NOW** is the highest score. **UP NEXT** is the following two actions — one below 24 terminal rows.
- Ties break by action ID, ascending (`job`, `lesson:0.2`, `task:7`). So a boosted lesson at 60 loses to the job nudge at 60.
- The free window runs from now — or from the end of the current event — to the start of the next event. No next event means no bonus.
- Task position counts only open tasks, in file order. The floor is 25 from the sixth open task onward.
- The reason string names the winning signal. The line under the hero (`3h56 free before Dentist at 14:00`) is day context, not a score.

What each reason means:

| Reason | Meaning |
|---|---|
| `daily nudge · not done today` | The built-in job check has not been completed today |
| `next in line` | First open task in `tasks.md`; its position sets the score |
| `next TinyGPT lesson` | First unchecked row in `PROGRESS.md`, with less than 40 free minutes before the next event (or no next event) |
| `next TinyGPT lesson · fits before 14:00` | Same lesson, and at least 40 minutes remain before the 14:00 event |

**Slipping** is computed separately and capped at three lines:

| Signal | Threshold | Text |
|---|---|---|
| learning idle | `PROGRESS.md` untouched for 3+ days | `tinygpt idle 4d` |
| stale inbox | oldest item 7+ days old | `1 inbox item > 7 days` |
| task pile-up | 8+ open tasks | `11 open tasks` |

## Sources and freshness

Every source carries its own age. Nothing is presented as fresher than it is.

| Source | Where it comes from | Age shown |
|---|---|---|
| agenda | SQLite `events` table | always `fresh` (read live) |
| tasks | `tasks.md` modification time | `fresh` / `12m old` / `3h old` / `2d old` |
| learning | `PROGRESS.md` modification time | same |
| inbox | oldest file in `inbox/` | same |
| commits | `git log` (last 7 days) | `fresh`, or `unavailable` outside a git repo |
| weather | SQLite `cache` table | cache age; `3h old` past two hours |

`?` lists every source with its age, or the error that made it unavailable. A missing or unreadable source is contained per source: the pane keeps its shape, the rest of the screen renders, `--dump-state` still prints JSON, and the app stays open. Missing `tasks.md` or `PROGRESS.md` simply means no tasks or no lesson.

Relative paths in `~/.config/helm/config.toml` resolve from the current working directory. `helm init` writes absolute paths so this stops mattering.

## Development

```bash
python3 -m venv .venv
.venv/bin/pip install -e . pytest ruff
PYTHONPATH=src .venv/bin/python -m pytest -q      # 301 tests
.venv/bin/ruff check src tests scripts
.venv/bin/ruff format src tests scripts
PYTHONPATH=src .venv/bin/helm --demo --preview 80x24
```

`flow.py` holds the sources and the ranker; `render.py` is a pure `State + size -> Rich Text` layer; `app.py` is the Textual shell — keys, painting, timers, and workers. Initial paint is built before the app starts; `r` and the 300s timer rebuild in a worker thread with its own SQLite connection, so the UI thread never waits on files, git, or weather. The git call is capped at 2 seconds. `docs/SPEC.md` is the authoritative behaviour spec.

## Limitations

- No recurrence, invites, attendees, time zones, or month/week views. No ICS import or export.
- No accounts, sync, telemetry, plugins, or AI. The ranker is the whole intelligence.
- UTF-8 glyphs are assumed; there is no ASCII mode.
- No mouse, no tabs, no settings screen. One screen by design.
- Weather is current conditions plus the first hour with 50%+ rain probability. Nothing more.
- `d` only completes the DO THIS NOW item. To finish something further down, complete your way to it or edit the file.
- `helm --no-color` and `NO_COLOR=1` switch the screen to the mono palette.
- `--demo` uses in-memory storage and sample data; `d` / `a` / `n` never touch your real files.
