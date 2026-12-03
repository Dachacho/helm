# 03 · Chaos Gremlin — hostile-input review of helm v0.4

**Build:** `a9ddb03 chore(v04): retire v0.3 and verify the gate` on `main`.
**Environment:** macOS (Darwin 25), Python 3.13, `textual 8.2.8`, `rich 15.0.0`.
**Rule kept:** every run used `HELM_NOTE` in `$TMPDIR`; `~/helm.md` (90 B, mtime
15:09, before this review) was never read or written. No product code, tests or
scripts were edited. This file is the only addition (`git status` at the end).

Baseline before breaking anything:

```text
$ PYTHONPATH=src .venv/bin/python -m pytest -q
357 passed in 21.37s
$ .venv/bin/ruff check src tests scripts
All checks passed!
```

---

## Scores

| Dimension | Score | Why |
|---|---:|---|
| **Robustness** | **6/10** | Ten bad files, a 300-note hostile-alphabet fuzz and nine resize sizes produce zero tracebacks in `--preview`/`--dump-note`/the TUI. Then a 50k note freezes for 3.9 s per keystroke at the bottom, a tab overflows the frame, raw ESC in a line wipes the screen, and `helm add` on a directory throws. |
| **Unicode** | **5/10** | Frames are exactly `width` cells in Rich's accounting; CJK, flags and combining marks wrap, pad and place the caret correctly; on-disk non-ASCII survives an edit byte for byte. But the renderer's wrap shortcut hides the tail of wide lines, and ZWJ/ZWNJ/ZWSP/LRM are silently deleted from anything you type. |
| **Honesty of error states** | **4/10** | Every designed empty/error state exists and is well written. Then: "press q" does not quit, the unreadable-note warning is destroyed by the first keystroke *and* by `ctrl-l`, the conflict banner self-erases after 400 ms, save errors leak raw errno strings, and `--preview` hides every error behind a clean new note. |

---

## Defects

### Blockers

#### B1 — A 50k note takes 3.9 s to paint once the caret is below the first screen
`render_frame` walks the document from line 0 on every paint:
`_cursor_visual` sums `_wrap_count` for every line above the caret and
`_anchor` scans again for the scroll row. `scripts/bench_note.py` only ever
measures the caret on the capture line, so it reports 0.45 ms and the budget
"passes".

Repro (the bench fixture, same file):

```text
$ PYTHONPATH=src .venv/bin/python scripts/bench_note.py --lines 50000
{ "open_ms": 21.7, "rail_ms": 312.2, "compose_p50_ms": 0.418,
  "compose_p95_ms": 0.453, "rss_mb": 44.2 }    # abridged; PASS, caret at line 1

# the same fixture, caret moved, one render_frame at 60x18:
cursor_line=     1  compose_p50=   0.40 ms
cursor_line=  5000  compose_p50= 392.98 ms
cursor_line= 25000  compose_p50=1973.48 ms
cursor_line= 49999  compose_p50=3920.78 ms  p95=3980.10 ms
```

End to end in a real pty, `python -m helm`, 60×18, on that 50k note:

```text
ctrl-end          first byte after 3910 ms   (total 4066 ms)
one keystroke     first byte after 3876 ms
one arrow-up      first byte after 7957 ms
```

Profiler, one frame with the caret at the end: `_wrap_count` 99,996 calls →
`wrap_line` 88,001 → 7,194,077 `_cluster_end` calls, 18.1 s under cProfile.

**Expected:** a frame in < 3 ms p95 anywhere in the note (< 16.7 ms typing
echo). **Cause:** `noteui._cursor_visual` / `_anchor` (noteui.py:282–301) are
O(cursor line); the wrap counts should be cached or the anchor derived from the
previous frame. **This is the regression the bench cannot see:** the product's
own 50k fixture is unusable below the first screen.

#### B2 — Note content is written to the terminal unescaped; `ESC[2J` in a line wipes the app
A note is a file the user edits and `helm add` accepts arbitrary bytes. The
renderer puts the line's characters into `Text` and the app writes them to the
tty, so control sequences in the note are executed by the terminal.

