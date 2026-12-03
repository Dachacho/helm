# v0.4 — visual directions: the note and its rail

One note at the top, a sorted view of it beside or above. No timer, no coach, no
dashboard, no modes. Each frame below is exactly N columns by N rows, padded to the
cell; ASCII plus `─ ▌ │ ○ ◐ ◌ ✓ · ▏ ↻ →`. Append-at-top is the `▏` cursor line;
`[ ]` is what you type, `○` is what the rail reads back; `↻` marks a line that
returns; `/ find` is search; `review` is the rescue line; the footer is the whole
keymap.

## 1. Palette

| Token | Hex | Use | Contrast |
|---|---|---|---|
| `bg` | `#0B0C0E` | screen, the note's paper | 15.8:1 against `text` |
| `panel` | `#16181D` | the rail band and the rescue strip only | 1.10:1 vs `bg` — a band, never a box |
| `text` | `#E9E7E0` | note lines, titles, the cursor bar | 15.8:1 on `bg` |
| `muted` | `#9AA0AA` | times, counts, keys, section labels | 7.4:1 on `bg` — quiet, still readable |
| `faint` | `#555B66` | rules, `│`, done text, padding | 2.9:1 on `bg` — rules and struck text only; already the value in `theme.py` |
| `accent` | `#E5B567` | cursor, `▌`, `↻`, now-lines, `✓` | 10.4:1 on `bg` |
| `danger` | `#E06C75` | overdue `!`, the review count | 6.1:1 on `bg` |

Seven tokens: five grays, one accent, one alarm. Two changes from v0.3, one line
each. `success` (`#8FBF7F`) is dropped — finishing is `✓` in faint plus a
strikethrough, and a second green made "done" look like a reward. `faint` stays
`#555B66` (the value already in `theme.py`; the `#3A3F47` in the older
`DESIGN.md` vanished at 60×18 in daylight). The accent stays exactly where it
was: it is the only warm thing on screen and the note needs no help being the
product.

## 2. Three directions

### A — note full-bleed, rail as a right gutter

The rail never leaves. It takes 15 / 20 / 38 columns and the note gives them up at
every size. The gutter is quiet: a date label, a box, a title. No panel, no border,
no counts except the day totals; the rescue numbers live on their own line above
the keys.

**60×18**

```text
  helm                         thu 03 dec · 09:41   / find
  ────────────────────────────────────────────────────────

  NOTE                     append at top │ TODAY         3
  ▏ type a line · it sorts itself        │ ○ 09:00 standup
  ask nika for the referral · fri        │ ○ 14:00 dentist
  [ ] dentist 12 dec 14:00 #health       │ ↻ 18:00 gym
  [ ] apply to 2 jobs ↻ daily            │
  [x] read csapp ch3                     │ TOMORROW      1
  [ ] taxes 2027-03-01                   │ ○ 10:00 coffee
  [ ] renew passport · someday           │ SAT 12 DEC    1
  [ ] gym every mon,wed 18:00            │ ○ passport
  ship the v0.4 note                     │ LATER         2
  idea: the note is the app              │ ○ 01 mar taxes
                                         │ REVIEW        2
  ────────────────────────────────────────────────────────
  review  3 older than 30d · 2 undated   r rescue
  a append  space check  / find  r rescue  ? keys  q quit
```

**80×24**

