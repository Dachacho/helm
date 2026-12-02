# helm — Spec

## What it is

A terminal cockpit that answers three questions every morning:

1. **What's today?** Events, time until the next commitment, weather.
2. **What now?** One action, a reason, two next.
3. **What's slipping?** Stalled learning, idle project, stale inbox.

Plus four momentum numbers. One screen. No navigation.

Not a calendar app, job tracker, note editor, habit tracker, or metrics dashboard.

---

## The screen

```text
 helm                                    Wed 02 Dec · 10:04 · 3° overcast
 ──────────────────────────────────────────────────────────────────────
 ● NOW                                             15 min
   Check jobs
   you apply daily · not done today

 ● NEXT
   ○ TinyGPT lesson 3.3
   ○ Wire the weather pane

 ● TODAY
   09:00  Standup                        30m
   18:30  Dentist                        60m
   no rain today · open until 18:30 · 1h48

 ● SLIPPING
   ! 1 inbox item > 7 days

 ● MOMENTUM
   2/5 lessons      2 commits      0 tasks      1 day

 d done   r refresh   q quit
```

---

## Data flow

```text
sources → flow.build_state() → State → app.py
```

The UI never reads files, runs git, or touches the network. `app.py` renders a `State` and handles `d` / `r` / `q`.

---

## Sources

| Source | Path / origin | Notes |
|---|---|---|
| Events | SQLite `events` (`store.py`) | local agenda |
| Tasks | `tasks.md` | `- [ ]` lines |
| Learning | `PROGRESS.md` | next unchecked lesson |
| Inbox | `inbox/` | file count + oldest age |
| Commits | `git log --since=7.days` | repo containing `tasks.md` |
| Weather | Open-Meteo, cached | `helm weather` |
| Days active | SQLite `opens` | one row per day |

All paths are configurable in `~/.config/helm/config.toml`. Absolute paths make `helm` work from any directory.

---

## Ranker (deterministic, v0)

| Signal | Points |
|---|---:|
| daily job nudge, not done today | +60 |
| task, first in line | +50, −5 per position |
| next learning lesson | +40 |
| task age > 7 days | +10 |

- **Do now** = highest score.
- **Next** = the following two.
- **Slipping** = learning tracker idle > 3 days, inbox items > 7 days, > 8 open tasks.
- Ties break by action ID.
- The reason string must name the winning signal.

No LLM in v0. If the decision can't be explained, the ranker is wrong.

---

## Local agenda

An agenda, not a calendar app.

- Event: title, date, start, duration, optional note.
- Today: next events + time until the next commitment.
- Add / delete via CLI and TUI.
- No recurrence, invites, attendees, time zones, month/week views.

Storage: one SQLite table, local time ISO strings. See `store.py`.

```bash
helm cal add "Dentist" --at "14:00" --for 60
helm cal list
helm cal rm <id>
```

Sync later, not now: `helm export --ics` (v1), read-only ICS import (v1.1).

---

## Momentum

Four positive numbers, no streaks, no guilt:

| Metric | Source |
|---|---|
| lessons done | `PROGRESS.md` |
| commits this week | `git log` |
| tasks done | `tasks.md` |
| days active | SQLite `opens` |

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

- Cache-first: paint from local data, fetch nothing on the UI thread.
- First paint target < 150 ms.
- Per-module timeout; one failing source never crashes the app.
- Idle ~0% CPU, < 80 MB RAM.
- On-demand process, not a daemon.

---

## Design

- Near-black background, one warm accent, everything else grayscale.
- No boxes inside boxes. Thin rules and whitespace.
- Align columns. Dim metadata, bold content.
- Design every empty state (`— nothing today`).
- No animations, no spinners. Data swaps in place.
- Keyboard-first: `d` done, `r` refresh, `q` quit.

Palette: bg `#0B0C0E`, panel `#14171C`, text `#E8E8E3`, muted `#A7ACB5`, faint `#4A4F57`, accent `#E5B567`.

---

## Scope

**v0:** the screen above, real sources, ranker, `d`/`r`, local agenda, weather cache.

**v1:** evening review, `helm now`, 10:00 `launchd` notification, command palette, AI synthesizer via OpenCode CLI, optional phone brief, ICS export.

**Never:** note editor, planner with projects/tags/priorities, habit streaks, 20-metric dashboard, accounts, sync, plugins, native/web/mobile app.

Every feature must pass: *does this help me decide what to do next, this morning, in under 10 seconds?*

---

## Definition of done

- `helm --dump-state` prints valid JSON.
- `helm` renders at 80×24 and 120×40.
- `q` quits, `r` refreshes, `d` completes the current action.
- No blocking I/O in `app.py`.
- The "do now" decision is explainable.
