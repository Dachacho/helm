# helm — Spec (v0.4.2)

**Status:** shipped as v0.4.2. This document describes v0.4 only. The v0.3 agenda, NOW
hero, focus timer, receipt, weather and command palette are gone; anything in
older commits that describes them is history, not behaviour.

helm is a terminal note that sorts itself. One plain-text file, `~/helm.md`, is
the whole product. It opens with the cursor already in it, under today's date
marker. Beside it (at wide sizes) or under it (at small sizes) is a **rail**: a
read-only projection of the same lines, ordered by date and age. Nothing else.
No timer, no dashboard, no modes, no second store.

The design brief (`docs/DESIGN-BRIEF.md`) is authoritative where this file is
silent.

---

## The model

One file. A line is one of five things, derived from what is written:

| Kind | Written as | In the rail? | Completable? |
|---|---|---|---|
| **Task** | `- [ ] text` | yes, while open | yes, `ctrl-d` |
| **Done task** | `- [x] text` | no | yes, `ctrl-d` reopens |
| **Reminder** | any line with a date or time | yes, on its day | no; rescue or re-date |
| **Prose** | everything else | no | promoted by `ctrl-d` |
| **Day marker** | `## thu 03 dec` | no | no |

A plain bullet (`- text`) is prose that looks like a task. It is not silently
promoted: `ctrl-d` turns it into `- [ ] text` first, and a second press
completes it. That promotion is the only path from prose to task, and it is
undoable.

### The note

```text
## thu 03 dec

- [ ] apply to one job
- [ ] dentist tomorrow 14:00 #health
read the attention paper, take notes
- [ ] renew passport 12 dec
- [x] ship the parser fix

## wed 02 dec
- [ ] gym every mon,wed 18:00
```

- **Newest day at the top; newest line at the top of its day.** Append is a
  cursor at the top, not a command. On open the cursor sits on a fresh line
  under today's marker; the `type here` row is a ghost
  placeholder, never file content.
- `enter` on that fresh top line commits it and opens a new one above, so the
  newest line is always first. `enter` anywhere else is an ordinary newline.
  A multi-line paste into that line commits the whole block and leaves a fresh
  capture line above it, as one undo step; the next typed line still goes on top.
  `ctrl-t` returns to today's capture line from anywhere.
- Day markers are inserted automatically on the first write of a new day. They
  are ordinary text: editable, deletable, greppable, and they give every line an
  age without a timestamp on every line.
- Done lines stay in place: `[x]`, muted, struck through. They leave the rail,
  never the note. There is no auto-archive.
- **Archive** is `## archive` at the bottom of the same file. `ctrl-shift-r`
  (alias `alt-r`) moves the current line there; pressing it on an archived line
  brings it back to today; `ctrl-z` restores either move. The caret stays on the
  vacated row's neighbour and the viewport does not jump, and one footer line
  says `moved to archive · ctrl-z undoes` (or `moved back to today · ctrl-z
  undoes`). Undo and redo say `undone · ctrl-y redoes` / `redone · ctrl-z
  undoes`.
- **Recurrence** is a phrase: `every mon,wed`, `daily`, `weekly`, `monthly`.
  Completing a repeating line keeps `[ ]` and appends `@done 2026-12-03`; the
  next occurrence is computed from that stamp. It is the only metadata token in
  the grammar, and it exists because a checked box that silently returns is a
  lie. A non-repeating task simply becomes `[x]`.

### The grammar

```text
line     := task | reminder | prose | day-marker | blank
task     := "- [ ] " text | "- [x] " text
day      := "## " weekday " " day " " month
date     := today | tomorrow | mon..sun | 14:00 | 9am | 12 dec | 2026-12-05
repeat   := every <day[,day]> | daily | weekly | monthly
tag      := #word
estimate := 45m | 1h | 1h30 | ~2h        (text only; the rail ignores it)
done     := "@done " YYYY-MM-DD          (written by helm, not typed)
```

Whatever the parser cannot match stays in the title. No properties, no
priorities, no nesting, no links, no query language. A bare hour is a time only
when a date word is present, so `Lesson 3.3` never becomes 03:00.

### The rail

A pure function of the note and the clock, never written to. The edited line is
re-parsed immediately; the whole rail is rebuilt on open, on save, and after the
note has been idle for 250 ms — not on every keystroke. Until the first
projection lands the rail is blank: the first frame never claims an empty state
it has not read.