```text
  helm                                             thu 03 dec · 09:41   / find
  ────────────────────────────────────────────────────────────────────────────

  NOTE                                    append at top │ TODAY              3
  ▏ type a line — it sorts itself                       │ ○ 09:00  standup
  ask nika for the referral link · fri                  │ ○ 14:00  dentist
  [ ] dentist 12 dec 14:00 #health                      │ ↻ 18:00  gym mon,wed
  [ ] apply to 2 jobs ↻ daily                           │
  [x] read csapp ch3 · yesterday                        │ TOMORROW           1
  [ ] taxes 2027-03-01                                  │ ○ 10:00  coffee nika
  [ ] renew passport · someday                          │ SAT 12 DEC         1
  [ ] gym every mon,wed 18:00                           │ ○ renew passport
  ship the v0.4 note — one screen, no modes             │
  idea: the note is the app, the rail is a view         │ LATER              2
  [ ] write the v0.4 spec — one note, no timer          │ ○ 01 mar  taxes
  [ ] email the recruiter back · fri                    │ ○ ship the v0.4 note
  standup: parser merged, tests green                   │
  [ ] read the parser diff again                        │ REVIEW             2
                                                        │ ! taxes · 12d over
  (end of note · 21 nov)                                │

  ────────────────────────────────────────────────────────────────────────────
  review  3 older than 30d · 2 undated · 1 repeating skipped   r rescue
  a append  ⏎ edit  space check  / find  r rescue  : cmd  ? keys  q quit
```

**120×40**

```text
  helm                                                                                     thu 03 dec · 09:41   / find
  ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

  NOTE                                                          append at top │ TODAY                                3
  ▏ type a line — it sorts itself, dates become reminders                     │ ○  09:00  standup                  30m
  ask nika for the referral link · friday                                     │ ○  14:00  dentist  #health         60m
  [ ] dentist 12 dec 14:00 #health                                            │ ↻  18:00  gym · mon,wed            45m
  [ ] apply to 2 jobs ↻ daily                                                 │
  [x] read csapp ch3 · yesterday                                              │ TOMORROW                             1
  [ ] taxes 2027-03-01                                                        │ ○  10:00  coffee with nika         60m
  [ ] renew passport · someday                                                │
  [ ] gym every mon,wed 18:00                                                 │ SAT 12 DEC                           1
  ship the v0.4 note — one screen, no modes                                   │ ○  renew passport              all day
                                                                              │
  idea: the note is the app, the rail is a view                               │ LATER                                2
  [ ] write the v0.4 spec — one note, no timer                                │ ○  01 mar  taxes
  [ ] email the recruiter back · fri                                          │ ○  ship the v0.4 note
  standup notes: parser merged, tests green                                   │
  [ ] read the parser diff again                                              │ REVIEW                               3
                                                                              │ !  taxes · 12d over       since nov 21
  [ ] book the dentist for real this time                                     │ ·  renew passport · 30d        someday
  [ ] ask about the referral bonus                                            │ ·  read csapp ch3          done 2d ago
  the note sorts by date, then by nothing                                     │
  [x] reply to the recruiter                                                  │ DONE TODAY                           1
  [ ] update the README screenshot                                            │ ✓  reply to the recruiter        12:04
  [ ] fix the g G jump                                                        │
                                                                              │ 12 open · 1 done today
  [ ] check the parser edge cases                                             │
  [ ] standup notes into the note                                             │
  wrote: keep the rail minimal at 60                                          │
                                                                              │
  (end of note · 21 nov)                                                      │
                                                                              │
                                                                              │


  ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
  review  3 older than 30d · 2 undated · 1 repeating you keep skipping   r rescue
  a append  ⏎ edit  space check  / find  r rescue  : cmd  ? keys  g G  q quit

```

### B — note left / rail right at wide, rail collapses to a footer strip at small

At 120 the rail is a real right panel with sections, times and the rescue action
inside it. At 80 and 60 it collapses into a two-line `RAIL`/`NEXT` strip above the
rule and the note takes the full width back. The strip keeps counts, not items.

**60×18**

```text
  helm                         thu 03 dec · 09:41   / find
  ────────────────────────────────────────────────────────

  NOTE                                    9 lines · 7 open
  ▏ type a line — it sorts itself
  ask nika for the referral link · fri
  [ ] dentist 12 dec 14:00 #health
  [ ] apply to 2 jobs ↻ daily
  [x] read csapp ch3 · yesterday
  [ ] taxes 2027-03-01
  [ ] renew passport · someday
  [ ] gym every mon,wed 18:00
  ship the v0.4 note

  RAIL   3 today · 2 soon · 4 later · 2 review
  ────────────────────────────────────────────────────────
  review  3 older than 30d · 2 undated   r rescue
  a append  space check  / find  r rescue  ? keys  q quit
```

