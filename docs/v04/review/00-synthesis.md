# v0.4 human review — synthesis

Four independent testers ran the shipped `main` build as users, not as readers of
tests: first-timer, keyboard masher, chaos gremlin, design snob. Each wrote its
own report in this directory. This file ranks what they found and separates
"the model is wrong" from "the edges are wrong".

**Verdict: the model is right; the edges are not. This is a strong 0.4 beta, not
a shipped 0.4.** Nothing found requires redesigning the note or the rail. Almost
everything found is a boundary — a bad file, an unencoded key, a signal, a wide
glyph — and boundaries are where a note app earns trust.

| Tester | Grades | One-line verdict |
|---|---|---|
| First-timer | clarity 7 · capture 7 · reopen 9 · empty 7 | *maybe* — `ctrl-d` reads as broken |
| Masher | text 5 · modeless 4 · undo 5 | text lost in three paths |
| Gremlin | robustness 6 · unicode 5 · honesty 4 | destroyed an unreadable note |
| Design snob | hierarchy 6 · alignment 6 · copy 5 · empty 4 | light is in the wrong places |

---

## P0 — fix before calling it shipped

### 1. An unreadable note is destroyed by the first keystroke
`Note.load` swallows every `OSError` and returns an empty buffer
(`src/helm/note.py:575`). `_open_note` paints `note unavailable · …` but still
mounts an editable buffer (`noteapp.py:181`). Typing marks it dirty, autosave
writes the empty buffer, and `os.replace` needs only directory permission — so a
`chmod 000` note is replaced even though it cannot be written.

Repro: `chmod 000 $HELM_NOTE`; open; type `x`; `cat` the file.
Fix: when the load failed, the buffer is **read-only** until `ctrl-l` succeeds;
`_save` refuses while `load_failed` is set. The error is the body, not a line
above a live ghost.

### 2. `alt-r` and `alt-z` are dead on the terminals people use
Terminal.app, iTerm2 and tmux deliver `alt+r` as a printable `r` with an escape
prefix. `on_key`'s printable branch runs first, so `alt-r` **types `r`** and
mutates the line (`r- [ ] apply…` stops being a task). Archive and redo are
unreachable there, and the shifted-chord fallback is the one most terminals do
not encode.

Fix: check the alt modifier before the printable branch, and add one
terminal-proof chord for each action. `ctrl-g` archive, `ctrl-y` redo are free.

### 3. Autosave is a pure trailing debounce
Typing without a 400 ms gap never saves. 3.1 s of continuous typing then
`SIGTERM` → nothing on disk. `SIGTERM`, `SIGHUP`, `SIGQUIT` also skip `_flush`
and leave the alt screen on with the cursor hidden.

Fix: a maximum-interval flush (save at least every 1 s while dirty) plus signal
handlers that run `_flush` and `restore_terminal`.

### 4. Two writers, silent loss
There is no single-writer guard. `helm add "…"` from a shell while the TUI is
open is erased by the next whole-file save. Two windows do the same to each
other.

Fix: record `(mtime_ns, size)` at load; before every save, compare. Changed →
set `FILE_CHANGED`, do not write. `helm add` can take an advisory lock and fail
loudly if the note is open.

### 5. Control bytes reach the screen and the frame
A line containing `ESC[2J` is emitted raw and wipes the header, marker and
capture row; `ESC[?1049l` leaves the alt screen. A literal tab makes an 80-cell
row render 83 cells.

Fix: replace C0/C1 controls (except nothing) on load and on insert, and expand
tabs to spaces. The measurement already strips ANSI (`textutil.strip_ansi`); the
renderer must too.

### 6. Typing at the bottom of a large note is slow
`render_frame` walks the whole note per keystroke (`_stale_map`,
`_capture_line`, `_anchor`, `_cursor_visual`). Measured on a 50k note of short
lines at 80×24: **~110 ms per keystroke** (budget 16.7 ms). On the long-line
bench fixture one tester measured 3.9 s per key.

Fix: cache the stale map, today's capture index and the anchor; recompute the
stale map on rail rebuild only. Typing echo must not depend on note length.

---

## P1 — wrong, but not fatal