Order: **overdue** (oldest first) → **today** (timed before all-day) → **next**
(dated items in the next 14 days, soonest first) → **later** → **stale**
(undated open lines under a marker older than 7 days, oldest first).

- Overdue is a muted age in words (`3d late`), never a red badge.
- Rows are pointers to lines, not copies. `ctrl-n` walks them in rail order
  (overdue first) and puts the cursor on the line. The rail never takes focus and is never editable in place. At
  strip widths the strip is a window that follows the caret's row — a stale row
  is reachable at 80×24 — and that row's title is bold, never gold.
- No counts, no badges, no scores, no "23 more". A section with nothing is
  absent.
- Checked non-repeating tasks never appear. A repeating line whose `@done` is
  today or later appears at its next occurrence, never as done. Archive lines
  never appear.

---

## The screen

Three sizes, one frame. The note owns the width; the rail is a right margin at
≥108 terminal columns and a two-to-three-row `NEXT` strip below that. Everything
below is real output of `helm --demo --preview WxH` with the padding trimmed.

### 60×18

```text
  helm                                   thu 3 dec · 16:49
  ────────────────────────────────────────────────────────
                                              ctrl-t today
    ## thu 03 dec
  ▌ type here
    - [ ] apply to one job today
    - [ ] dentist today 14:00 #health
    read the attention paper, take notes
    - [ ] renew passport 2026-11-30
    - [x] ship the parser fix
    - [ ] gym every mon,wed 18:00
    - [ ] standup fri 10:00
    - [ ] passport photo 2026-12-13
    3d late     renew passport                        NEXT
    14:00       dentist
  ────────────────────────────────────────────────────────
  ctrl-d done  ctrl-f find  ctrl-r rescue
  ctrl-n next  ctrl-/ keys  ctrl-q quit
```

The note gets 10 rows, the rail collapses to a two-row `NEXT` strip, and the
footer wraps onto two lines. The sticky marker and `ctrl-t today` replace a
scrolled-away section label.

### 80×24

```text
  helm                                                       thu 3 dec · 16:49
  ────────────────────────────────────────────────────────────────────────────
                                                                  ctrl-t today
    ## thu 03 dec
  ▌ type here
    - [ ] apply to one job today
    - [ ] dentist today 14:00 #health
    read the attention paper, take notes
    - [ ] renew passport 2026-11-30
    - [x] ship the parser fix
    - [ ] gym every mon,wed 18:00
    - [ ] standup fri 10:00
    - [ ] passport photo 2026-12-13
    - [ ] taxes 2027-01-12

    ## tue 24 nov
    - [ ] read CSAPP ch 3 · 9d
    - [ ] clean the desk · 9d

    3d late     renew passport                                            NEXT
    14:00       dentist
    all day     apply to one job
  ────────────────────────────────────────────────────────────────────────────
  ctrl-d done ctrl-f find ctrl-r rescue ctrl-n next ctrl-/ keys ctrl-q quit
```

This is the reference size: one screen, one column, the note obviously first.
The note gets 15 lines and the strip grows to three rows.

### 120×40

```text
  helm                                                                                               thu 3 dec · 17:25
  ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
                                                                                                          ctrl-t today
    ## thu 03 dec                                                                │  OVERDUE
  ▌ type here                                                                    │  3d late     renew passport
    - [ ] apply to one job today                                                 │
    - [ ] dentist today 14:00 #health                                            │  TODAY
    read the attention paper, take notes                                         │  14:00       dentist
    - [ ] renew passport 2026-11-30                                              │  all day     apply to one job
    - [x] ship the parser fix                                                    │
    - [ ] gym every mon,wed 18:00                                                │  NEXT
    - [ ] standup fri 10:00                                                      │  fri 10:00   standup
    - [ ] passport photo 2026-12-13                                              │  mon 18:00   gym
    - [ ] taxes 2027-01-12                                                       │  13 dec      passport photo
                                                                                 │
    ## tue 24 nov                                                                │  LATER
    - [ ] read CSAPP ch 3 · 9d                                                   │  jan         taxes
    - [ ] clean the desk · 9d                                                    │
    - [x] reply to the recruiter                                                 │  STALE
                                                                                 │  9d          read CSAPP ch 3
    ## archive                                                                   │  9d          clean the desk
    - [ ] an old thing, archived                                                 │
                                                                                 │
                                                                                 │
                                                                                 │
                                                                                 │
                                                                                 │
                                                                                 │
                                                                                 │
                                                                                 │
                                                                                 │
                                                                                 │
                                                                                 │
                                                                                 │
                                                                                 │
                                                                                 │
                                                                                 │
                                                                                 │
  ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
  ctrl-d done  ctrl-f find  ctrl-r rescue  ctrl-g archive  ctrl-n next  ctrl-z undo  ctrl-/ keys  ctrl-q quit
```

