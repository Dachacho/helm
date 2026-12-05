> **Status: v1, complete — archived.** Successor: a TypeScript rewrite
> (helm-ts). v0.3 was a dashboard; v0.5 cut it to one note. This repo is frozen
> as the reference implementation.

# helm

helm is a terminal note that sorts itself. One plain-text file, `~/helm.md`,
opens with the cursor already in it, on today's capture line, the last line of
today's block. It reads top-down: oldest day first, today's block last. Beside
it (at wide sizes) or under it (at small sizes) is a rail: a read-only view of
the same lines, ordered by date and age. Typing is capture. There is no second
place to write and no second place to look.

It exists because the plan is never the problem. A task manager with a note
attached sees only the 4% of your lines that are checkboxes; a note with a task
view sees all of it.

## Install

```bash
python3 -m venv .venv
.venv/bin/pip install -e .
.venv/bin/helm
```

Python 3.12+. The only dependency is `textual`, and this is helm 0.5.0;
`helm --version` says so. The note defaults to `~/helm.md`; set
`HELM_NOTE=/path/to/note.md`, or `[paths] note` in
`~/.config/helm/config.toml` (see `config.example.toml`), to point it elsewhere.

## Use it

Type. `enter` opens a new line below, so the note is written downward and
today's block stays last. `ctrl-d` completes a task or promotes the line under
the cursor into one. `ctrl-t` comes back to today from anywhere in the note.
Autosave is on, and a dirty note is flushed at least once a second even while you
keep typing; `ctrl-q` quits. On the first open of a v0.4 note, helm reorders it
once to read top-down and says so in the footer. If another window (or
`helm add`) wrote the file while you were typing, helm does not guess and does
not lose the line: the footer asks once — `ctrl-l` reloads their file, `ctrl-o`
writes yours over it, `esc` keeps editing with autosave off — and `ctrl-q`
refuses to exit until you choose. An unreadable note opens read-only: it shows
the path and `ctrl-l retry`, and no key can overwrite it.

### Editing

helm is a text editor with no mode to enter. `shift-arrow` selects, and the
selection is painted behind the text as a graphite slab, never a hue, so the
accent stays on the `▌` caret. Typing replaces it; `esc` clears it. Undo is by
typed run: `hello` is one step, `hello world` is three, and a paste, a word
delete or an archive is one step each. `ctrl-←/→` move by word,
`ctrl-backspace` deletes one, `ctrl-↑/↓` jump between blank lines and day
markers, `home` goes to the first non-blank cell and then column 0, and `enter`
continues an indent. `ctrl-a` selects the whole note; `alt-a` selects the line.
`ctrl-c` and `ctrl-x` copy and cut to the terminal's clipboard through OSC 52
and to one internal slot, so `ctrl-v` pastes even in a terminal with no
clipboard; a `ctrl-x` with nothing selected removes the whole line, newline and
all, so deleting a line deletes the row. The editor bar sits on the cell where
the caret is, not just on the line. Over 100 KB, or when the terminal refuses,
the footer says `copied inside helm · terminal clipboard skipped`. `ctrl-c` no
longer quits.
Prose wraps by word, and a wrapped task line hangs under its text. The mouse is
a shortcut for the same actions: click places the caret, drag selects,
double-click selects the word, shift-click extends, and the wheel moves three
rows. Nothing is mouse-only, and `shift+drag` keeps the terminal's own
selection.

### 80×24

Real output of `helm --demo --preview 80x24`:

```text
  helm                                                       fri 4 dec · 13:14
  ────────────────────────────────────────────────────────────────────────────
  wed 25 nov                                                      ctrl-t today
    - [ ] read CSAPP ch 3 · 9d
    - [ ] clean the desk · 9d
    - [x] reply to the recruiter

    ## fri 04 dec
    - [ ] apply to one job today
    - [ ] dentist today 14:00 #health
    read the attention paper, take notes
    - [ ] renew passport 2026-12-01
    - [x] ship the parser fix
    - [ ] gym every mon,wed 18:00
    - [ ] standup sat 10:00
    - [ ] passport photo 2026-12-14
    - [ ] taxes 2027-01-13
  ▌ type here

    3d late     renew passport                                            NEXT
    14:00       dentist
    all day     apply to one job
  ────────────────────────────────────────────────────────────────────────────
  ctrl-d done ctrl-f find ctrl-r rescue ctrl-n next ctrl-/ keys ctrl-q quit
```

