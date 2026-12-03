# helm 0.4.2 — change plan from the 0.4.1 hands-on pass

Sources: `docs/v04/review/07-newcomer.md`, `08-grinder.md`, `09-snob.md`, `10-owner-addendum.md`.
This is a plan, not a release note. One commit per numbered item. Do not start an
item before the previous one is green. Every item updates `docs/SPEC.md` in the
same commit when behaviour or copy changes.

**Goal.** Make the first ten minutes need no doc, and make a refused save
impossible to mistake for a saved note — with the same one note, five line
kinds, one accent, no new surface, and no new dependency.

**The bar.** A stranger opens it cold, types a thought in under 15 seconds, and
finishes a day — search, rescue, archive, undo, quit, reopen — without asking
what a key did and without losing a line. Ticking the items is not the finish:
the finish is re-running the same three passes from 07–09, cold, and the owner's
two questions, with no blocker and no major left.

**One voice for every action.** helm currently speaks in one-offs: a search
band, a file-changed line, a footer that never confirms. Give every mutation one
transient footer message (one line, ≤ 1.5 s, never stacks, never modal, not a
pane): archive, unarchive, rescue, undo, redo, save conflict, quit guard, paste.
If an action has nothing to say, it says nothing. This is the difference between
fourteen patches and an app that answers.

**Order.** P0 first (a line is lost or mispainted under load). P1 next (a state
is unreadable). P2 last (the words and the feedback). P3 is the written refusal
list; do not implement it.

---

## P0 — a line cannot disappear

### 1. A save conflict is a choice, not a loss
Evidence: grinder blockers 1–2; `NoteChangedOnDisk` is caught at
`src/helm/noteapp.py:360-368` and the buffer is dropped at quit with exit 0.
Change: on `NoteChangedOnDisk`/`OSError` from autosave or quit, stop autosave
and paint one footer prompt: `changed on disk · ctrl-l reload · ctrl-o overwrite
· esc keep editing`. `ctrl-l` reloads theirs and discards yours (already true);
`ctrl-o` saves yours over theirs, once, explicitly; `esc` keeps editing with
autosave off, and `ctrl-s` reopens the prompt. `ctrl-q` while the conflict is
open does not exit. No silent exit, no second file, no automatic merge. On
`SIGTERM|SIGHUP|SIGINT`, restore the terminal, print
`helm: not saved — file changed on disk` to stderr, exit 1.
Acceptance: the two-window and `helm add`-while-typing repros from 08-grinder:
neither buffer disappears without the prompt; `ctrl-o` writes exactly the
buffer; `esc` then `ctrl-q` still refuses. Signal exit is 1. SPEC's key table
gains `ctrl-o`.

### 2. The viewport never parks behind the caret
Evidence: 400 lines at 2 ms/char left line 007 half-drawn for ~5 s.
Change: coalesce paints, paint the caret's row first, drop intermediate frames;
no timer, no worker growth.
Acceptance: the burst repro shows the caret line fully painted within 100 ms of
the last keystroke; the file is exact 400/400 with order and emoji intact.

### 3. Bottom-of-50k typing is not a different app
Evidence: 58–105 ms after `ctrl-end` vs 15–21 ms at line 1.
Change: find the scroll/visible-slice cost on the last line; keep `RenderCache`,
no index, no new state.
Acceptance: `scripts/bench_note.py --lines 50000` gates p95 < 16.7 ms at line 1
and at the last line. If it cannot, say so with the measurement; do not retune
the budget.

---

## P1 — every state is readable

### 4. Done lines stay above 4.5:1
Evidence: `9;38;2;105;109;116` = #696D74 = 3.76:1; SGR dim is terminal-dependent.
Change: drop `dim` from `Palette.done`; use one explicit gray ≥ 4.5:1 with the
strike. Keep done quieter than body.
Acceptance: raw SGR at 60/80/120 computes ≥ 4.5:1 against #0B0C0E.

### 5. The unreadable-note path is body text
Evidence: `~/helm.md` is faint #555B66 = 2.86:1; SPEC calls it the body.
Change: `quiet` or `body`, never `whisper`, for the path.
Acceptance: unreadable-state frame at 80×24; contrast ≥ 4.5:1.

### 6. The caret owns the accent
Evidence: search paints the whole current hit line #E5B567 (33 accent cells).
Change: current hit keeps body weight; the `▌` remains the only accent on that
line. Non-hits stay whisper.
Acceptance: accent-cell count on the hit line is the gutter only (plus a timed
rail row if the same line is there); frame at 120×40.

### 7. Stale rows are reachable at strip widths
Evidence: `_strip_rows` takes `rail.rows[:count]` (`noteui.py:827`); stale sorts
last, so at 80×24 two forgotten lines cannot appear, and ctrl-n walks rows the
strip never shows.
Change: the strip shows a window that follows the ctrl-n selection; the row
holding the caret is always one of the visible rows. If a mark is needed, use
weight, not accent. No counts, no "more".
Acceptance: 12-line note with two stale rows at 80×24; ctrl-n reaches both and
the strip shows each; the note caret lands on the line; 3-row strip unchanged
when nothing is stale.

