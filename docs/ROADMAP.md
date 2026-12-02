# Roadmap

Pick **one** item. One commit per behaviour. Update `docs/SPEC.md` when behaviour changes.

## v0 — finish the flow

- [x] In-TUI `a` add task (inline prompt) → appends `- [ ] ...` to `tasks.md`
- [x] In-TUI `n` note (inline prompt) → writes to `inbox/`
- [x] Tests for `flow.py`: task parsing, progress parsing, ranking, inbox age
- [x] `helm now` — one-line answer for mid-day
- [x] Background weather refresh on launch (non-blocking), fall back to cache
- [x] `helm init` — write a config with absolute paths
- [x] Snapshot tests at 80×24 and 120×40 (`tests/test_render.py`)
- [x] Design polish: spacing, empty states, error states
- [x] Plain-language labels (`DO THIS NOW`, `ATTENTION`, `PROGRESS`)
- [x] First-run welcome; `?` guide explains the screen
- [x] `u` undo and a held-key guard on `d`

## v1 — after five real mornings

- [ ] Evening review: shipped / broke / learned
- [ ] 10:00 `launchd` notification
- [ ] Command palette (`:`)
- [ ] AI synthesizer via the OpenCode CLI (IDs only, validated, fallback)
- [ ] `helm export --ics`
- [ ] Optional phone brief

## Never

- Note editor, planner with projects/tags/priorities, habit streaks, 20-metric dashboard
- Accounts, sync, telemetry, plugins, native/web/mobile app

Every item must pass: *does this help me decide what to do next, this morning, in under 10 seconds?*
