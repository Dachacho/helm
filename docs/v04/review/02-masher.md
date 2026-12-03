# Review 02 — The Keyboard Masher

**Verdict:** I typed with both hands and it kept up — every printable key lands,
`d`, `q` and `t` type normally, and nothing I typed was lost by `ctrl-q`, `ctrl-d`,
undo or archive. Then I hit `alt-r`, the archive key the in-app card advertises,
and it typed a literal `r` into the line, turning `- [ ] apply to one job today`
into `r- [ ] apply to one job today`. And when I pasted a 50-line block, helm
silently swallowed all of it: no text, no message, no undo entry. That is the
moment I stopped trusting it with three days of thoughts.

Grades: **never-lose-text 5/10 · modeless-correctness 4/10 · undo trust 5/10.**

Method: no docs used as a script. Every run: `HELM_NOTE` in a fresh temp dir,
`HOME` also the temp dir, `PYTHONPATH=src`, `TERM=xterm-256color`, pty at
100×30 and 80×24 driven by a throwaway copy of the `Screen` emulator from
`scripts/tty_check.py` plus a raw key sender in `$TMPDIR`. Keys are described as
the bytes a real terminal sends (`ctrl-z` = `0x1a`, `alt-r` = `ESC r`,
`ctrl-shift-r` in kitty encoding = `ESC[114;6u`). The file on disk, not the
screen, is the evidence in every table below. Dozens of cold starts; no product
file, test or script was edited and the real `~/helm.md` was never opened.

---

## 1. The action letters, and the first mid-word mash

Fresh note, typed with no pauses:

```text
type:  don't quit, do it
frame: ▌ don't quit, do it
key:   enter
file:  ## thu 03 dec
       <blank>
       don't quit, do it
```

`d`, `q` and `t` are just letters. Good. Nothing in the header/footer reacted.

Then the mash a fast typist actually does — `ctrl-d` in the middle of a word
because the left hand lands there:

```text
type:      send the em
ctrl-d:    ▌ - [ ] send the em
type:      ail
frame:     ▌ - [ ] send ailthe em
file:      - [ ] send ailthe em
```

The promotion happened, but the caret stayed at **character column 11**, which
was the end of `send the em` and is now the middle of `the`. The rest of the
word went into the wrong place. Same shape with three more letters:

```text
type:    ship the par
ctrl-d:  ▌ - [ ] ship the par
type:    ser
file:    - [ ] ship tserhe par
```

`ctrl-r` does **not** have this bug: it appends ` today` after the caret and
leaves the caret where it was, so `call mum` + `ctrl-r` + ` and dad` gives
`call mum and dad today`. `ctrl-d` is the odd one out because it inserts six
characters *before* the caret and then re-uses the old column.

---

## 2. Selection

Fixture: the SPEC's own sample note, one line per case, saved after each run.

| Keys | Result on disk | Verdict |
|---|---|---|
| `end`, 7×`shift-left`, `X` | `- [ ] dentist today 14:00 X` | replaces the selection |
| …then `ctrl-z` | `- [ ] dentist today 14:00 #health` | exact restore |
| `end`, 4×`shift-left`, `backspace` | `- [ ] dentist today 14:00 #he` | deletes the selection |
| `ctrl-a`, type `REPLACED` | `REPLACED` (the whole line) | select-line + replace |
| `ctrl-a`, type `REPLACED`, `ctrl-z` | `REPLACE` | one undo = one keystroke |
| 2×`shift-down` from a line start, `!` | `!- [ ] renew passport 2026-11-30` | multi-line replace, merged tail |

Selection is honest: type replaces, backspace deletes, undo puts it back byte for
byte. Two traps a masher will hit, both documented behaviour but both nasty:

- `ctrl-a` is **select the line**, not start-of-line. On macOS muscle memory
  (`ctrl-a` = beginning of line in every Cocoa text field) the next character you
  type replaces the entire line. Recoverable with one `ctrl-z`, but it looks like
  the app ate a line.
- `ctrl-f`, query, `esc` lands on the hit **with the whole line selected**
  (SPEC §Search). The very next character replaces the line: `- [ ] dentist
  today 14:00 #health` → `Z`, restored only by `ctrl-z`.

