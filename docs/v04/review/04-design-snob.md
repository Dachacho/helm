# Review 04 — The Design Snob

**Verdict:** the frame is disciplined and the model is honest, but the light is in
the wrong places. The note is drowned by its own metadata, the rail is as loud as
the page it projects, and the one sentence that tells you what to do is the
faintest text on screen.

Grades: **visual hierarchy 6/10 · alignment & restraint 6/10 · copy 5/10 ·
empty states 4/10.**

Reviewed at 60×18, 80×24, 120×40 (`--demo --preview`, plain) and live in a real
pty at the same sizes plus 50×14. Palette measured against `#0B0C0E`. Every cell
count below is from `rich.cells.cell_len`, not eyeballed.

---

## The five-second test (80×24, cold)

1. The gold `▌` at the top of the block, immediately followed by
   `type a line — it sorts itself`.
2. The ten near-white lines under it — a wall of tasks, all equally important.
3. The gold footer, `ctrl-d done  ctrl-f find …` — the busiest colour on screen
   sits on the least important row.

Could I act without the footer? I would type, because the ghost says to. I would
not know what `NEXT  ! 3d` means, and nothing in the first glance says which of
those ten lines matters now. That is the gap: the screen looks like a *list*, not
like a *decision*.

---

## Exactness (this part is good)

| Size | Rows | Cells per row | Rule | Header / sticky end | Footer end |
|---|---|---|---|---|---|
| 60×18 | 18 | 60 on every line | 56 `─`, cols 2–57 | col 58 | cols 41 and 39 |
| 80×24 | 24 | 80 on every line | 76 `─`, cols 2–77 | col 78 | **col 80** |
| 120×40 | 40 | 120 on every line | 116 `─`, cols 2–117 | col 118 | col 107 |

- No overflow at any size; no line is wider than the terminal; both rules are the
  same width and share the same right edge as the header and sticky marker.
- The 120 rail is a real column: divider at cell 81 on all 35 body rows, `when`
  at 84, title at 96, every row.
- CJK and emoji never push a frame wider than the terminal (they are dropped
  instead — see blocker 2).
- Every row is space-padded to the exact width. Consistent, if wasteful on copy.

The one exception to the right edge is the 80 footer, which ends at cell 80 while
everything above it stops at 78. That is not a style choice; it is a two-cell
overhang on the reference size.

---

## Hierarchy

The note is the loudest thing by *area*, not by *treatment*.

- **The rail is not quieter.** At 120 the rail titles are the same `#E9E7E0` body
  colour as the note (`│  14:00       dentist`), and the section labels are
  **bold** uppercase (`  OVERDUE`, `  STALE`). The projection has the same voice
  as the source. A rail should whisper its structure and let the note carry the
  weight.
- **The accent is spent on chrome.** Measured accent runs: 8 at 60×18, 8 at
  80×24, 10 at 120×40. Of those, 6–8 are footer key names. The cursor bar is one
  cell; the footer is 105 cells of alternating gold and grey at 120. The eye goes
  to the bottom of the screen.
- **Times flip colour mid-screen.** In the note, `dentist today 14:00 #health`
  paints `14:00` muted `#9AA0AA`; in the rail the same time is accent `#E5B567`
  (`│  14:00       dentist`). The margin is warmer than the page.
- **The invitation is the faintest text.** `▌ type a line — it sorts itself` is
  `#555B66`: **2.86:1** on the paper, while the note body is 15.81:1. The one
  instruction on the first-run screen is below every accessibility floor.
- **Done and stale text is effectively gone.** The renderer emits
  `9;38;2;59;64;72` — strike + `#3B4048`, **1.88:1**. At 80×24, `- [x] ship the
  parser fix` is a rumour. Worse, an *open* stale task is painted the same way:
  `- [ ] read CSAPP ch 3 · 9d` in the note is 1.88:1 while its copy in the rail
  is 15.81:1. The record is fainter than the projection of the record.
- Rules at `#555B66` are fine at 2.86:1. Rules are not language.

---

## Alignment

