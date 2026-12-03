# 06 — Usage audit (shape, read-only)

Scope: `~/Desktop/helm` capture surfaces (`tasks.md`, `PROGRESS.md`, `inbox/`) and
`~/Desktop/research` (33 markdown files, 2,987 lines, 13 directories). Measured
2026-12-03. **Shape only** — no note content is reproduced, paraphrased, or stored
here. Counts and ratios only. Nothing was modified.

## Headline

**The corpus is a freshly scaffolded vault, not a usage history.** 97% of files
were last touched within two days, 100% within thirty days, and the whole tree is
25 commits old. So the *structural* conventions below are real and worth designing
against, but **no conclusion about daily habits is supportable** — there is no old
data to be stale, no checked box to prove a completion flow, no date-prefixed line
to prove how the user marks "today". Treat this as a grammar sample, not a diary.

## Observed conventions

| Convention | Observed | Note |
|---|---|---|
| Note files | 33 (32 `.md`, 1 `.txt`) | 7 are ≤20 lines; 5 exceed 6 KB |
| Modified ≤2 days ago | 32/33 · **97%** | seeded, not lived-in |
| Modified >30 days ago | **0/33 · 0%** | recency signal unmeasurable |
| Files containing checkbox rows | 6/33 · 18% | 95 rows total |
| Checked rows (`[x]`) | **0/95 · 0%** | no completion evidence anywhere |
| Checkbox marker vocabulary | `- [ ]` in **95/95** | zero `*`, `+`, `[X]` variants |
| Nested / indented tasks | **0/95** | flat lists only |
| Task row length | median 6 words, 45 chars, max 87 | fits one line at 80 cols |
| Date-prefixed lines (`YYYY-MM-DD …`) | **0/2,150 · 0%** | dates are not inline |
| Dates in filenames | 2 files (`YYYY-MM-DD-<slug>.md`) | session + inbox convention |
| Date-stamped headings | 6 headings | the other place a date lives |
| `#tag` usage in notes | **1 line / 2,150** | tags are aspirational, not habitual |
| Recurrence words (`daily`/`weekly`/`every`) | 31 lines, 3 inside checkboxes | mostly prose, not scheduling |
| Bullet marker | dash in **542/542** | one marker, no mixing |
| Heading shape | 29/33 open with `# `; H2 188, H3 83 | headed documents, not flat streams |
| Line length | median 48, p90 111, **281 lines >100 chars**, 40 >200 | long prose lines are normal |
| Duplicate lines (normalized) | 52/1,812 · 2.9% | low; one full-file `.bak` copy |
| Rewrite vs append | `tasks.md`: 2 commits, +5/−1 lines | edited in place, not appended |
| Capture-surface sprawl | 3 progress-like files, 2 `inbox/` dirs, 1 `tasks.md`, 1 `.bak` | state is split |
| Empty/never-used surfaces | `research/archive`, `research/inbox` (README only), `research/notes` (README only) | planned capture never happened |
| Line-shape mix | prose 24%, bullet 21%, heading 15%, table 14%, `label: value` 13%, numbered 7%, **checkbox 4%** | checkbox is the *minority* form |

Two things this table is really saying: (1) the user writes **prose and bullets**,
and only occasionally a checkbox — a v0.4 that only understands `- [ ]` would see
4% of the note; (2) the designated task file is **4 lines / 62 bytes / 2 rows,
0 checked** — the current v0.3 task surface is already abandoned, which is the
strongest argument for the pivot.

## Three moments that make or break daily use

**1. The morning dump** — one thought arrives, where does it go?

| | |
|---|---|
| What the notes show | Capture is fragmented across 3 status files, 2 inbox dirs and a 4-line `tasks.md`; 2 of 3 `inbox/`-style dirs contain only a README. Nothing gets a second visit. |
| v0.4 must do | Make "type a line, it lands at the top of the one note" the entire entry cost — zero folder, zero filename, zero mode choice. Opening the app *is* the cursor. |
| What would kill it | Any required decision at capture time (which file, new note vs append, task vs note), or an insert that lands at the bottom so the newest thought is off-screen. |