---

## 3. Undo and redo

20 keystrokes, 10 `ctrl-z`, 5 `alt-z`:

```text
typed        : abcdefghijklmnopqrst
10 × ctrl-z  : abcdefghij
5 × alt-z    : abcdefghijzzzzz
```

Undo is exact, per keystroke, and the caret lands at the end of what is left.
`alt-z`, the documented redo fallback, inserted five `z`s.

A probe app on the same Textual 8.2.8 and the same pty settles why:

```text
--- alt+z (ESC z): b'\x1bz'
{"key": "alt+z", "char": "z", "printable": true}
--- alt+r (ESC r): b'\x1br'
{"key": "alt+r", "char": "r", "printable": true}
--- ctrl+z: b'\x1a'
{"key": "ctrl+z", "char": "\u001a", "printable": false}
--- ctrl+shift+z (kitty): b'\x1b[122;6u'
{"key": "ctrl+shift+z", "char": null, "printable": false}
```

`on_key` checks `event.is_printable and event.character` **before** the
`alt+r` / `alt+z` branches, so every `alt+<letter>` chord types its letter and
never reaches the action. On a terminal that does not do the kitty keyboard
protocol — Terminal.app, default iTerm2, tmux without `extended-keys` — the
shifted chords collapse onto their unshifted forms, so `ctrl-shift-z` *is*
`ctrl-z` (another undo, one layer further back) and `ctrl-shift-r` *is* `ctrl-r`
(rescue, which appends ` today`). Redo is unreachable there; undo is reachable
but a user reaching for redo undoes twice.

Where the kitty protocol is available the whole set works: `ctrl-shift-z` redid
`a` → `ab`, and undo across a capture commit round-tripped exactly:

```text
after enter : file ['', 'hello']
after ctrl-z: file ['hello', '- [ ] start']   caret on 'hello'
after redo  : file ['', 'hello']
```

The other undo cost is granularity. Per-keystroke history is correct but a
keyboard masher pays for it:

```text
12 committed lines, then 30 × ctrl-z
→ still mid-history: 'li', 'line 07', 'line 06', …   (≈96 presses to get back)
```

And history dies with the process, so reopening after a bad `alt-r` cannot undo
it.

---

## 4. Jumping: `ctrl-t` and `ctrl-n`

`ctrl-t` from the middle of `## tue 24 nov` lands on the ghost capture line under
today's marker, and `ctrl-z` restores the stray character I had typed. Correct.

`ctrl-n` moves the real caret onto real lines and wraps, but it walks **document
order** (line numbers), not the rail's order. Fixture rail order is
`OVERDUE renew → TODAY dentist → apply → NEXT standup → gym → STALE CSAPP →
clean`. From the capture line, eight presses gave:

```text
apply to one job today
dentist today 14:00 #health
renew passport 2026-11-30
gym every mon,wed 18:00
standup fri 10:00
read CSAPP ch 3 · 9d
clean the desk · 9d
apply to one job today          (wrap)
```

The first press is the third rail item and the overdue item is third. The rail is
also up to 250 ms stale, and the jump trusts its line numbers:

```text
type 'new line', enter, then ctrl-n after 60 ms
→ caret: ▌ new line          (the line I just typed; not a rail row)
same, ctrl-n after 600 ms
→ caret: ▌ - [ ] apply to one job today
```

Nothing is lost, but "next rail row" can silently land on a line that is not in
the rail.

---

## 5. Rescue and archive

`ctrl-r`, file-verified:

| Line before | After `ctrl-r` |
|---|---|
| `- [ ] read CSAPP ch 3` (stale, 9d) | `- [ ] read CSAPP ch 3 today` |
| `- [ ] standup fri 10:00` (future) | `- [ ] standup today 10:00` |
| `- [ ] renew passport 2026-11-30` (overdue) | `- [ ] renew passport today` |
| `- [ ] gym every mon,wed 18:00` (repeat) | `- [ ] gym every mon,wed 18:00 today` |