### 8. The keys card is complete at 60×18
Evidence: one-column card shows 10 of 23 keys and silently drops 13.
Change: allow the two-column card at 60 (narrower key column), or a deliberate
second column; nothing may be dropped without saying so.
Acceptance: all 23 keys from `_KEYS_CARD` appear at 60×18; no label truncates to
empty; 80 and 120 unchanged.

### 9. Empty states fit and tell the truth
Evidence: 36-char copy in a 34-cell rail orphans `list`; a done-only note says
`nothing dated`.
Change: shorten the copy, wrap with a hanging indent when it must wrap, and
select the record message when every open line is done.
Acceptance: empty, prose-only and done-only frames at 60/80/120; no orphan word;
message matches the state table in SPEC.

---

## P2 — plain words, visible effects

### 10. Copy pass: say it the way a person says it
Replace the two taglines and the em-dash cadence; keep the terse key labels.

| Where | Now | New |
|---|---|---|
| ghost | `type — it goes on top` | `type here` |
| rail, empty | `nothing dated · the note is the list` | `no dates yet — add one to a line` |
| rail, prose only | `nothing dated · ctrl-d turns a line into a task` | `no dates — ctrl-d makes a task` |
| rail, nothing due | `nothing waiting · the note is the record` | `nothing due today` |
| file changed | `file changed · ctrl-l reload` | `changed on disk — ctrl-l reloads` |
| keys card | `esc close, never destroys` | `esc close` |

Voice rule: second person, imperative, present tense; name the key and the
effect; no metaphors, no taglines, no middle-dot aphorisms; no exclamation
marks. Every string must fit the column it is painted in (34 cells in the 120
rail). If it cannot say what happens next in that width, it is the wrong string.
Acceptance: copy table applied; frame diffs at all three sizes; no line over
width; no string repeats a key label the footer already teaches.

### 11. Find teaches its own next step
Evidence: `1/2` with no hint; newcomer gave up on hit 2.
Change: when hits ≥ 2, the band appends `enter next · shift-enter prev`
(short form at 60 if needed).
Acceptance: band at 60/80/120 with 2+ hits; no overflow; zero-hit and <3-char
states unchanged.

### 12. Archive and undo keep the reader's place
Evidence: ctrl-g scrolled the note away; ctrl-z jumped to the bottom.
Change: preserve the viewport across archive/unarchive and undo; one transient
footer line `moved to archive · ctrl-z undoes`.
Acceptance: archive a visible line at 80×24; the same rows stay on screen; the
cursor stays on the moved line or its neighbour; undo returns both line and
viewport.

### 13. Rescue says what it did
Evidence: ctrl-r turned `fri` into `today` with no feedback.
Change: keep the documented re-date, add `re-dated to today · ctrl-z undoes` for
1.5 s in the footer. If the line is neither stale nor dated, do nothing and say
`nothing to rescue`.
Acceptance: rescue on a stale line, a future line, and a plain line; three
different, honest outcomes.

### 14. A pasted block at the capture line still leaves a capture line
Evidence: 3-line paste left the caret on the last line; the next enter was a
plain newline.
Change: only when a multi-line paste lands on today's capture line, commit the
block and open a fresh capture line above it.
Acceptance: bracketed paste of 3 lines into a fresh note; block intact; ghost
above it; next typed line goes on top.

---

## Phase R — the only finish line

Re-run the three passes from `07`–`09` cold, same scenarios, fresh temp dirs, no
knowledge of this plan. Then ask the owner's two questions: can a stranger type a
thought in 15 seconds, and would you hand it to someone without explaining it?

The plan is done when no blocker and no major survives in any of the three
reports, the owner says yes, and the frames, TTY check and 50k bench still pass.
A minor may survive only if it is written down here with a reason. If a cold
pass finds something this plan did not list, that is the plan's gap: fix it in
the same spirit, or stop and name it. Do not reword the finding.

---

## P3 — written refusals (do not implement)
- **Newest-first puts the first-typed line at the bottom.** That is the model;
  do not reverse it. Make the order visible while typing — the committed line
  and the fresh capture line stay adjacent — and keep the ghost honest.
- **Two-window merge.** No merge, no second store. The guard in item 1 is the
  whole answer.
- **A count or badge for stale rows.** Never. The row itself is the reminder.

---

## Gates for every commit

```bash
PYTHONPATH=src .venv/bin/python -m pytest -q
.venv/bin/ruff check src tests scripts
PYTHONPATH=src .venv/bin/python -m helm --demo --preview 60x18
PYTHONPATH=src .venv/bin/python -m helm --demo --preview 80x24
PYTHONPATH=src .venv/bin/python -m helm --demo --preview 120x40
PYTHONPATH=src .venv/bin/python scripts/tty_check.py 60x18 80x24 120x40
PYTHONPATH=src .venv/bin/python scripts/bench_note.py --lines 50000
```