### 60×18

The minimum. The note keeps 10 rows and the rail becomes a two-row strip:

```text
  helm                                   fri 4 dec · 13:14
  ────────────────────────────────────────────────────────
  fri 4 dec                                   ctrl-t today
    - [ ] apply to one job today
    - [ ] dentist today 14:00 #health
    read the attention paper, take notes
    - [ ] renew passport 2026-12-01
    - [x] ship the parser fix
    - [ ] gym every mon,wed 18:00
    - [ ] standup sat 10:00
    - [ ] passport photo 2026-12-14
    - [ ] taxes 2027-01-13
  ▌ type here
    3d late     renew passport                        NEXT
    14:00       dentist
  ────────────────────────────────────────────────────────
  ctrl-d done  ctrl-f find  ctrl-r rescue
  ctrl-n next  ctrl-/ keys  ctrl-q quit
```

Below 60×18 the app shows a resize notice instead of a broken layout.

### 120×40

At 108 columns and up the rail becomes a 36-column right margin with labelled
sections — `OVERDUE`, `TODAY`, `NEXT`, `LATER`, `STALE` — and the note gets 35
rows. `helm --demo --preview 120x40` prints the full frame; the layout is the
same one the app paints.

## Keys

Printable keys always type. Actions are `ctrl`/`alt` chords, so there is no
insert mode and no normal mode.

| Key | What it does |
|---|---|
| `enter` | newline below the caret, continuing an indent; the note is written downward |
| `↑ ↓ ← →` | one line or character; `alt-↑ ↓` moves six |
| `pgup` `pgdn` | one viewport |
| `home` `end` | first non-blank, then column 0 / logical line end; `ctrl-home` `ctrl-end` note start and end |
| `shift-arrow` `shift-home` `shift-end` | extend the selection |
| `ctrl-← →` / `ctrl-shift-← →` | move / extend by a word |
| `ctrl-↑ ↓` / `ctrl-shift-↑ ↓` | move / extend by a paragraph |
| `ctrl-backspace` `ctrl-delete` | delete the word before / after the caret, one step |
| `ctrl-a` / `alt-a` | select the whole note / select the line |
| `ctrl-c` `ctrl-x` `ctrl-v` | copy / cut / paste; with nothing selected, copy or cut the whole line, and a cut removes the row |
| `tab` | two spaces, never focus |
| `ctrl-d` | done / undone; on a plain line, promote it to `- [ ]` first |
| `ctrl-r` | rescue: re-date a stale or future line to today; a plain line gets `nothing to rescue` |
| `ctrl-shift-r` / `alt-r` / `ctrl-g` | archive / unarchive under `## archive` |
| `ctrl-f` | find; `enter` next, `shift-enter` previous, `esc` close and select |
| `ctrl-t` `ctrl-n` | today's capture line / next rail row |
| `ctrl-z` / `ctrl-shift-z` / `alt-z` / `ctrl-y` | undo / redo |
| `ctrl-s` `ctrl-q` | save now / quit; while a save conflict is open, `ctrl-s` asks again and `ctrl-q` refuses |
| `ctrl-o` | overwrite the file that changed on disk with this buffer, once |
| `ctrl-l` | reload from disk; in a save conflict it takes their file, discarding yours |
| `ctrl-/` / `F1` | the keys card; any key closes it |
| `esc` | close the transient, clear the selection |

The mouse repeats these — click, drag, double-click, shift-click, the wheel — and
adds no action of its own. Nothing is mouse-only, and `shift+drag` keeps the
terminal's own selection.

## The note

Plain text, UTF-8. Day markers are `## thu 03 dec`. A task is a box; anything
with a date or time is a reminder; everything else is prose. `ctrl-d` is the
only promotion path.

