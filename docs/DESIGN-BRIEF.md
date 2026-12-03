# helm v0.4.1 — Design Brief

**Status:** design gate. No product code has been written. This document decides
what v0.4 is, what it refuses, and what the screen looks like at three sizes.

**Evidence:** seven artifacts in `docs/v04/` (`01`–`07`), the v0.3 tree (703
tests passing, `ruff` clean), and measurements taken on 2026-12-03. The spike
code lives only in its worktree; nothing in `src/helm` was changed.

---

## 1. The decision

**Build one note that sorts itself.**

A single plain-text note, `~/helm.md`, opens with the cursor already in it at the
top. The note is the app: you type, you scroll, you tick boxes. Beside it (at
wide sizes) or under it (at small sizes) is a **rail** — not a second list, not a
database, just a read-only projection of the same lines, sorted by date and age.
No timer. No coach. No dashboard. No modes.

The v0.3 agenda, NOW hero, focus timer, receipt, weather, command palette,
`a`/`enter` editor, focus score and seeded nudge are **cut**. The parser
survives. The seven-day receipt does not.

Why this is a pivot and not a reskin: the usage audit found **4% of the user's
lines are checkboxes, 0% carry an inline date, and the designated task file is
four lines and already abandoned**. The user writes prose, bullets and headings.
A task manager with a note attached would see 4% of the note. A note with a
task view sees all of it. The audit is a shape sample, not a week of habit data
(the corpus is two days old); the structural finding — an abandoned task file
and a checkbox-minority note — is what the design trusts, not the exact ratios.

Why it can be built in one pass: the spike composed the **18 visible lines** of a
**50,000-line** note in **0.65–0.67 ms** per 60×18 frame, with a 278–291 ms cold
process start. The document size is not the risk; the design is.

---

## 2. What changes

| v0.3 | v0.4 | Why |
|---|---|---|
| Items in SQLite | One `helm.md` (source of truth) | The user already writes files; a database is a second place to look |
| NOW hero + focus score | The first rail row, one accent | The decision stays; the ceremony goes |
| Focus timer, `f`, `space` | Nothing | A clock you start is a mode, and a mode is a thing to fail |
| Seven-day receipt + sparkline | Nothing | Any counter becomes a report card |
| `a` to add, `enter` to edit | Cursor is always in the note | Capture is typing; no gesture before the thought |
| Command palette (`:`) | `ctrl` chords + the footer | No modes means no command mode |
| Weather in the header | Date and clock only | One less network call, one less thing to be stale |
| Seeded "Apply to one job" | The first line you type | No fake data in a personal note |
| `NEXT`/`WAIT`/`SOMEDAY` states | Date + checkbox only | One state machine: the box |

The v0.3 CLI (`add`, `list`, `done`, `receipt`, `focus`, …) is not part of the
v0.4 screen. Keep `helm` and a thin read-only `helm --dump-note` for tests; add
`helm add "line"` only if it can write the same line the TUI writes. The screen
is the product.

---

## 3. The model

One file. Three line kinds, plus one combination, **derived** from what is
written and never stored as a field:

| Kind | Written as | In the rail? | Completable? |
|---|---|---|---|
| **Task** | `- [ ] text` | yes (open), no (done) | yes, `ctrl-d` |
| **Reminder** | any line containing a date or time | yes, on its day | no; archive or re-date |
| **Prose** | everything else | no | no; can be promoted with `ctrl-d` |
| Task + reminder | `- [ ] text tomorrow 14:00` | yes, on its day | yes |

A plain bullet (`- text`) is prose that looks like a task. The audit found 447 of
them; they are not silently promoted. `ctrl-d` on one adds `- [ ] ` first, then
a second press completes it. That is the only promotion path, and it is undoable.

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

- **Newest day at the top. Newest line at the top of its day.** Append is a
  cursor at the top, not a command. On open the cursor sits on a fresh line
  under today's marker; the `type here` row in the frames is
  a ghost placeholder, not file content. It disappears on the first keystroke
  or when the cursor moves away without typing.
- **`enter` on that fresh top line commits it and opens a new one above**, so
  the cursor never leaves the top and the newest line is always first. `enter`
  anywhere else is an ordinary newline. `ctrl-t` returns to today's capture line
  from anywhere, which is how a thought gets added while scrolled into history.
- **Day markers** (`## thu 03 dec`) are inserted automatically on the first write
  of a new day. They are ordinary text: editable, deletable, greppable. They
  give every line an age without a timestamp on every line.