The repeat case is the rough one: the rescue phrase lands *after* the repeat
phrase, producing a line that is both repeating and dated today. Legal, but it is
a line I now have to hand-edit.

Archive, using the kitty encoding that actually reaches the binding
(`ESC[114;6u`), is correct: right place, no duplication, exact undo.

```text
press 1 : … ## archive
              - [ ] apply to one job today
press 2 : - [ ] apply to one job today   (back under the capture line,
              ## archive                  marker left empty at the bottom)
press 3 : … ## archive
              - [ ] apply to one job today
ctrl-z  : back to press 2
ctrl-z  : byte-identical to the fixture
```

Three different lines archived in a row produced one `## archive` and three
lines, newest directly under the marker, no duplicates. Archiving the blank
capture line or a day marker is refused cleanly (file unchanged).

With the key every non-kitty terminal sends (`ESC r`), archive is not archive:

```text
on   : ▌ - [ ] apply to one job today
alt-r: ▌ r- [ ] apply to one job today
file : ## thu 03 dec
       <blank>
       r- [ ] apply to one job today        ← no longer a task at all
       - [ ] dentist today 14:00 #health
```

On the capture line, `abc` + `alt-r` saved `abcr`. The keys card still says
`ctrl-shift-r/alt-r  archive`, so the app teaches a key that mutates text and
leaves the feature unreachable.

---

## 6. `ctrl-d`, three ways, checked in the file

| Line | 1st press | 2nd | 3rd |
|---|---|---|---|
| `- [ ] apply to one job today` | `- [x] apply to one job today` | `- [ ] …` | `- [x] …` |
| `- buy milk` (plain bullet) | `- [ ] buy milk` | `- [x] buy milk` | `- [ ] buy milk` |
| `- [ ] gym every mon,wed 18:00` | `- [ ] gym every mon,wed 18:00 @done 2026-12-03` | stamp removed | stamp again |
| ghost capture line | unchanged, file untouched | — | — |

All three behaviours are exactly the SPEC. My only complaint is section 1: the
caret after a promotion.

---

## 7. Save trust — where the text actually goes

`ctrl-q` is trustworthy: 50 ms after the last keystroke it flushed
`typed then quit` and restored the terminal (`ESC[?1049l`, `ESC[?25h`, status 0).
`ctrl-c` does **not** quit, which is the right call for a masher.

Everything else was a loss:

**Signals.** SIGTERM, file on disk:

| Kill after last keystroke | Line saved? | Alt screen restored? |
|---|---|---|
| SIGTERM 250 ms | no | no |
| SIGTERM 350 ms | no | no |
| SIGTERM 450 ms | yes | no |
| SIGTERM 700 ms | yes | no |
| SIGHUP 100 ms | no | no |
| SIGKILL 200 ms | no | no (unavoidable) |

For SIGTERM/SIGHUP the terminal is left inside the alt screen with the cursor
hidden — the SPEC's "terminal restored on every exit path" is false for the two
signals a closing terminal window actually sends.

**The debounce is trailing, so a masher is never saved.** 49 characters typed at
60 ms intervals over 3.1 s (never 400 ms of silence, so the timer is re-armed
every key), then SIGTERM:

```text
typed 49 chars over 3.1 s of continuous typing
saved in file: False
file: '## thu 03 dec\n\n- [ ] start\n'
```

The same run with one 500 ms pause in the middle saved the first half
(`FIRSTFIRSTFIRSTFIRST`) and lost the second half. The loss window is not "the
last 400 ms"; it is "everything since the last time I paused".

**Two writers, whole-file save, last one wins.** Two helm windows on one note:

```text
after A saves : ## thu 03 dec / line written in window A / - [ ] start
after B saves : ## thu 03 dec / line written in window B / line written in window A / - [ ] start
after A saves again (stale buffer)
              : ## thu 03 dec / line written in window Asecond line in A / - [ ] start
B's line still on disk: False
```

The documented CLI is the same wound, and this is the one I would hit in real
life:

```text
TUI open, clean.  shell: helm add "from the cli"
cli says: added · …/cli2.md
disk    : ## thu 03 dec / from the cli / - [ ] start
then I type one line in the TUI
disk    : ## thu 03 dec / typed in the tui afterwards / - [ ] start
cli line survived: False
```

