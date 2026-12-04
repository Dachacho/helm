# helm v0.5 — the one-page contract

Status: frozen by the orchestrator before Phase 1. Every branch codes against
this page, never against another branch. The plan is
`docs/v05/01-editor-feel-plan.md`; the model pivot (§2a) lands before any of
this. Where this page and the plan differ, the plan wins and the orchestrator
fixes this page in the same commit.

## The model (already on main)

Oldest day first, newest last; today's block is the last block, `## archive` is
below it. The **capture line** is the last line of today's block: a blank line
directly above `## archive`, or the last line of the file. `enter` is a plain
newline below the caret everywhere. A multi-line paste inserts at the caret.
`reorder_lines` / `needs_reorder` in `note.py` are the one migration path.

Everything the buffer, renderer and shell need to agree on follows.

## 1. `notebuf.py` — the buffer contract (buffer agent owns)

Positions stay `Pos(line, col)` in code points. All movement takes `width` only
where the screen wraps.

### Wrapping (P0.2)

```python
def wrap_line(text: str, width: int) -> list[tuple[int, int]]  # unchanged shape
```

Word-aware: fill greedily, back up to the last space at or before the width; the
space ends the row (a trailing blank cell is fine), the next row starts on the
next word. A word wider than the column is hard-split. CJK/emoji clusters are
never split. The spans still tile the line exactly (first 0, contiguous, last
`len(text)`); an empty line is `[(0, 0)]`. **One implementation.** `visual_rows`,
`_row_index`, `_span_index`, `pos_to_visual`, `visual_to_pos`, the renderer's
`_wrap_rows` / `_wrap_count` / `_row_in_line` / `RenderCache.build`, and the
mouse map all call it; no second wrap may exist.

### Undo runs (P0.3)

```python
def insert(self, text: str, *, run: bool = False) -> None
def insert_block(self, text: str) -> None      # keep; nothing calls it
def backspace(self, *, run: bool = False) -> None
def delete(self, *, run: bool = False) -> None
```

- `run=False` (the default): one snapshot per call — paste, `tab`, structural
  edits, `ctrl-d`, archive, reload.
- `run=True`: merge with the previous `run=True` insert/delete only when the
  buffer has not moved, not selected, not undone/redone, and the characters on
  both sides of the seam are **ASCII word characters** (`[A-Za-z0-9_]`).
  Whitespace, punctuation, newlines, CJK, emoji and accented characters each
  start a new step; a combining mark, variation selector, skin tone or ZWJ
  extends the current step. No clock, no timers — the seam alone decides.
- Any movement method, `clear_selection`, `select_all`, `select_line`,
  `goto`, `replace_line`, `replace_all`, `newline`, `undo`, `redo` closes the
  run, so the next `run=True` call takes a fresh snapshot.
- Everything else (`replace_line`, `replace_all`, `newline`, `insert_block`,
  `delete_word_left/right`) stays exactly one step.

### Word and line primitives (P1.1, P1.4, P1.6)

```python
def word_left(self, extend: bool = False) -> None
def word_right(self, extend: bool = False) -> None
def delete_word_left(self) -> None        # one undo step
def delete_word_right(self) -> None       # one undo step
def line_home(self, extend: bool = False) -> None
def line_end(self, extend: bool = False) -> None
def paragraph_up(self, extend: bool = False) -> None
def paragraph_down(self, extend: bool = False) -> None
```

- A word is a maximal run of ASCII letters/digits/underscore; punctuation and
  whitespace separate words; each CJK character is its own word; `- [ ] `,
  `#tag` and `2026-12-05` split on their punctuation; the caret lands after the
  word's last character for `word_right`, on its first for `word_left`.
- `line_home`: first non-blank cell; a second press with the caret already
  there goes to column 0 (the buffer keeps that memory, no app state).
  `line_end`: logical line end. Both work on wrapped rows.
- `paragraph_up/down`: previous/next blank line or day marker (`## `), clamped
  at the ends.
- `newline(self, indent: bool = False)`: `indent=True` copies the split line's
  leading spaces onto the new line (spaces only; one undo step with the split).
  The app passes `indent=True`; a blank line copies nothing.
- `select_all()` selects the note (caret at the end); `select_line()` selects
  the logical line. `selection()` returns the ordered pair or None.

### Scroll (P0.4)

```python
def scroll_for(cursor_row: int, scroll: int, height: int, margin: int = 0) -> int
```

Minimum change that keeps the caret `margin` rows inside the window when it
would otherwise be on/over an edge; the margin collapses at the first and last
line of the note (never scroll past the end, never negative). `margin=0` is
today's behaviour.

## 2. `noteui.py` / `theme.py` — the frame contract (renderer agent owns)

