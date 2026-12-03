# helm v0.5 — the editor-feel plan (proposal, nothing built)

Status: **proposal only**. No code, tests or docs outside this file are changed.
The request: typing and editing should feel like a text editor (the editing
model of Emacs, not its key bindings). This is a new release, not a patch to
0.4.2; it keeps one note, one writer, one accent, no modes and no second
surface.

**Decisions, settled 2026-12-04:**

1. `ctrl-a` is **select all**; `alt+a` selects the line.
2. **Mouse is in**, as a convenience, never a requirement: every mouse action
   has a keyboard equivalent, and `shift+drag` keeps the terminal's own
   selection.
3. Clipboard is **OSC 52 + a best-effort native fallback + one internal slot**.
   Copy and cut leave helm through the terminal's clipboard; `ctrl-v` pastes
   the last copy/cut inside helm, and the terminal's own paste (bracketed
   paste) always works.
4. Undo is **word runs**: deterministic, testable, and it never undoes a
   paragraph because you paused. Revisit only if it feels too coarse in the
   cold pass.
5. **Line operations are cut.** No duplicate/move/delete-line feature set; that
   is a different product.
6. **The model pivots to C: a chronological note.** Oldest day first, newest at
   the bottom; today is the last block; the capture line is the end of the note
   (just above `## archive`). Enter is a newline below the caret everywhere.
   This supersedes the 0.4.2 "newest-first / do not reverse" refusal and the
   design brief's model section. Details in §2a.

---

## 1. Diagnosis — why it does not feel like an editor today

These are the concrete reasons, in order of how much they hurt. Each is visible
in the current tree.

| # | What happens | Why | Where |
|---|---|---|---|
| 1 | `shift+←/→` selects, but **nothing is painted**; typing silently replaces text you cannot see | `render_frame` takes `anchor` and ignores it; the comment says the app paints the selection, but the app never does | `noteui.py:1104`, `noteapp.py` |
| 2 | **Undo steps one character at a time** | every printable key calls `Buffer.insert`, and every insert pushes an undo snapshot | `notebuf.py:409`, `noteapp.py:on_key` |
| 3 | Prose **wraps mid-word** | `wrap_line` slices at the cell width; the ASCII path is arithmetic | `notebuf.py:143` |
| 4 | **No word editing**: `ctrl+←/→`, `ctrl+backspace`, `ctrl+delete` do nothing | the keys are unbound; movement is code point / visual row only | `noteapp.py:on_key` |
| 5 | **No clipboard out**: `ctrl-c`, `ctrl-x`, `ctrl-v` are absent; copying means the terminal's own selection | only bracketed paste is handled | `noteapp.py:on_paste` |
| 6 | The caret is **pinned to the viewport edge** when scrolling | `scroll_for` is the minimum-change function, with no context margin | `notebuf.py:245` |
| 7 | `Home`/`End` go to the **visual row**, not the line; no first-non-blank toggle | they are passed `width`, so they use the wrapped span | `noteapp.py:on_key`, `notebuf.py:642` |
| 8 | **The mouse does nothing**: no click-to-caret, drag-select, double-click word, wheel | no mouse handlers; Textual's mouse events are ignored | `noteapp.py` |
| 9 | `enter` on an indented line starts at column 0 | no auto-indent | `notebuf.py:newline` |
| 10 | The caret is the terminal's default block, not an editor bar | no cursor-shape sequence is written | `noteapp.py` |

Two things are **not** in this list: line numbers and a second surface (the
product refuses them), and the capture line — which stopped being a special
case when the model pivoted to C (§2a). With chronological order and capture at
the end, every line, including the one you are typing, behaves like a normal
buffer.

---

## 2. Principles

1. **Modeless.** Printable keys type. Editor actions are `ctrl`/`alt` chords.
   Selection is a buffer state, not a mode. `esc` clears it and destroys
   nothing.
2. **One accent.** The caret keeps `▌` and the accent. Selection is a neutral
   graphite *background* (a gray, not a hue), so the one-accent rule survives.
3. **Keyboard-first.** Every action is reachable from the keys, and no action
   requires a chord a normal terminal cannot send. The mouse is a shortcut for
   the same actions (click = move, drag = select, wheel = scroll), never the
   only way to do something. A keyboard pass is judged without touching the
   mouse.
4. **The note stays the product.** No line numbers, no minimap, no status bar,
   no second pane, no syntax engine, no autocomplete, no LSP.
5. **The budgets do not move.** Typing echo < 16.7 ms p95 at 50k, compose
   < 3 ms p95, open < 350 ms, RSS < 80 MB, exact frames at 60×18 / 80×24 /
   120×40. Selection and word wrap are O(visible).