**80×24**

```text
  helm                                             thu 03 dec · 09:41   / find
  ────────────────────────────────────────────────────────────────────────────

  NOTE                                        13 lines · 7 open · 1 done today
  ▏ type a line — it sorts itself, dates become reminders
  ask nika for the referral link · fri
  [ ] dentist 12 dec 14:00 #health
  [ ] apply to 2 jobs ↻ daily
  [x] read csapp ch3 · yesterday
  [ ] taxes 2027-03-01
  [ ] renew passport · someday
  [ ] gym every mon,wed 18:00
  ship the v0.4 note — one screen, no modes
  idea: the note is the app, the rail is a view
  [ ] write the v0.4 spec — one note, no timer
  [ ] email the recruiter back · fri
  standup: parser merged, tests green

  RAIL   3 today · 2 soon · 4 later · 2 review
  NEXT   09:00 standup · 14:00 dentist · ↻ 18:00 gym

  ────────────────────────────────────────────────────────────────────────────
  review  3 older than 30d · 2 undated · 1 repeating skipped   r rescue
  a append  ⏎ edit  space check  / find  r rescue  : cmd  ? keys  q quit
```

**120×40**

```text
  helm                                                                                     thu 03 dec · 09:41   / find
  ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

  NOTE                                                    append at top │ RAIL                                  7 open
  ▏ type a line — it sorts itself, dates become reminders               │ TODAY                                      3
  ask nika for the referral link · friday                               │ ○  09:00  standup                        30m
  [ ] dentist 12 dec 14:00 #health                                      │ ○  14:00  dentist  #health               60m
  [ ] apply to 2 jobs ↻ daily                                           │ ↻  18:00  gym · mon,wed                  45m
  [x] read csapp ch3 · yesterday                                        │
  [ ] taxes 2027-03-01                                                  │ TOMORROW                                   1
  [ ] renew passport · someday                                          │ ○  10:00  coffee with nika               60m
  [ ] gym every mon,wed 18:00                                           │
  ship the v0.4 note — one screen, no modes                             │ SAT 12 DEC                                 1
                                                                        │ ○  renew passport                    all day
  idea: the note is the app, the rail is a view                         │
  [ ] write the v0.4 spec — one note, no timer                          │ LATER                                      2
  [ ] email the recruiter back · fri                                    │ ○  01 mar  taxes
  standup notes: parser merged, tests green                             │ ○  ship the v0.4 note
  [ ] read the parser diff again                                        │
                                                                        │ REVIEW                                     2
  [ ] book the dentist for real this time                               │ !  taxes · 12d over             since nov 21
  [ ] ask about the referral bonus                                      │ ·  renew passport · 30d              someday
  the note sorts by date, then by nothing                               │ r  rescue these
  [x] reply to the recruiter                                            │
  [ ] update the README screenshot                                      │ DONE TODAY                                 1
  [ ] fix the g G jump                                                  │ ✓  reply to the recruiter              12:04
                                                                        │
  [ ] check the parser edge cases                                       │ 12 open · 1 done today
  [ ] standup notes into the note                                       │
  wrote: keep the rail minimal at 60                                    │
                                                                        │
  (end of note · 21 nov)                                                │
                                                                        │
                                                                        │
                                                                        │


  ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
  review  3 older than 30d · 2 undated · 1 repeating you keep skipping   r rescue
  a append  ⏎ edit  space check  / find  r rescue  : cmd  ? keys  g G  q quit
```

### C — rail is a thin top band, note owns the screen

Two band lines at 60 and 80, three at 120: counts, the next sorted lines, then a
full-width note under a rule. The band is the only place the sort is visible; the
note owns every other row.

**60×18**

