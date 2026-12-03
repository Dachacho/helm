# Roadmap

One note, one writer, one projection. Pick **one** item. One commit per
behaviour. Update `docs/SPEC.md` when behaviour changes.

The design brief (`docs/DESIGN-BRIEF.md`) decides what is in scope. Anything
that needs a clock to start, a count to prove it, a second store or a second
capture surface is out.

## v0.4 — the note that sorts itself (shipped)

- [x] Freeze the model: one `helm.md`, five line kinds, day markers, `@done`
- [x] Note load/save: atomic tmp + rename, UTF-8, LF, missing file is a new note
- [x] Modeless buffer: caret, selection, insert/delete, undo/redo, wrap-aware
      movement, minimum scroll
- [x] Rail projection: overdue → today → next → later → stale, strip and panel,
      pure, never written to
- [x] Exact frames at 60×18, 80×24, 120×40; resize notice below 60×18
- [x] Textual shell: every key from the brief, autosave 400 ms, rail in a worker,
      clock, terminal restored on every exit path
- [x] Search in memory: 3-character floor, 120 ms debounce, dim in place,
      `esc` selects the hit
- [x] Rescue, archive/unarchive, recurrence via `@done`
- [x] CLI: `helm`, `helm add "line"`, `--demo --preview WxH`, `--dump-note`
- [x] Real-TTY check at all three sizes (`scripts/tty_check.py`)
- [x] 50k-line bench (`scripts/bench_note.py`) and the gate in `tests/test_gate.py`
- [x] Retire the v0.3 tree: agenda, NOW hero, timer, receipt, weather, palette,
      SQLite store and their tests are deleted, not parked

Measured at 50,000 lines: note open ~25–32 ms, frame compose ~0.43 ms p95,
typing echo 0.42 ms p95 at line 1 and 0.55 ms p95 at the last line, RSS
~45–50 MB, rail + cache ~1 s in a worker. The budgets are < 350 ms open,
< 3 ms p95 compose, < 16.7 ms p95 typing, < 80 MB RSS.

## v0.4.1 — the boundary release (shipped)

- [x] A failed load is read-only; it is never written, and `ctrl-l` retries
- [x] `NoteChangedOnDisk`: a save refuses to clobber another writer
- [x] Autosave flushes on a one-second maximum and on TERM/HUP/INT
- [x] Control bytes and tabs never reach a frame; joiners and U+2028 survive
- [x] `alt+r`/`alt+z` plus terminal-proof `ctrl-g`/`ctrl-y`
- [x] Bracketed paste keeps its shape; `ctrl-d` replaces a line atomically
- [x] `RenderCache`: typing is O(visible) at the first and last line of 50k
- [x] Wide lines wrap by cells; the design pass (accent, contrast, alignment)
- [x] The four repros, the gate assertions and the 50k last-line bench

## Next — only if it serves the brief

Nothing here is promised. Each item must earn its place by making it easier to
write the next line or find the one that matters.

- [ ] FTS5 behind the same in-memory search interface, when the note passes
      ~100k lines (50k is already inside the debounce without it)
- [ ] An evening review, *if* it can be one line in the same note rather than a
      new screen (a `## fri 04 dec` marker is already the review)
- [ ] ICS export as a read-only render of the rail, no import, no second store

Explicitly not next: tags UI, projects, priorities, nesting, links, counts,
streaks, dashboards, sync, accounts, telemetry, plugins, AI, a web or mobile
app, a second capture surface.

## Never

- Never a timer, a score, a hero, a receipt, a sparkline, a week chart
- Never a forecast, a network call, a command palette, or a mode
- A database, a cache, or any state that is not the note
- Counts, badges, streaks, or anything that turns the note into a report card

Every item must pass: *does this help me write the next line and find the one
that matters, in under 10 seconds?*