- **120: the note has no gutter before the divider.** `text_width = 77`, so a
  full line can occupy cells 4–80 and the `│` is at 81: gap 0. Real frame:
  `  ▌ - [ ] alpha bravo charlie delta echo foxtrot golf hotel india juliet kilo lim│`
  and the wrap `  ▌ a …│`. Type a normal sentence at 120 and it touches the rule.
  It should stop two cells short.
- **80: the footer collides with the edge.**
  `  ctrl-d done  ctrl-f find  ctrl-r rescue  ctrl-n next  ctrl-/ keys  ctrl-q quit`
  is exactly 80 cells, so `quit` ends at column 80 while the rule ends at 78. It
  should be measured to `width - 4` and drop a key (or break) at 80.
- **60/80: the `NEXT` strip hangs.** Note text starts at column 4; strip rows put
  `when` at 8 and the title at 20 (`  NEXT  ! 3d        renew passport`). Four
  cells of unexplained indent with nothing above or below to align to.
- **60: the footer has no rule.** At 80 and 120 the second rule separates the
  footer; at 60 the strip, a blank row and two footer rows just stack. Same
  product, two different bottoms.
- **The keys card is not a table.** At 80×24 the entries are
  `type prints as you type`, `enter newline and capture`, `↑ ↓ ← → move`,
  `ctrl-shift-r/alt-r archive` — labels begin at columns 7, 8, 12 and 21. The one
  screen made of pairs does not align its pairs. At 120 it is 15 lines floating in
  the top-left of a 116-column body with the whole rail gone; at 60 it truncates
  its own labels (`ctrl-d done / reopen / pro…`, `ctrl-s save now (autosave …`)
  while wasting a second column.

---

## Copy

Read every string. Most are blunt and good; four are wrong or weak.

- Best line in the app: `nothing dated · ctrl-d turns a line into a task`. It
  names the state and the next key. Every empty state should be that good.
- `no match · esc` and `find dentist█  1/1` are exactly right.
- `nothing waiting · the note is the record` is a slogan where the other message
  is an instruction. It is also the state you reach by finishing work, so it is
  the one place a small reward is allowed. It is fine, barely.
- `NEXT  nothing dated · the note is the list` labels an empty section with a
  section name. Remove `NEXT` when there are no rows.
- `type a line — it sorts itself` is cute; at the caret it should say where the
  line goes. `type — it goes on top` says the thing the user needs.
- `type prints as you type` is not a key, and "prints" is wrong; drop the row or
  say `any key types`.
- `enter newline and capture` overpromises: `enter` only captures on today's
  top line.
- `ctrl-r rescue: move to today` uses the brief's internal noun. `move to today`
  is the whole meaning; `rescue` is the second word.
- `note unavailable · <path> · ctrl-l retry` puts the longest, least actionable
  thing in the middle. At 60×18 it renders as
  `note unavailable · /Users/mr.mgeli/helm.md · ctrl-l ret…` — the retry key is
  cut in half. At 80 with a real temp path the whole hint is gone:
  `note unavailable · /var/folders/…/probe-n…`. Action first, path second.
- Dates appear in three dialects on one screen: `thu 03 dec` (header, zero-padded
  lowercase), `2026-11-30` (note), `13 dec` / `jan` (rail). The first two are the
  user's text and cannot be changed; the header could at least be `thu 3 dec`.

---

## Empty states, judged as screens

1. **No note yet (60/80/120).** Date, then the same date again, then a ghost at
   2.86:1, then 9–34 blank rows. The rail says `nothing dated · the note is the
   list`; at 60 it is prefixed `NEXT`. At 120 the message is flush against the
   divider: `│nothing dated · the note is the list` — two cells left of every
   populated rail row (`│  OVERDUE`). First run reads as an empty file viewer,
   not an invitation.
2. **Prose only.** The best state: the note is populated, the rail says
   `nothing dated · ctrl-d turns a line into a task`. Correct and calm.
3. **Nothing left today.** `nothing waiting · the note is the record`, one dim
   `[x]` line at 1.88:1. Honest, but the "record" is nearly invisible.
