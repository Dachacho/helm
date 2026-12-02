# AGENTS.md

Project instructions for coding agents working on **helm** — a terminal cockpit for the day.

**Read `docs/SPEC.md` before changing product behavior.** It is the authoritative product and data-flow spec. This file covers commands, architecture, and rules.

## Commands

```bash
python3 -m venv .venv
.venv/bin/pip install -e .
.venv/bin/helm                  # run the TUI
.venv/bin/helm --dump-state     # print the real State as JSON
.venv/bin/helm cal list --today
.venv/bin/helm weather
```

No test suite yet. Add `pytest` tests for `flow.py` before changing ranking logic.

## Architecture

```text
src/helm/
├── __main__.py   CLI: run, dump-state, cal, task, note, weather
├── app.py        Textual UI. Renders State. No I/O.
├── config.py     ~/.config/helm/config.toml
├── flow.py       sources + deterministic ranker -> State
├── state.py      dataclasses: Event, Action, Momentum, State
└── store.py      SQLite: events, completions, opens, cache
```

Data flow: **sources → `flow.build_state()` → `State` → `app.py`**. The UI must never read files or the network directly.

## Rules

1. **The UI never blocks.** `app.py` only renders a `State`. No file reads, no HTTP, no subprocess in the UI thread.
2. **No new dependencies** unless the stdlib can't do it. Current: `textual`, `httpx`.
3. **One screen.** Do not add tabs, pages, navigation, or settings screens.
4. **Deterministic ranker.** No LLM in v0. Scores must be explainable from the data.
5. **Every source shows age.** Never fake freshness. If a source fails, show it as unavailable and keep the app alive.
6. **No job tracker, note editor, habit streaks, or 20-metric dashboards.**
7. **Plain text is the interface.** Tasks and notes live in markdown files, not a proprietary DB. Events are the only SQLite-owned data.
8. **One accent colour.** Follow the palette in `README.md` / the design notes. No boxes inside boxes.
9. **Type hints everywhere.** Use `from __future__ import annotations`. Dataclasses over dicts.
10. **Small commits.** One behaviour per commit.

## Code style

- Python 3.12+, `ruff` line length 100.
- Functions small and pure where possible. `flow.py` functions take paths/config and return data.
- No `print` in library code. CLI output belongs in `__main__.py`.
- Handle missing files and empty data without exceptions.

## Definition of done

A change is done when:

- `.venv/bin/helm --dump-state` prints valid JSON
- `.venv/bin/helm` renders at 80×24 and 120×40
- `q` quits, `r` refreshes, `d` completes the current action
- No blocking I/O in `app.py`
- The decision ("do now") is still explainable

## Do not

- Add a web server, Electron, Docker, Postgres, or Redis.
- Add accounts, sync, or telemetry.
- Commit `config.toml`, `.venv/`, or `lab/runs/`.
