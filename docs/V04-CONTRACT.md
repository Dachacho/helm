# v0.4 contract — interfaces, ownership, gates

**Authority:** `docs/DESIGN-BRIEF.md` wins over everything here. This file only
freezes the module boundary so seven streams can land without touching the same
file. If an interface must change, change this file first and tell the
orchestrator; do not fork a second shape.

**Branch:** `v04/build`. Each stream gets a git worktree forked from it and a
branch `v04/<stream>`. Never push, never rewrite history, never run
`git checkout/reset/stash` in the shared tree, never add a dependency.

**One rule for every stream:** the note is the only source of truth. The rail is
a pure projection. No timer, receipt, weather, palette, counts, badges, modes, or
second store. Printable keys type. Actions are `ctrl`/`alt` chords.

## Files and ownership

| Stream | Owns (only these files) | Must not touch |
|---|---|---|
| note-core | `src/helm/note.py`, `tests/test_note.py` | any other source or test |
| buffer | `src/helm/notebuf.py`, `tests/test_notebuf.py` | any other source or test |
| rail | `src/helm/noterail.py`, `tests/test_noterail.py` | any other source or test |
| render | `src/helm/noteui.py`, `tests/test_noteui.py` | any other source or test |
| cli | `src/helm/__main__.py`, `src/helm/config.py`, `src/helm/theme.py`, `src/helm/theme.tcss`, `scripts/bench_note.py`, `tests/test_cli_v04.py` | `tests/test_cli.py` is replaced by qa |
| app | `src/helm/noteapp.py`, `tests/test_noteapp.py` | every other file |
| qa | `scripts/tty_check.py`, `docs/SPEC.md`, `docs/ROADMAP.md`, `README.md`, `pyproject.toml`, deletions of v0.3 modules/tests, `tests/test_gate.py` | new module internals |

`src/helm/editor/parse.py` survives unchanged. `src/helm/textutil.py` survives.
`editor/model.py` survives until qa and then keeps only `Parsed` if needed.

## Shared model

### `note.py`

```python
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

MARKER_PREFIX = "## "
ARCHIVE_MARKER = "## archive"

@dataclass(frozen=True)
class LineInfo:
    kind: str            # "blank" | "marker" | "task" | "task-done" | "reminder" | "prose"
    text: str            # raw line, unchanged
    title: str           # parser title, checkbox/@done stripped
    due: datetime | None # effective due (recurrence advanced past @done)
    all_day: bool
    repeat: str | None
    tags: tuple[str, ...]
    minutes: int | None
    done: date | None    # the @done stamp
    marker: date | None  # day marker for a marker line
    has_box: bool
    checked: bool

def parse_marker(text: str, today: date) -> date | None
def today_marker(now: datetime) -> str
def parse_done(text: str) -> date | None
def parse_line(text: str, now: datetime, *, marker: date | None = None) -> LineInfo
def ensure_capture(lines: Sequence[str], now: datetime) -> tuple[list[str], int]
def capture_index(lines: Sequence[str], now: datetime) -> int
def marker_above(lines: Sequence[str], index: int) -> tuple[int, date] | None
def stale_age(lines: Sequence[str], index: int, now: datetime) -> int | None
def complete_text(text: str, now: datetime) -> str
def rescue_text(text: str, now: datetime) -> str
def archive_lines(lines: Sequence[str], index: int) -> tuple[list[str], int]
def unarchive_lines(lines: Sequence[str], index: int, now: datetime) -> tuple[list[str], int]
def search_lines(lines: Sequence[str], query: str) -> list[int]

@dataclass
class Note:
    path: Path
    @classmethod
    def load(cls, path: Path) -> "Note"
    def lines(self) -> list[str]
    def save(self, lines: Sequence[str]) -> None  # tmp + os.replace, UTF-8, LF
```