| # | Defect | Evidence | Fix |
|---|---|---|---|
| 7 | Below-minimum notice says `press q`; `q` types and writes a `q` line | `noteui.py:683`; verified on disk | say `ctrl-q quit`; swallow keys while the notice is up |
| 8 | Wide CJK lines truncated, not wrapped — rest of the line invisible at 60/80/120 | 90-cell line at 80 | wrap by cells; never let a visible line end without a wrap |
| 9 | `ctrl-d` mid-word scrambles the word (`par` → `serhe par`) | `ctrl-d` then `ctrl-d` at caret | apply completion to the whole line, keep the caret offset |
| 10 | Bracketed paste is dropped with no message | Cmd+V of 50 lines | accept the paste event into the buffer |
| 11 | `ctrl-f` + `mo` reports `no match` although `call mom friday` matches | under the 3-char floor | sub-3 chars = no-op, not "no match" |
| 12 | `ctrl-l` clears the `note unavailable` warning | reload path sets `error = None` | keep the error until the load succeeds |
| 13 | `helm add` on a directory raises `IsADirectoryError` | documented command | catch `OSError`, exit 2 with one line |
| 14 | U+200D/U+200C/U+200B/U+200E deleted on save; U+2028 splits a line | ZWJ emoji saved as 4 people | preserve joiners; treat U+2028 as text |
| 15 | Done/stale text 1.88:1, ghost 2.86:1, footer brightest object | `dim` over `faint` | done ≈4.5:1; ghost = `muted`; accent on caret + today only |
| 16 | 120 note touches the divider (0-cell gutter); 80 footer overhangs by 2 | `text_width = 77` | gutter 2; footer measured to `width-4` |
| 17 | Empty rail is labelled `NEXT`, out of column at 120 | `NEXT  nothing dated…` | drop the label; inset the message |
| 18 | Search does not narrow the rail | hits shown, rail unchanged | rail shows hits only |
| 19 | Keys card unaligned, truncates its own labels, omits six keys | 60×18 | fixed key column; list every key |

---

## P2 — polish

Sticky marker duplicates the note's first line; `NEXT` strip hangs 4 cells right
of the note text; `·` means both all-day and age; `! 3d` is unexplained; a
wrapped cursor line repeats `▌` on every visual row; `panel` is defined and
unused; the caret is drawn twice (gutter + reverse video); copy nits
(`type prints as you type`, `enter newline and capture`, `ctrl-r rescue`).

---

## What is genuinely good

- **Three exact frames**, identical rules, no overflow, a real 36-column rail
  with a divider that aligns on every body row. Rare.
- **The save is atomic** and the last line you typed is on disk even when you
  quit without pressing `enter`.
- **`ctrl-d` semantics are exactly per spec** on all three line kinds, verified
  against the file rather than the screen.
- **Multi-MB notes open and scan fast**: ~110 ms to first keystroke-path, 25 ms
  open, FTS5 not needed.
- **Empty states all exist**, and two of them are the best copy in the app
  (`nothing dated · ctrl-d turns a line into a task`, `no match · esc`).

---

## The append-at-top question

Enforcement is real but positional: the caret opens under *today's* marker, and
`enter` there commits and opens a line above. It does not normalise the file.

| Case | Actual |
|---|---|
| New day | marker inserted at the top, capture below it — correct |
| Today's marker mid-file (hand-edited, imported) | new lines go under that marker, not the top |
| Today's marker at the bottom | bottom-append, exactly the observed behaviour |
| Typing below everything | ordinary newline, stays put |

Recommendation: **do not reorder the user's file.** Move the marker only when
helm creates a new day. Mid-file markers are user intent in a plain-text note,
and silently rewriting history to enforce a layout is the one thing this product
must not do. Document it as "newest first within today's section".

---

## Order of work

1. P0 1, 3, 4 (data loss) — one day.
2. P0 2, 5, 6 (dead keys, injection, latency) — one day.
3. P1 7–14 (honesty and correctness) — one day.
4. P1 15–19, P2 (design pass) — one day.

Nothing above touches the model. The note is still the app, the rail is still a
projection, and the design brief does not change.
