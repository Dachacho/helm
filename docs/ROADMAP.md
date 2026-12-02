# Roadmap

Pick **one** item. One commit per behaviour. Update `docs/SPEC.md` when behaviour changes.

## v0 — finish the flow

- [ ] In-TUI `a` add task (modal input) → appends `- [ ] ...` to `tasks.md`
- [ ] In-TUI `n` note (modal input) → writes to `inbox/`
- [ ] Tests for `flow.py`: task parsing, progress parsing, ranking, inbox age
- [ ] `helm now` — one-line answer for mid-day
- [ ] Background weather refresh on launch (non-blocking), fall back to cache
- [ ] `helm init` — write a config with absolute paths
- [ ] Snapshot tests at 80×24 and 120×40
- [ ] Design polish: spacing, empty states, error states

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