`ensure_capture` inserts `## thu 03 dec` at the top when today's marker is
absent, reuses an existing empty line directly under the marker, otherwise
inserts one, and returns its index. `stale_age` is non-None only for an undated,
open, non-marker line whose day marker is more than 7 days old. `complete_text`
promotes prose to `- [ ] `, toggles `[x]`, and for a repeating line writes
`@done YYYY-MM-DD` while keeping `[ ]` (a second press removes today's stamp).
`archive_lines` moves the line to just under `## archive` at the bottom (creating
it if needed) and returns its new index.

### `notebuf.py`

```python
@dataclass(frozen=True, order=True)
class Pos:
    line: int
    col: int   # code-point index in the line

@dataclass
class Buffer:
    lines: list[str]
    cursor: Pos
    anchor: Pos | None = None

    @classmethod
    def from_lines(cls, lines: Sequence[str], cursor: Pos | None = None) -> "Buffer"
    def text(self) -> str
    def insert(self, text: str) -> None            # replaces selection
    def newline(self) -> None
    def backspace(self) -> None
    def delete(self) -> None
    def left(self) -> None
    def right(self) -> None
    def up(self, width: int, extend: bool = False) -> None
    def down(self, width: int, extend: bool = False) -> None
    def home(self, extend: bool = False) -> None
    def end(self, extend: bool = False) -> None
    def note_home(self, extend: bool = False) -> None
    def note_end(self, extend: bool = False) -> None
    def page(self, delta: int, width: int, viewport: int, extend: bool = False) -> None
    def goto(self, pos: Pos, extend: bool = False) -> None
    def select_all(self) -> None
    def select_line(self) -> None
    def clear_selection(self) -> None
    def selection(self) -> tuple[Pos, Pos] | None  # ordered
    def selected_text(self) -> str
    def undo(self) -> None
    def redo(self) -> None

def wrap_line(text: str, width: int) -> list[tuple[int, int]]  # code-point spans
def visual_rows(lines: Sequence[str], width: int) -> list[tuple[int, int, int]]
def pos_to_visual(lines: Sequence[str], width: int, pos: Pos) -> tuple[int, int]
def visual_to_pos(lines: Sequence[str], width: int, row: int, col: int) -> Pos
def scroll_for(cursor_row: int, scroll: int, height: int) -> int
```

Every mutating method snapshots for undo before changing text. `undo`/`redo`
restore lines, cursor and anchor. `up`/`down` move one visual (wrapped) row and
keep the display column when possible. `page` moves `viewport - 3` rows.
`scroll_for` clamps `scroll` so `cursor_row` is visible with minimal movement.

### `noterail.py`

```python
@dataclass(frozen=True)
class RailRow:
    section: str      # overdue | today | next | later | stale
    line: int
    title: str
    when: str         # "14:00" | "fri 10:00" | "12 dec" | "jan" | "· 9d"
    due: datetime | None
    all_day: bool
    age_days: int
    overdue: bool
    repeating: bool

@dataclass(frozen=True)
class RailSection:
    label: str        # OVERDUE | TODAY | NEXT | LATER | STALE
    rows: tuple[RailRow, ...]

@dataclass(frozen=True)
class Rail:
    sections: tuple[RailSection, ...]

    @property
    def rows(self) -> tuple[RailRow, ...]
    def by_line(self, line: int) -> RailRow | None
    def next_after(self, line: int) -> RailRow | None
    def is_empty(self) -> bool

def build_rail(lines: Sequence[str], now: datetime) -> Rail
def empty_message(lines: Sequence[str]) -> str
```

Order: overdue (oldest first) → today (timed before all-day) → next (next 14
days) → later → stale (undated open lines under a marker >7 days old, oldest
first). Checked non-repeating tasks never appear. A repeating line whose
`@done` is today or later appears at its next occurrence, never as done. Archive
section lines never appear. A timed `today` row's `when` is `HH:MM`; next/later
rows use `fri 10:00`, `12 dec`, or `jan`; stale rows use `· Nd`.

### `noteui.py`

```python
@dataclass
class Frame:
    lines: list[Text]                 # exactly height lines, each exactly width cells
    scroll: int
    caret: tuple[int, int] | None     # screen (row, col) when show_caret

def render_frame(
    lines: Sequence[str],
    cursor: Pos,
    anchor: Pos | None,
    rail: Rail,
    now: datetime,
    width: int,
    height: int,
    *,
    scroll: int = 0,
    show_caret: bool = False,
    query: str = "",
    hits: Sequence[int] = (),
    hit_index: int = -1,
    card: bool = False,
    error: str | None = None,
    demo: bool = False,
) -> Frame
```

`render_frame` never raises for width >= 60 and height >= 18, returns exactly
`height` lines, and no line exceeds `width` cells. Below 60×18 it returns the
resize notice padded to the real size. Plain preview is `"\n".join(line.plain
for line in frame.lines)`.

Layout: 2-column outer padding; header + faint rule; sticky marker row with
`ctrl-t today`; note rows in a cursor gutter (`▌ ` current, `  ` otherwise);
right rail panel at width >= 108 (36 columns + one faint `│`), otherwise a
`NEXT` strip above the footer; footer keys in accent. At 60 the footer wraps to
two lines, at 80 one line, at 120 one line with `ctrl-t today` and `ctrl-z undo`.
The keys card replaces the body. Search band sits under the header.

## CLI contract

`helm` opens the app on `~/helm.md` (override with `HELM_NOTE` for tests).
`helm add "line"` writes the same line the TUI writes, at today's capture line.
`helm --demo --preview 60x18|80x24|120x40` prints exactly 18/24/40 plain lines,
no line over the width, exit 0. `helm --dump-note` prints JSON with `path` and
`lines` (each line's raw text + parsed fields), `json.loads`-able. `--no-color`
is accepted and ignored by the plain preview. No v0.3 subcommand survives.

## App contract

`NoteApp(path: Path, demo: bool = False)` is a Textual `App`. On mount: load the
note, `ensure_capture`, put the cursor on the capture line, paint the note, build
the rail in a worker, patch it in. Autosave 400 ms after an edit and on quit; save
on `ctrl-s`; `ctrl-q` quits. All keys from the brief are bound. Terminal restored
on every exit path.

## Gates (run after every merge)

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

Every stream returns: files changed, commands run, exit codes, and the failing
test names if any. A merged stream leaves HEAD green. Tests are never weakened;
v0.3 tests for cut features are deleted with the feature in the qa stream.