4. **No search hits.** `find zzz█` at the left edge, `no match · esc` at the
   right edge, 58–100 cells of nothing between them; the whole note drops to
   `#555B66`. The screen goes dark to say "nothing", and the result is a dead
   end rather than a next step.
5. **Unreadable file.** A danger line that truncates its own recovery key, above
   a ghost that invites you to type into the file it just said it cannot read,
   above a rail that says `nothing dated`. Three messages, one of which is a
   trap.
6. **Below 60×18.** `needs 60x18 · this is 50x14` / `resize the window or press q`
   over 11 blank rows. Blunt and legible. The key is false.

---

## Defects

1. **[blocker] The below-minimum screen names a key that does not quit, and it
   writes into the note.** At 50×14 the only instruction is
   `  resize the window or press q`. In a real pty, `q` left the process running
   with the frame unchanged; after `ctrl-q` the note on disk was
   `## thu 03 dec` + `q`. In a modeless product `q` types, and the notice hides
   the typing. It should say `ctrl-q quit`, and no key should reach the buffer
   while the notice is up.
2. **[blocker] Wide (CJK/emoji) text is silently dropped at 80 and 120.** A
   54-code-point line that is 90 cells wide renders at 80×24 as one row,
   `  ▌ 读 编译器 第三章 以及 注意力 机制 的 论文 做 笔记 并且 整理 出 三个 问题`,
   and the remaining `明天 问 助教 谢谢` is not on screen, not wrapped, and not
   ellipsised. At 120×40 the same line runs into the rule and stops. The frame is
   exact; the note is not. Wrap by cells, always, and never let a visible line end
   without a wrap or a mark.
3. **[major] Done and stale lines are 1.88:1.** Frame: `    - [x] ship the parser
   fix` in `9;38;2;59;64;72` (`#3B4048`). Open stale lines get the same treatment:
   `    - [ ] read CSAPP ch 3 · 9d`. Done should be dim but readable (~4.5:1);
   stale should be a step quieter than body, not a step below the floor.
4. **[major] The ghost, checkbox brackets and tags are 2.86:1.** Frame:
   `  ▌ type a line — it sorts itself` in `#555B66`. The invitation cannot be the
   palest object on the page. Ghost should be muted `#9AA0AA`; faint belongs to
   rules and the divider only.
5. **[major] 120×40 has no gutter between the note and the divider.** Cell 80
   text, cell 81 `│`, gap 0:
   `  ▌ - [ ] alpha bravo charlie delta echo foxtrot golf hotel india juliet kilo lim│`.
   Reserve two cells before `│` (text width 75, not 77).
6. **[major] The 80×24 footer overhangs the right margin by two cells.** Every
   header/rule/sticky row ends at 78; the footer row is 80 cells and ends at 80.
   Same six keys, measured to 78 (or wrapped 3+3 as at 60).
7. **[major] The 120 empty rail is two cells out of column and unnamed.**
   `│nothing dated · the note is the list` vs `│  OVERDUE`. Inset the message by
   two cells and give it the same label rhythm as a populated rail.
8. **[major] The empty rail is labelled `NEXT` at 60/80.**
   `  NEXT  nothing dated · the note is the list`. A section header over an empty
   section is noise; drop it or make the message the header.
9. **[major] The keys card is unaligned, un-dismissable by the copy, and orphaned
   at 120.** At 80 labels start at columns 7, 8, 12, 21; at 60 labels are
   truncated (`ctrl-s save now (autosave …`); at 120 the rail disappears and 15
   lines sit in the top-left of a 116-column void. Pad the key column to a fixed
   width, keep the rail or centre the card, and say `any key closes`.
10. **[major] The error line truncates the action, not the path.**
    `note unavailable · /var/folders/…/probe-n…` at 80 — no `ctrl-l retry`; at 60
    `ctrl-l ret…`. Lead with `note unavailable · ctrl-l retry`, then the path in
    faint, shortened with `~`.
11. **[major] The unreadable state still invites capture.**
    `note unavailable · …` is followed by `## thu 03 dec`, `▌ type a line — it
    sorts itself`, and `NEXT nothing dated …`. If the file cannot be read, the
    body should be the error; typing into an unsaveable note is the one thing a
    note must never silently allow.