### Frame

```python
@dataclass(frozen=True)
class FrameRow:
    screen_row: int      # 0-based row in Frame.lines
    line: int            # logical line index
    start: int           # first code point of the visible span
    end: int             # one past the last code point
    x: int               # cell column where `start` is painted (PAD+GUTTER+indent)
    indent: int          # hanging-indent cells before `start` (0 when none)

@dataclass
class Frame:
    lines: list[Text]
    scroll: int
    caret: tuple[int, int] | None
    rows: tuple[FrameRow, ...] = ()          # visible note rows, top to bottom
    selection: tuple[Pos, Pos] | None = None # normalised, or None
```

`rows` covers the body rows only (not header/rail/footer), in screen order, one
entry per visible visual row. The shell maps a mouse cell to
`(line, col)` through it: find the row with `screen_row == y`, then
`visual_to_pos(lines, text_width, row, x - row.x + ...)` is not needed — map
`x` to a code point by walking the span's cells from `row.x`. The contract is
that `FrameRow.x` is exactly the screen cell of `start`.

### Rendering the selection (P0.1)

- `render_frame(..., anchor=...)` paints `(anchor, cursor)`; the caret stays at
  the active end. Selected cells keep their foreground, gain
  `Palette.select` as background; `faint` tokens (tags, brackets) switch to
  `muted` while selected. The two-cell gutter is never selected, and `▌` is
  still the only accent on the caret's row.
- No selection → byte-identical to 0.4.2 output.
- Search open → the selection is not painted (the band owns the keyboard).
- Wrapped rows, CJK/emoji and the read-only frame all use the same span maths.

### Theme

```python
Palette.select: str = "#2E323A"
Palette.selection: str        # "on #2E323A" (empty in mono)
Palette.selected: str         # body on select
```

New `render_frame` keyword-only parameters (all defaulted, so old callers and
tests keep working): `margin: int = 0` (scroll margin, rows), `theme:
Palette = DARK` is **not** added; the palette stays module-level `DARK` with
`mono` as today.

### Hanging indent (P2.2)

Wrapped continuation rows of a task/prose line start at the text column after a
leading `- [ ] ` / `- [x] ` / `- ` marker (marker width in cells, clamped to
half the text width). `FrameRow.indent` carries it; the caret's column includes
it. No indent on the first row, none on blank/marker lines. The ghosts and the
marker rows are unchanged.

## 3. `noteapp.py` — the shell contract (shell agent owns)

### Keys added (all modeless, no bare letters)

| Key | App call |
|---|---|
| printable | `buffer.insert(ch, run=True)` |
| `enter` | `buffer.newline(indent=True)` |
| `backspace` / `delete` | `buffer.backspace(run=True)` / `buffer.delete(run=True)` |
| `ctrl+←` `ctrl+→` | `buffer.word_left()` / `buffer.word_right()` |
| `ctrl+shift+←` `ctrl+shift+→` | same with `extend=True` |
| `ctrl+backspace`, `alt+backspace` | `buffer.delete_word_left()` |
| `ctrl+delete` | `buffer.delete_word_right()` |
| `ctrl+↑` `ctrl+↓` | `buffer.paragraph_up()` / `paragraph_down()` |
| `ctrl+shift+↑` `ctrl+shift+↓` | same with `extend=True` |
| `home` `end` | `buffer.line_home()` / `line_end()` |
| `shift+home` `shift+end` | same with `extend=True` |
| `ctrl+a` | `buffer.select_all()` |
| `alt+a` | `buffer.select_line()` |
| `ctrl+c` | copy selection or line |
| `ctrl+x` | cut selection or line, one undo step |
| `ctrl+v` | paste the internal slot at the caret |
| `esc` | clear selection / close transient |

Shifted `ctrl` chords are only encoded by Kitty-class terminals; the `alt`
spellings and the ordinary keys are the fallbacks. `ctrl-c` no longer quits
outside the resize notice.

### Clipboard

- One internal slot `self.clipboard: str`.
- Copy writes the slot and asks the terminal: OSC 52
  (`ESC]52;c;<base64>BEL`) through the driver, plus a best-effort native
  fallback (`pbcopy`, else `wl-copy`, else `xclip`) in a worker, never awaited
  by a paint and never on the UI thread. Text over 100 KB, or any failure,
  copies inside helm only and the footer says exactly
  `copied inside helm · terminal clipboard skipped`.
- Successful copy says `copied · ctrl-v pastes`; cut says
  `cut · ctrl-z undoes` plus the paste hint if it fits; paste says nothing when
  it works and `clipboard is empty` when the slot is empty.
- Copy/cut with no selection takes the whole logical line, without the newline.