**2. Mid-day, a line becomes real** — the date or the checkbox must not need editing.

| | |
|---|---|
| What the notes show | 0% of lines carry an inline date; dates live in a filename (2 files) or a heading (6). 0/95 boxes are checked, so no completion path has ever been exercised. Recurrence appears in 31 prose lines but only 3 task rows. |
| v0.4 must do | Parse date/`every`/`#tag` out of the *same* line the user typed, in place, with no syntax to learn; make checking a box a single keystroke that visibly moves the line to "done today" and, if recurring, re-materialises it with the next date. |
| What would kill it | Requiring a separate date field or a `/due` command; a check that only dims a line without moving it ("did it save?"); a recurring row that vanishes instead of returning, since the user's notes show recurrence is a *state of a sentence*, not a schedule object. |

**3. The weekly rescue** — what rotted, without a dashboard.

| | |
|---|---|
| What the notes show | Zero files older than 30 days, so staleness has never had to be faced; 2.9% duplicate lines and one manual `.bak` show edits are rewrites-with-backup, i.e. the user overwrites rather than prunes. Three overlapping progress files mean "what's stale" is currently unanswerable. |
| v0.4 must do | One review pass over the single note: group undated open lines by age, surface the oldest few, and offer keep / reschedule / delete inline. The review is a *filtered reading of the note*, not a new screen with its own state. |
| What would kill it | A stats dashboard, a streak, or a "stale count" badge with no action; a review that requires the user to file things into categories; adding a fourth status surface instead of collapsing the existing three. |

## Grammar fit — the five line shapes present on day one

Abstract templates only; `<…>` are placeholders, not extracted text.

1. **Checkbox line, bare** — the dominant task form (95 rows, 100% of boxes,
   median 6 words, no metadata at all):
   `- [ ] <Capitalised verb phrase>`
2. **Checkbox line with trailing schedule** — rare but must merge, not replace
   (3/95 carry recurrence, 2/95 a clock time, 0/95 a tag):
   `- [ ] <Verb phrase> <date-or-every-expression> [#<tag>]`
3. **Plain bullet** — 447 rows, the actual majority list form, semantically a
   task without a box; must be promotable to a checkbox in one keystroke:
   `- <noun or verb phrase>`
4. **Headed block** — 29/33 files open with `# `, 271 H2/H3 headings; the note is
   read in sections, so the parser must treat headings as boundaries, never as
   items:
   `# <Document title>` / `## <Sentence-case section label>`
5. **Label-value / dated line** — 279 rows use a `label: value` shape and dates
   appear only in filenames or headings; this is the edge the parser must not
   swallow:
   `<Label>: <value>` and `<YYYY-MM-DD>-<slug>.md` (filename-as-date)

Deferred but visible: numbered lists (146 rows), tables (295 rows). These should
render untouched and be *excluded* from the sorted rail on day one.

## Confidence

- **Low on habits, high on shape.** 33 files, 2 days of mtimes, 0 checked boxes
  and 0 inline dates mean I can describe the grammar but cannot claim how the user
  actually works on a normal Tuesday.
- **Could not see:** real message-level edit history (only 25 whole-file commits;
  `tasks.md` has just 2), any phone/notes app, any calendar, iCloud/Obsidian vaults
  outside `~/Desktop`, or `~/Documents` (empty of notes). Long-form private
  journaling was in scope to *skip*, and was skipped.
- **What would change the conclusion:** a real week of captured lines would settle
  whether prose dominates permanently (24% prose, 21% bullets today is a doc-vault
  artifact), whether dates are ever typed inline, and whether review actually
  happens. If a genuine corpus shows >30-day-old open lines, moment 3 becomes the
  primary design driver instead of moment 1.
- **Biggest risk to v0.4 from this data:** designing for the checkbox when the
  checkbox is 4% of lines. The note is prose, headings and plain bullets; the
  sorter must read all of them, and only *promote* to tasks.
