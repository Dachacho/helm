# v0.4 change plan — every reviewer

One entry per defect from `01-first-timer.md`, `02-masher.md`, `03-gremlin.md`
and `04-design-snob.md`. The design-only subset is `05-design-changes.md`; this
file supersedes it where they overlap.

Format: **what breaks → the change → the test that proves it.** Ordered by risk,
not by reviewer.

---

## 1. DATA SAFETY

### 1.1 A failed load must not be writable
**Source:** gremlin (destroyed a `chmod 000` note), masher (two writers).

`Note.load` returns an empty note on any `OSError` (`note.py:575`); the app
mounts it editable and autosave replaces the file. `os.replace` only needs
directory permission, so an unreadable file is still destroyed.

**Change**

- `Note` gains `load_error: str | None`. `load()` records it instead of
  swallowing silently.
- `NoteApp._open_note`: if `load_error`, set `self.read_only = True`, paint the
  error as the body, show no ghost and no caret.
- `on_key`: when `read_only`, only `ctrl-l`, `ctrl-q`, `ctrl-c`, resize and
  `F1` are accepted; every other key is swallowed (no buffer insert).
- `_save` and `_flush` return early while `read_only`.
- `ctrl-l` success clears `read_only` and `error` **only after a successful
  reload**; failure keeps both.

**Test** `test_note_guards.py`: chmod 000 a note, mount, press `x`, `ctrl-q`;
file bytes unchanged; frame contains exactly one error line.

### 1.2 Single-writer guard
**Source:** masher, gremlin.

**Change**

- `Note` remembers `(st_mtime_ns, st_size)` from load and from its own last save.
- `Note.save` stats the path first. If the stamp changed since load/last save,
  raise `NoteChangedOnDisk`; `_save_worker` turns it into `FILE_CHANGED` and
  does **not** write.
- `ctrl-l` is the only recovery when the buffer is dirty.
- `helm add` takes an advisory `flock` on a sibling `.lock` file for the duration
  of load→save; if the note is open in the TUI, the TUI holds the same lock, so
  `add` exits 1 with `note is open in another window · close it or press ctrl-s`.

**Test** `test_writers.py`: open app, run `add_line` in a thread, assert the
app's next save raises `NoteChangedOnDisk` and the added line survives.

### 1.3 Autosave must not be a trailing debounce only
**Source:** masher (3.1 s of typing then SIGTERM saved nothing).

**Change**

- Keep `AUTOSAVE_SECONDS = 0.4` for the idle save.
- Add `AUTOSAVE_MAX = 1.0`: `_changed` records `_dirty_since`; a repeating
  every-0.5 s timer calls `_autosave` when `now - _dirty_since >= AUTOSAVE_MAX`
  even if typing continues.
- Register `SIGTERM`/`SIGHUP`/`SIGINT` handlers that schedule `_flush()` and
  `restore_terminal()` before exit; `on_unmount` already flushes for `ctrl-q`.

**Test** `test_autosave.py`: type for 3 s without a gap, deliver SIGTERM, assert
the last line is on disk and the emitted stream ends with alt-screen-off +
cursor-show.

### 1.4 Control bytes must never reach the screen
**Source:** gremlin (`ESC[2J` wipes the header; `ESC[?1049l` leaves the alt screen).

**Change**

- `Note.load`: strip C0/C1 (`\x00-\x08`, `\x0b-\x1f`, `\x7f-\x9f`) except
  nothing; replace with U+FFFD or drop. Log nothing.
- `Buffer.insert`: same filter, so a paste cannot inject either.
- `noteui` already measures with `strip_ansi`; also strip before building spans.
- Tab: expand to two spaces on load and on insert (matches the `tab` key's two
  spaces).

**Test** `test_sanitize.py`: a line containing `\x1b[2J`, `\x1b[?1049l`, `\t`,
and a lone `\x07` renders a frame with no ESC bytes and exact width; the raw pty
stream never contains those sequences.

### 1.5 Preserve joiners and line separators
**Source:** gremlin (ZWJ emoji saved as four people; U+2028 splits a line).

**Change**