```console
$ HELM_NOTE=$PWD/ansi.md PYTHONPATH=src .venv/bin/python -m helm --preview 60x18
5 '    - [ ] red \x1b[31mzone\x1b[0m end                               '
6 '    - [ ] \x1b[2Jcleared?                                       '
```

Real pty, 60×18, same note — screen captured after the first paint:

```text
 0 ''  1 ''  2 ''  3 ''  4 ''  5 ''   ← header, rule, marker, capture: wiped
 6 '          cleared?'
 7 '    - [ ] after'
14 '  NEXT  nothing dated · the note is the list'
```

`helm add "$(printf 'x\033[2J')"` writes the escape into the file, so the CLI
is a second door. `ESC[?1049l` in a line leaves the alternate screen while the
app keeps running; `ESC[31m` tints everything painted after it; OSC 52/8 are
equally reachable (clipboard, hyperlinks, title). **Expected:** control
characters in the note are shown as `·`/`^[`/U+FFFD (as the paste path already
does for `^[`) and never forwarded to the tty. This is the sharpest form of
"content can corrupt the screen the app owns".

#### B3 — A tab in a line overflows the frame and the footer falls off the screen
`cell_len` charges a tab one cell; a terminal expands it to the next 8-column
stop. The row is padded to the wrong width and the terminal wraps it.

```console
$ printf '## thu 03 dec\n\n- [ ] tab\tinside a title\n- [ ] next line\n' > tab.md
$ HELM_NOTE=$PWD/tab.md ... -m helm --preview 80x24
row 5: 83 terminal cells (Rich counts 80)  '    - [ ] tab\tinside a title …'
row 5 at 120 columns: 123 terminal cells (Rich counts 120)
# a second fixture with a tab-indented heading is 84 cells at 80 columns
```

Real pty, 80×24, same note: the body shifts down one row and the last footer
row is gone from the 24-row screen (verified in the capture: row 23 is the
rule, the key line never appears). **Expected:** tabs are rendered as spaces
(or `→`) with a cell width the padding agrees with — a note is a text file, and
hand-edited/code-pasted lines contain tabs.

#### B4 — Typing into an unreadable note destroys it, and the warning disappears
`Note.load` swallows the `PermissionError` into an empty note; `_unavailable`
prints the designed danger line; the first keystroke autosaves the empty buffer
over the file. `os.replace` needs only directory write permission, so the
original content is gone and `_save_worker` then clears `self.error`.

```console
$ printf '## thu 03 dec\n\n- [ ] private thing\n' > locked.md && chmod 000 locked.md
$ HELM_NOTE=$PWD/locked.md .venv/bin/python -m helm      # 80x24
  note unavailable · /…/locked.md · ctrl-l retry
  ▌ type a line — it sorts itself

# type "my new line", wait 1 s, ctrl-q:
$ chmod 644 locked.md && cat locked.md
## thu 03 dec
my new line
```

The danger line is gone from the screen before quit; the user is never told the
old content was unreadable and is now unrecoverable. Worse, the CLI does the
same without a prompt:

```console
$ HELM_NOTE=$PWD/locked.md .venv/bin/python -m helm add "sneaky add"
added · /…/locked.md          # exit 0; "- [ ] private thing" is gone
```

**Expected:** an unreadable note is read-only. Refuse to save (or save beside
it and say so) until the file can be read. Data loss is the one thing the only
writer must never do.

#### B5 — `helm add` on a note path that is a directory prints a traceback
```console
$ HELM_NOTE=$PWD/iamadir.md .venv/bin/python -m helm add "should not crash"
Traceback (most recent call last):
  …
  File "src/helm/__main__.py", line 228, in add_line
    note.save(lines)
  File "src/helm/note.py", line 617, in save
    os.replace(tmp, self.path)
IsADirectoryError: [Errno 21] Is a directory: '…/.iamadir.md.….tmp' -> '…/iamadir.md'
exit=1
```

The TUI handles the same path with the designed danger line, so the model
exists; `add_line` just does not use it. The temp file is cleaned up (checked).
**Expected:** `helm: could not write … · Is a directory` and exit 2, or the same
"note unavailable" copy the screen uses.