6. **Every mutation says what it did, or says nothing.** Clipboard actions use
   the one footer line; a plain typed character does not.
7. **Undo is one action per action.** A typed word is one undo step; a
   structural move is one step; a paste is one step. No test is weakened to
   make this true; the undo contract changes and its tests change with it.

---

## 2a. The model pivot (C) — one commit before P0

The note becomes a log you write at the end of.

- **Order:** day markers oldest → newest, top to bottom. Today's block is last;
  inside a day, lines run in the order they were written. Newest day at the
  bottom is the one being written, so opening the note opens at the end.
- **Capture:** `ensure_capture` finds or appends today's marker at the end of
  the days (before `## archive`) and keeps one blank line under it. That blank
  line is the capture line; it is an ordinary last line, not a special case.
- **Enter:** a newline below the caret everywhere. No "commit and open above";
  the line you wrote stays above the caret. `ctrl-t` jumps to the capture line
  at the end.
- **Paste:** a multi-line paste inserts where the caret is; the caret ends at
  the end of the block and Enter adds a line below. The 0.4.2 paste-commit rule
  is removed.
- **Archive:** stays at the very bottom of the file, under the newest day.
  Capture sits just above `## archive`; archive/unarchive and their messages
  are unchanged; new lines always insert before the archive marker, and an
  empty archive disappears.
- **Rail:** untouched. It sorts by date and age; stale ages still come from the
  nearest day marker above a line; rows still point at lines.
- **Migration:** the first v0.5 open of an existing newest-first note rewrites
  it once, atomically: reverse the day blocks, reverse each day's lines, keep
  `## archive` at the bottom, change no text. It is announced in the footer
  (`note reordered to read top-down`); the rail and ages are unchanged. There
  is no backup file and no second store. A round-trip test proves the content
  set is identical before and after.
- **Files:** `note.py` (`ensure_capture`, `today_marker` placement,
  `archive_lines`, `unarchive_lines`, marker resolution), `noteapp.py`
  (`_capture_row`, `_enter`, paste, `_goto_today`, migration on open),
  `__main__.py` (`demo_note`, `add_line` writes at the end), the frames' demo
  content, `tests` for order/capture/archive/paste/burst, and
  `SPEC`/`DESIGN-BRIEF`/`ROADMAP`/`AGENTS.md` (the P3 refusal is reversed by the
  owner's decision).

The editor P0 then lands on a buffer with no capture exception, which is the
point: selection, word wrap, word motion, undo runs and the scroll margin do not
need a special case for the first line.

---

## 3. P0 — make it respond like an editor (the feel release)

These five items are the keyboard-feel pass, judged with the mouse never
touched: a selection you can see, prose that wraps by word, undo that matches
the action, a viewport with breathing room, and a caret that looks like an
editor. None of them needs a shifted `ctrl` chord that an ordinary terminal
cannot encode; the `alt` fallbacks are the escape hatch.

### P0.1 Paint the selection

The single biggest gap. `render_frame` already receives `anchor`; use it.

- Normalise `(anchor, cursor)`; the caret stays at the active end.
- For every visible row span, intersect with the selection and paint those
  cells with a `select` background, keeping each token's foreground (checkbox
  faint, dates muted, body text, tags faint). The `▌` gutter stays the only
  accent and stays on the caret's row.
- Add `select = "#2E323A"` (graphite, a gray) to the palette. Selected body
  text stays ≥ 4.5:1; selected faint tokens stay ≥ 3:1 or switch to muted on
  selection.
- Wrapped rows, CJK/emoji cells and the search state all use the same span
  maths; selection is not painted while the search band owns the keyboard.
- Acceptance: shift+arrow paints a visible region across rows; typing replaces
  it; `esc` clears it; frames with no selection are byte-identical to 0.4.2;
  a raw-SGR contrast test covers selected body, selected done and selected tag.

### P0.2 Word-aware soft wrap

Prose must break at spaces, not in the middle of a word.

- `wrap_line` greedily fills the width, then backs up to the last space in the
  row; the space ends the row (it may render as a blank cell at the edge) and
  the next row starts on the next word. A single word wider than the column is
  hard-split, as today. CJK breaks between clusters; the existing cluster logic
  is kept.
- One implementation feeds `wrap_line`, `_wrap_count`, `_row_in_line`,
  `RenderCache.build` and mouse mapping, so the caret and the screen cannot
  disagree.
- The ASCII fast path becomes "last space at or before the width", still linear
  and still cheap; the cache build stays in the worker.
