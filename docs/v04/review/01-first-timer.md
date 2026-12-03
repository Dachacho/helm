# Review 01 — The Impatient First-Timer

**Verdict:** the first frame is honest and fast, and typing "call mom friday"
made the rail fill in *before* I pressed enter — that is the moment I would keep
it for. Then I pressed `ctrl-d`, the key the footer calls `done`, and the app
did not mark the line done; it added `- [ ]` and sat there. That is the moment I
would have uninstalled it.

Grades: **first-frame clarity 7/10 · capture flow 7/10 · quit-and-reopen trust
9/10 · empty states 7/10.**

Method: no docs read. Every run used a fresh temp note
(`HELM_NOTE=$(mktemp -d)/note.md`), `PYTHONPATH=src .venv/bin/python -m helm`
driven over a real pty with the `Screen` emulator from `scripts/tty_check.py`
plus a throwaway key-sender in `$TMPDIR`. Sizes: 60×18, 80×24, 120×40, 50×15.
The `--demo --preview` frames were checked separately for padding honesty — the
live frames below are the real app.

---

## 1. The 15-second test (80×24, cold, empty note)

Exact first frame, no interaction:

```text
  helm                                                      thu 03 dec · 15:15
  ────────────────────────────────────────────────────────────────────────────
  thu 03 dec                                                      ctrl-t today
    ## thu 03 dec
  ▌ type a line — it sorts itself














  NEXT  nothing dated · the note is the list


  ────────────────────────────────────────────────────────────────────────────
  ctrl-d done  ctrl-f find  ctrl-r rescue  ctrl-n next  ctrl-/ keys  ctrl-q quit
```

What I actually saw, in order: the cursor bar `▌` and `type a line — it sorts
itself`. It is unambiguous. I typed immediately. That is a good first frame.

What I could not tell:

- **What the app is for.** No sentence says "your note, sorted" or "dates become
  reminders". The ghost says what to *do*, not what will *happen*.
- **`ctrl-r rescue`** — rescue what? From where? This is vocabulary from inside
  the product, on the very first row of copy I read.
- **`nothing dated · the note is the list`** — I read this three times before I
  gave up parsing it. It is a rail empty state; it sounds like a riddle.
- **`## thu 03 dec`** — raw Markdown, directly under a sticky header that already
  says `thu 03 dec`. The date appears twice and the first copy looks like a bug.
- 14 blank rows under the ghost. It reads as "empty notebook", which is fair, but
  the empty note is the emptiest screen in the app and it is the first one.

The 60×18 first frame is the same story, compressed (8 blank rows, 2-row `NEXT`
strip, footer on two lines) — and it fully fits, no overflow.

---

## 2. Jargon audit

| Visible where | Word | Verdict |
|---|---|---|
| first frame, footer | `ctrl-r rescue` | undefined product noun |
| first frame, `NEXT` | `nothing dated · the note is the list` | cryptic |
| keys card | `capture line` | internal noun, never explained |
| keys card | `rail row` | internal noun, never explained |
| keys card | `ctrl-d done / reopen / promote` | "promote" is undefined |
| keys card | `enter newline and capture` | does not say the new line goes on top |

`capture`, `rail`, `marker` and `@done` do **not** leak onto the first frame —
that is genuinely well controlled. All the internal vocabulary is concentrated
in the keys card, which is the one place a beginner goes to learn.

---

## 3. Capture flow, with the file on disk

I typed like a human: `call mom friday`, `enter`, `buy milk`, `enter`. Note
block, excerpted (the rail and footer are unchanged):

```text
  thu 03 dec                                                      ctrl-t today
    ## thu 03 dec
  ▌ type a line — it sorts itself
    buy milk
    call mom friday
```

`NEXT` had already populated while I was still typing the first line:

```text
  NEXT  fri         call mom
```

Saved file afterwards (this is the real bytes):

```text
## thu 03 dec

buy milk
call mom friday
```

**Did the newest line end up on top?** Yes, and the motion was gentle: the line I
typed never jumps — it stays put and a fresh ghost line opens above it. Nothing
"moved" on me. But nothing on screen or in the card ever says "newest first", so
I only understood the rule after typing the second line and looking at the file.

**Aha moment:** typing `call mom friday` produced `fri  call mom` in the strip
*before* I pressed enter. That is the product working exactly as promised, and it
is the best thing in the app.

---

## 4. The three guesses

### `ctrl-d` on a plain line — the bad one