#### B6 — Typing silently deletes U+200D, U+200C, U+200B and U+200E
`noteapp.on_key` inserts only when `event.is_printable`; those characters are
category Cf, so `str.isprintable()` is False and they never reach the buffer.
The display and the on-disk content are fine — only the thing you typed is
changed.

Typed into the capture line in a pty, then saved:

| typed | saved |
|---|---|
| `A<U+200D>B` | `AB` |
| `C<U+200C>D` | `CD` |
| `E<U+200B>f` | `Ef` |
| `G<U+FE0F>h` | `G<U+FE0F>h` (kept) |
| `I<U+200E>J<U+00A0>K` | `IJ<U+00A0>K` (NBSP kept, LRM gone) |

Concrete damage: an emoji picked from the macOS picker is one ZWJ cluster
(`👨‍👩‍👧‍👦`, 7 code points) but the file receives four separate people
(`f09f91a8 f09f91a9 f09f91a7 f09f91a6`, no `e2808d`); Persian
`می<U+200C>خواهم` becomes `میخواهم` with the ZWNJ gone; an Indic conjunct using
a joiner is altered. The caret also lands 6 cells too far
(`東京👨‍👩‍👧‍👦` → caret at cell 16 instead of 10) because the buffer no longer
matches the cluster.

**Expected:** every code point that arrives is stored; the renderer decides how
to show a zero-width character. **Note:** `Note.load` → `save` keeps existing
non-ASCII byte for byte (verified with the family/flag/combining/Arabic/Japanese
fixture), so this is input-only, but it is still silent data loss.

### Major

#### M1 — Bracketed paste does nothing (Cmd+V is a no-op)
The app turns on bracketed paste (`\x1b[?2004h` is in the startup stream) and
has no paste handler, so what every modern terminal sends is discarded.

```text
payload                                   result
"dentist fri 14:00 #health"               nothing inserted
"first line\nsecond line\nthird"          nothing inserted
"👨‍👩‍👧‍👦"                                  nothing inserted
"a\tb" / "one\r\ntwo"                      nothing inserted
7 / 8 paste payloads: file unchanged, no message
(the eighth contained ESC, which ended the paste — see below)
```

Keys sent *without* the `200~` markers insert normally, so only real terminal
paste is affected — which is the normal path on macOS. Borderline blocker: it
is the only way a job URL gets into the note, and it fails silently. (A pasted
line containing `ESC[31m` does partly insert, as literal `^[31m`, because the
escape terminates the paste — that is the one case that reaches the buffer, and
it writes caret notation into the note.)

#### M2 — Wide-character lines are not wrapped once they stop fitting; End+type edits invisible text
`_wrap_rows`/`_wrap_count` test `len(text) <= width` (code points) before paying
for `wrap_line` (cells). A line of 40 CJK characters is 80 cells but 40 code
points, so at 60×18 it is drawn as one 27-character row and truncated without
an ellipsis; the buffer's own model has two rows and `End` stops at the wrap
boundary, col 27.

```text
60x18, one line "東"*40 (80 cells), caret at the end:
drawn rows containing the line: 1  → '  ▌ 東東…東'  (27 chars, 54 cells)
buffer wrap_line rows: 2  ((0,27),(27,40))
press ↓ then End then Z  →  saved line = 東×27 + "Z" + 東×13
```

The Z lands in the middle of the line the user sees ending at the right margin.
CJK users hit this on any line longer than ~27 characters at 60 columns;
emoji-only lines behave the same. **Expected:** wrap on `cell_len`, exactly as
`Buffer` already does.

#### M3 — U+2028 / U+2029 / U+0085 (and `\v \f \r`) split a line in two on the first save
`Note.load` uses `str.splitlines()` (which breaks on Unicode line boundaries)
and `Note.save` joins with `\n`. The file is silently rewritten with extra
lines — and because day markers give lines their age, one line can become two
in different sections.

```text
before: 2323207…0a0a 6f6e65 e280a8 74776f 0a …
lines:   ["'## thu 03 dec'", "''", "'one'", "'two'", "'three'", "'four'", "'five'"]
after : 2323207…0a0a 6f6e65 0a 74776f 0a 7468726565 0a …
changed: True
```

