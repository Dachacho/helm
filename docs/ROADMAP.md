# Roadmap

Pick **one** item. One commit per behaviour. Update `docs/SPEC.md` when behaviour changes.

## v0.3 — the editor-first cockpit (shipped)

- [x] Freeze the item/move model, store schema, and the `View` contract
- [x] Plain-language parser: dates, times, repeats, tags, estimates
- [x] Inline editor + one-line buffer with unicode-safe windowing
- [x] Editable agenda: add, edit, done, delete, states, schedule, undo
- [x] Deterministic focus score with a human reason
- [x] Focus timer that logs elapsed minutes
- [x] Seven-day receipt + week chart
- [x] Command palette (`:`) and help (`?`)
- [x] Editor-first static frame at 60×18, 80×24, 120×40
- [x] CLI: add/list/done/rm/edit/log/receipt/focus/now + `--dump-view`
- [x] Integration tests, parser/focus/editor/UI/perf suites
- [x] Real-TTY check (`scripts/tty_check.py`)

## v0.4 — after five real mornings

- [ ] Evening review: shipped / broke / learned
- [ ] 10:00 `launchd` notification with the one move
- [ ] ICS export and read-only ICS import
- [ ] Optional AI focus opinion through the OpenCode CLI (IDs only, validated,
      deterministic fallback)
- [ ] Optional phone brief

## Never

- Note editor, job tracker or feed, habit streaks, 20-metric dashboard
- Accounts, sync, telemetry, plugins, native/web/mobile app

Every item must pass: *does this help me decide what to do next, this morning, in under 10 seconds?*
