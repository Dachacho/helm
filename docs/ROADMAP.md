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

## v0.4.2 — usable without a doc (shipped)

The first-ten-minutes release, from the three cold passes in
`docs/v04/review/07`–`09`.

- [x] A save conflict is a choice; `ctrl-q` refuses and signals exit 1
- [x] A burst of typing coalesces to one paint of the latest frame
- [x] The last line of 50k composes like the first, at 60×18 and 120×40
- [x] Done lines keep 4.5:1 without terminal `dim`
- [x] The unreadable note's path is body text, not faint
- [x] The current search hit keeps body weight; the caret owns the accent
- [x] The strip follows `ctrl-n` to stale rows
- [x] The 60×18 keys card shows all 23 keys
- [x] Empty states fit the column and match the state
- [x] Plain copy: `type here`, no taglines
- [x] Find teaches `enter next · shift-enter prev`
- [x] Archive and undo keep the viewport and the caret
- [x] Rescue says `re-dated to today` or `nothing to rescue`
- [x] A block pasted at the capture line leaves a capture line (reversed in
      v0.5: a paste inserts at the caret)

## v0.5 — the editor-feel release

The note becomes a log you write at the end of, then the buffer starts to feel
like a text editor. Plan and frozen contract: `docs/v05/01-editor-feel-plan.md`
and `docs/v05/03-contracts.md`. One commit per item; each lands with its tests
and its SPEC paragraph.

### The model pivot (landed)

- [x] Chronological note: oldest day first, today's block last, `## archive`
      at the very bottom
- [x] The capture line is the last line of today's block; `ctrl-t` goes there
- [x] `enter` is a newline below the caret everywhere; the 0.4.2
      commit-and-open-above and paste rules are removed
- [x] First v0.5 open of a newest-first note reorders it once: in memory for the
      first paint, then one atomic worker write; a failure says
      `note reordered in memory · not saved`
- [x] `helm add` writes at today's capture line, at the end of today's block

### Editor feel (shipped in 0.5.0)

- [x] Word-aware soft wrap; one wrap implementation for the caret, the screen and
      the row map
- [x] A painted selection in a neutral graphite background; the caret keeps the
      accent
- [x] Undo by word run, not by character
- [x] A scroll margin at every size: two rows on the ten-row body at 60×18,
      three at 80×24 and 120×40, collapsing at the ends
- [x] An editor caret (steady bar), restored on every exit path, and actually
      shown — the driver starts with the terminal caret hidden
- [x] Word motion and word delete (`alt-backspace`)
- [x] Clipboard: OSC 52 plus a best-effort native fallback and one internal slot
- [x] `ctrl-x` with nothing selected removes the logical line, newline included,
      instead of emptying it; a blank line is deletable too
- [x] Select all (`ctrl-a`), select line (`alt-a`), logical Home/End, auto-indent
- [x] Paragraph movement on `ctrl-↑` / `ctrl-↓`
- [x] Mouse as a shortcut: click, drag, double-click, shift-click and the wheel,
      mapped through `Frame.rows`; every action has a key
- [x] Hanging indent for wrapped task rows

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

v1 (0.5.0) is archived; v2 is a TypeScript rewrite.