Trigger: any edit (400 ms autosave) or `helm add`. Text pasted from a browser or
a PDF (form feed) can contain these. **Expected:** `split("\n")` on load with
`\r` stripped, and any remaining U+2028 shown as a visible glyph.

#### M4 — Two windows silently eat each other's lines, and the survivor's screen lies
Both instances save whole-file snapshots taken from their own buffer; nothing
compares mtimes or inodes (only `ctrl-l` reloads, and only when the buffer is
clean).

```text
A: opens, types "line from A", autosaves   → file has A
B: opens, types "line from B", autosaves   → file has B, A is gone
A: still displays "▌ line from A" forever, no warning
final file: "## thu 03 dec\nline from B\n- [ ] shared start\n"
reproduced 2/2
```

**Expected:** the terminal app a user will open twice (two tabs, tmux, a
split) either detects the change before overwriting (`stat` mtime/size and a
one-line notice, the same `FILE_CHANGED` banner already exists) or does not
pretend to be a live view of a file another process has written.

#### M5 — `ctrl-l` on a clean, unreadable note erases the "note unavailable" warning
`_reload_worker` sets `self.error = None` unconditionally before loading, and
`Note.load` returns `[]` for a directory or an unreadable file.

```text
directory note, clean buffer
before ctrl-l: 'note unavailable · /…/iamadir.md · ctrl-l retry'
after  ctrl-l: 'thu 03 dec · ctrl-t today'   (a pristine new note, no error)
```

The path is still a directory; nothing re-checks. **Expected:** the reload path
runs the same `_unavailable` check that mount runs, so the warning survives a
failed reload.

#### M6 — A read-only (0444) note is overwritten without a word
`os.replace` replaces a 0444 file whenever the directory is writable, and the
app never checks for it.

```console
$ chmod 444 ro.md
$ HELM_NOTE=$PWD/ro.md .venv/bin/python -m helm add "added anyway"
added · /…/ro.md            # "- [ ] keep me" still there, "added anyway" inserted
$ chmod 444 note.md         # in the TUI: type "x", wait 400 ms → file replaced, no banner
```

**Expected:** at minimum the same honesty the read-only *directory* case gets
(`could not save · Permission denied`); the user's only lock on a single-file
product should not be ignored silently.

#### M7 — SIGTERM, SIGQUIT and SIGHUP leave the terminal inside the alt screen
Measured the way `scripts/tty_check.py` does it (drain before reaping):

| exit | status | alt-screen off | cursor shown | paste/mouse off | typed line saved |
|---|---|---:|---:|---:|---:|
| `ctrl-q` | 0 | yes | yes | yes | yes |
| SIGINT | 0 | yes | yes | yes | yes |
| SIGTERM | signal 15 | **no** | **no** | **no** | no (autosave only) |
| SIGQUIT | signal 3 | **no** | **no** | **no** | no |
| SIGHUP | signal 1 | **no** | **no** | **no** | **no** |

Closing a terminal window sends SIGHUP, so the shell prompt lands in the alt
screen with the cursor hidden — and whatever is inside the 400 ms autosave
window is gone (verified: the line typed just before SIGHUP is not in the file).
The raw tail ends at the last frame paint (`…quit\x1b[5;20H`) with no shutdown
sequence. `ctrl-q` and SIGINT are clean, so the restore path works; the app just
does not install handlers for the other three. **Expected:** flush, restore,
exit 0/1 on TERM/HUP (a `signal.signal` in `NoteApp.run` or a Textual handler).

#### M8 — A UTF-8 BOM makes the first day marker a phantom reminder and duplicates it
`decode("utf-8")` keeps U+FEFF, so the marker no longer starts with `##`.
`parse_line` sees "thu" and calls the line a *reminder due today*; `ensure_capture`
does not recognise it and inserts a second marker above it.

```text
120x40, note starts with EF BB BF "## thu 03 dec":
  ## thu 03 dec                      │  TODAY
▌ type a line — it sorts itself     │  ·           ## thu
  ## thu 03 dec                      │  NEXT
                                     │  fri 14:00   dentist
```