- Acceptance: a 200-character prose line never splits a word unless that word
  alone is wider than the column; up/down stay on the visual row; CJK/emoji
  wrap tests pass; the three previews are unchanged (their lines fit); 50k
  compose/typing budgets hold and the bench gates them.

### P0.3 Undo by action, not by character

- A **typing run** is consecutive characters on one line with no movement and
  no selection change; a run ends at whitespace, a newline, punctuation, a
  caret move, a search/card transient, or any structural command. Backspace
  and delete runs merge the same way.
- `Buffer` exposes `insert`/`backspace`/`delete` with a run key or the app
  passes `group=True`; the snapshot is taken at the start of a run, not per
  key. Paste, selection replacement, `ctrl-d`, archive, rescue, line moves and
  reload stay one step each.
- The undo stack stays bounded by the existing pointer budget; grouping makes
  it smaller.
- Acceptance (intentional contract change): typing `hello` then `ctrl-z`
  restores the line to empty (or to before the word), not `hell`; a second
  `ctrl-z` restores the previous word; `ctrl-y` redoes the run; structural
  actions remain one step; the existing per-character test is rewritten to the
  new contract, never deleted.

### P0.4 A scroll margin

- Keep two rows of context at 60×18 (10 body rows), three at 80×24 and 120×40,
  when movement or typing would otherwise pin the caret to the edge. At the
  first/last line the margin collapses rather than showing blank paper.
- `scroll_for(cursor_row, scroll, height, margin)`; page movement still moves
  one viewport; the scroll position is still the minimum change that satisfies
  the margin.
- Acceptance: typing at the bottom row keeps the caret at least two rows above
  the edge until the note ends; the first and last line still sit on the edge;
  exact frame heights are unchanged.

### P0.5 An editor caret

- Write DECSCUSR `ESC[5 q` (steady bar) on mount and restore `ESC[0 q` on
  every exit path; a terminal that ignores it loses nothing.
- No blink timer, no animation; the caret's cell is still `▌`.
- Acceptance: the raw pty stream contains the set and restore sequences;
  `tty_check` terminal restore still passes.

---

## 4. P1 — the editing vocabulary

### P1.1 Word movement and selection

| Key | Action |
|---|---|
| `ctrl+←` `ctrl+→` | previous / next word (punctuation-aware, then whitespace) |
| `ctrl+shift+←` `ctrl+shift+→` | extend the selection by a word |
| `ctrl+backspace` | delete the word before the caret |
| `ctrl+delete` | delete the word after the caret |
| `alt+backspace` | the same as `ctrl+backspace`, for terminals that encode it |

Acceptance: word boundaries treat `#tag`, `- [ ]`, `2026-12-05` and CJK
sensibly (a run of letters/digits/underscore is a word; CJK characters are
individual words unless the parser says otherwise); the caret lands after the
word's last character; delete-word is one undo step.

### P1.2 Clipboard: copy, cut, paste