```text
  helm                         thu 03 dec · 09:41   / find
  ────────────────────────────────────────────────────────
  RAIL   3 today · 2 soon · 4 later · 2 review
  NEXT   09:00 standup · 14:00 dentist · ↻ 18:00 gym
  ────────────────────────────────────────────────────────
  ▏ type a line — it sorts itself
  ask nika for the referral link · fri
  [ ] dentist 12 dec 14:00 #health
  [ ] apply to 2 jobs ↻ daily
  [x] read csapp ch3 · yesterday
  [ ] taxes 2027-03-01
  [ ] renew passport · someday
  [ ] gym every mon,wed 18:00

  review  3 older than 30d · 2 undated   r rescue

  ────────────────────────────────────────────────────────
  a append  space check  / find  r rescue  ? keys  q quit
```

**80×24**

```text
  helm                                             thu 03 dec · 09:41   / find
  ────────────────────────────────────────────────────────────────────────────
  RAIL   3 today · 2 soon · 4 later · 2 review        7 open · 1 done today
  NEXT   09:00 standup · 14:00 dentist · ↻ 18:00 gym · 10:00 coffee nika
  ────────────────────────────────────────────────────────────────────────────
  ▏ type a line — it sorts itself, dates become reminders
  ask nika for the referral link · friday
  [ ] dentist 12 dec 14:00 #health
  [ ] apply to 2 jobs ↻ daily
  [x] read csapp ch3 · yesterday
  [ ] taxes 2027-03-01
  [ ] renew passport · someday
  [ ] gym every mon,wed 18:00
  ship the v0.4 note — one screen, no modes
  idea: the note is the app, the rail is a view
  [ ] write the v0.4 spec — one note, no timer
  [ ] email the recruiter back · fri
  standup notes: parser merged, tests green


  review  3 older than 30d · 2 undated · 1 repeating skipped   r rescue

  ────────────────────────────────────────────────────────────────────────────
  a append  ⏎ edit  space check  / find  r rescue  : cmd  ? keys  q quit
```

**120×40**

```text
  helm                                                                                     thu 03 dec · 09:41   / find
  ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
  RAIL   3 today · 2 soon · 4 later · 2 review                                  7 open · 1 done today
  NEXT   09:00 standup   ·   14:00 dentist   ·   ↻ 18:00 gym   ·   10:00 coffee with nika
  NOTE   append at top · the rail is only a view
  ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
  ▏ type a line — it sorts itself, dates become reminders
  ask nika for the referral link · friday
  [ ] dentist 12 dec 14:00 #health
  [ ] apply to 2 jobs ↻ daily
  [x] read csapp ch3 · yesterday
  [ ] taxes 2027-03-01
  [ ] renew passport · someday
  [ ] gym every mon,wed 18:00
  ship the v0.4 note — one screen, no modes

  idea: the note is the app, the rail is a view
  [ ] write the v0.4 spec — one note, no timer
  [ ] email the recruiter back · fri
  standup notes: parser merged, tests green
  [ ] read the parser diff again

  [ ] book the dentist for real this time
  [ ] ask about the referral bonus
  the note sorts by date, then by nothing
  [x] reply to the recruiter
  [ ] update the README screenshot
  [ ] fix the g G jump

  [ ] check the parser edge cases
  [ ] standup notes into the note
  wrote: keep the rail minimal at 60

  (end of note · 21 nov)



  ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
  review  3 older than 30d · 2 undated · 1 repeating you keep skipping   r rescue
  a append  ⏎ edit  space check  / find  r rescue  : cmd  ? keys  g G  q quit
```

## 3. Verdict

Build **B**. The note is the product, and B is the only direction where the note is
full width at the size you actually use — 60 and 80 columns, half a laptop screen —
while the sorted rail still earns a real panel at 120 where there is room to scan
it. A's failure mode is structural: it makes the note permanently narrower than the
rail's own content, so at 60×18 you type into a 38-column column and the "one big
note" is never big; worse, the gutter is always on, so a view that is supposed to be
derived ends up governing the paper. C's failure mode is the mirror image and easier
to see: it spends the scarcest resource, vertical rows, on a band that can never hold
more than a ticker, so review has no home and `NEXT` silently truncates — at 18 rows
the band eats an eighth of the screen to say "4 later". B's own risk is that the
strip at 60 is easy to ignore; that is survivable, because ignoring a summary costs
you nothing while the note itself still shows every date, box and `↻` it was typed
with.
