# helm — Design Review (second pass)

Pinned revision: `e39f9e0` + working tree at 2026-12-02 18:02.
`render.py` `7629774…`, `app.py` `eabf80e…`, `flow.py` `3859a77…`, `theme.tcss` `2f3ef09…`,
`SPEC.md` `7f98092…`. Re-run the frames below before quoting numbers; the tree is live.

Everything here is measured, not read: frames come from `--demo --preview WxH` and
`render_screen(fake_state(), w, h, refreshed_at=now)`, spans from the `Rich` `Text` itself.

**Verdict: 35 / 50.** The cockpit is honest at 80×24 and above and the visual system holds.
Two P0 truth bugs remain: the compact layout still invents zeros, and the TODAY summary can
claim the day is open while listing an event.

> **Post-audit update.** Both P0s and the three PARTIAL items in §1 were fixed after this
> review: compact momentum honours unavailable sources, the TODAY summary no longer claims
> an open day while listing an event, the NEXT empty copy is unified, the footer carries a
> compact `partial` stamp down to 60×18, help replaces the source list with `helm doctor`
> below 24 rows and no longer advertises action keys in its footer, and live metadata uses
> `muted`. The frames below are pinned to the pre-fix revision and are kept as the audit
> record; the current screens are in `README.md` and `docs/SPEC.md`.

## 1. The ten fixes

| # | Claim | Status | Evidence |
|---|---|---|---|
| 1 | Healthy zeros → `—`, `unavailable`, `partial` | **PARTIAL** | `momentum_block` (`render.py:505`) blanks failed commits/tasks; `compact_momentum` (`462`) does not — `60×18` partial shows `0 commits  0 tasks`. |
| 2 | 80×34 keeps MOMENTUM; min 60×18; notice below | **FIXED** | `80×34` renders SLIPPING + MOMENTUM + rule + footer; `59×18`, `60×17`, `52×16` render the notice. |
| 3 | TODAY windows around the next commitment | **FIXED** | `80×24` shows one past row + `▸ 14:00`; `60×18` shows only `▸ 14:00 Dentist`. `render.py:339-351`. |
| 4 | No base-style leak (bold everywhere) | **FIXED** | Bold inventory of the 80×24 frame (§3) contains exactly the intended set. |
| 5 | `faint` for decoration only | **PARTIAL** | Past times/titles, durations and strip endpoints are `muted`; help ages (`746`), FREE header (`433`), `open day` (`325`) and every empty state are still `faint` at 2.37:1. |
| 6 | `partial · HH:MM`; inbox age = oldest | **FIXED** | `render.py:552-555`; `flow.py:356` uses `oldest_age_seconds`; `80×24` partial footer reads `partial · 10:04`. |
| 7 | Strip marker never hides an event | **FIXED** | `render.py:419-420` draws `│` only when the cell is `─`, in `strong`. Inside an event no marker is drawn at all. |
| 8 | `build_state` off the UI thread | **FIXED** | `app.py:138-152` — `asyncio.to_thread` + a fresh `Store`, closed in `finally`. |
| 9 | Demo touches no real files/store | **FIXED** | `__main__.py:124` uses `Store(":memory:")`; the app is constructed with `cfg=None, store=None` (`200`). |
| 10 | Empty NEXT has a designed state | **PARTIAL** | Stacked: `— nothing after this` / `— nothing queued` (`633`). Wide: `— queue is clear` (`619`). Three strings for one state. |

## 2. Frames

`helm --demo --preview 80x24` (the real TUI adds the `refreshed` stamp, see P2-6):

```text
  helm                                         Wed 2 Dec · 10:04 · 3° overcast
  ────────────────────────────────────────────────────────────────────────────

  ▌ NOW                                                                 d done
  ▌ Check jobs — LinkedIn, jobs.ge
  ▌ 15 min · daily nudge · not done today
  ▌ 3h56 free before Dentist at 14:00

  NEXT
  ○ Lesson 0.2 — matmul & broadcasting                                     40m
  ○ Wire the weather pane

  TODAY                                                             next 14:00
    09:00  Standup                                                         30m
  ▸ 14:00  Dentist                                                         60m
  no rain today

  SLIPPING
  ! tinygpt idle 4d · 1 inbox item > 7 days

  MOMENTUM
  8/32 lessons   14 commits this week   6 tasks done   12 days active

  a add   n note   d done   r refresh   ? help   q quit        refreshed 10:04
```