12. **[major] Search does not narrow the rail.** Live at 120×40 with
    `find dentist█  1/1`, the rail still shows `renew passport` (OVERDUE) and
    `call mom` (NEXT). Non-matching note lines drop to 2.86:1 while their rail
    copies stay full body colour. The rail should show only hits.
13. **[major] The rail is body-weight and the accent is on the footer.** At 120,
    `│  fri 10:00   standup` uses the same `#E9E7E0` as `    - [ ] standup fri
    10:00`, headings are bold, and 8 of the 10 accent runs are key names. Make
    rail titles muted, headings quiet (not bold), and let the accent live on the
    cursor bar and today's time only.
14. **[minor] The sticky marker repeats the first line of the note.**
    `  thu 03 dec … ctrl-t today` sits directly above
    `    ## thu 03 dec`. Two dates, two indents, two rows. The sticky row earns
    its keep only after scrolling; on first paint it stutters.
15. **[minor] The `NEXT` strip hangs four cells right of the note.** Note text
    column 4; strip `when` column 8; title column 20. Start the strip at column 4
    or at 2, not between.
16. **[minor] 60×18 has no rule above the footer, 80/120 do.** The bottom of the
    product changes shape with width for no stated reason.
17. **[minor] `·` is overloaded.** In the rail, `·` means all-day
    (`│  ·           apply to one job`) and `· 9d` means stale. Cold, neither
    reads. Use `all day` or nothing, and `9d` alone for age.
18. **[minor] `! 3d` is unexplained jargon** and is the loudest row in the 80
    strip. `overdue 3d` fits at 120; `3d late` fits everywhere.
19. **[minor] A wrapped cursor line repeats `▌` on every visual row**
    (`  ▌ alpha … lim` / `  ▌ a`) and reads as a quote block, not a caret. Draw
    the bar on the caret's row only.
20. **[nit] `panel` `#16181D` is in the palette and used nowhere.** The rail is
    bare text beside a 35-row `│`; the token that was supposed to separate it was
    never applied. Either give the band its background or delete the token.
21. **[nit] The cursor is drawn twice.** A one-cell accent gutter `▌` plus a
    reverse-video caret cell (`7;38;2;229;181;103`). Pick one.
22. **[nit] The keys card omits `shift-arrow`, `ctrl-a`, `home/end`, `pgup/pgdn`,
    `ctrl-l`, `alt-z`** — six of the keys the spec promises, in the one place
    that promises to list them.
23. **[nit] Low-value key rows in the card:** `type prints as you type` is not a
    key; `ctrl-s save now (autosave on)` says "save" twice if you read it with
    the footer.

---

## What I would keep

- Three exact frames with identical rules and no overflow. That is rarer than it
  should be, and it is the reason the rest is worth fixing.
- One column, no boxes, no counts. The restraint in the *model* is right.
- The day marker as ordinary text, and `· 9d` as the only age. When it is legible
  it is better than a timestamp per line.
- `nothing dated · ctrl-d turns a line into a task`, `no match · esc`, and the
  `find …█  1/1` band. Blunt, lowercase, no exclamation marks.
- The strike-and-dim idea for done work. The idea is right; the value is wrong.

---

## The grades, restated

- **Visual hierarchy 6/10** — the note wins by area, loses by light. The rail is
  a second body column and the footer is the brightest thing on screen.
- **Alignment & restraint 6/10** — exact frames, identical rules, a rail that
  truly aligns; undone by the 0-cell divider touch, the 80 footer overhang, the
  hanging strip and the ragged keys card.
- **Copy 5/10** — one false instruction, one truncated recovery hint, two cute
  labels, and a slogan in an empty state; the rest is admirably plain.
- **Empty states 4/10** — all six exist, which is more than most products; two
  are good, and four look like the app gave up (or lied).

---

**The one visual change that would most improve the product:** stop spending the
bright end of the palette on metadata and chrome — give the note the only
15.8:1 text, lift the ghost to muted, drop the rail titles to muted, and let the
accent appear only on the cursor bar and today's time.
