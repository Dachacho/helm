# v0.4.1 contract — the only synchronisation point

This file freezes the APIs the four build streams write against. It is the
contract for `docs/v04/review/00-synthesis.md` and
`docs/v04/review/06-full-change-plan.md`. If an implementation wants a different
shape, stop and change this file first: the tests in
`tests/test_contract_v041.py` name the behaviour and may not be weakened.

The model does not change. One note, one writer, the rail is a projection.
Everything here is a boundary: a bad file, an unencoded key, an injection, a
wide glyph, or a keystroke that waits on 50,000 lines.

## Ownership (no stream edits another stream's files)

| Stream | Product files | Tests |
|---|---|---|
| orchestrator | `docs/V041-CONTRACT.md`, `tests/test_contract_v041.py`, `tests/test_gate.py` (QA pass), docs + version at the end | contract only |
| data | `src/helm/note.py`, `src/helm/textutil.py` (sanitizer only) | `tests/test_note_guards.py`, `tests/test_unicode_roundtrip.py` |
| core/cli | `src/helm/notebuf.py`, `src/helm/__main__.py` | `tests/test_cli_v04.py` |
| app | `src/helm/noteapp.py` | `tests/test_autosave.py`, `tests/test_keys.py`, `tests/test_paste.py` |
| frame | `src/helm/noteui.py`, `src/helm/theme.py`, `src/helm/noterail.py` | `tests/test_noteui.py`, `tests/test_noterail.py` |
| qa | no product file | `tests/test_gate.py`, `scripts/` probes |

Existing tests survive. Where a design change deliberately changes copy or a
layout row, the assertion is updated to the new contract in the same commit; it
is never deleted, skipped, or loosened.

## 1. Data safety — `src/helm/note.py`

```python
class NoteChangedOnDisk(OSError):
    """The file changed since load/last save; the save must not clobber it."""

@dataclass
class Note:
    path: Path
    _lines: list[str]
    load_error: str | None = None       # human reason, None when the load was honest
    stamp: tuple[int, int] | None = None  # (st_mtime_ns, st_size) at load/last save
```

- `Note.load(path)`:
  - a missing file is a new note: `load_error is None`, `lines() == []`, stamp
    `None`;
  - any other `OSError`, a directory, an unreadable file, or a broken symlink
    sets `load_error` (one line, no traceback) and leaves the in-memory note
    empty rather than inventing content;
  - decode is UTF-8 with `errors="replace"`;
  - normalise `\r\n` / `\r` to `\n`, then split on `"\n"` **only**. Never
    `splitlines()`: U+2028/U+2029 are text inside a line, not line breaks;
  - every line is sanitised with `textutil.sanitize_text`;
  - `stamp` is `(st_mtime_ns, st_size)` of the file as read.
- `Note.save(lines)`:
  - refuses while `load_error` is set (raises `OSError`); an unreadable note is
    never replaced;
  - stats the path first. If the current `(st_mtime_ns, st_size)` differs from
    `stamp`, raises `NoteChangedOnDisk` **before writing**. A missing-at-load
    note that now exists is a change too;
  - sanitises every line, keeps the atomic tmp + `os.replace` + `fsync` path,
    and records the new stamp on success.
- `add_line` uses the same `Note.load`/`Note.save`; any `OSError` is one CLI
  line, exit 2, never a traceback.

### Sanitiser — `src/helm/textutil.py`

```python
def sanitize_text(text: str, *, keep_newlines: bool = True) -> str:
    """Drop C0/C1 controls, expand tabs to two spaces, keep joiners."""
```