- **Done lines stay in place.** `[x]`, muted, struck through. They leave the rail
  but never the note. There is no auto-archive.
- **Archive** is `## archive` at the bottom of the same file. `ctrl-shift-r`
  moves the current line there; `ctrl-z` restores it. Search can still find it.
- **Recurrence** is a phrase: `every mon,wed`, `daily`, `weekly`, `monthly`.
  Completing a repeating line keeps `[ ]` and appends `@done 2026-12-03`; the
  next occurrence is computed from that stamp. While the stamp is the latest
  occurrence the line renders dim; at the next occurrence it returns to body.
  This is the only metadata token in the grammar, and it exists because a
  checked box that silently returns is a lie. A non-repeating task simply
  becomes `[x]`.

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

Everything the parser cannot match stays in the title. No properties, no
priorities, no nesting, no links, no query language. The v0.3 parser already
handles the date/time/repeat/tag vocabulary; v0.4 adds day markers and `@done`
and removes nothing.

### The rail

A pure function of the note and the clock. It is never written to. The edited
line is re-parsed immediately; the full rail is rebuilt on open/save and after
250 ms idle, not on every keystroke (a 50k-line parse is not free).

Order: **overdue** (oldest first) → **today** (timed before all-day) →
**next** (dated items in the next 14 days, soonest first) → **later** (beyond
that) → **stale** (undated open lines under a marker older than 7 days, oldest
first).

- Overdue is a muted age in words (`3d late`), never a red badge and never
  punctuation the reader has to decode. Rail `when` is words throughout:
  `14:00`, `fri 10:00`, `12 dec`, `jan`, `all day`, `3d late`, `9d`.
- Rows are pointers to lines, not copies. `ctrl-n` walks them and puts the
  cursor on the line. The rail itself never takes focus.
- No counts, no badges, no scores, no "23 more". A section that has nothing is
  absent.
- A timed commitment is never hidden by backlog: overdue and today's timed rows
  come first, and the strip at 60×18 is allowed to show only those.

---

## 4. The screen

Three sizes, one frame. The note always owns the width; the rail is a right
margin at wide sizes and a bottom strip below them. Nothing here is a mockup of
a different product: every row is a line the model above can produce.

The frames show the **target** state, not the user's current note. The audit
found almost no inline dates today; after a week of typing `dentist fri 14:00`
they accumulate. That is why the empty rail is designed first, and why a frame
full of dated lines is not evidence that the rail will always be full.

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

At 60×18 the note gets 10 rows, the rail collapses to a two-row `NEXT` strip,
and the footer wraps onto two lines and keeps the six keys that matter. The
sticky day marker and `ctrl-t today` replace a scrolled-away section label.
There is no hero, no receipt, no weather.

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

At 80×24 the note gets 15 lines and the strip grows to three rows. This is the
reference size: one screen, one column, the note obviously first.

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

At 120×40 the rail becomes a 36-column right margin with labelled sections, and
the note gets 35 lines. The divider is one faint `│`, not a border. The rail is
still a projection: rows are dim metadata, titles muted, overdue keeps its
muted age, and the accent appears only on the cursor bar and today's time.

These frames were built by adapting the nine explored in `01-visual.md`, not by
copying them. Two things in that exploration are rejected here: the counts
(`3 today`, `7 open`, `12 open · 1 done`) and the single-key actions (`a`,
`space`, `/`, `r`). Counts are the dashboard wearing a smaller hat; single-letter
actions cannot survive a modeless editor. The layout is Direction B, the
recommendation in `01`; the details are the brief's.

### Palette

| Token | Hex | Use |
|---|---|---|
| `bg` | `#0B0C0E` | the paper |
| `text` | `#E9E7E0` | note lines, titles |
| `muted` | `#9AA0AA` | times, dates, section labels |
| `faint` | `#555B66` | rules, `│`, brackets, tags |
| `accent` | `#E5B567` | cursor bar, times, the one warm thing |
| `danger` | `#E06C75` | the error line only; overdue is a muted age |

`success` is dropped from v0.3. Finishing is a `✓` glyph, a strike and a muted
gray, not a green reward or a terminal dim; a second status colour made done
look like a score, and SGR dim is the terminal's choice, not helm's. The
faint value stays `#555B66` (already in `theme.py`), because v0.4 draws more
rules than v0.3.

### Anatomy