No warning, no mtime check, no merge. `ctrl-l`'s `file changed · ctrl-l reload`
guard only covers a *manual* reload; the save path never looks at the disk.

---

## 8. Paste

Bracketed paste, the form every modern terminal sends, is dropped entirely:

```text
ctrl-t, then ESC[200~ + 50 lines of "- [ ] pasted line NN #block" + ESC[201~
elapsed 0.83 s
'pasted line 00' present: False
'pasted line 49' present: False
block preserved verbatim: False
lines in file: 4            (unchanged fixture)
```

A 1500-character single-line bracketed paste is dropped too (longest line stayed
22). Textual raises `events.Paste`; `NoteApp` has no `on_paste`, so the event
falls through and dies. `Buffer.insert` already splits on `\n`, so the feature is
one handler away — right now a paste is a silent black hole that looks like it
worked.

Without bracketed paste the text at least arrives, but reversed, because each
`\r` commits a new line at the top:

```text
type: first\rsecond\rthird
file: ## thu 03 dec / third / second / first / - [ ] start
```

Also checked, all fine: `tab` types two spaces; 40 characters written to the pty
in one burst all landed in order; a 400-character line survived `enter` intact;
CJK and emoji round-tripped (`日本語 café 👍`); typing 30 keys on a 20 000-line
note lost nothing; the keys card opens with `ctrl-/`, closes on `x` without
typing the `x`, and the next `y` typed normally; no temp files are left in the
note directory.

---

## 9. Defects

1. **[blocker] `alt+letter` types the letter instead of running the key, so
   archive and redo are unreachable on a plain terminal and corrupt text when
   tried.** Repro (xterm encoding, what Terminal.app / default iTerm2 / tmux
   send): caret on `- [ ] apply to one job today`, `ESC r` → the line becomes
   `r- [ ] apply to one job today` (it stops being a task and leaves the rail).
   `abc` + `ESC z` → `abcr` / `abzz`; redo never happens. `ctrl-shift-r` and
   `ctrl-shift-z` on those terminals collapse to `ctrl-r` (appends ` today`) and
   `ctrl-z` (undoes again). Expected: `alt-r` archives, `alt-z` redoes, and no
   chord ever inserts a character. Root cause: the `event.is_printable` branch in
   `NoteApp.on_key` precedes the `alt+…` branches, and Textual gives alt+letter a
   printable `character`.
2. **[blocker] there are two writers and the save is whole-file, so one window
   silently deletes another's lines.** Repro A: two helm windows on one note, B
   types and saves, A types and saves a stale buffer → B's line is gone from disk.
   Repro B: TUI open, `helm add "from the cli"`, then type one line in the TUI →
   the CLI line is gone. Expected: compare mtime/size before writing and refuse
   (the `file changed · ctrl-l reload` path already exists), or re-read and merge
   the capture line; never overwrite silently.
3. **[blocker] bracketed paste is silently discarded.** Repro: `ctrl-t`,
   `ESC[200~ …50 lines… ESC[201~` → note unchanged, no message, no undo entry.
   Same for a single long line. Expected: insert the block at the caret (the
   buffer already handles `\n`), and if it is too big, say so.
4. **[major] autosave never fires while I keep typing.** Repro: write 49
   characters 60 ms apart (3.1 s of continuous typing), SIGTERM → nothing saved;
   insert one 500 ms pause and only the first half is saved. Expected: a maximum
   wait (e.g. save every 2 s of typing regardless of pauses) plus a flush on
   SIGTERM/SIGHUP.
5. **[major] SIGTERM and SIGHUP leave the terminal broken and the buffer
   unwritten.** Repro: type, `kill -TERM` at 250 ms → no `ESC[?1049l`, no
   `ESC[?25h`, last line lost. Expected: handle both signals, restore the screen
   and flush the note.
6. **[major] `ctrl-d` on a line scrambles the word you are typing.** Repro: type
   `ship the par`, `ctrl-d`, type `ser` → `- [ ] ship tserhe par`. Expected: the
   caret keeps its place relative to the text (column + 6 after promotion).