Fresh note, type `buy milk`, `enter`, `↓` onto it, `ctrl-d`:

```text
  ▌ - [ ] buy milk
    call mom friday
```

Nothing is checked, nothing is in the rail, and the footer still says
`ctrl-d done`. I pressed `ctrl-d` again:

```text
  ▌ - [x] buy milk
```

So the key does work — on the *second* press, with no hint that a second press is
needed. A first-timer's conclusion is "the done key is broken". (The design brief
says promotion-then-complete is deliberate; the *interface* never says so.)

### `ctrl-f` — works, but lies about short queries

With `- [ ] call mom friday` in the note, `ctrl-f` then `mo` (two characters):

```text
  find mo█                                                      no match · esc
```

There **is** a match. One more character:

```text
  find mom█                                                                1/1
```

So a 2-character query reports `no match` instead of "keep typing". A newcomer
types a short word, is told there is no match, and concludes find is broken.
The real no-match state (`find momq█  no match · esc`) and the hit state are both
fine; the sub-3-character case is the one that is wrong.

### `ctrl-q` — quits and restores

```text
=== exit status 0 ===
restored alt-screen off: True
cursor shown again: True
traceback in stream: False
```

Clean. But see defect 5: `ctrl-q` sent before the first frame is processed is
swallowed 6/6.

---

## 5. Quit and reopen

The strong part. I typed a line and quit **without pressing enter**:

```text
type draft idea no enter
key ctrlq
```

File after exit:

```text
## thu 03 dec
draft idea no enter
```

Reopened (note block, excerpt):

```text
  thu 03 dec                                                      ctrl-t today
    ## thu 03 dec
  ▌ type a line — it sorts itself
    draft idea no enter
```

Nothing lost, the cursor is back in the capture line, the terminal is restored.
Also correct: opening an empty note and quitting writes **no file at all**
(`note exists=False`) — no empty husk left behind. I trust this app with my text.

Two small trust wobbles:

- The file shape depends on whether I pressed enter: `## thu 03 dec` + blank +
  line if I did, no blank if I quit mid-line.
- An existing note without a `##` day marker gets a virtual `## thu 03 dec`
  heading on screen but the file is left untouched (verified mtime + md5). Good
  behaviour, but the heading looks like content that isn't there.

---

## 6. Empty states

| State | What it says | Written? |
|---|---|---|
| brand-new note | ghost line + `NEXT  nothing dated · the note is the list` | yes, but cryptic |
| prose only | `NEXT  nothing dated · ctrl-d turns a line into a task` | yes, and it teaches |
| nothing waiting (done dated item) | `NEXT  nothing waiting · the note is the record` | yes, good |
| future only (`taxes 2027-01-12`) | `NEXT  jan         taxes` | yes |
| no search hits | `find momq█   no match · esc` | yes |
| short query | `find mo█   no match · esc` | **wrong** — there is a match |
| below 60×18 | `needs 60x18 · this is 50x15` / `resize the window or press q` | yes, but wrong key (defect 4) |

The prose-only state is the best copy in the app: it tells you the exact next
keystroke. The fresh-note state does not do that — it says "the note is the
list", which is a mood, not an instruction.

One behavioural gap: `ctrl-d` promotes prose to `- [ ]`, and the rail still says
`nothing dated` — the task I just made appears nowhere in the projection, because
only dated lines (or lines 7+ days stale) make it. Pressing the app's headline
key produced no visible consequence outside the note text.

---

## 7. The keys card

`ctrl-/` and `F1` both open it; any key closes it without typing that key (I
verified with `x` — the note stayed empty). At 80×24 and 120×40 it is
complete (card block, excerpt):

```text
  KEYS
  type prints as you type
  enter newline and capture
  ↑ ↓ ← → move
  ctrl-d done / reopen / promote
  ctrl-r rescue: move to today
  ctrl-shift-r/alt-r archive
  ctrl-f find in the note
  ctrl-t today: capture line
  ctrl-n next rail row
  ctrl-z undo
  ctrl-s save now (autosave on)
  ctrl-q quit
  ctrl-/ this card
  esc close, never destroys
```

At 60×18 — the minimum supported size — the card is **cut off mid-word**
(card block, excerpt):

