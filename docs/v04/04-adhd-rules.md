# v0.4 — ADHD rules

Five rules for the one big note that sorts itself. Each rule names the failure it
prevents, the concrete thing on screen, and the anti-pattern. If a proposed
feature breaks a rule, it does not ship.

The user: tasks live in their head, starts late morning, abandons tools that feel
like homework, compares this to opening Instagram, not to a productivity app.

---

## 1. Capture is typing. Nothing else.

**Rule.** `helm` opens with the cursor already in the note. The first keystroke is
the first character of a thought. There is no "new item" gesture, no dialog, no
mode, no field to tab into.

**Prevents.** Capture friction. Every step between "I remembered it" and "it is
written" loses items — a keypress, a prompt, a schema question, a blank form.
Memory lives about 20 seconds; the tool must not spend them.

**On screen.** Top of the note, line one, cursor blinking. The line is plain text:
`call the dentist tomorrow 14:00` is one keystroke stream. `enter` commits and the
line sorts into the rail; `esc` leaves the cursor where it is, it does not throw
the thought away. No date, no tag, no estimate required — a bare sentence is a
valid task.

**Never.** "Add item" flows. A modal, a picker, a "what kind is this?" question,
or a key you must remember before you may type.

---

## 2. The frame never changes, and it is never empty.

**Rule.** Same layout every open: clock, note, rail. The note is pre-filled with
what you wrote last — not a blank canvas and not a fresh start. Empty is a state
the screen designs for, not a state it shows you.

**Prevents.** Blank-page paralysis (a cursor on nothing is a decision you have to
make) *and* the pull toward novelty (a new theme, pane, or mode is more
interesting than the item you were avoiding).

**On screen.** With zero notes, line one carries a muted ghost: `type anything —
it sorts itself`. Below it, `nothing waiting · that is allowed`. The rail still
shows its labels so the shape is familiar. There is no welcome screen, no changelog,
no "what's new", no theme, no layout that rearranges itself. The only motion is
the cursor and the clock.

**Never.** Onboarding tours, "v0.4 is here" banners, configurable panes, or an
empty state that congratulates you for having nothing.

---

## 3. Seven things exist at once, and one of them is next.

**Rule.** The sorted rail shows a hard maximum of seven lines: one `NOW`, then the
nearest dated items, then one `WAITING`. Everything else is behind `/`. A long
note is allowed; a long *screen* is not.

**Prevents.** Overwhelm from a long list. A wall of 40 open loops reads as "you are
behind" and triggers shutdown or scrolling-as-avoidance. A short list reads as
"pick one".

**On screen.** `NOW` is the single highest-scoring line, marked with the accent
`▌`. It is chosen by date and age, never by an LLM, and it is the only bold line.
The rail ends with `+23 more · / search` in faint. `/` filters the whole note;
`esc` returns. The note pane scrolls; the rail does not grow.

**Never.** A scrollable task list you are expected to survey. Counts of open items
("23 tasks") — the number is the overwhelm.

---

## 4. Time is on screen and always in human words.

**Rule.** The clock is always in the header, and every date resolves to a phrase:
`in 2h10`, `now`, `40m ago`, `tomorrow 14:00`. Never a raw timestamp to decode.

**Prevents.** Time blindness. `2026-12-03T14:00` is arithmetic; `in 2h10` is a
fact you can act on. Without it, "later" silently becomes "never" and the 10:00
thing gets noticed at 15:00.

**On screen.** Header: `thu 03 dec · 09:41`. A reminder reads `10:00 · in 19m`.
When it lands it flips to `now` in accent and moves to the top of the rail. When it
passes it reads `· 40m ago` in muted — a fact, not an alarm. After midnight the
header changes day and yesterday's checked lines fold into one collapsed
`done yesterday · 4` line.

**Never.** Red overdue badges, countdown timers, or a notification that interrupts
whatever you were doing.

---

## 5. Nothing disappears. Nothing is scolded.

**Rule.** A line stays visible until you decide what it is. Stale items do not sink,
grey out, or vanish — they collect in `WAITING` with their age stated plainly, and
one `R` review offers three exits: done, waiting, drop.

**Prevents.** Object permanence loss (out of sight is gone, so un-surfaced work
silently dies) *and* shame (a red "12 days overdue" makes the app an accuser, and
an accuser gets closed).

**On screen.** `WAITING` shows at most three lines as `12d · renew passport` in
muted, with no color. `R` opens a rescue band, one line at a time:
`still true?  x done  w waiting  d drop  esc later`. It never shows a total, never
asks why, and ends with `nothing else is waiting on you`. Checking a line strikes
it through and dims it in place — no score, no streak, no receipt.

**Never.** Streaks, weekly completion charts, "you haven't opened helm in 4 days",
or auto-archiving anything you did not archive.

---

## First 10 seconds

1. **0.0s** — terminal opens, `helm`. Frame is painted from local SQLite in under
   150 ms. No spinner, no network wait.
2. **0.2s** — clock top right, `thu 03 dec · 09:41`. Cursor blinking on line one of
   the note, which already holds last night's line.
3. **0.5s** — the rail is already there: one accent `▌` line under `NOW` —
   `20 min · apply to one job · in 19m`. That is the whole decision.
4. **1.0s** — the user either types (rule 1), or reads one line and acts.
5. **1.5s** — typing: `email prof about extension` → `enter`. The line appears at
   the top of the note in muted-until-sorted style, then files itself under
   `TODAY`/`LATER` in the rail with no further input.
6. **8.0s** — the user presses `x` on the `NOW` line, or `enter` on it to edit.
7. **10.0s** — one visible action is done: the line is struck through and dimmed in
   place, and the next `NOW` moved up into the accent. No confirmation, no score.

The app has asked for exactly one thing: type, or check one line.

---

## Do not add

1. **A focus timer / pomodoro.** A clock you must start is a mode, and a mode is a
   thing to fail. The note is the timer: `in 19m` and `now` already tell the truth.
2. **Streaks, "days active", completion counts.** Any number that can go down makes
   the note a report card. Checked lines dim; that is the entire reward.
3. **Tags, projects, priorities, nested pages.** Sorting is the feature; making the
   user design a taxonomy is homework, and homework is what got the last four apps
   deleted.
4. **An AI "plan my day" / coach / summary.** A second surface to read before acting,
   plus a daily dose of novelty. The rail picks one line deterministically; the
   reason is one muted phrase, not a paragraph.
5. **Themes, plugins, a config screen, a dashboard pane.** Every one is a reason to
   open the app and not use it. One accent, one layout, four keys, forever.
