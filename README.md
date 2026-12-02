# helm

A terminal cockpit for the day: what's today, what to do now, what's rotting — and four momentum numbers.

```text
 helm                                     Wed 2 Dec · 10:04 · fresh
 ──────────────────────────────────────────────────────────────────────
 TODAY                                CONDITIONS
 09:00  Standup · 30m                 12° clear · rain 16:00
 14:00  Dentist                       open until 14:00 · 2h
 ──────────────────────────────────────────────────────────────────────
 DO NOW
 ● Check jobs — LinkedIn, jobs.ge
   15 min · you apply daily · not done today

 THEN
 ○ Lesson 3.3 — scaled dot-product attention · 40m
 ○ Wire the weather pane (helm)
 ──────────────────────────────────────────────────────────────────────
 ROTTING   tinygpt idle 4d · 3 inbox items > 9 days
 MOMENTUM  lessons 8/32 · commits 14/wk · tasks 6 · 12 days active
 ──────────────────────────────────────────────────────────────────────
 a add   d done   n note   r refresh   R regenerate   : command   ? help
```

## Status

v0 scaffold: the screen renders from a fake `State`. Real adapters come next.

## Run

```bash
python3 -m venv .venv
.venv/bin/pip install -e .
.venv/bin/helm
```

## Config

Copy `config.example.toml` to `~/.config/helm/config.toml`.

## Principles

- The UI never waits on the network. Paint from cache, fetch in the background.
- One screen, one decision: do this now, here's why, ignore the rest.
- No job tracker, no note editor, no habit streaks.
- Every source shows its age. Never fake freshness.