`helm --demo --preview 120x40`:

```text
  helm                                                                                 Wed 2 Dec · 10:04 · 3° overcast
  ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

  ▌ NOW                                                                                                         d done
  ▌
  ▌ Check jobs — LinkedIn, jobs.ge
  ▌ 15 min · daily nudge · not done today
  ▌ 3h56 free before Dentist at 14:00
  ▌


  NEXT                                                          TODAY                                       next 14:00
  ○ Lesson 0.2 — matmul & broadcasting                   40m      09:00  Standup                                   30m
  ○ Wire the weather pane                                       ▸ 14:00  Dentist                                   60m
                                                                  19:00  Deep work block                           90m
                                                                no rain today


  08:00 ───────▓▓▓▓────│────────────────────────────▓▓▓▓▓▓▓──────────────────────────────▓▓▓▓▓▓▓▓▓▓▓─────────── 22:00


  FREE                                                                                                     until 22:00
    10:04 → 14:00                                                                                                 3h56
    15:00 → 19:00                                                                                                 4h00
    20:30 → 22:00                                                                                                 1h30


  SLIPPING
  ! tinygpt idle 4d · 1 inbox item > 7 days


  MOMENTUM
  8/32 lessons   14 commits this week   6 tasks done   12 days active





  ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
  a add   n note   d done   r refresh   ? help   q quit                                                refreshed 10:04
```

## 3. Emphasis audit — 80×24 spans

Every span carrying `bold`, in frame order: `helm` + `3°` (1); `▌`, `NOW`, `d` (4);
the bar and hero title (5–7); `NEXT`, `TODAY`, `SLIPPING`, `MOMENTUM` (9, 13, 18, 21);
`▸` (15); `!` (19); `8/32`, `14`, `6`, `12` (22); `a n d r ? q` (24).

**No unintended bold.** Clock, `next 14:00`, metadata, the stamp and key labels are all
non-bold. Section labels also bold their trailing padding — invisible, but it means the
two-column gutter inherits `bold`.

Contrast (computed, sRGB): `text` 15.9:1, `muted` 7.4:1, `accent` 10.4:1, `danger` 6.1:1,
`success` 9.3:1, **`faint` 2.37:1**. Faint is fine for `─` and `▓`; it is not fine for the
strings listed in P1-5.

## 4. Size matrix

| Size | Lines | Max line | Content | Notes |
|---|---:|---:|---|---|
| 52×16 | 16 | 50 | notice | correct; footer ellipsizes `q quit` (P2-8) |
| 59×18 | 18 | 57 | notice | correct |
| 60×17 | 17 | 58 | notice | correct |
| 60×18 | 18 | 58 | 1 NEXT, 1 event, inline SLIPPING/MOMENTUM | no footer stamp, fabricated momentum |
| 60×20 | 20 | 58 | 2 NEXT, 2 events | no footer stamp |
| 80×24 | 24 | 78 | reference | clean |
| 80×34 | 34 | 78 | framed footer, no FREE | 6 dead rows below MOMENTUM |
| 80×39 | 39 | 78 | framed footer, no FREE | 7 dead rows |
| 80×40 | 40 | 78 | FREE, no strip | 4 dead rows |
| 96×24 | 24 | 94 | two columns (content 92 = threshold) | no strip, no FREE |
| 120×40 | 40 | 118 | two columns + strip + FREE | 5 dead rows |

Assertions for every size above: `len(frame) == height` exactly; `max(line) == width − 2`
(2-column padding); nothing overflows; no number is ever ellipsized — at 60×18 under a stress
state titles truncate (`…second v… 135m`) while `135m`, `40m`, `137 commits`, `128 days`
survive intact.

## 5. Findings

### P0-1 — the compact layout invents zeros (`render.py:462-477`)

