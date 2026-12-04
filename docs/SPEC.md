# helm — Spec (v0.5.0)

**Status:** v0.5.0. This document describes the behaviour that ships: one
chronological note, written top-down, with today's block last and the capture
line the last line of that block — and a buffer that edits like a text editor.
The editor-feel release ships word-aware soft wrap, a painted selection, undo by
typed run, an editor caret, word and paragraph motion, logical Home/End, select
all and select line, auto-indent on `enter`, copy/cut/paste with OSC 52, a
hanging indent for wrapped task rows, a scroll margin around the caret, and a
mouse that is a shortcut for actions the keys already own.
No v0.3 timer, receipt, weather or command palette is left; anything in older
commits that describes one is history, not behaviour.

helm is a terminal note that sorts itself. One plain-text file, `~/helm.md`, is
the whole product. It reads top-down: oldest day first, today's block last, the
cursor on today's capture line, the last line of that block. Beside it (at wide
sizes) or under it (at small sizes) is a **rail**: a read-only projection of the
same lines, ordered by date and age. Nothing else. No timer, no dashboard, no
modes, no second store.

The design brief (`docs/DESIGN-BRIEF.md`) is the v0.4 record and is
authoritative where this file is silent, except its model section, which v0.5
superseded.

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
## wed 02 dec
- [ ] gym every mon,wed 18:00

## thu 03 dec
- [ ] apply to one job
- [ ] dentist tomorrow 14:00 #health
read the attention paper, take notes
- [ ] renew passport 12 dec
- [x] ship the parser fix

## archive
- [ ] an old thing, archived
```

- **Oldest day first, newest last.** Today's block is the last block, directly
  above `## archive` when there is one, and inside a day the lines run in the
  order they were written. The **capture line** is the last line of today's
  block: a blank line directly above `## archive` (or at the end of a note with
  no archive) until something is typed there. On open the cursor sits on it;
  while it is blank, the `type here` row is a ghost placeholder on it, never
  file content.
- **`enter` is a newline below the caret, everywhere.** On the capture line the
  text you typed stays above the caret and the new blank line under it becomes
  the capture line, so the note is written downward. There is no commit step
  and nothing is reordered; `enter` in the middle of a day splits the line in
  place. An indented line continues its leading spaces (spaces only) on the new
  line; a blank or unindented line copies nothing, so the capture line stays at
  column 0. The split and the indent are one undo step. `ctrl-t` returns to
  today's capture line from anywhere.
- A multi-line **paste** inserts at the caret as typing does, keeping the
  block's shape; the caret ends after the pasted lines and `enter` adds the next
  line below them. One action, one undo step.
- Day markers are added automatically: when today has no marker, one is
  appended after the last day block, above `## archive`, and reaches the file
  with the first save. They are ordinary text: editable, deletable, greppable,
  and they give every line an age without a timestamp on every line.
- Done lines stay in place: `[x]`, muted, struck through. They leave the rail,
  never the note. There is no auto-archive.
- **Archive** is `## archive` at the very bottom of the same file, below today's
  block. `ctrl-shift-r` (alias `alt-r`, `ctrl-g`) moves the current line there;
  pressing it on an archived line brings it back to the end of today's block,
  above the capture line; `ctrl-z` restores either move. The caret stays on the
  vacated row's neighbour and the viewport does not jump, and one footer line
  says `moved to archive · ctrl-z undoes` (or `moved back to today · ctrl-z
  undoes`). Undo and redo say `undone · ctrl-y redoes` / `redone · ctrl-z
  undoes`. New lines are always inserted above the archive marker, and an empty
  archive disappears.
- **Migration.** The first v0.5 open of a v0.4 newest-first note — day markers
  running newest to oldest — reverses the day blocks and each block's lines
  once, in memory for the first paint, then in one atomic write. The footer says
  `note reordered to read top-down`; a write that fails says `note reordered in
  memory · not saved` and the note stays readable. One or zero markers, markers
  out of order, and a note already chronological are left alone, so a second
  open never writes again. There is no backup and no second store.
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

## The editor

The note is an ordinary text buffer with one caret and one optional selection.
There is no insert mode, no normal mode and no command mode: printable keys
type, and every action is a `ctrl`/`alt` chord. The rules below are what the
buffer, the renderer and the shell all obey.

### Soft wrap, by word

