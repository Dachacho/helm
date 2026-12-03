# v0.4 — Interaction

One note, one cursor. Typing edits the note; there is nothing to enter and nothing to exit.

---

## 1. Modeless: cursor + selection replace modes

No insert mode, no normal mode, no command mode, no `:` prompt. The note is always live text and the
cursor is always a caret between two characters. Every printable key inserts at the caret.

Modes exist to answer "does this key mean `d` or the letter d?" helm answers once: **a key that
produces a character produces that character.** Keys that never produce one (arrows, paging, `esc`,
F-keys) are gestures. The few letter gestures that survive are **chorded with `ctrl`**, which never
types on a terminal.

Selection covers the rest. `shift`+arrows extends a range, `ctrl-a` selects the line, typing or
`backspace` replaces it. `esc` clears the selection and leaves the caret exactly where it was — it does not
revert edits and does not leave a mode, because there is none.

The two things modes bought — "move without typing" and "act on a range" — are bought by caret keys
and selection. Nothing else is missing.

---

## 2. Scrolling a huge note

The cursor is the scroll anchor: **the cursor is always visible.** If a movement puts the caret
outside the viewport, the viewport shifts the minimum number of lines to bring it back, keeping
three lines of trailing context when it can.

| Gesture | Effect |
|---|---|
| `↑` `↓` | one visual line (a wrapped line counts as one) |
| `←` `→` | one cell; `←` at column 0 wraps to the previous line's end |
| `alt-↑` `alt-↓` | six visual lines, column preserved |
| `pgup` `pgdn` | one viewport minus three lines |
| `home` `end` | start / end of the visual line |
| `ctrl-home` `ctrl-end` | top / bottom of the note |
| `ctrl-t` | jump to **today's marker** |
| `ctrl-n` | jump to the **next reminder** below the caret (wraps) |
| `ctrl-g` | recentre the caret ("you are here") |

The **sticky context line** in the top chrome never scrolls: it names the nearest date marker above
the viewport, or `top · thu 03 dec` at the head. That is the fix for a 4,000-line note — you always
know *when* you are looking at, even when the marker is 300 lines up.

When the caret leaves the viewport (a page-jump past the edge, a paste that grew the note under it)
nothing animates and nothing centres: the viewport shifts the minimal number of lines until the caret
is visible, then stops. No smooth scroll, no scrollbar flicker.

---

## 3. Search

`ctrl-f` opens a band under the header: `find ▏` and a right-aligned `3/12`. Incremental on every
keystroke, case-insensitive, literal — no regex. `enter` / `ctrl-f` step forward, `shift-enter` back,
`esc` closes.

**Matches dim in place; they are not filtered into a list.** Filtering would answer "which lines
match" but destroy the one thing this app has that a search box does not: the shape of the note.
Dimming keeps every line's position, so the cursor never leaves the document it is editing and the
context around each hit stays readable. Non-matches go faint, matches stay in body colour, the
current hit takes the accent.

While the band is open the note is read-only; characters go to the query and `↑`/`↓` walk hits in
document order. `esc` closes search and **the caret lands on the current hit with its text selected** —
you search in order to edit, so closing search must not throw you back. Zero hits: `no match`, and
`esc` returns the caret to where search opened.

---

## 4. Review / rescue

No dashboard, no coach, no decay score, no red badge. Staleness is **dim text in place**: an undated
line with no checkbox under a marker older than 14 days renders faint with a trailing `· 23d`. That
is the whole mechanism. Nothing pops up, nothing is counted, nothing is ranked.

The gesture is one keystroke on the line, and it is reversible:

- `ctrl-r` on a stale line → **rescue**: the line opens in the caret with the word `today` added, so
  it moves into today's section and the dimming stops. Then you keep typing.
- `ctrl-r` on a dated line → **re-date**: that date becomes `today`.
- `ctrl-shift-r` → **archive**: the line moves unchanged under `## archive` at the bottom of the note;
  `ctrl-z` restores it to its old position.

Rescue is "put it today, then keep typing." Archive is "move it down, still mine." Neither asks a
question, neither opens a dialog, neither counts.

---

## 5. Interaction rules

1. Every key that produces a character inserts that character at the caret and never fires an
   action, so `d` types `d` and only `ctrl-d` completes. — *Not:* `d` finishing the line under the
   caret (v0.3).
2. The caret is visible in every reachable viewport state, and any movement that would push it
   off-screen scrolls by exactly enough lines to keep it on the edge, so one `↓` at the bottom edge
   always moves one line. — *Not:* re-centring the caret on every page jump.
3. `esc` never destroys text and never enters a mode: it closes the topmost transient (search,
   selection, help) and otherwise does nothing, so pressing it twice is always safe. — *Not:* `esc`
   reverting an accidental keystroke or discarding a draft.
4. Search must end in an edit: `esc` from the band puts the caret on the current hit with its text
   selected, so the next keystroke replaces it. — *Not:* `esc` restoring the pre-search caret.
5. No surface may show a count, streak, badge, or score of unfinished or stale work; staleness
   appears only as dim text plus an age on that line. — *Not:* a header reading `7 stale items need
   review`.

---

## 6. Keys

| Key | Action |
|---|---|
| printable | insert at caret (replaces selection) |
| `enter` | newline |
| `backspace` `delete` | delete before / after caret, or the selection |
| `tab` | indent four spaces (never moves focus) |
| `↑` `↓` `←` `→` / `alt-↑` `alt-↓` | move one line / six lines |
| `pgup` `pgdn` | page the viewport |
| `home` `end` / `ctrl-home` `ctrl-end` | line / note start and end |
| `shift-arrow` / `ctrl-a` | extend selection / select the line |
| `esc` | close transient, clear selection |
| `ctrl-f` / `enter` / `shift-enter` | open search (again = next) / next hit / previous hit |
| `ctrl-t` `ctrl-n` `ctrl-g` | today's marker, next reminder, recentre |
| `ctrl-d` | complete the line's checkbox |
| `ctrl-r` / `ctrl-shift-r` | rescue or re-date / archive |
| `ctrl-z` `ctrl-shift-z` | undo / redo |
| `ctrl-s` / `ctrl-q` | save (also autosaves) / quit |

`pgup`/`pgdn` are page keys, not `ctrl-u`/`ctrl-v`, because those two are readline gestures and a note
app should not quietly disagree with a terminal's line editor. `ctrl-k`, `ctrl-w` and `ctrl-y` stay
**unbound** — they collide with the shell habits this app is meant to feel like.