`compact_momentum` never consults `state.sources`, while `momentum_block` does. With `tasks`,
`learning` and `commits` failed, 80×24 says `— lessons   — commits this week   — tasks done`;
the same state at 60×18 says `0 commits   0 tasks`. (Lessons escape only by accident —
`flow` resets progress to `0/0` on failure, which happens to render as `—`.) The product's one
unforgivable lie, reachable at the documented minimum size.

Fix: take `learning_ok / commits_ok / tasks_ok` from `momentum_block` and share the parts
builder between the two functions; delete the duplicate lessons logic.

### P0-2 — TODAY claims the day is open while listing an event (`render.py:365-376`)

The summary is now `weather → current event → else "the rest of the day is open"`. With
`weather="—"`, `weather_detail="run helm weather"` (a first run, before the fetch lands, or
any offline start) the 80×24 frame prints `▸ 14:00  Dentist` and, two rows below it,
`the rest of the day is open`. The same happens whenever Open-Meteo is down. This is the
class of bug the previous pass called P0, reintroduced by the 17:57 summary change.

Fix: `elif next_event: f"{span(free)} free · until {next:%H:%M}"`; keep `the rest of the day
is open` for "no current, no next" only.

### P1-3 — freshness disappears from the footer below 65 columns (`render.py:536-570`)

`left` (six keycaps) is 53 cells; the stamp needs 14. Below 65 columns the right side is
dropped silently (`60x24  a add … q quit` with nothing after it), 65–74 renders it half-word
(`… q quit refres…`), and only at 80 does it read `refreshed 10:04`. So at 60×18 — the
advertised minimum — a `partial` state cannot show `partial · HH:MM` at all. Fix: reserve
the right side first and drop key pairs from the end (tiers at 74 / 66 / 56), replacing the
never-reached `width < 44` branch.

### P1-4 — help is not size-aware and advertises dead keys (`render.py:713-762`)

`body = lines[:height-2]` truncates from the bottom, silently: at 60×18 help shows 3 of 6
sources and drops `esc or any key to close`; at 52×16 it shows one (`tasks.md`) and the
`? help …` keycap is cut mid-word. `?` is where you go when a source is missing, and it is
the screen that hides sources. `help` is also drawn at 52×16 without the minimum-size
notice, and its footer keeps the live key list although any key closes help — pressing `d`
there closes the overlay instead of completing. Fix: compact the help rows (drop notes below
24 rows, source label on its own line below 20), reuse the notice below 60×18, and pass a
footer `hint` that replaces the keycaps with `esc closes`.

### P1-5 — `faint` (2.37:1) still carries live text

| Site | Line | Text |
|---|---|---|
| `age_text` in help | `746` → `152-161` | `2m old`, `1h old`, `fresh` |
| FREE header tail | `433` | `until 22:00` |
| TODAY tail | `325` | `open day` |
| Empty states | `334`, `450`, `492`, `619`, `636` | `— nothing stale`, `— nothing on the agenda`, … |

The empty states are per `DESIGN.md`; the ages are not — they are the one thing `?` exists
to report. Fix: `p.quiet` for the ages and the FREE tail; either raise `faint` to `#5A6069`
(≈3.0:1) or accept it for decoration only.

### P1-6 — a failed weather source never looks failed (`render.py:169-183`, `flow.py:453-458`)

`flow.build_state` sets `error=None` when the cache is empty, so `weather_text` takes the
`not source.ok and age is None and not error` branch and prints `weather —` in `muted`. The
red `weather unavailable` branch needs `state.weather == "weather unavailable"`, which
`fetch_weather` never returns (`"—"`). First paint of every run therefore shows a decorative
dash for a source that has no reading; only the footer `partial` betrays it. Fix: return
`weather unavailable` for `not source.ok`, and reserve `weather —` for "source ok, no value".

### P2 — polish

1. **The strip loses "now" while you are busy.** The marker is suppressed inside an event
   and ongoing/upcoming are both accent `▓` (`414`, `420`), so at 14:20 the map says nothing
   about the present. Consider `▒` for the ongoing block.