7. **[major] `ctrl-n` jumps to a stale line and ignores the rail's order.** Repro:
   type a line, `enter`, `ctrl-n` within 250 ms → the caret lands on the line just
   typed, which is not a rail row; with the rail current, the walk is
   document-order (overdue third, not first). Expected: walk the rail in the order
   it is drawn, and rebuild (or defer) before jumping.
8. **[minor] a multi-line paste without bracketed-paste support reverses the
   block.** Repro: `first\rsecond\rthird` → `third / second / first`. Expected:
   a paste should keep its order or be refused with a message.
9. **[minor] `ctrl-r` on a repeating line appends ` today`,** giving
   `gym every mon,wed 18:00 today`. Expected: re-date the next occurrence or leave
   the line alone.
10. **[minor] undo has no coalescing.** 12 short committed lines needed ~96
    `ctrl-z` presses; a 400-character line needs 400. Expected: merge a burst of
    same-line keystrokes into one undo step (the archive/complete actions are
    already single steps).
11. **[minor] the keys card advertises a broken key and hides a working one.** It
    lists `ctrl-shift-r/alt-r archive` (types `r` here) and lists no redo at all,
    although `ctrl-z` is listed.
12. **[nit] `ctrl-a` is select-the-line, not start-of-line.** On macOS muscle
    memory the next character replaces the whole line (one `ctrl-z` recovers).
13. **[nit] search ends with the whole hit line selected,** so the next character
    replaces it — spec'd, but it is the one flow where the natural next key eats a
    line.
14. **[nit] `helm add` prints `added · <path>` even when a running TUI will
    overwrite it milliseconds later** (defect 2). Expected: at least say "a helm
    window is open on this note".

---

## 10. Would I keep it?

**Not yet, and it is not the editing I am worried about.** The modeless core is
the best part: no modes, every printable key lands, `ctrl-q` flushed a line
typed 50 ms earlier, undo restores byte-identical text across completes, archives
and capture commits, and the file never grew a stray temp file. If the app only
ever had one window and a paste was never used, I would grade it 8.

What actually stands between me and trusting it:

1. Fix alt-chords (blocker 1). The card advertises a key that types a letter into
   my task and silently un-tasks it; redo cannot be reached at all on a normal
   Mac terminal.
2. Make saves single-writer (blocker 2). `helm add` is a documented command and it
   loses to an open window every time.
3. Implement `on_paste` (blocker 3). Pasting three days of notes is exactly what
   this persona does on day one.
4. Bound the autosave (major 4) and flush on SIGTERM/SIGHUP (major 5).
5. Move the caret after a promotion (major 6), and walk the rail in rail order
   (major 7).

---

### Evidence appendix

- Every run: `HELM_NOTE=<temp>/note.md`, `HOME=<temp>`, `PYTHONPATH=src`,
  `TERM=xterm-256color`, pty 100×30 (80×24 for the frame checks), cold start,
  `TERM`-encoded keys (`0x1a`, `\x1bz`, `\x1b[114;6u`, `\x1b[122;6u`,
  `\x1b[200~…\x1b[201~`).
- Key encodings were verified with a 40-line Textual probe app logging
  `{"key", "char", "printable"}` for `ESC z`, `ESC r`, `0x1a`, `CSI 122;6u`,
  `CSI 122;3u`, `0x04`, `CSI 1;2D` — results quoted in §3.
- File contents are `repr()` of the bytes helm wrote, read after `ctrl-s` or after
  a normal `ctrl-q`; where a screen is shown it is the emulator's text at that
  instant.
- Loss numbers: SIGTERM 250/350 ms lost, 450/700 ms saved (n=4); SIGHUP 100 ms
  lost (n=1); continuous-typing burst 49/49 chars lost (n=1, repeated once with
  the same shape); two-writer clobber reproduced 2/2 (two windows) and 1/1
  (`helm add`); bracketed paste dropped 2/2 (a 50-line block and a
  1500-character line).
- Runs were 15:16–15:36 on thu 03 dec. The driver and probe live in `$TMPDIR`
  and are not in the repo; this file is the only thing written to the repo.