Removed: `\x00-\x08`, `\x0b-\x1f`, `\x7f-\x9f`. Kept: `\n` when
`keep_newlines`, U+200B/U+200C/U+200D/U+200E, U+2028/U+2029, combining marks,
emoji ZWJ sequences. A tab becomes two spaces (the `tab` key's two spaces).
Applied on load, on save, on `Buffer.insert`/`replace_line`, and before the
renderer builds a span. No ESC byte can reach a frame or the pty stream.

## 2. The buffer — `src/helm/notebuf.py`

```python
def replace_line(self, index: int, text: str, caret: int | None = None) -> None:
    """Replace one whole line atomically, keeping the caret column.

    One undo snapshot, no select-all dance. An unchanged line is a no-op.
    The caret is clamped to the new text; ``None`` keeps the current column.
    """
```

`Buffer.insert` sanitises its input (controls stripped, tabs expanded) and
keeps newlines, joiners and U+2028. `ctrl-d`, `ctrl-r`, `ctrl-g`/`alt-r` use
`replace_line`, never select-all + insert.

## 3. Render cache — `src/helm/noteui.py`

```python
@dataclass(frozen=True)
class RenderCache:
    rows_before: tuple[int, ...]   # length len(lines) + 1; visual rows before line i
    capture: int | None            # blank line under today's marker
    stale: Mapping[int, int]       # line -> age in days
    markers: tuple[date | None, ...]  # governing day marker per line

    @classmethod
    def build(cls, lines: Sequence[str], now: datetime) -> RenderCache: ...

def render_frame(..., cache: RenderCache | None = None,
                 read_only: bool = False) -> Frame: ...
```

- With a cache, caret row is `rows_before[cursor.line] + in_line`, the scroll
  anchor is a binary search in `rows_before`, capture/stale/marker are O(1)
  lookups. `render_frame` never scans the whole note on a keystroke.
- Without a cache (preview, CLI, first paint, tests) the current lazy scan is
  the fallback and must stay correct.
- `rows_before` is a prefix: an edit at line `L` does not invalidate
  `rows_before[L]`, which is exactly what typing needs. Whole-buffer moves,
  reload and undo rebuild it in the rail worker.
- `RenderCache.build` is the worker-side O(n) pass; the app calls it beside
  `build_rail`, never on the UI thread.
- `read_only=True`: the body is the error (message plus `~`-shortened path), no
  ghost, no caret, no rail/strip. The header, sticky marker and footer remain.

`Frame.caret` is the terminal caret cell only. The note line's cursor marker is
the accent `▌` gutter on the caret's **visual row**, not every wrapped row. The
reverse-video cell is gone.

## 4. The app — `src/helm/noteapp.py`

Public state the contract tests read:

```python
self.read_only: bool          # set from Note.load_error, cleared only by a successful ctrl-l
self.error: str | None        # "note unavailable · ctrl-l retry\n~/helm.md" while read-only
self.render_cache: RenderCache | None
AUTOSAVE_SECONDS = 0.4
AUTOSAVE_MAX = 1.0
```

- `_open_note`: `load_error` -> `read_only=True`, `error` as above, no capture
  insertion, no ghost. Missing file -> read-only `False`, normal new note.
- `on_key` while read-only: only `ctrl-l`, `ctrl-q`, `ctrl-c`, `F1`, resize are
  accepted; everything else is swallowed. `_save`/`_flush`/`on_unmount` return
  early while read-only.
- `ctrl-l`: a failed reload keeps `read_only` and the error; a successful reload
  clears both **after** the new lines are in the buffer. A clean buffer reload
  never shows a transient empty/`None` error.
- Autosave: idle save at 0.4 s, plus an every-0.5 s tick that flushes when
  `now - dirty_since >= AUTOSAVE_MAX`. `SIGTERM`/`SIGHUP`/`SIGINT` handlers save
  synchronously (off the debounce) and restore the terminal before exit.
- Paste: `on_paste` inserts `event.text` through the buffer and saves like
  typing. Fifty lines keep their order and land on disk.
- Alt chords are dispatched **before** the printable branch. `alt+r` /
  `ctrl+shift+r` / `ctrl+g` archive; `alt+z` / `ctrl+shift+z` / `ctrl+y` redo.
  An unhandled `alt+letter` is swallowed, never typed.
- Below 60x18 only `ctrl-q`/`ctrl-c`/resize do anything; printable keys are
  swallowed and never reach the buffer.
- Search floor: a query shorter than 3 characters leaves `hits == []`, leaves
  the caret alone, shows no counter and does not say `no match`.

## 5. The frame — `src/helm/noteui.py`, `src/helm/theme.py`, `src/helm/noterail.py`

- Accent budget: the cursor gutter and today's timed rail row. Footer keys are
  `strong` (bold body), not accent. Rail titles are `quiet` (muted).
- `Palette.done` is muted + dim (>= 4.5:1); `Palette.stale` is muted. The ghost
  is `quiet`, not `whisper`; `faint` is for rules, the divider, brackets, tags.
- 120: two-cell gutter before the divider; no body cell touches `│`.
- 80: the six-key footer never overhangs the rule; tighten the separator to one
  cell when it must.
- 60/80/120: one rule above the footer at every size; the 60 strip reclaims the
  spacer row, so all three heights stay exact.
- `NEXT` strip: `when` at `PAD + 2`, title at `PAD + 2 + WHEN_COLUMN + 2`, the
  `NEXT` label right-aligned on the first strip row. An empty strip has no
  label; its message starts at `PAD + 2`.
- Keys card: fixed key column, labels start at the same cell, one column below
  80, every key listed (`shift-arrow`, `ctrl-a`, `home/end`, `pgup/pgdn`,
  `ctrl-l`, `alt-z`, archive/redo chords), last row `any key closes`, rail still
  visible beside the card at 120.
- Search narrows the rail to `hits`; no hits -> the rail paints nothing.
- `when` words: all-day today = `all day`; stale = `9d`; overdue = `3d late`.
  `·` remains only as the separator before a tag or an age in the note body.
- Sticky marker drops the duplicated date when the note's first visible row is
  that marker; the hint stays.
- Copy: ghost `type — it goes on top`; error `note unavailable · ctrl-l retry`
  with the `~`-shortened path on the next body row; keys card labels from
  `05-design-changes.md`.

## 6. CLI — `src/helm/__main__.py`

- `helm add` on a directory or any unwritable path: exit 2, exactly one stderr
  line, no traceback, no partial file.
- `VERSION = "0.4.1"` and `pyproject.toml` version `0.4.1` (orchestrator commit).
- The three previews, `--dump-note`, and `--version` stay exact.

## 7. The repro gate (`tests/test_contract_v041.py`)

Each test names one defect from the review. It may not be deleted or weakened.

1. `chmod 000` note + any key: bytes unchanged, only `ctrl-l`/`ctrl-q` respond.
2. Save over a file changed on disk raises `NoteChangedOnDisk`, file survives.
3. `Buffer.replace_line` is one undo step and restores byte-for-byte.
4. ESC[2J, ESC[?1049l, tab and BEL never reach a frame; width exact.
5. ZWJ family, Persian ZWNJ, U+2028 and a combining sequence round-trip.
6. `alt+r`/`alt+z` and `ctrl+g`/`ctrl+y` act without inserting `r`/`z`/`g`/`y`.
7. Below-minimum notice says `ctrl-q` and swallows `q`, `x`, `enter`.
8. Search under 3 chars is silent; 3 chars hits.
9. A 50-line paste keeps order, line count and the file.
10. Continuous typing still saves inside `AUTOSAVE_MAX`.
11. `helm add` on a directory: exit 2, one line, no traceback.
12. Search narrows the wide rail to the hit.
13. 50k note: p95 keystroke < 16.7 ms at the last line and at line 1, with the
    render cache.