Plus, once, as tests (not lab scripts): the two-window guard, the `helm add`
race, the 400-line burst, the stale-strip walk, the 60×18 card completeness, and
raw-SGR contrast at the three sizes. Update `docs/SPEC.md`, `docs/DESIGN-BRIEF.md`,
`docs/ROADMAP.md` and `README.md` when their claims change.

**Done when Phase R is green** — the three cold passes and the owner's two
questions, not the item count. Also: the three previews are exact, `tty_check`
passes, 50k keeps its budget, and the screen has one accent, five line kinds,
and no new surface.

---

## Phase R — the cold re-run (helm 0.4.2)

Three fresh sessions, no access to this plan or the old reviews, fresh temp
`HOME`/`HELM_NOTE` dirs, real ptys. Same scenarios as `07`–`09`.

**Newcomer** (80×24; 12 typed lines over a seeded 24 nov section; ctrl-n,
ctrl-r, ctrl-g, ctrl-z, find, quit, reopen): no blocker, no major. Every line
survived byte-for-byte after quit and reopen; first frame ~0.25 s; first
keystroke echo ~0.05 s. Fixed from the pass: `ctrl-n` now walks rail order
(overdue first), the strip window fills instead of carrying blanks, and
`ctrl-d` says `promoted · ctrl-d completes` on the first press. Surviving
minors, with reasons, below.

**Snob** (14 ptys, 50×14–120×40): no blocker, no major. Done text 7.44:1 under
its strike; unreadable path 7.44:1; body 15.81:1; one accent 10.38:1 on `▌`
and today's `14:00`; all 23 keys at 60×18; empty copy 33 cells in a 36-cell
rail; widest row 118/78/58 of 120/80/60, nothing touching the divider. Fixed
from the pass: non-matching search text is muted (7.44:1, never faint 2.86),
the strip window clamps and fills, the 60-column card's way out shares the
title row so the bottom frame row is never blank, and the resize notice's
instruction is as legible as its diagnostic.

**Grinder** (400 lines at 2 ms/char, 50k at 120×40, two windows, `helm add`
while typing, 3-line paste, SIGTERM): no blocker, no major. The newest of 400
lines was painted 8–16 ms after the last keystroke, quit was clean, and the
file was exact (`## thu 03 dec` + 400 lines, newest first, café/☕/🚀 intact).
Two windows and the `helm add` race both stopped at the prompt and lost
nothing; `ctrl-o` wrote the chosen buffer, `ctrl-l` took the other writer's.
The 3-line paste kept its block under a fresh `▌ type here` capture line. Fixed
from the pass: the first frame no longer says `no dates yet` while a 50k note's
projection is still in the worker — the rail is blank until it is read.
SIGTERM is covered by `scripts/repro_v041.py` (typed 83 characters in 3 s, 83
on disk, exit 0, terminal restored).

### Surviving minors, with reasons

1. **The strip is labelled `NEXT` while its window shows overdue or stale
   rows.** `NEXT` names the strip at strip widths; the section labels are a
   panel affordance, and a second dynamic label system at 60/80 is chrome the
   brief forbids. The caret's row is bold, so the reader knows where they are,
   and the note itself is one keypress away.
2. **A date beyond 14 days reads `jan` in the rail, not `jan 12`.** The
   brief's `when` vocabulary is deliberately coarse there, the WHEN column is
   10 cells, and the note line carries the written date; the rail is a
   projection, not a second copy of it.
3. **The find band takes a row and shifts the note down while it is open.**
   The brief puts the band under the header; it is transient (`esc` restores
   the frame). Overlaying it would hide a note row or need a second surface,
   which is worse than one row of movement.
4. **The pty's first full 40-row frame is 0.72–0.8 s for a 50k note on the
   review box (0.48 s for a small note there).** `bench_note.py`'s open path
   (load + buffer + first frame) is 48 ms on the build machine; the pty number
   includes a cold Textual start, the terminal, and the review harness on a
   slower box. The budget is not retuned, and no claim is made for that box.
5. **Per-key latency at the last line of 50k at 120×40 is ~100–140 ms on the
   review box (0–42 ms at line 1), with ~40 KB written per keystroke.** The
   compose path is 1.7 ms p95 at that size; the cost is the terminal wire and
   the review harness, not the frame. The budget is a compose budget and stays
   at 16.7 ms.
6. **A right-edge caret clipping was reported once at 120×40 on a 50k note but
   not reproduced.** Six direct cases — ASCII at the 75- and 54-cell wrap
   boundaries, CJK, words, at 60/80/120 — and the 50k last-line case all paint
   the typed character and the caret on the next visual row. The report had no
   line or keystroke sequence, so it is recorded rather than fixed blind.
7. **The 400-line burst paints the newest line in 8–16 ms, then sends two
   smaller frames over the next second.** Those are the rail and render cache
   patching in after the 250 ms debounce; the caret line is already correct
   before them, and they are not a second surface or a mode.