- **Header.** `helm` bold left; `thu 3 dec · 09:41` muted right (the
  chrome date is unpadded; the note's `## thu 03 dec` is not). One faint
  rule.
- **Sticky marker.** The day of the section at the top of the viewport, plus
  `ctrl-t today` on the right. It never scrolls, so a 4,000-line note always
  says when you are.
- **Note.** One column of text with a one-cell cursor gutter (`▌` accent on the
  current line). Checkbox brackets are faint, titles body, dates muted, tags
  faint, done lines struck and muted, stale lines muted — never below 4.5:1
  against the paper. No line numbers, no fold markers.
- **Rail.** `OVERDUE` / `TODAY` / `NEXT` / `LATER` / `STALE` in uppercase muted; rows
  are `when  title` with the time in accent. Below 108 terminal columns it is a
  two- or three-row `NEXT` strip instead of a panel.
- **Footer.** Keys in bold body, labels muted. The accent belongs to the
  cursor and today's time. At 60 the footer is two lines:
  `ctrl-d done  ctrl-f find  ctrl-r rescue` and `ctrl-n next  ctrl-/ keys
  ctrl-q quit`. At 80 the same six keys fit on one line. At 120, add `ctrl-g
  archive  ctrl-z undo`. The sticky marker carries `ctrl-t today` at every size.

No boxes inside boxes. No centered text. No animation. Every empty state is
written:

| State | What the screen says |
|---|---|
| no note yet | cursor on line 1, ghost `type here`; rail `no dates yet — add one to a line` |
| prose only | rail `no dates — ctrl-d makes a task` |
| nothing left today | rail `nothing due today` |
| no search hits | `no match · esc` |
| file unreadable | body is `note unavailable · ctrl-l retry` and the `~`-shortened path; no ghost, no caret, no rail |

---

## 5. Interaction

Five rules, in order of enforcement:

1. **Every key that produces a character inserts that character.** `d` types
   `d`; `ctrl-d` completes. There is no insert mode, no normal mode, no command
   mode, no `:` prompt. Letter actions are `ctrl` chords, which never type.
2. **The cursor is always visible.** Movement that would push it off-screen
   scrolls the minimum number of lines; no centring, no animation. `ctrl-home` /
   `ctrl-end` go to the ends of the note; `pgup` / `pgdn` move a viewport.
3. **`esc` never destroys text.** It closes the topmost transient (search,
   selection, the keys card) and otherwise does nothing. Pressing it twice is
   always safe.
4. **Search ends in an edit.** `ctrl-f` dims non-matches in place; `enter` steps
   forward; `esc` closes and lands the cursor on the current hit with its text
   selected. Zero hits returns the cursor to where search opened.
5. **Nothing scolds.** Staleness is dim text plus `· 9d` on the line. There is
   no count, no badge, no streak, no weekly report, and no surface that says how
   many things are unfinished.

### Keys

| Key | Action |
|---|---|
| printable | insert at the caret; replaces the selection |
| `enter` | newline |
| `backspace` `delete` | delete before / after the caret, or the selection |
| `tab` | two spaces (never moves focus) |
| `↑ ↓ ← →` / `alt-↑ ↓` | one line / six lines |
| `pgup` `pgdn` | one viewport |
| `home` `end` / `ctrl-home` `ctrl-end` | line / note start and end |
| `shift-arrow` / `ctrl-a` | extend selection / select the line |
| `ctrl-d` | complete / uncomplete; on a non-task line, promote to `- [ ]` first |
| `ctrl-r` | rescue: move a stale line to today and add `today`; re-date a future line to today; say `nothing to rescue` on a plain line |
| `ctrl-shift-r` / `alt-r` | archive / unarchive under `## archive` |
| `ctrl-f` | find; `enter` next, `shift-enter` previous, `esc` close |
| `ctrl-t` `ctrl-n` | jump to today's capture line / next rail row |
| `ctrl-z` `ctrl-shift-z` / `alt-z` | undo / redo |
| `ctrl-s` `ctrl-q` | save now (autosave is on) / quit |
| `ctrl-l` | reload the file when it changed on disk and the buffer is clean; in a save conflict, take their file |
| `ctrl-o` | overwrite the changed file with this buffer, once |
| `ctrl-/` / `F1` | one static keys card; any key closes it |
| `esc` | close the transient, clear the selection |

`ctrl-d` is the only overloaded key: on a plain line it promotes, on a task it
completes, on a done task it reopens, and on a repeating line it writes or
removes today's `@done` stamp while the box stays open. The footer calls it
`done`; the first press visibly turns the line into a task, and `ctrl-z` undoes
it. No other key has two meanings.

Terminal caveat: shifted `ctrl` chords (`ctrl-shift-r`, `ctrl-shift-z`) are only
encoded by Kitty/Ghostty/WezTerm-class terminals. Bind `alt-r` and `alt-z` as
aliases and use them when the terminal collapses the shift; `F1` is the same
fallback for `ctrl-/`. Nothing in the core loop depends on a shifted chord.

### Search

Incremental, case-insensitive, literal. Query shorter than 3 characters does
nothing: one- and two-character queries match most of the note, and dimming
everything is noise. Debounce 120 ms. No regex, no filters, no syntax. The rail
narrows with the search: only matching rows survive. (If FTS5 is enabled later,
the 3-character floor also avoids its measured 14–17 ms two-character tail.)

Search is **in memory** for v0.4. At 50k lines a plain Python scan is 10–11 ms
p95, within the debounce, and it needs no index to keep in sync. SQLite FTS5
remains the escape hatch when the note passes ~100k lines; the spike measured it
at 5 ms p50 / 10 ms p95 at 50k, so the upgrade path is known.

---

## 6. Evidence

| Source | Finding | Consequence |
|---|---|---|
| Usage audit (`06`) | 4% checkbox lines, 0% inline dates, 96% of lines are not checkboxes (prose, bullets, headings, tables); `tasks.md` is 4 lines, 0 checked | Prose-first note; promote, don't require, task syntax |
| Visual (`01`) | nine frames in three directions; B keeps the note full width at 60/80 | Note-first layout; reject counts and single-key actions |
| Usage audit (`06`) | state split across 3 progress files, 2 unused inboxes | One note, one file, one place |
| Interaction (`02`) | a modeless editor cannot bind `d`/`f` | `ctrl` chords; cursor + selection replace modes |
| Org/Karpathy (`03`) | append-only capture, plain text, one derived view, no second store | `helm.md` is the record; the rail is a projection |
| ADHD (`04`) | capture must cost zero gestures; a long list triggers shutdown | cursor on open; rail is a short strip, not a scrollable list |
| Competitors (`05`) | every product owns half the combination; none owns the conjunction | the moat is the absence of a second source of truth |
| Spike (`07`) | 0.65–0.67 ms compose at 50k lines; 278–291 ms cold; FTS5 10 ms p95 | 50k is safe; document size is not the risk |
| This pass | in-memory search 10–11 ms p95 at 50k | no FTS index in v0.4; defer it |
| v0.3 baseline | 703 tests pass, `ruff` clean, frames exact at 60/80/120 | the parser and frame discipline carry over |

### The swarm

Seven agents, one artifact each, each in its own git worktree under
`~/.local/share/opencode/worktree/70e1bc/`; only the documents were copied into
`docs/v04/`. No product code was written, and the spike code stayed in its
worktree.

| Agent | Artifact | One-line result |
|---|---|---|
| Visual | `01-visual.md` | 9 frames, 3 directions; B wins |
| Interaction | `02-interaction.md` | 5 rules; modeless typing forces `ctrl` chords |
| Org/Karpathy | `03-copy-cut.md` | 8 copy, 8 cut; three-line grammar |
| ADHD | `04-adhd-rules.md` | 5 rules; capture is typing, no counts |
| Competitors | `05-competitors.md` | 5 products; the conjunction is the moat |
| Usage audit | `06-usage-audit.md` | 4% checkboxes, 0 inline dates; prose-first |
| Spike | `07-spike.md` | 0.65–0.67 ms to compose the visible 18 lines; 278–291 ms cold; FTS5 10 ms p95 |

---

## 7. What is cut

| Cut | Reason |
|---|---|
| Focus timer (`f`, `space`) | A mode you must start; the note already carries times |
| NOW hero and focus score | One accent row in the rail is enough; the hero was a second decision surface |
| Receipt, sparkline, week chart | Counts become a report card; the note is the record |
| Weather | A network call and a stale fact on a screen that should open offline |
| Command palette (`:`) | A mode by another name; `ctrl` chords and the footer replace it |
| `a` / `enter` inline editor | The whole note is the editor |
| `NEXT`/`WAIT`/`SOMEDAY` item states | One state machine: the checkbox; `NEXT` is a rail section, not an item state |
| Tags UI, projects, priorities | The parser may keep `#tag` as searchable text; no surface, no taxonomy |
| Seeded daily nudge | Fake data in a personal note |
| Notes/inbox/`helm note` | A second capture surface is exactly the sprawl the audit found |
| Separate archive files / monthly pages | One `## archive` section in the same note; no second place to look |
| Calendar/task CLI aliases | The screen is the product; keep `helm`, `--dump-note`, and optionally `helm add` if it writes the same line |

Not cut: the parser, the one-accent palette, the no-boxes frame, the 60×18
minimum, the exact-width renderer, the real-TTY check, and the parser/frame
tests. The v0.3 agenda, timer and receipt tests go with the features they test.

---

## 8. Build order (after this gate)

1. **Note model.** Load/save `helm.md` atomically (tmp + rename, 400 ms
   debounce, save on quit), day markers, `@done`, line spans for styled dates.
   Tests: round-trip, CRLF, CJK/emoji widths, 50k lines.
2. **Modeless buffer.** Caret, selection, insert/delete, undo/redo, wrap-aware
   movement, minimum scroll. Tests at 60/80/120.
3. **Virtualized view.** One widget, render only the visible window (the spike's
   `DocView` proves the shape). Read the file and paint the visible lines first;
   build the rail in a worker and patch it in. Frame must be exact at 60×18,
   80×24, 120×40.
4. **Rail projection.** Order, sections, strip/column breakpoints, `ctrl-n`;
   incremental on the edited line, full rebuild on open/save. Golden tests for
   every empty state.
5. **Search.** In-memory, dim-in-place, 3-char minimum, 120 ms debounce,
   `esc` selects the hit.
6. **Rescue / archive / recurrence.** Move lines, undo, `@done` next-occurrence
   math, archive section.
7. **Migration.** First v0.4 run: if `helm.md` is absent, write today's marker
   and one line per open v0.3 item (`- [ ] title` + date words). Never write
   the old DB again.
8. **Real TTY.** `scripts/tty_check.py` at 60×18, 80×24 and 120×40; typing,
   search, rescue, resize, quit; terminal restored on every path.

Gates before merge: 50k-line note opens in <350 ms wall (first frame <150 ms
after Textual starts); frame compose <3 ms p95; typing echo <16.7 ms; no network;
no timer; all new tests plus the existing suite green; `ruff` clean.

---

## 9. Risks and open decisions

1. **Modeless `ctrl` keys are less discoverable than `d`/`f`.** Mitigation: the
   footer carries the four that matter; `ctrl-/` is a static card; every action
   is undoable. If a week of use shows people hunting, add a `ctrl-space` action
   bar — still not a mode, and never a bare letter.
2. **`@done` is the one metadata token.** It is visible, portable and small. If
   it feels like syntax, the fallback is to store recurrence phase in SQLite and
   accept a possible reappearance after a lost index. Decide in build step 6.
3. **Whole-file save at 400 ms.** 2.5 MB writes are cheap, but a crash can lose
   a few seconds. Save on quit and on blur; never lose a completed line.
4. **External edits.** The note is a file; the user may edit it in another
   editor. Check mtime on focus. If the buffer is clean, reload; if dirty, stop
   autosave and show one footer prompt: `changed on disk — ctrl-l reloads ·
   ctrl-o overwrites · esc keeps editing`. Ever clobbering a dirty buffer, or
   exiting over one, is the failure this guard exists to prevent.
5. **The rail may be empty most days** because the audit found almost no dated
   lines. That is why the empty rail is designed, and why `ctrl-d` promotion is
   one key. If the rail stays empty for a week, the feature is wrong, not the
   user.
6. **60×18 cannot show overdue + today + next + stale.** The strip shows the two
   most urgent and `ctrl-n` walks the rest. If that is not enough, the minimum
   size is wrong; do not add a second column at 60.
7. **Cold start is 278–291 ms wall, above the old 150 ms target.** 108 ms is Python
   + Textual import, 60 ms is Textual start to first frame, 5.5 ms is the 50k
   note. The v0.4 budget is <350 ms wall and <150 ms from Textual start to the
   first frame; that is honest. If 150 ms wall is non-negotiable, cut imports,
   not features. Do not claim 150 ms.

---

## 10. Recommendation

**Build the note-first margin (Direction B, from `01-visual.md`): the note always
owns the width, the rail is a 36-column right margin at ≥108 terminal columns and
a two-to-three-row `NEXT` strip below that.**

It is the only direction that survives the audit: checkboxes are 4% of the
writing, so the note must never be squeezed to make room for a task pane. It is the only
direction that survives the spike: one virtualized widget plus one projection is
cheap at 50k lines. And it is the only direction that keeps the promise of the
pivot: there is one place to write and one place to look, and the second is
generated from the first.

The failure mode to watch is not performance. It is the rail becoming a second
list that people maintain by hand. If a rail row is ever editable in place, the
design is broken.