- `Note.load`: `text.split("\n")` after normalising `\r\n`/`\r`, never
  `splitlines()` (which splits on U+2028/U+2029).
- Round-trip test for `👨‍👩‍👧‍👦`, `می‌خواهم`, U+2028 inside a line, and a
  combining sequence, through both the buffer and `add_line`.

**Test** `test_unicode_roundtrip.py`.

### 1.6 Paste
**Source:** masher, gremlin (Cmd+V does nothing).

**Change**

- Handle Textual's `Paste` event (`on_paste`) and call
  `buffer.insert(event.text)` then `_changed()`.
- Keep the existing newline-splitting behaviour.

**Test** `test_paste.py`: paste 50 lines into an empty note; line count, order
and the on-disk file match exactly.

---

## 2. KEYS

### 2.1 `alt-r` / `alt-z` are unreachable where most people run this
**Source:** masher (alt+letter arrives as a printable char; the printable branch
runs first).

**Change**

- In `on_key`, before the `event.is_printable` branch, check
  `event.key_aliases` / `event.modifiers` for `alt` and dispatch
  `alt+r` / `alt+z` explicitly.
- Add terminal-proof chords: `ctrl-g` archive/unarchive, `ctrl-y` redo.
- Keep `ctrl-shift-r` / `ctrl-shift-z` as aliases.
- Footer at 120 shows `ctrl-g archive`; the keys card lists all four forms.

**Test** `test_keys.py`: raw `ESC r` and `ESC z` bytes produce archive/redo and
**do not** insert `r`/`z`; `ctrl-g` and `ctrl-y` do the same.

### 2.2 `ctrl-d` must be atomic on the line
**Source:** masher (`ship the par` → `- [ ] ship tserhe par`).

**Change**

- Add `Buffer.replace_line(index: int, text: str, caret: int)`.
- `_complete`, `_rescue`, `_archive` use it instead of select-all + insert.
- `_complete` keeps the caret column clamped to the new text.

**Test** `test_keys.py`: for every caret column in a 20-char line,
`ctrl-d` yields exactly `complete_text(line, now)`, and undo restores byte-for-byte.

### 2.3 The resize notice must not eat keys
**Source:** design snob, gremlin (`press q` writes a `q` line).

**Change**

- `noteui._resize_notice`: `resize the window or press ctrl-q`.
- `NoteApp.on_key`: when `self.screen.size` is below 60×18, accept only
  `ctrl-q`, `ctrl-c`, and resize; swallow the rest.

**Test** `test_noteapp.py`: at 50×14, press `q`, `x`, `enter`; buffer and file
unchanged; `ctrl-q` exits 0.

### 2.4 Search floor
**Source:** first-timer (`mo` says `no match` although `call mom friday` matches).

**Change**

- `_update_hits`: `if len(self.query) < 3: self.hits = []; self.hit_index = -1;
  paint; return` — and the band shows no counter, not `no match`.
- `_search_row`: `no match · esc` only when `len(query) >= 3 and not hits`.

**Test** `test_search.py`: `mo` → no counter, no dimming; `mom` → one hit.

### 2.5 `ctrl-l` must not erase the reason it exists
**Source:** gremlin.

**Change:** `_reload_worker` sets `error` only on success, and keeps the previous
message on failure; `_open_note` is the only place that clears `load_error`.

**Test:** unreadable note, `ctrl-l`, assert the error line is still there.

---

## 3. PERFORMANCE

### 3.1 Typing must not scan the note
**Source:** gremlin (3.9 s/key on the long-line fixture), my measurement
(~110 ms/key on 50k short lines at 80×24).

`render_frame` walks all lines per key: `_cursor_visual`, `_anchor`,
`_capture_line`, `_stale_map`.

**Change**

- `NoteApp` caches: `capture_index`, `stale_map`, and a prefix-wrap index
  (`rows_before[line]`) rebuilt only on `_changed` (debounced), not on caret
  moves.
- `render_frame` accepts those caches; when absent, falls back to the current
  scan (preview/CLI keep working).
- Caret moves (`up/down/home/end/pgup/pgdn`) use cached offsets; typing uses the
  cached prefix and only recomputes the dirty line's wrap.