```markdown
## wed 02 dec
- [ ] gym every mon,wed 18:00
- [x] draft the v0.4 brief

## thu 03 dec
- [ ] apply to one job
- [ ] dentist tomorrow 14:00 #health
read the attention paper, take notes
- [ ] renew passport 12 dec
- [x] ship the parser fix
- [ ] taxes 2027-03-01
```

The note reads top-down: oldest day first, today's block last, ending on the
capture line; `## archive` sits at the very bottom. Day markers give every line
an age without a timestamp on every line, and done lines stay where they are.

Dates: `today`, `tomorrow`, a weekday (the next one, never today), `12 dec`,
`2026-12-05`. Times: `14:00`, `9am`, `6pm`. Repeats: `daily`, `weekly`,
`monthly`, `every mon,wed`. Tags: `#word`. Estimates: `45m`, `1h30` (kept as
text; the rail ignores them). A bare hour is a time only when a date word is
present, so `Lesson 3.3` stays a title.

Completing a repeating line keeps it open and appends `@done 2026-12-03`; the
next occurrence is computed from that stamp, so the line honestly returns
instead of silently reappearing. Done lines stay in the note, struck through and
muted, and leave the rail.

## CLI

```bash
helm                                              # open the note
helm add "dentist fri 14:00 #health"              # the same line the app writes
helm --demo --preview 60x18                       # a real frame, no TTY
helm --demo --preview 80x24
helm --demo --preview 120x40
helm --dump-note                                  # the note model as JSON
```

`--dump-note` prints `path` plus every line's raw text and parsed fields, and is
`json.loads`-able. There is no other command: no `list`, no `done`, no `--view`,
no database. `helm` without a TTY prints the note path and a hint.

## Design notes

- Near-black paper (`#0B0C0E`), one warm accent (`#E5B567`), five grays.
- No boxes inside boxes. Thin `─` rules, one `▌` cursor bar, one `│` divider at
  wide sizes. Uppercase only for rail section labels.
- Metadata is dim, content is body, rules are faint. Done lines are struck
  through, never green. A selection is a graphite slab (`#2E323A`) behind the
  text, so the accent is never in it.
- Every empty state is written: `type here`,
  `no dates yet — add one to a line`, `no dates — ctrl-d makes a task`,
  `nothing due today`, `no match · esc`,
  `note unavailable · ctrl-l retry` with the path on the next row.
- Done lines are muted and struck, stale lines are muted, and neither drops
  below 4.5:1. The accent belongs to the cursor and today's time, not the
  footer.
- No animation, no spinners, no network. Widths are measured in terminal cells,
  so CJK and emoji never shift a column.

## Development

```bash
python3 -m venv .venv
.venv/bin/pip install -e . pytest ruff
PYTHONPATH=src .venv/bin/python -m pytest -q
.venv/bin/ruff check src tests scripts
PYTHONPATH=src .venv/bin/python -m helm --demo --preview 80x24
PYTHONPATH=src .venv/bin/python scripts/tty_check.py 60x18 80x24 120x40
PYTHONPATH=src .venv/bin/python scripts/bench_note.py --lines 50000
```

`note.py` owns the file and the grammar adapter; `notebuf.py` is the modeless
buffer; `noterail.py` is the pure projection; `noteui.py` is the exact renderer;
`noteapp.py` is the Textual shell; `__main__.py` is the CLI; `config.py` resolves
the note path; `theme.py` holds the colours. `docs/SPEC.md` is the behaviour spec;
`docs/DESIGN-BRIEF.md` is the v0.4 record.

Measured at 50,000 lines (`bench_note.py --lines 50000`, 2026-12-06, quiet
machine): open 56.2 ms, frame compose 0.245 ms p95, typing echo 0.28 ms p95 at
line 1 and 0.245 ms p95 at the last line, RSS 55.0 MB. The rail and render cache
are built off the UI thread (307.7 ms and 682.6 ms in a worker).
`tests/test_gate.py` runs the fast gate; the 50k bench is run by hand.

## What it refuses

No clock, no score, no counter, no forecast, no command mode, no dashboard, no
counts, no streak, no tags UI, no projects, no second capture surface, no
network, no accounts, no sync, no telemetry, no plugin, no AI.