### Mouse (P2, in but keyboard-first)

Textual mouse events: click = place caret, drag = select, double-click = select
word, shift+click = extend, wheel = scroll three rows. Every one of these is
also a key. `shift+drag` leaves the terminal's own selection alone (no handler
claims it). The map uses `Frame.rows`; no action is mouse-only.

### Caret shape (P0.5)

Write DECSCUSR `ESC[5 q` on mount and `ESC[0 q` on every exit path
(`_restore_terminal`), best effort, no blink timer. The caret cell is still
`▌`.

### Migration hook (model agent, done)

On open, a newest-first file is reordered in memory, written once in a worker,
and the footer says `note reordered to read top-down`.

## 3a. What actually shipped

A short delta between this frozen page and the code that shipped in v0.5.0.
§1–§4 above are the contract as frozen and are not rewritten here.

- **The mouse shipped with one reading to record.** `noteapp.py` has
  `on_mouse_down` / `on_mouse_move` / `on_mouse_up` / `on_click` /
  `on_mouse_scroll_{up,down}`, all mapped through `Frame.rows` by
  `mouse_caret(frame, lines, text_width, x, y)` (one `FrameRow` lookup, one
  cluster walk from `row.x`; no second wrap). Click places the caret, drag
  selects from the mouse-down cell, double-click calls
  `Buffer.select_word(pos)` (new: `select_word(pos: Pos | None = None)` selects
  the word under the caret by default, caret at its end), `shift+click` extends,
  and the wheel moves the caret `WHEEL_ROWS = 3` visual rows, so the viewport
  follows. `shift+drag` extends nothing in helm and leaves the terminal its own
  selection; `ALLOW_SELECT = False` turns off Textual's selectable layer. The
  handlers are inert in a read-only note, the card, an open search band and the
  resize notice. §3's "wheel = scroll three rows" is the same behaviour seen
  from the other end: the wheel moves the caret and the frame keeps it visible.
- **The scroll margin is wired.** `_scroll_margin()` returns
  `MARGIN_ROWS_TIGHT = 2` when the note body is at most `MARGIN_TIGHT_MAX_ROWS =
  12` rows (60×18 has ten), `MARGIN_ROWS_WIDE = 3` above that (80×24, 120×40),
  and `0` for a read-only note and the keys card; `_paint_now` passes it as
  `render_frame(..., margin=...)`. The `margin: int = 0` default is unchanged for
  callers that ask for no context (the preview, tests).
- **The cut message is `cut · ctrl-z undoes`.** The "plus the paste hint if it
  fits" was dropped; the paste hint stays on the copy message.
- **`Frame.selection` is `None` for the keys card and a read-only note**, and is
  reported but not painted while the search band is open — the reading §2's
  "selection is not painted while the band owns the keyboard" implies.
- **Paste is `Buffer.insert(text)`**: one snapshot, closes the run.
  `insert_block` is kept and nothing calls it, per §1.

## 4. Ownership and test files

| File | Owner | New tests |
|---|---|---|
| `note.py`, `__main__.py` | model agent, then frozen | `tests/test_migration_v05.py` |
| `notebuf.py` | buffer agent | `tests/test_wrap_v05.py`, `test_undo_runs_v05.py`, `test_scroll_v05.py`, `test_words_v05.py`, `test_indent_v05.py` |
| `noteui.py`, `theme.py` | renderer agent | `tests/test_selection_v05.py`, `test_frame_map_v05.py`, `test_indent_render_v05.py` |
| `noteapp.py` | shell agent | `tests/test_clipboard_v05.py`, `test_mouse_v05.py`, `test_caret_v05.py`, `test_keys_v05.py` |
| `noterail.py` | frozen | — |
| docs | docs agent | `docs/v05/`, SPEC, BRIEF, ROADMAP, AGENTS, README |

Existing tests are edited only by the owner of the contract they assert, or by
the orchestrator in the integration commit. No test is weakened, skipped or
deleted; a test is rewritten to the new intended contract when the contract
changes, and the old intent is preserved.

## 5. Integration order (one commit each, on main)

1. model pivot (done first)
2. word wrap (buffer)
3. selection (renderer)
4. undo runs (buffer)
5. scroll margin (buffer)
6. caret shape (shell)
7. word motion (buffer + shell wiring)
8. clipboard (shell)
9. select all / Home-End / auto-indent (buffer + shell)
10. paragraph movement (buffer + shell)
11. mouse (shell)
12. hanging indent (renderer)

After each merge the orchestrator runs the full gate list on main. Verification
agents run against the frozen commit and file `[blocker]/[major]/[minor]`
findings; the owner fixes them, never the verifier.