The BOM is invisible, so the note looks like it has two identical marker lines
and the rail has a row pointing at a heading. **Expected:** `decode("utf-8-sig")`
(or strip a leading U+FEFF) on load.

### Minor

- **m1 — "press q" does not quit.** `_resize_notice` says `resize the window or
  press q`; below 60×18 `q` is typed into the note (invisibly, because the
  notice covers it) and saved. Verified at 50×15: process still alive, file
  gained a line `q`. The only quit key is `ctrl-q`. Either bind `q` in the
  notice state or change the copy.
- **m2 — Rail empty state has no gutter.** At 120 columns the message butts
  against the divider: `│nothing dated · the note is the list`, while every
  section row is `│  TODAY` / `│  ·  14:00`. Add the same two spaces.
- **m3 — The conflict banner is false and self-erasing.** `ctrl-l` while dirty
  shows `file changed · ctrl-l reload` — but nothing changed on disk; the
  honest copy is "unsaved changes · reload refused". The next autosave clears
  `self.error`, so the banner is gone in ~400 ms (verified: present at +0.15 s,
  absent at +0.65 s) and the external change is then overwritten. Also, this
  message replaces the *real* error: on a directory note, typing then `ctrl-l`
  shows "file changed" instead of "could not save · Is a directory".
- **m4 — The error line truncates the actionable half.** At 80 columns:
  `note unavailable · /private/var/folders/t5/9zkq2mgj63v7x1hncr3yfxm80000gn/T…`
  — the path eats the row and `ctrl-l retry` is never visible. Put the hint
  before the path, or wrap the message onto a second row.
- **m5 — Save failures leak raw errno text.** Typing on a directory note shows
  `could not save · [Errno 21] Is a directory: '/private/var/…` — honest but
  not designed, and truncated mid-path. Use the danger line's vocabulary.
- **m6 — A FIFO note path blocks forever.** `mkfifo helm.md`, then
  `--preview`/`--dump-note` both hang (killed at 15 s, no output). `Note.load`
  reads without a size or regular-file check. A `stat` before `read_bytes`
  would let `_unavailable` answer.
- **m7 — `--preview` is the one place errors are invisible.** A directory, a
  chmod-000 file and a missing file all print the same clean new note (ghost
  line, `nothing dated · the note is the list`). The spec calls the preview "a
  real frame"; screenshots and tests will show a fresh note where the app shows
  `note unavailable`. Either print the danger line in the preview or refuse.

### Nits

- **n1 — Rows can be one cell short.** `noteui._pad_text` measures once and
  appends the spaces; a trailing U+200D absorbs the first space, so the row
  ends up at 59/79/119 cells. Found by the fuzz in 4/900 frames (rail titles
  ending in a ZWJ). `textutil.pad_right` already loops until the measured width
  is right — reuse it.
- **n2 — 1×1 preview is a single `…`.** Padded correctly, useless copy. Fine.
- **n3 — An invalid byte becomes U+FFFD and is written back.** `\xff\xfe`
  loads as `caf�� latte` with no notice; the next save makes the replacement
  permanent. Acceptable for a text note, but `--dump-note` does not flag it.
- **n4 — `- [ ]` alone and `##` alone are first-class.** Neither crashes nor
  appears in the rail; `- [ ]` is completable. No action needed, just noting
  the hostile lines are absorbed rather than rejected.

---

## The seven tests, as run

### 1 · Huge note (50,000 lines)

Fixture: one `## day` marker per 50 lines, dated tasks, done tasks, prose, and
15,000 unicode-heavy lines (CJK, RTL, emoji) — 2.17 MB.

| Metric | Measured |
|---|---|
| `bench_note.py --lines 50000` | open 21.7 ms, rail 312.2 ms, compose p50 0.418 / p95 0.453 ms, RSS 44.2 MB |
| Same 50k note with unicode lines: rail build | 528.6 ms (worker, off the UI thread) |
| First frame in a pty, 60×18 / 120×40 | 0.239 s / 0.252 s |
| Rail visible, 60×18 / 120×40 | 0.24 s / 0.748 s |
| Typing at the top, 50 chars | p50 0.21–0.23 ms/key, worst key 24.6–58.0 ms |
| 20 rows of arrow scrolling | 116–156 ms wall including an 80 ms quiet window |
| **Compose with the caret at line 49,999** | **3.9 s p50 (ascii), 354 ms p50 (unicode)** |
| Frame rows / max cells | 18/60, 24/80, 40/120 exactly |