2. **Same column, two colours.** FREE spans are accent (`438`); event and NEXT durations are
   muted (`362`, `303`). They share the right-hand column at 120×40. Pick muted.
3. **Two duration formats.** `135m` (`362`) beside `1h30` (`437`). Use `span_text` for both.
4. **The 34–39 row band is a hole.** FREE is gated on `wide or height >= 40` (`651`), so
   80×34 renders 6 blank rows between MOMENTUM and the rule while 80×40 recovers by adding a
   6-line block. Enable FREE at `height >= 34` with `limit=2`, or move the framed rule up.
5. **`NO_COLOR` is incomplete.** `render.py` switches palette; `theme.tcss` hardcodes
   `#E5B567` / `#4A4F57`, so the prompt row and its cursor stay amber under `--no-color`.
   In `MONO`, past and future times (`313`) collapse to one style — "past is muted" becomes
   colour-only. Add `dim=True` for past rows.
6. **`--preview` never exercises the footer tail.** `_preview` omits `refreshed_at`
   (`__main__.py:227`), so the documented 80×24 frame cannot be reproduced by the documented
   command and `partial` is untestable in previews.
7. **Write-backs still on the UI thread.** `store.mark_done` (`app.py:202`), `complete_task`
   (`205`), `add_task` (`266`), `add_note` (`270`) run in the event loop, and `Store` sets no
   `timeout=` (`store.py:43`) — a 5 s busy wait is possible while a refresh worker holds the
   write lock. Wrap each in `asyncio.to_thread`.
8. **Small print.** Three strings for one empty NEXT state (`619` vs `633`); TODAY caps at
   5 events with no `+2 more` marker (`340-351`); 52×16 truncates `q quit` to `…` on the
   notice screen whose body says "press q".

## 6. Scores

| Category | Score | Why |
|---|---:|---|
| Hierarchy | 4 | NOW dominates, one accent, metadata dim. FREE and the strip compete with the hero at 120×40. |
| Spacing | 3 | Rhythm holds at 80×24, but 6 dead rows at 80×34 and 5 at 120×40 read as unfinished. |
| Alignment | 4 | Right columns land on 118/78, marker gutter keeps titles on one axis, FREE indents match TODAY. |
| Color | 3 | One accent used semantically; free spans vs durations disagree, `faint` on live text. |
| Typography | 4 | Bold inventory is exactly right; `90m`/`1h30` mix, mono loses emphasis. |
| States | 3 | Every empty state is designed and failures are contained, but two P0 truth bugs and a help screen that hides sources. |
| Keyboard | 4 | Six single keys, all shown in the footer and the hero hint, `esc` cancels, keys correctly suspended while typing. Footer does not adapt to mode. |
| Resize | 4 | Notice below 60×18, five breakpoints, exact line counts at every size; help is the exception; the 34–39 hole. |
| Accessibility | 2 | `NO_COLOR` handled in the renderer only; `faint` text at 2.37:1; past events are colour-only in mono; no ASCII fallback for `▌ ▸ ○ ▓ │`. |
| Paint | 4 | 0.35 ms/frame at 80×24, 0.92 ms at 120×40; state built before mount, refresh and weather both off-thread; residual UI-thread writes. |
| **Total** | **35/50** | Good with polish needed — fix the two P0s. |

## Top 5 remaining

1. **P0-2** — `the rest of the day is open` under a listed event. One branch in
   `today_block`, three lines, and it is the newest lie on the screen.
2. **P0-1** — `compact_momentum` fabricating `0 commits  0 tasks`. Share the parts builder
   with `momentum_block` so both honour `state.sources`.
3. **P1-3** — the freshness stamp vanishing below 65 columns. Reserve the tail, then drop
   keys; the minimum size must still say how fresh it is.
4. **P1-4** — help dropping sources at 18 rows and advertising keys that only close it. This
   is the screen you open when something is wrong.
5. **P1-5 / P1-6** — `faint` on help ages and the FREE tail, and a weather failure that
   renders as `weather —`. Both are the same rule: faint is decoration, failures are red.