The rail becomes a 36-column right margin with labelled sections and the note
gets 35 lines. The divider is one faint `│`, not a border. Rows are dim
metadata, titles are body; the accent appears only on the cursor bar and times.

### Anatomy

- **Header.** `helm` bold left; `thu 3 dec · 09:41` muted right (the
  chrome date is unpadded; the note's `## thu 03 dec` is not). One faint
  rule.
- **Sticky marker.** The day of the section at the top of the viewport, plus
  `ctrl-t today` on the right. It never scrolls.
- **Note.** One column with a one-cell cursor gutter (`▌` accent on the current
  line). Checkbox brackets are faint, titles body, dates muted, tags faint, done
  lines struck and muted. No line numbers, no fold markers.
- **Rail.** `OVERDUE` / `TODAY` / `NEXT` / `LATER` / `STALE` labels in uppercase
  muted; rows are `when  title` with the time in accent. Below 108 columns it is
  a `NEXT` strip instead of a panel.
- **Footer.** Keys in bold body, labels muted: six keys at 60 and 80, eight at
  120 (`ctrl-g archive` replaces `ctrl-t today`, which the sticky marker keeps).

**v0.4.1.** Rows are dim metadata, titles muted; the accent appears only on the
cursor bar and today's timed rail row. Footer keys are bold body weight, labels
muted. Done lines are muted and struck, never dimmed (SGR dim is terminal-
dependent and fell under 4.5:1 on the review terminal), and stale lines are
muted — never below 4.5:1 against the paper — and `faint` is for rules, the
divider, brackets and tags only. Rail `when` is words, never punctuation: `all day`, `3d late`, `9d`.
The ghost is `type here`; an unreadable note paints
`note unavailable · ctrl-l retry` and the `~`-shortened path as the body, with
no ghost, no caret and no rail. The header date is unpadded (`thu 3 dec ·
09:41`); the note's own `## thu 03 dec` keeps the bytes the user typed. A search
dims a non-matching note line in place and narrows only the rail to its hit
lines; under three characters nothing dims and nothing narrows.

Every empty state is written:

| State | What the screen says |
|---|---|
| no note yet | cursor on line 1, ghost `type here`; rail `no dates yet — add one to a line` |
| prose only | rail `no dates — ctrl-d makes a task` |
| nothing left today (everything open is done) | rail `nothing due today` |
| no search hits | `no match · esc`; under three characters, no message |
| file unreadable | body is `note unavailable · ctrl-l retry` and the `~`-shortened path; no ghost, no caret, no rail |
| below 60×18 | the resize notice, padded to the real size |

---

## Keys

Printable keys type. Actions are `ctrl`/`alt` chords; there is no insert,
normal, or command mode, and no `:` prompt.

| Key | Action |
|---|---|
| printable | insert at the caret; replaces the selection |
| `enter` | newline; on today's capture line, commit and open a fresh line above |
| `backspace` `delete` | delete before / after the caret, or the selection |
| `tab` | two spaces (never moves focus) |
| `↑ ↓ ← →` / `alt-↑ ↓` | one line / six lines |
| `pgup` `pgdn` | one viewport |
| `home` `end` / `ctrl-home` `ctrl-end` | line / note start and end |
| `shift-arrow` / `ctrl-a` | extend selection / select the line |
| `ctrl-d` | complete / uncomplete; on a plain line, promote to `- [ ]` first and say `promoted · ctrl-d completes` |
| `ctrl-r` | rescue: move a stale line to today and add `today`; re-date a future line to today; on a plain line say `nothing to rescue` |
| `ctrl-shift-r` / `alt-r` / `ctrl-g` | archive / unarchive under `## archive` |
| `ctrl-f` | find; `enter` next, `shift-enter` previous, `esc` close and select the hit |
| `ctrl-t` `ctrl-n` | jump to today's capture line / next rail row |
| `ctrl-z` `ctrl-shift-z` / `alt-z` / `ctrl-y` | undo / redo |
| `ctrl-s` `ctrl-q` | save now (autosave is on) / quit; while a save conflict is open, `ctrl-s` asks again and `ctrl-q` does not exit |
| `ctrl-o` | overwrite the changed file with this buffer, once, explicitly |
| `ctrl-l` | reload the file when it changed on disk and the buffer is clean; in a save conflict, take their file and discard yours |
| `ctrl-/` / `F1` | one static keys card; any key closes it |
| `esc` | close the transient, clear the selection |

`ctrl-d` is the only overloaded key, and the footer calls it `done`. Shifted
`ctrl` chords are only encoded by Kitty/Ghostty/WezTerm-class terminals;
`alt-r`, `alt-z` and `F1` are the fallbacks. Nothing in the core loop depends on
a shifted chord. The keys card shows every key at every size: at 60 it is two
columns with a 13-cell key column and short labels, and `any key closes` shares
the title row, because dropping seven keys silently is worse than a shorter
label.

`ctrl-g` archives/unarchives and `ctrl-y` redoes: one chord each that every
terminal encodes. `alt` chords are dispatched before the printable branch, and
an unhandled `alt+letter` is swallowed rather than typed. Autosave is the 400 ms
debounce plus a maximum interval: a dirty note is flushed at least once a second
even while typing continues, and `SIGTERM`/`SIGHUP`/`SIGINT` save synchronously
and restore the terminal before exit.

### Search

Incremental, case-insensitive, literal, in memory. Queries shorter than 3
characters do nothing. Debounce 120 ms. No regex, no filters, no syntax. The
band sits under the header: `find dentist█  1/1`. With two or more hits the band
appends `enter next · shift-enter prev`, so the second hit is discoverable
without the keys card. Non-matching lines dim in
place: a dimmed line is muted (`#9AA0AA`, 7.44:1), never faint, so it stays
readable while the hits keep body weight; the rail narrows with the search. The
current hit keeps body weight and
the `▌` stays the only accent on its line. `esc` closes the band and lands the
cursor on the current hit with its text selected; zero hits returns the cursor
to where search opened.

At 50k lines a plain Python scan is 10–11 ms p95, inside the debounce, so there
is no index to keep in sync. SQLite FTS5 remains the escape hatch past ~100k
lines.

---

## CLI

The screen is the product. The CLI exists for three honest jobs and nothing
else.

| Command | Effect |
|---|---|
| `helm` | Open the note. Without a TTY, print the path and a hint instead |
| `helm add "dentist fri 14:00"` | Write the same line the TUI writes, at today's capture line |
| `helm --demo --preview 60x18\|80x24\|120x40` | Print a real frame and exit: exactly 18/24/40 plain lines, none wider than the width |
| `helm --dump-note` | Print the note model as JSON: `path` plus every line's raw text and parsed fields |
| `helm --version` | `helm 0.4.2` |

`--demo` never reads or writes the real note; it builds a sample note relative
to the clock, so the frame is honest on any day. `--no-color` is accepted and
ignored by the plain preview. Those flags and `--version` are the whole
surface: any other command exits 2 with
`unknown command '…' · helm has one: add`.

---

## Where the data lives

| What | Where |
|---|---|
| The note | `~/helm.md` |
| Config (optional) | `~/.config/helm/config.toml`, `[paths] note = "…"` |
| Override | `HELM_NOTE=/path/to/note.md` |

`HELM_NOTE` wins over the config file, which wins over `~/helm.md`. A missing or
unreadable config means defaults; it is never an error. Save is whole-file,
UTF-8, LF, tmp + `os.replace`, debounced 400 ms after an edit and flushed on quit.
No database, no network, no telemetry, no second file.

The note is only written when the read was honest and the file is the one helm
read. A load that fails — a directory, a FIFO or other non-regular path, an
unreadable file, a broken symlink — records one reason and leaves the in-memory
note empty; that note is never written, and the screen offers `ctrl-l` to retry.
Each load and each save also records `(st_mtime_ns, st_size)`; if the file
changed underneath, the save raises `NoteChangedOnDisk` before touching a byte,
so a second window or `helm add` is never clobbered. The app turns that refusal
into one footer prompt — `changed on disk — ctrl-l reloads · ctrl-o
overwrites · esc keeps editing` — stops autosave, and refuses `ctrl-q` until the reader
chooses; `ctrl-o` is the one explicit overwrite and `ctrl-l` is the one explicit
discard. A fatal `SIGTERM`/`SIGHUP`/`SIGINT` restores the terminal, prints
`helm: not saved — file changed on disk` to stderr and exits 1 rather than
exiting over the line. Text is UTF-8 with
`errors="replace"`, one leading BOM is dropped, CRLF/CR are normalised and the
split is on LF only (U+2028 is text, not a line break). Every line is sanitised
on load and on save: C0/C1 controls are dropped, tabs become two spaces, and
ZWJ/ZWNJ joiners, combining marks and emoji sequences are preserved. One writer,
one atomic replace, no silent loss.

---

## Gates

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

Measured on the build machine at 50,000 lines:

| Metric | Budget | Measured |
|---|---|---|
| Note open (`bench_note.py`) | < 350 ms | ~33–35 ms |
| Frame compose | < 3 ms p95 | ~0.23 ms p95 |
| RSS after open | < 80 MB | ~48–61 MB |
| Rail build, 50k lines | off the UI thread | ~0.3 s, in a worker |
| Render cache build, 50k lines | off the UI thread | ~0.7 s, in the same worker |
| Typing echo, line 1 and last line | < 16.7 ms p95 | 0.24 ms / 0.17 ms p95; `bench_note.py` gates both |
| Typing echo at 120×40 (panel) | < 16.7 ms p95 | ~1.2 ms / ~0.8 ms p95; gated too |

A burst of keystrokes is coalesced into one paint of the latest buffer state:
the request is made per edit, the frame is composed at paint time, and an
intermediate frame can never win. That is why the caret's row is current after
a 400-line burst and why the visible slice, not the document, is re-wrapped.

Cold process start is ~280–290 ms wall, of which ~108 ms is Python + Textual
import. The honest budget is < 350 ms to first frame, not 150 ms.

`render_frame` never raises for width ≥ 60 and height ≥ 18, returns exactly
`height` lines, and no line exceeds `width` cells. CJK and emoji are measured in
terminal cells, not code points. The terminal is restored on every exit path.

---

## Scope

**v0.4 (this release):** one note, one writer, the modeless buffer, the rail
projection, exact frames at 60×18 / 80×24 / 120×40, search, rescue, archive,
recurrence via `@done`, autosave, the real-TTY check, the 50k bench, and a
three-command CLI.

**v0.4.1 (this release):** the boundary release from the four human reviews.
A failed load is read-only and never written; a changed file is refused before
a byte is replaced; autosave flushes on a one-second maximum and on
`SIGTERM`/`SIGHUP`/`SIGINT`; control bytes and tabs never reach a frame; ZWJ,
ZWNJ, U+2028 and combining text round-trip; `alt+r`/`alt+z` work on ordinary
terminals beside `ctrl-g`/`ctrl-y`; bracketed paste keeps its shape; typing at
50k lines is O(visible); wide lines wrap by cells; and the design pass gives
the note the only body-weight text while the accent lives on the cursor and
today's time.

**v0.4.2 (this release):** the first-ten-minutes release from the three cold
passes. A save conflict is a choice, never a loss (`ctrl-l` / `ctrl-o` / `esc`,
and `ctrl-q` refuses); a burst of typing paints the latest frame; the last line
of 50k types like the first at both widths; done lines, the unreadable path and
search hits are readable and the caret keeps the accent; `ctrl-n` walks a strip
that follows it; the 60-column keys card shows every key; every empty state
fits and tells the truth; the copy is plain; find teaches its own next step;
archive and undo keep the reader's place; rescue reports what it did; and a
block pasted at the capture line leaves a capture line.

**Cut and never coming back by the back door:** timer, focus score, NOW hero,
and never a receipt, a sparkline, a week chart, weather or a command palette;
never item states, a tags UI, a seeded nudge, notes/inbox, a second capture
surface, separate archive files, or calendar/task CLI aliases.

**Next, only if it serves the brief:** FTS5 behind the same in-memory search
interface when the note passes ~100k lines.

Every feature must pass: *does this help me write the next line and find the one
that matters, in under 10 seconds?*