Scrolling near the top is smooth; the note is unusable near the bottom (B1).
`--dump-note` on 10,000 blank lines produced 140,005 lines of valid JSON in
0.1 s.

### 2 · Unicode

Caret placement (real pty, 60×18, capture line, measured from the CUP the app
emits; gutter+pad = 4 cells):

| Typed | Cells | Caret after | Correct? |
|---|---:|---:|---|
| `東京` | 4 | +4 | yes |
| `🇬🇪` | 2 | +2 | yes |
| `e` + U+0301 | 1 | +1 | yes |
| `مرحبا` | 5 | +5 | yes |
| `👨‍👩‍👧‍👦` | 2 | **+8** | no — the three ZWJs were dropped (B6) |
| `a` + U+200D + `b` | 1 | **+2** | no — same |

Alignment: every row of `--preview` at 60×18/80×24/120×40 is exactly the width
in cells (`cell_len`), the rail divider is at cell 81 on every row of the 120
frame, and CJK/flag/combining rows align with ASCII rows. On-disk unicode
(`👨‍👩‍👧‍👦`, `🇬🇪`, `e◌́`, `مرحبا`, `東京で会議`) is byte-identical after
typing a new line and saving. Wide lines longer than the column are the failure
(M2), and a trailing ZWJ can leave a row one cell short (n1).

### 3 · Bad files

| Fixture | `--preview` / `--dump-note` | TUI |
|---|---|---|
| CRLF line endings | 18 rows, loads and saves as LF | fine |
| No trailing newline | fine, save adds one | fine |
| UTF-8 BOM | loads; **first marker becomes a reminder** | duplicate marker + phantom TODAY row (M8) |
| Invalid byte `\xff\xfe` | loads as U+FFFD, no notice | fine, rewritten on save (n3) |
| 10,000 blank lines | 18 rows, dump 140,005 lines JSON | fine |
| Path is a directory | **clean new-note frame, no error** | danger line; typing → save error; **ctrl-l erases it** (M5, m7, B5 via `add`) |
| chmod 000 | clean new-note frame | danger line; **typing destroys the file** (B4) |
| Missing file | new note, ghost line, rail copy | new note (correct) |
| FIFO | **hangs** (killed at 15 s) | — (m6) |
| U+2028/U+2029/U+0085 in a line | the raw separator is passed into the frame (some terminals break the row there) | **split into extra lines on save** (M3) |

No traceback from `--preview` or `--dump-note` on any of them; the only crash in
the whole review is `helm add` on a directory (B5).

### 4 · Hostile lines

`- [ ]` (empty), `- [x]`, `##`, `###`, three duplicate `## thu 03 dec`,
`@done` on a non-repeating line, `@done 9999-99-99`, `<!-- -->`,
`- [ ] <!-- comment --> task`, an indented `## not a marker`, a tab-indented
heading, a NUL inside a title, U+2028 inside a line, a marker after
`## archive`, a line of 8,000 `x`, and a 500-space gap.

Frames at 60×18/80×24/120×40 are complete, exact-width, and the rail shows
`nothing dated · the note is the list` for the tasks without dates. The
8,000-character line wraps to 104 rows at 120 columns (149 at 60) and is
reachable only by scrolling (cost: see B1). Three duplicate markers are
accepted, the first wins, `helm add` writes under the first. No crash, no
overflow, except the tab (B3) and the raw ESC/NUL class (B2). A NUL is dropped
from the painted row.

### 5 · Resize

| Size | Rows | Min/max cells | Overflow |
|---|---:|---:|---:|
| 59×17 | 17 | 59 | none — `needs 60x18 · this is 59x17`, padded |
| 60×18 | 18 | 60 | none — full frame |
| 61×19 | 19 | 61 | none |
| 119×39 | 39 | 119 | none (strip, not panel) |
| 120×40 | 40 | 120 | none (panel) |
| 200×60 | 60 | 200 | none |
| 60×17 | 17 | 60 | none — height-only notice |
| 20×5 | 5 | 20 | none — copy truncated with `…` |
| 1×1 | 1 | 1 | none — a single `…` |