**Test** `test_perf.py`: 50k lines, 200 keystrokes at the bottom, p95 < 16.7 ms,
and the same at line 1 (no regression); `bench_note.py` asserts it and fails the
build.

### 3.2 Wide lines must wrap, not truncate
**Source:** design snob, gremlin (90-cell CJK line painted as one row).

**Change**

- `_wrap_rows` uses `wrap_line` for every line longer than `text_width` in
  **cells** (it already exists); find the caller that passes `len(text) <= width`
  on code points and switch that guard to `cell_len(text) <= width`.
- Assert every visible row's `cell_len` equals the note column.

**Test** `test_noteui.py`: mixed CJK/emoji line at 60/80/120 wraps and every
character appears exactly once across the rows.

---

## 4. HONESTY AND FRAMES

### 4.1 The unreadable state must not invite typing
Covered by 1.1; the frame shows only the error and the path.

### 4.2 Search must narrow the rail
**Source:** design snob.

**Change:** pass `hits` into `_rail_panel_rows` / `_strip_rows`; filter rows by
`line_no in hits`; empty result renders nothing (the band already says the
state).

**Test:** search a word in one line; rail shows only that row.

### 4.3 `helm add` must fail like a CLI, not a traceback
**Source:** gremlin (`IsADirectoryError` on a directory path).

**Change:** `add_line` catches `OSError`, prints
`cannot write <path> · <reason>` and returns exit 2; `main` propagates.

**Test** `test_cli_v04.py`: `HELM_NOTE=<dir>` → exit 2, one line, no traceback.

### 4.4 Design pass
Everything in `05-design-changes.md`: accent budget, rail weight, ghost, done
contrast, 120 gutter, 80 footer, strip alignment, footer rule, keys card,
sticky duplication, `·` overload, `! 3d`, one caret, `panel`.

---

## 5. SEQUENCING

One commit per row; each keeps the gates green.

| # | Commit | Depends on |
|---|---|---|
| 1 | `fix(note): a failed load is read-only` | — |
| 2 | `fix(note): refuse to save over a changed file` | 1 |
| 3 | `fix(app): flush autosave on a max interval and on signals` | — |
| 4 | `fix(note): strip control bytes on load and insert` | 1 |
| 5 | `fix(note): preserve joiners and U+2028` | — |
| 6 | `feat(app): paste into the buffer` | — |
| 7 | `fix(keys): alt chords and terminal-proof archive/redo` | — |
| 8 | `fix(keys): complete the line atomically` | — |
| 9 | `fix(ui): resize notice says ctrl-q and swallows keys` | — |
| 10 | `fix(search): the 3-character floor is silent` | — |
| 11 | `fix(app): ctrl-l keeps the error until it succeeds` | 1 |
| 12 | `perf(ui): cache capture, stale and wrap offsets` | — |
| 13 | `fix(ui): wrap by cells, never truncate a wide line` | — |
| 14 | `fix(ui): search narrows the rail` | — |
| 15 | `fix(cli): add on a bad path exits 2` | — |
| 16–20 | design pass in five commits | 12 |

Rows 1–6 are the data-safety block and should ship together behind one
`pyproject` bump to `0.4.1`. Rows 7–15 are the honesty block. The design pass
last, because it changes the frames the tests compare against.

## 6. Ship gate (unchanged budgets)

```bash
PYTHONPATH=src .venv/bin/python -m pytest -q
.venv/bin/ruff check src tests scripts
PYTHONPATH=src .venv/bin/python -m helm --demo --preview 60x18
PYTHONPATH=src .venv/bin/python -m helm --demo --preview 80x24
PYTHONPATH=src .venv/bin/python -m helm --demo --preview 120x40
PYTHONPATH=src .venv/bin/python -m helm --dump-note
PYTHONPATH=src .venv/bin/python scripts/tty_check.py 60x18 80x24 120x40
PYTHONPATH=src .venv/bin/python scripts/bench_note.py --lines 50000
```

Add two assertions to `tests/test_gate.py`: no frame line contains `\x1b`, and a
50k note types at p95 < 16.7 ms at the **last** line, not only the first.
