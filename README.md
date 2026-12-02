# helm

A terminal cockpit for the day: what's today, what to do now, what's slipping — and four momentum numbers.

```text
 helm                                    Wed 02 Dec · 10:04 · 3° overcast
 ──────────────────────────────────────────────────────────────────────
 ● NOW                                             15 min
   Check jobs — LinkedIn, jobs.ge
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

## Status

v0 flow: the screen renders a real `State` built from your local agenda, `tasks.md`, a learning tracker, `inbox/`, the git log, and cached weather. The ranker is deterministic.

No AI yet. No job tracker. No note editor. One screen.

## Run

```bash
python3 -m venv .venv
.venv/bin/pip install -e .
.venv/bin/helm
```

## Commands

```bash
helm                         # the TUI
helm --dump-state            # print the real State as JSON
helm cal add "Dentist" --at "14:00" --for 60
helm cal list
helm cal rm <id>
helm weather                 # fetch Open-Meteo and cache it
helm task add "Ship the weather pane"
helm note "an idea"
```

Keys: `d` complete the current action · `r` refresh · `q` quit.

## Config

Copy `config.example.toml` to `~/.config/helm/config.toml` and point the paths at your files.

## Principles

- The UI never waits on the network. It renders a `State`; sources are read before it opens.
- One screen, one decision: do this now, here's why, ignore the rest.
- No job tracker, no note editor, no habit streaks.
- Every source shows its age. Never fake freshness.

See `AGENTS.md` for the architecture and rules.