The notice is padded to the real size at every size, including the odd ones.
The copy lies about `q` (m1).

### 6 · External change

| Case | Result |
|---|---|
| clean + `ctrl-l` | reloads the shell's edit correctly |
| clean, no `ctrl-l`, quit | the shell's edit survives (nothing is written) |
| dirty + `ctrl-l` | refuses to reload, buffer intact; banner is false and clears in 400 ms (m3) |
| dirty + autosave | the buffer overwrites the external edit silently |
| two instances | last save wins; the other line is gone; the loser's screen still shows it (M4) |

`ctrl-l` is respected only when clean, as specified; there is no conflict
detection anywhere else, which is the hole M4 describes.

### 7 · Exit paths

| Signal | Terminal restored | Unsaved line | Status |
|---|---|---|---|
| `ctrl-q` | yes (`?1049l`, `?25h`, `?2004l`, mouse off) | saved | 0 |
| SIGINT (Ctrl-C) | yes | saved | 0 |
| SIGTERM | **no** | only if autosave already fired | 15 |
| SIGQUIT | **no** | no | 3 |
| SIGHUP (window close) | **no** | **no** | 1 |

Measured with a pty drain that runs until EOF *before* `waitpid` — reaping
first loses the shutdown bytes and makes every path look broken, which is a
trap worth knowing when reproducing.

---

## What held up (credit where due)

- 357 tests and ruff green; nothing in this review touched them.
- **300 random hostile notes (CJK, emoji, ZWJ, tabs, NUL, ESC) × 3 sizes = 900 frames, zero exceptions**, always
  `height` rows; only 4 rows were one cell short (n1, a trailing ZWJ).
- Resize handling is exact at nine sizes including 1×1 and 20×5; the notice is
  always padded to the real terminal.
- CJK, flags, combining marks and RTL text render, wrap, pad and place the caret
  correctly; existing non-ASCII content survives an edit byte for byte.
- Every designed empty state is written and reachable: new note, prose-only,
  nothing waiting, no search hits. The prose-only rail copy
  (`nothing dated · ctrl-d turns a line into a task`) is exactly right.
- `--demo` never touches the note (checksum unchanged), `--no-color` and
  `--version` behave, `helm list` exits 2 with
  `unknown command 'list' · helm has one: add`, and a non-TTY run prints the
  path plus the hint instead of hanging.
- CRLF, a missing trailing newline, 10k blank lines and an invalid byte are all
  absorbed without an exception; a missing file is a new note, correctly.
- The 10-second loop (type, enter, complete, undo, find, today) works on all
  three sizes — the repo's own `tty_check.py` passes 3/3, and I reproduced it.

---

## Method and limits

- Fixtures and drivers live under `$TMPDIR/helm-gremlin`: a fixture generator, a
  pty driver that reuses `scripts/tty_check.py`'s `Screen` emulator, and probe
  scripts. Nothing was added to the repo except this file.
- Frame "exact width" is checked with `rich.cells.cell_len` (Rich 15 is
  grapheme-cluster aware: family ZWJ = 2 cells, flag = 2). Overflow claims for
  tabs and ESC are recomputed with real terminal semantics (tab stops every 8
  columns, escape sequences consumed) and confirmed in a pty.
- Huge-note timings include process startup for the pty numbers; the render
  numbers are in-process `perf_counter` around `render_frame`.
- The "typing" in these tests is a byte burst into a pty, not a human; the ZWJ
  loss and the paste no-op were each reproduced more than once, and the
  chmod-000, tab, ESC, BOM, U+2028, two-writer and resize results were each
  reproduced at least twice. One earlier observation (a typed line apparently
  lost after `ctrl-l`) did **not** reproduce under a corrected absolute-path
  harness and is deliberately **not** reported.

```text
$ git status --short
?? docs/v04/review/          # the review folder: 01, 02, 03 (this file), 04
```