```text
  KEYS
  type prints as you type      ctrl-t today: capture line
  enter newline and capture    ctrl-n next rail row
  ↑ ↓ ← → move                 ctrl-z undo
  ctrl-d done / reopen / pro…  ctrl-s save now (autosave …
  ctrl-r rescue: move to tod…  ctrl-q quit
  ctrl-shift-r/alt-r archive   ctrl-/ this card
  ctrl-f find in the note      esc close, never destroys
```

Four entries lose their meaning exactly where a small window needs the card
most. And even complete, the card explains *mechanics*, not the model: it never
says that `enter` puts the new line above, that dates become reminders, or that
`ctrl-d` on prose needs a second press. Could a first-timer learn the app from
it alone? No — they could learn the key list, not the behaviour.

---

## 8. Defects

1. **[major] `ctrl-d` doesn't do what the footer says.** `ctrl-d done` on a plain
   line inserts `- [ ]` and stops; nothing is completed and no rail row
   appears. Repro: fresh note, type `buy milk`, `enter`, `↓`, `ctrl-d` → line is
   `- [ ] buy milk`; press `ctrl-d` again → `- [x] buy milk`. Expected: one press
   completes, or the promotion says "ctrl-d again to complete" (and the footer
   should not call the key plain `done`).
2. **[major] the keys card truncates at the minimum size.** At 60×18, `ctrl-`/
   or `F1` shows `ctrl-d done / reopen / pro…`, `ctrl-r rescue: move to tod…`,
   `ctrl-s save now (autosave …`. Expected: wrap to one column or a taller card
   so the only teaching surface is readable where it is most needed.
3. **[major] `ctrl-f` says "no match" for 1–2 character queries that do match.**
   Repro: note contains `call mom friday`; `ctrl-f`, type `mo` → `find mo█
   no match · esc`; type one more character → `find mom█ 1/1`. Expected: no
   verdict until 3 characters, or "keep typing".
4. **[major] the below-minimum notice tells you to press a key that does
   nothing.** At 50×15 the screen says `resize the window or press q`. I sent a
   plain `q`: the notice stayed and the app kept running; only `ctrl-q` exited.
   There is no `q` binding in the app. Expected: `press ctrl-q`, or bind `q`.
5. **[minor] `ctrl-q` pressed before the first frame is processed is dropped**
   (6/6 with the key sent at launch; not reproducible once the frame is up or
   after a 1 s wait — a second `ctrl-q` always quits). In the failing runs the
   process had to be killed and the terminal was left in the alt screen (raw
   capture had no `ESC[?1049l`). Expected: the key queue survives startup.
6. **[minor] the first frame talks in product vocabulary.** `ctrl-r rescue`,
   `nothing dated · the note is the list`, and the card's `capture line`,
   `rail row`, `promote`. Expected: human words — "move to today", "the top
   line", "turn into a task" — or one plain sentence saying what helm does.
7. **[minor] the date is printed twice,** `thu 03 dec` in the sticky row and the
   literal `## thu 03 dec` immediately under it, on every frame. Expected: one
   of them, and the marker styled as a heading rather than raw `##`.
8. **[nit] the rail does not narrow with the search.** With `find mom█ 1/1`, the
   strip still showed `14:00  dentist` next to `fri  call mom`, so a hit in the
   note and an unrelated row in the projection are on screen at the same time.
   Expected (per the brief): the rail narrows with the search.
9. **[nit] the saved file has no stable shape:** `enter` writes
   `## thu 03 dec` + blank + line; quitting mid-line writes `## thu 03 dec` +
   line. Both parse, but the file looks different for the same content.

---

## 9. Would I keep it?

**Maybe.** One sentence: *I'd keep it for a week because my first line hit the
rail before I even pressed enter, but the first `ctrl-d` made me think the app
was broken, and the card that would have explained it is cut off at the size
where I'd actually need it.*

Five things to fix first, in this order: `ctrl-d` feedback → keys card fit →
short-query search copy → `q` in the resize notice → jargon on the first frame.

---

### Evidence appendix

Every run: `HELM_NOTE="$(mktemp -d)/note.md"`, `PYTHONPATH=src`, pty at the
stated size, `TERM=xterm-256color`, empty `HOME`. Scripts were plain keystroke
sequences (`type …`, `key …`, `snap …`); the driver was a throwaway in `$TMPDIR`
and only this review file was written in the repo. No product file, test, script
or the real `~/helm.md` was touched. Frames are copied from the emulator; the
full 80×24 frame is 24 lines, and where a snippet is marked excerpt only the
relevant block is shown. Captured 15:15–15:32 on thu 03 dec.