A line wraps at a space, never inside a word. A row fills greedily to the
column, then ends at the last space in it: that space is the row's final
character (one blank cell at the edge) and the next row starts on the next word.
The only word ever split is one wider than the whole column, which is hard-split
at the width. An empty line is one row.

`wrap_line` is the one implementation: the buffer's caret row, the renderer's
visible window, the `RenderCache` row counts and the frame's row map all call it,
so the caret and the screen cannot disagree. Widths are terminal cells: a CJK
character or an emoji is two, and a grapheme-ish cluster (a combining mark, a
variation selector, a skin tone, a flag's letter pair, a ZWJ sequence) is never
split — a cluster wider than the column gets a row of its own rather than an
infinite loop. A caret that would land inside a cluster stops before it.

A wrapped continuation row of a task or bullet hangs under the text: `- [ ] `,
`- [x] ` and `- ` start the first row only, and continuation rows are padded by
the marker's width in cells, clamped to half the text column. Prose, day
markers and blank lines do not hang. The caret, the selection and the frame's
row map all count the indent.

### The selection

Selection is buffer state, not a mode: the anchor is the other end and the caret
stays the active one. `shift-arrow` extends by a character or a visual row,
`shift-home`/`shift-end` extend to the line ends, `ctrl-shift-left/right` extend
by a word, `ctrl-shift-up/down` by a paragraph, `ctrl-a` selects the note,
`alt-a` selects the logical line, and `esc` clears it without touching the text.

The painted slab is graphite `#2E323A` (`Palette.select`) as a background only:
every token keeps its foreground, so a selected date stays muted and selected
body text stays body. `faint` tokens (the checkbox brackets, tags and the
`@done` stamp) are lifted to `muted` while selected, because faint on the slab
is 1.88:1, under the 4.5:1 body-text floor. On a terminal that renders the
palette (truecolor or 256 colours) selected body text is 10.39:1 (9.17) and a
selected done line or lifted tag 4.89:1 (4.93), so the selected-text floors
hold. A 16-colour terminal quantises the graphite slab to bright black
`#808080` — selected body 3.95:1, a selected tag 2.17:1 — so the floor cannot be
promised there, though unselected text still meets its floors everywhere (done
7.44/7.48/11.54). The two-cell gutter is never selected, and `▌` stays the only
accent on the caret's row. In mono there is no slab and no lift beyond the
styles that already exist.

No selection means no slab: a frame with nothing selected is byte-identical to
one composed before selection was painted. While the search band is open the
slab is not painted (the band owns the keyboard) and the selection is still
reported to the shell; `esc` ends the search by selecting the current hit, so
what comes back is that line. A read-only note and the keys card publish no
selection.

### Undo by typed run

Undo is by action, not by character, and the rule is the seam, not a clock.
`insert`, `backspace` and `delete` take `run=True` for a typed key. A key joins
the open run only when all of these hold:

- the previous edit was the same kind (insert, backspace or delete);
- the caret is exactly where that edit left it;
- nothing is selected;
- the character on the inside of the seam and the new character are both ASCII
  word characters: `A-Z`, `a-z`, `0-9`, `_`.

A combining mark, variation selector, skin tone or ZWJ joins whatever precedes
it, and a ZWJ waiting for its base lets the base join too. Whitespace,
punctuation, a newline, a CJK character, an accented letter and an emoji each
start a new step. So `hello` is one step, `hello world` is three (the space is
its own step), and a backspace run deletes a word at a time.

Everything else is exactly one step: a paste, `tab`, `enter` (the split and the
indent together), `ctrl-d`, `ctrl-r`, `ctrl-g`, a reload, a word delete, a line
join. Any movement, any selection change, and undo or redo — even a no-op — close
the run, so the next typed key starts its own step. There is no time grouping
and no timer: the same keystrokes always produce the same steps.

The stack is bounded by memory, not by a fixed count: at most 1000 snapshots,
at least 20, and `2,000,000 / lines` in between, so a short note keeps a long
history and a 50k-line note keeps a short one.

### Scroll margin and the caret

The frame keeps the caret off the edge of the note column. The shell's
`_scroll_margin()` returns **two rows** when the note body is at most twelve rows
(60×18 has ten) and **three** when it is taller (80×24 and 120×40); a read-only
note and the keys card have no caret to keep off an edge, so they ask for none.
The rule itself is `notebuf.scroll_for(cursor_row, scroll, height, margin)`: the
smallest change to the scroll that keeps the caret `margin` rows inside the
window, never negative and never a centre jump. The margin cannot exceed half the
window, and it collapses at the first and last line because the frame clamps the
scroll to the last full window instead of scrolling past the paper — so typing at
the end of the note still moves the caret down the page.

`render_frame(..., margin=0)` keeps the v0.4 edge rule for callers that ask for
no context (the CLI preview, the tests, a frame composed before the shell knows
its size). Typing, motion, `pgup`/`pgdn` and the wheel all paint through the same
margin.

The caret is an editor bar, not a block: helm writes DECSCUSR `ESC[5 q` (steady
bar) once on mount, shows the terminal's own caret with `ESC[?25h` so the bar is
actually visible on the cell where typing and deleting happen, and restores
`ESC[0 q` on every exit path — quit, unmount, `SIGTERM`/`SIGHUP`/`SIGINT`. The
bar is hidden again (`ESC[?25l`) in every state that has no note caret: a
read-only note, the keys card, the search band and the resize notice. It is best
effort: a terminal that ignores the sequences loses nothing, and the painted
`▌` cell still shows which line the caret is on. There is no blink timer and no
animation.

### Motion and deletion

- `← →` move one code point, across line ends; `↑ ↓` move one visual row and
  keep the display column where the next row has one.
- `ctrl-←` / `ctrl-→` move by word, across line ends. A word is a maximal run of
  ASCII letters, digits and `_`; punctuation and whitespace separate words; each
  CJK character and each accented letter is a word on its own. `- [ ] `, `#tag`
  and `2026-12-05` break on their punctuation.
- `ctrl-backspace` (and `alt-backspace`) delete back to the start of the previous
  word; `ctrl-delete` deletes to the end of the next word. Each is one undo step
  and joins lines when the word crosses a line end.
- `ctrl-↑` / `ctrl-↓` move to the previous / next blank line or day marker and
  land in column 0; with no boundary they go to the start or the end of the note.
- `pgup` / `pgdn` move one viewport less a three-row overlap.
- `home` goes to the first non-blank cell of the logical line; a second press
  with the caret already there goes to column 0, and a third toggles back. On an
  unindented line both are column 0. `end` goes to the logical line end, even
  when the line wraps. `ctrl-home` / `ctrl-end` remain note start and end.
  `shift` extends to any of them.

### Clipboard

One internal slot, the terminal, and a best-effort native fallback.

- `ctrl-c` copies the selection, or the whole logical line without its newline
  when nothing is selected. `ctrl-x` cuts the same range; with nothing selected
  the whole logical line leaves the note — text and the newline after it — in one
  undo step, so a line delete deletes the row instead of leaving a blank one
  behind, and cutting a blank line removes that blank row. The blank line at
  today's capture point is never cut: it is the place to write, not content.
  `ctrl-v` pastes the slot at the caret, replacing a selection, in one undo step.
- The text goes into the slot first, so `ctrl-v` works even when the terminal or
  the OS has no clipboard. Then the terminal's clipboard: OSC 52
  (`ESC]52;c;<base64>BEL`) through the driver. Then a native writer in a worker —
  `pbcopy`, else `wl-copy`, else `xclip -selection clipboard`, two-second timeout
  — which no frame ever awaits.
- Text over 100 KB (UTF-8 bytes), a driver that refuses the write, or a failing
  native writer each copy inside helm only, and the footer says exactly
  `copied inside helm · terminal clipboard skipped`. A successful copy says
  `copied · ctrl-v pastes`; a cut says `cut · ctrl-z undoes`; a paste that works
  says nothing; an empty slot says `clipboard is empty`.
- `ctrl-c` no longer quits. It is a priority binding, so the only place it still
  exits is the `needs 60×18` resize notice.
- The terminal's own bracketed paste still arrives as typing at the caret;
  helm's `ctrl-v` is the internal slot, not the system clipboard.

The keys card teaches `ctrl-a alt-a`, `ctrl-c ctrl-x`, `ctrl-v`, `ctrl-←/→`,
`ctrl-backspace` and `ctrl-↑/↓`, so none of this needs the manual.

### Mouse

The mouse is a shortcut, never the only way. A click places the caret on the
cell under the pointer and clears any selection; a drag selects from the
mouse-down cell as `shift+arrow` would; a double-click selects the word under
the pointer (`Buffer.select_word`, the same word rule as `ctrl-←/→`);
a `shift+click` extends the selection to the pointer — from the anchor, or from
the caret when there is none; the wheel moves the caret three visual rows, so
the viewport follows.

The cell is mapped through the frame's own row map — `Frame.rows`, one
`FrameRow` per visible note row with the exact cell of its first code point and
its hanging indent — so a click never re-wraps the line and never lands inside a
wide glyph: the caret goes before the cluster, a cell in the hanging indent maps
to the row's first character, and a cell past the row's last glyph maps to its
end. A cell outside the note column — the header, the sticky marker, the rail,
the strip, the footer, the outer padding or the gutter — is inert.

`shift+drag` is the terminal's own selection and helm never claims it: the drag
extends nothing on helm's side, and the terminal draws and copies what it always
did. Textual's own selectable-text layer is off (`ALLOW_SELECT = False`), so
there is one slab on screen and helm paints it.

The mouse is inert in every state that owns the keyboard or has no note on
screen: a read-only note, the keys card, an open search band, and the resize
notice. There is no hover state and no context menu. Nothing is mouse-only:
click is the arrows, drag is `shift+arrow`, the word is a `ctrl-←/→` walk
selected with `ctrl+shift-←/→`, and the wheel is three `↓`;
`tests/test_mouse_v05.py` walks both paths to the same caret and the same
selection.

---

## The screen

Three sizes, one frame. The note owns the width; the rail is a right margin at
≥108 terminal columns and a two-to-three-row `NEXT` strip below that. Everything
below is real output of `helm --demo --preview WxH` with the padding trimmed.

### 60×18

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

The note gets 10 rows, the rail collapses to a two-row `NEXT` strip, and the
footer wraps onto two lines. The viewport opens at the end of the note, so
today's marker is scrolled out and the sticky marker names the day at the top
of the viewport; `ctrl-t today` sits beside it.

### 80×24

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

This is the reference size: one screen, one column, the note obviously first.
The note gets 15 lines and the strip grows to three rows. The older day fills
the top of the viewport and today's block, ending on the capture line, fills
the bottom.

### 120×40

```text
  helm                                                                                               fri 4 dec · 13:14
  ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
                                                                                                          ctrl-t today
    ## wed 25 nov                                                                │  OVERDUE
    - [ ] read CSAPP ch 3 · 9d                                                   │  3d late     renew passport
    - [ ] clean the desk · 9d                                                    │
    - [x] reply to the recruiter                                                 │  TODAY
                                                                                 │  14:00       dentist
    ## fri 04 dec                                                                │  all day     apply to one job
    - [ ] apply to one job today                                                 │
    - [ ] dentist today 14:00 #health                                            │  NEXT
    read the attention paper, take notes                                         │  sat 10:00   standup
    - [ ] renew passport 2026-12-01                                              │  mon 18:00   gym
    - [x] ship the parser fix                                                    │  14 dec      passport photo
    - [ ] gym every mon,wed 18:00                                                │
    - [ ] standup sat 10:00                                                      │  LATER
    - [ ] passport photo 2026-12-14                                              │  jan         taxes
    - [ ] taxes 2027-01-13                                                       │
  ▌ type here                                                                    │  STALE
    ## archive                                                                   │  9d          read CSAPP ch 3
    - [ ] an old thing, archived                                                 │  9d          clean the desk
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
                                                                                 │
  ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
  ctrl-d done  ctrl-f find  ctrl-r rescue  ctrl-g archive  ctrl-n next  ctrl-z undo  ctrl-/ keys  ctrl-q quit
```

The rail becomes a 36-column right margin with labelled sections and the note
gets 35 lines. The divider is one faint `│`, not a border. Rows are dim
metadata, titles are body; the accent appears only on the cursor bar and times.
The capture line is the row directly above `## archive`.

### Anatomy

- **Header.** `helm` bold left; `thu 3 dec · 09:41` muted right (the
  chrome date is unpadded; the note's `## thu 03 dec` is not). One faint
  rule.
- **Sticky marker.** The day of the section at the top of the viewport, plus
  `ctrl-t today` on the right. It never scrolls.
- **Note.** One column with a one-cell cursor gutter (`▌` accent on the current
  line). Checkbox brackets are faint, titles body, dates muted, tags faint, done
  lines struck and muted. A selection is a graphite slab behind the text, never
  a hue, and the caret keeps the accent. A wrapped task row hangs under its text,
  not under its dash. No line numbers, no fold markers. The note reads
  top-down; the viewport opens at its end, on today's capture line.
- **Rail.** `OVERDUE` / `TODAY` / `NEXT` / `LATER` / `STALE` labels in uppercase
  muted; rows are `when  title` with the time in accent. Below 108 columns it is
  a `NEXT` strip instead of a panel.
- **Footer.** Keys in bold body, labels muted: six keys at 60 and 80, eight at
  120 (`ctrl-g archive` replaces `ctrl-t today`, which the sticky marker keeps).
  A footer answer to an action takes the keys' place for a moment and never
  stacks.

**v0.5.0.** The note reads top-down: oldest day first, today's block last, the
capture line the last line of that block, `## archive` at the very bottom. The
frames above are real output of this build, so they open at the end of the note
and the sticky marker names the day at the top of the viewport; `ctrl-t` goes
back to today's capture line. Prose wraps by word, a selection is painted, undo
is by typed run, and copy/cut/paste reach the terminal's clipboard; the frames
above are unchanged by all of it, because a frame with no selection is
byte-identical to the one before the slab existed.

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
| no note yet | today's marker, the ghost `type here` on the empty capture line under it; rail `no dates yet — add one to a line` |
| prose only | rail `no dates — ctrl-d makes a task` |
| nothing left today (everything open is done) | rail `nothing due today` |
| no search hits | `no match · esc`; under three characters, no message |
| paste with nothing copied | footer `clipboard is empty`; the note is unchanged |
| file unreadable | body is `note unavailable · ctrl-l retry` and the `~`-shortened path; no ghost, no caret, no rail |
| below 60×18 | the resize notice, padded to the real size |

---

## Keys

Printable keys type. Actions are `ctrl`/`alt` chords; there is no insert,
normal, or command mode, and no `:` prompt.

| Key | Action |
|---|---|
| printable | insert at the caret; replaces the selection |
| `enter` | newline below the caret, everywhere, continuing an indent as spaces; on the capture line the text stays above and the new blank line becomes the capture line |
| `backspace` `delete` | delete before / after the caret, or the selection |
| `tab` | two spaces (never moves focus) |
| `↑ ↓ ← →` / `alt-↑ ↓` | one visual row or code point / six rows |
| `pgup` `pgdn` | one viewport, less a three-row overlap |
| `home` `end` / `ctrl-home` `ctrl-end` | first non-blank then column 0 / logical line end; `ctrl-` note start and end |
| `shift-arrow` `shift-home` `shift-end` | extend the selection by a character or to the line ends |
| `ctrl-← →` / `ctrl-shift-← →` | word left/right / extend by a word |
| `ctrl-↑ ↓` / `ctrl-shift-↑ ↓` | paragraph up/down / extend by a paragraph |
| `ctrl-backspace` / `alt-backspace` | delete the word before the caret, one step |
| `ctrl-delete` | delete the word after the caret, one step |
| `ctrl-a` / `alt-a` | select the whole note / select the logical line |
| `ctrl-c` `ctrl-x` `ctrl-v` | copy / cut / paste; with nothing selected, copy or cut the whole logical line, and a cut removes the row |
| `ctrl-d` | complete / uncomplete; on a plain line, promote to `- [ ]` first and say `promoted · ctrl-d completes` |
| `ctrl-r` | rescue: move a stale line to today and add `today`; re-date a future line to today; on a plain line say `nothing to rescue` |
| `ctrl-shift-r` / `alt-r` / `ctrl-g` | archive / unarchive under `## archive` |
| `ctrl-f` | find; `enter` next, `shift-enter` previous, `esc` close and select the hit |
| `ctrl-t` `ctrl-n` | jump to today's capture line at the end / next rail row |
| `ctrl-z` `ctrl-shift-z` / `alt-z` / `ctrl-y` | undo / redo |
| `ctrl-s` `ctrl-q` | save now (autosave is on) / quit; while a save conflict is open, `ctrl-s` asks again and `ctrl-q` does not exit |
| `ctrl-o` | overwrite the changed file with this buffer, once, explicitly |
| `ctrl-l` | reload the file when it changed on disk and the buffer is clean; in a save conflict, take their file and discard yours |
| `ctrl-/` / `F1` | one static keys card; any key closes it |
| `esc` | close the transient, clear the selection |

The mouse adds no key and no action: click, drag, double-click, shift-click and
the wheel each repeat a row of this table.

`ctrl-d` is the only key that does two different things to a line, and the
footer calls it `done`. Shifted `ctrl` chords are only encoded by
Kitty/Ghostty/WezTerm-class terminals. Where a chord has a fallback it is an
`alt` spelling (`alt-r`, `alt-z`, `alt-a`, `alt-backspace`) or `F1` for the
card; the shifted motions (`ctrl-shift-arrow`, `ctrl-shift-↑/↓`) have none, and
nothing in the core loop depends on them.

The keys card names every action at every size, not every chord. It is 24 rows
of `key · label`, two columns with a 15-cell key column at 60, 80 and 120, and
`any key closes` shares the title row at 60. Extend is one action, so
`shift-arrow` stands for `shift-home`, `shift-end`, `ctrl-shift-←/→` and
`ctrl-shift-↑/↓` — each is the same extend over a different range, and
`shift-arrow` alone reaches it without a shifted `ctrl` chord. The standard
`backspace`, `delete`, `ctrl-home` and `ctrl-end` have no row of their own. No
row is dropped and no label is truncated at any size.

`ctrl-g` archives/unarchives and `ctrl-y` redoes: one chord each that every
terminal encodes. `alt` chords are dispatched before the printable branch, and
an unhandled `alt+letter` is swallowed rather than typed. `ctrl-c` copies; it no
longer quits anywhere outside the resize notice. Autosave is the 400 ms debounce
plus a maximum interval: a dirty note is flushed at least once a second even
while typing continues, and `SIGTERM`/`SIGHUP`/`SIGINT` save synchronously and
restore the terminal and the caret shape before exit.

### Search

Incremental, case-insensitive, literal, in memory. Queries shorter than 3
characters do nothing. Debounce 120 ms. No regex, no filters, no syntax. The
band sits under the header: `find dentist█  1/1`. With two or more hits the band
appends `enter next · shift-enter prev`, so the second hit is discoverable
without the keys card. Non-matching lines dim in
place: a dimmed line is muted (`#9AA0AA`, 7.44:1), never faint, so it stays
readable while the hits keep body weight; the rail narrows with the search. The
current hit keeps body weight and
the `▌` stays the only accent on its line. While the band is open it owns the
keyboard: printable keys and paste go to the query, the note does not change,
and no selection slab is painted. `esc` closes the band and lands the cursor on
the current hit with its text selected; zero hits returns the cursor to where
search opened.

At 50k lines a plain Python scan is 5.0–5.5 ms p95 across three queries (20
runs each), inside the 120 ms debounce, so there is no index to keep in sync.
SQLite FTS5 remains the escape hatch past ~100k lines.

---

## CLI

The screen is the product. The CLI exists for three honest jobs and nothing
else.

| Command | Effect |
|---|---|
| `helm` | Open the note. Without a TTY, print the path and a hint instead |
| `helm add "dentist fri 14:00"` | Write the same line the TUI writes, at today's capture line: the end of today's block |
| `helm --demo --preview 60x18\|80x24\|120x40` | Print a real frame and exit: exactly 18/24/40 plain lines, none wider than the width |
| `helm --dump-note` | Print the note model as JSON: `path` plus every line's raw text and parsed fields |
| `helm --version` | `helm 0.5.0` |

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

The first v0.5 open of a newest-first note is a write of its own: the reordered
buffer is saved once from a worker, through the same atomic replace and the same
`NoteChangedOnDisk` guard as any other save. A write that fails leaves the file
untouched, keeps the chronological note in memory and says `note reordered in
memory · not saved`. Opening a chronological note never rewrites it. `helm add`
takes the same path: a newest-first note is reordered and the new line written
in one save.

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

Measured on the build machine at 50,000 lines: one
`bench_note.py --lines 50000` run on 2026-12-04 with no other work running,
which exited 0 (every budget met):

| Metric | Budget | Measured |
|---|---|---|
| Note open (`bench_note.py`) | < 350 ms | 48.5 ms |
| Frame compose | < 3 ms p95 | 0.258 ms p95 (p50 0.233) |
| RSS after open | < 80 MB | 53.2 MB |
| Rail build, 50k lines | off the UI thread | 311.5 ms, in a worker |
| Render cache build, 50k lines | off the UI thread | 693.7 ms, in the same worker |
| Typing echo, line 1 and last line | < 16.7 ms p95 | 0.269 ms / 0.255 ms p95 |
| Typing echo at 120×40 (panel) | < 16.7 ms p95 | 0.906 ms / 0.943 ms p95 |

A burst of keystrokes is coalesced into one paint of the latest buffer state:
the request is made per edit, the frame is composed at paint time, and an
intermediate frame can never win. That is why the caret's row is current after
a 400-line burst and why the visible slice, not the document, is re-wrapped.

A cold `helm --demo --preview 80x24` — a Python process that imports `rich` and
the note modules but not Textual — took 54–66 ms wall in three runs; the app
path also imports Textual and the Textual shell. The budget is < 350 ms to first
frame, and `bench_note.py` measures the model-level open above at 48.5 ms.

`render_frame` never raises for width ≥ 60 and height ≥ 18, returns exactly
`height` lines, and no line exceeds `width` cells. CJK and emoji are measured in
terminal cells, not code points. The terminal is restored on every exit path.

---

## Scope

**v0.4:** one note, one writer, the modeless buffer, the rail
projection, exact frames at 60×18 / 80×24 / 120×40, search, rescue, archive,
recurrence via `@done`, autosave, the real-TTY check, the 50k bench, and a
three-command CLI.

**v0.4.1:** the boundary release from the four human reviews.
A failed load is read-only and never written; a changed file is refused before
a byte is replaced; autosave flushes on a one-second maximum and on
`SIGTERM`/`SIGHUP`/`SIGINT`; control bytes and tabs never reach a frame; ZWJ,
ZWNJ, U+2028 and combining text round-trip; `alt+r`/`alt+z` work on ordinary
terminals beside `ctrl-g`/`ctrl-y`; bracketed paste keeps its shape; typing at
50k lines is O(visible); wide lines wrap by cells; and the design pass gives
the note the only body-weight text while the accent lives on the cursor and
today's time.

**v0.4.2:** the first-ten-minutes release from the three cold
passes. A save conflict is a choice, never a loss (`ctrl-l` / `ctrl-o` / `esc`,
and `ctrl-q` refuses); a burst of typing paints the latest frame; the last line
of 50k types like the first at both widths; done lines, the unreadable path and
search hits are readable and the caret keeps the accent; `ctrl-n` walks a strip
that follows it; the 60-column keys card shows every key; every empty state
fits and tells the truth; the copy is plain; find teaches its own next step;
archive and undo keep the reader's place; rescue reports what it did; and a
block pasted at the capture line leaves a capture line (reversed in v0.5).

**v0.5.0 (this release):** two halves. The model pivot: the note is
chronological — oldest day first, today's block last, the capture line the last
line of that block, `## archive` at the very bottom. `enter` is a plain newline
below the caret everywhere; the 0.4.2 commit-and-open-above rule and its paste
rule are removed, and a paste inserts at the caret. A newest-first note is
reordered once on first open, in memory first and then in one atomic write, with
no backup and no second store. The CLI and the rail are unchanged.

The editor-feel half: word-aware soft wrap with one implementation behind the
caret, the screen and the row map; a painted graphite selection that keeps the
accent on the caret; undo by typed run with a seam rule and no clock; a steady
bar caret, shown on the caret's own cell and hidden wherever no note caret owns
the screen, restored on every exit path; word motion and word delete (with
`alt-backspace`); paragraph motion on `ctrl-↑/↓`; logical Home/End with the
first-non-blank toggle; `ctrl-a` select all and `alt-a` select line (a
deliberate break of the 0.4.2 binding); auto-indent on `enter`; copy, cut and
paste through OSC 52, a best-effort native fallback and one internal slot, with
`ctrl-c` no longer quitting outside the resize notice and a no-selection
`ctrl-x` removing the whole logical line; a hanging indent for
wrapped task rows; a scroll margin of two rows on the ten-row body and three on
the taller ones, collapsing at the ends; and a mouse that clicks, drags,
double-clicks, shift-clicks and wheels through the same row map, every action
also a key. The keys card names every action at 60, 80 and 120.

**Cut and never coming back by the back door:** timer, focus score, NOW hero,
and never a receipt, a sparkline, a week chart, weather or a command palette;
never item states, a tags UI, a seeded nudge, notes/inbox, a second capture
surface, separate archive files, or calendar/task CLI aliases.

**Next, only if it serves the brief:** FTS5 behind the same in-memory search
interface when the note passes ~100k lines.

Every feature must pass: *does this help me write the next line and find the one
that matters, in under 10 seconds?*