- `ctrl-c` copies the selection; with no selection it copies the whole line
  (without the newline, like an editor's line copy).
- `ctrl-x` cuts the same range; one undo step; the line leaves the note only
  when the cut is confirmed by the buffer mutation, and the footer says
  `cut · ctrl-z undoes`.
- `ctrl-v` pastes the app's last copy/cut at the caret, replacing a selection;
  the system's own paste (bracketed paste) still works as it does today.
- Transport: write OSC 52 (`ESC]52;c;<base64>BEL`) through the driver so the
  terminal's clipboard receives the text; best-effort native fallback
  (`pbcopy` on macOS, `wl-copy`/`xclip` on Linux) never on the UI thread, never
  a new dependency. If the write fails or the selection is larger than a
  terminal-safe cap (~100 KB), copy only inside helm and say
  `copied inside helm · terminal clipboard skipped`.
- `ctrl-c` no longer quits (only the resize notice uses it). `ctrl-q` remains
  quit.
- Acceptance: copy a two-line selection and paste it in another app through
  the terminal; cut a line and undo; paste over a selection is one step; no
  frame waits on the clipboard; the keys card and footer teach copy/cut/paste.

### P1.3 Select all and select line (settled)

`ctrl-a` selects the whole note; `alt+a` selects the line (caret at its end,
like 0.4.2's `ctrl-a`). The keys card lists both, and `esc` clears either. This
is a deliberate break of the 0.4.2 binding.

### P1.4 Logical Home/End and first-non-blank

- `Home` goes to the first non-blank cell of the logical line; a second press
  goes to column 0. `End` goes to the logical line end. `shift+Home/End`
  extend to those positions. `ctrl+Home/End` stay note start/end.
- On a wrapped row, this is still the logical line; up/down remain visual.

### P1.5 Auto-indent

`enter` on an indented line continues its leading whitespace (spaces only; a
tab is still two spaces). The capture line stays at column 0: a new thought has
no indent. One undo step for the split and the indent.

### P1.6 Paragraph movement (keyboard-first, not P2)

`ctrl+↑` / `ctrl+↓` move to the previous/next blank line or day marker;
`ctrl+shift+↑/↓` select to it. This is the keyboard answer to "jump through a
long note", and it costs one movement function; it is in P1 because the plan
is keyboard-first. Optional only if it collides with a terminal's own
`ctrl+↑/↓` (it does not in the reference terminals).

---

## 5. P2 — polish, only after the feel is right

1. **Mouse** (settled: in, as a shortcut). Click places the caret, drag
   selects, double-click selects a word, wheel scrolls three rows, shift+click
   extends. Textual's mouse events are mapped through the same wrap spans as
   the caret (the `Frame` gains a visible-row map). Every one of these has a
   key equivalent above; nothing is mouse-only. Enabling mouse costs the
   terminal's own drag-select; `shift+drag` is documented as the escape hatch.
   No hover states, no context menu, no mouse-only action.
2. **Hanging indent** for wrapped rows: continuation rows align under the text
   after a bullet's `- [ ] `, not under the dash. One indent, no markers.
3. **Kill ring**: refused. One internal clipboard slot plus the terminal's own
   paste is enough; a ring is a second store and a second surface.
4. **Bracket/quote pairing, autocomplete, snippets, multi-cursor, folding,
   split panes, minimap, line numbers, syntax engine**: refused. They are a
   different product and several violate the design brief.

---

## 6. Key map after this plan

Existing product keys stay: `ctrl-d` done, `ctrl-r` rescue, `ctrl-g` archive,
`ctrl-f` find, `ctrl-t` today, `ctrl-n` next rail, `ctrl-z`/`ctrl-y` undo/redo,
`ctrl-s` save, `ctrl-l` reload, `ctrl-o` overwrite, `ctrl-q` quit, `ctrl-/`
keys, `alt-r`/`alt-z`, `alt+↑/↓` six lines, `tab` two spaces.

New editor keys: `ctrl+←/→` word, `ctrl+shift+←/→` word select,
`ctrl+backspace`/`ctrl+delete` delete word, `ctrl-c/x/v` copy/cut/paste,
`ctrl-a` select all, `alt+a` select line, `ctrl+↑/↓` paragraph,
`ctrl+shift+↑/↓` select paragraph, `home`/`end` logical + first-non-blank,
`enter` auto-indent.

`ctrl-c` stops being a quit outside the resize notice. `esc` still clears the
selection and closes the top transient. Nothing becomes a bare letter, and no
mouse action is the only way to do anything.

---

## 7. Execution order and gates

One commit per item: the model pivot (§2a) first, then P0, P1, P2. Each commit
green on:

```bash
PYTHONPATH=src .venv/bin/python -m pytest -q
.venv/bin/ruff check src tests scripts
PYTHONPATH=src .venv/bin/python -m helm --demo --preview 60x18
PYTHONPATH=src .venv/bin/python -m helm --demo --preview 80x24
PYTHONPATH=src .venv/bin/python -m helm --demo --preview 120x40
PYTHONPATH=src .venv/bin/python scripts/tty_check.py 60x18 80x24 120x40
PYTHONPATH=src .venv/bin/python scripts/bench_note.py --lines 50000
```

Plus, as real tests: a migration round-trip that keeps every line (and the
archive), selection across wrapped rows and CJK, a raw-SGR contrast for the
selection, the word-wrap boundary table, an undo-run matrix, a 50k typing test
with selection active, a clipboard test that never blocks, and a mouse map test
at 60/80/120.

Estimated shape: the model pivot is one commit; P0 is the release (five
items); P1.1–P1.6 make it a text editor; P2 is mouse and polish, and none of it
is required to use the app. The finish is a cold pass again: open a note, type
a paragraph downward, select two words, cut, paste, undo three times, move by
word and by paragraph, quit, reopen, and never see an invisible selection, a
line jump away from the caret, or a word split in half — with the mouse never
touched.

---

## 8. Decisions settled

1. **`ctrl-a`** — select all; `alt+a` selects the line.
2. **Mouse** — enabled as a shortcut; every action has a key; `shift+drag`
   keeps the terminal's selection.
3. **Clipboard** — OSC 52 + a best-effort native fallback + one internal slot;
   `ctrl-v` pastes the internal slot, the terminal's bracketed paste always
   works.
4. **Undo** — word runs; deterministic and testable; revisit only if the cold
   pass finds it too coarse.
5. **Line operations** — cut.
