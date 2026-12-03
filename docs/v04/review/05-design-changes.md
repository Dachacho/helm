# Design changes — from review 04 (design snob)

Each finding from `04-design-snob.md` mapped to a concrete edit. Findings that
change the *contract* (palette, rail weight, footer colour, done treatment) also
need `docs/DESIGN-BRIEF.md` and the v0.4 `docs/SPEC.md` updated in the same
commit, or the next agent will "fix" them back.

Files: `src/helm/theme.py`, `src/helm/noteui.py`, `src/helm/noteapp.py`.

---

## A. Hierarchy — stop spending the bright end on chrome

### A1. Accent only on the cursor bar and one time (finding 13)
`_keys` currently paints every key `warm_bold`; 8 of 10 accent runs are footer.

```python
# noteui.py, _keys
out.append(key, style=palette.warm_bold)   # before
out.append(key, style=palette.strong)      # after — bold body, not accent
```

Rail today time keeps `palette.warm`; everything else in the rail goes muted.

**Brief delta:** "Footer. Keys in accent bold, labels muted" → "Keys in bold
body, labels muted. The accent belongs to the cursor and today's time."

### A2. Rail whispers (finding 13)
```python
# noteui.py, _rail_row_text
out.append(truncate(row.title, title_width), style=palette.body)   # before
out.append(truncate(row.title, title_width), style=palette.quiet)  # after
```
Section labels: `palette.heading` is muted **bold**; add a rail-only quiet
heading (`palette.quiet`, no bold) and use it in `_rail_panel_rows`.

**Brief delta:** "titles are body" → "rail titles are muted; the note is the only
body-weight text".

### A3. The invitation is legible (finding 4)
```python
# render_frame, ghost line
piece = Text(GHOST, style=palette.whisper)   # before — 2.86:1
piece = Text(GHOST, style=palette.quiet)     # after — muted, ~6:1
```
Checkbox brackets and tags stay `faint`; `faint` is for rules and the divider
only.

### A4. Done and stale are dim, not gone (finding 3)
`Palette.done` is `faint + dim` = 1.88:1. Add two tokens:

```python
# theme.py
@property
def done(self) -> str:
    return self.style(self.muted, dim=True)   # ~4.5:1 with the dim applied

@property
def stale(self) -> str:
    return self.style(self.muted)             # readable, a step under body
```
`_base_style`: `task-done → palette.done + _STRIKE`; `stale → palette.stale`.
The `· 9d` suffix goes to `palette.quiet`.

**Brief delta:** "dim, struck through" stays true; add "never below 4.5:1".

---

## B. Alignment

### B1. Two-cell gutter before the 120 divider (finding 5)
`note_width = content_width - (PANEL_WIDTH + 1)` leaves the text touching `│`.

```python
# render_frame, widths
GUTTER_BEFORE_DIVIDER = 2
note_width = content_width - (PANEL_WIDTH + 1 + GUTTER_BEFORE_DIVIDER)
```
and in the assembly, keep the divider where it is:

```python
row.append_text(piece)
row.append(" " * GUTTER_BEFORE_DIVIDER)
row.append("│", style=palette.whisper)
```
Text now ends two cells before the rule at every 120 frame. Verify: no body row
has `│` immediately after a non-space cell.

### B2. The 80 footer stops overhanging (finding 6)
Six pairs with two-space separators are 78 cells; plus `PAD` that is 80, two
past the rule at 78.

```python
# noteui.py, _keys
def _keys(pairs, palette, *, sep: str = "  ") -> Text: ...

# _footer_rows
one = _keys(pairs, palette)
if cell_len(one.plain) + PAD > width - PAD:
    one = _keys(pairs, palette, sep=" ")
```
All six keys stay; the gap tightens to one cell only when it must. Verify: every
footer row `cell_len <= width - 2 * PAD + PAD` and its last glyph is left of the
rule's last glyph.

### B3. The NEXT strip aligns with the note (finding 15)
Note text starts at column 4 (`PAD + gutter`); the strip puts `when` at 8.

Change the strip geometry to the panel's: `when` at `PAD + 2`, title at
`PAD + 2 + WHEN_COLUMN + 2`, and move the `NEXT` label to the right end of the
first strip row, right-aligned like `ctrl-t today`.

```text
before                          after
  NEXT  ! 3d        renew…         ! 3d        renew passport            NEXT
        14:00       dentist         14:00       dentist
```

### B4. One bottom at every size (finding 16)
60×18 has no rule above the footer; 80/120 do.

```python
footer_rule = 1          # was: 1 if width >= STRIP_MIN_WIDTH else 0
```
and at 60 reclaim the row from the strip spacer (`spacer = 0` when
`width < STRIP_MIN_WIDTH`), so the frame still fits 18 rows. Verify all three
frames keep their exact heights.

### B5. The keys card is a table (finding 9)
- Fixed key column: `KEY_COL = max(cell_len(k) for k, _ in _KEYS_CARD)` (18).
  Pad every key to 18, start every label at column 20.
- Truncate labels, never keys.
- One column below 80 (two columns at 60 makes each half 29 cells and truncates
  the labels the card exists to show).
- At 60×18 the body has 12 rows for a 14-row card: order the list by importance
  and show the first 11, with the twelfth row `… see ctrl-/ at a larger size`
  only if it fits; never truncate a label to nothing.
- Add the missing keys: `shift-arrow`, `ctrl-a`, `home/end`, `pgup/pgdn`,
  `ctrl-l`, `alt-z`.
- Last line of the card: `any key closes`.
- At 120 keep the rail visible beside the card (do not blank it).

---

## C. Copy

| Finding | Before | After |
|---|---|---|
| 13 | `type a line — it sorts itself` | `type — it goes on top` |
| 23 | `type prints as you type` | delete the row |
| 23 | `enter newline and capture` | `enter` · `new line` |
| 22 | `ctrl-r rescue: move to today` | `ctrl-r` · `move to today` |
| 22 | `ctrl-d done / reopen / promote` | `ctrl-d` · `done · again reopens` |
| 20 | `NEXT` over an empty strip | drop the label; message starts at col 4 |
| 19 | `note unavailable · <path> · ctrl-l retry` | `note unavailable · ctrl-l retry`, path after, `faint`, `~`-shortened |
| 21 | unreadable state still shows ghost + rail | body *is* the error; no ghost, no rail |

The unreadable state is the important one: it currently invites typing into a
file it just said it cannot read. Render:

```text
  note unavailable · ctrl-l retry
  ~/helm.md
```

and no cursor in the body until `ctrl-l` succeeds.

---

## D. Behaviour the snob saw but did not name as layout

### D1. Search narrows the rail (finding 12)
`_rail_panel_rows` / `_strip_rows` take `hits: set[int] | None`; when search is
open, keep only rows whose `line_no` is in `hits`. Empty result → the rail's
`no match` is already on the search band; the rail shows nothing.

### D2. Sticky marker stops repeating the note's first line (finding 14)
`_marker_row` gets `redundant: bool`. When `scroll == 0` and the first visible
body row is the day marker, render the sticky row as the hint only:

```text
                                                       ctrl-t today
  ## thu 03 dec
```
Same height, no duplicated date. Keep the full sticky row once the marker
scrolls away.

### D3. `·` means one thing (finding 17)
- all-day rail row: `when` = `all day` (fits the 10-cell column)
- stale rail row: `when` = `9d` (no `·`)
- `·` stays only as the separator before a tag or an age in the note body.

### D4. `! 3d` becomes words (finding 18)
Overdue `when` = `3d late`; row style stays `quiet`, no red.

### D5. One caret (finding 19)
Drop the reverse-video cell; keep the accent `▌` gutter on the caret's line.
Remove the `_apply_caret` call and the `caret` field from `Frame`'s use in
`noteapp` (keep the field for compatibility, always `None`).
If you prefer the reverse cell instead, delete the `▌` — but not both.

### D6. Wrapped cursor line (finding 19b)
`gutter = "▌ " if line_index == caret_pos.line else "  "` paints every visual
row. Pass `caret_visual_row` and use `▌` only when
`body_index == caret_row_in_body`; other rows of the same line get `"  "`.

### D7. `panel` earns its place (finding 20)
Pad every rail row to `PANEL_WIDTH` and style the padding `on_panel`, including
blank rows, so the margin is a band and not floating text. If that reads as a
box, delete the token instead — do not leave it defined and unused.

### D8. Header date is not zero-padded (finding 13, nit)
`_day_label` for the header: `thu 3 dec`. The note's own `## thu 03 dec` is the
user's text and must not be rewritten.

---

## Brief deltas (apply in the same commit)

`docs/DESIGN-BRIEF.md`:

1. "Rows are dim metadata, titles are body; the accent appears only on the
   cursor bar and times." → "Rows are dim metadata, titles muted; the accent
   appears only on the cursor bar and today's time."
2. "Footer. Keys in accent bold, labels muted" → "Keys in bold body, labels
   muted."
3. Done/stale: add "never below 4.5:1".

`docs/SPEC.md`: mirror the same three sentences in the `Anatomy` section.

---

## Verification (must all be true after the change)

```bash
PYTHONPATH=src .venv/bin/python -m helm --demo --preview 60x18
PYTHONPATH=src .venv/bin/python -m helm --demo --preview 80x24
PYTHONPATH=src .venv/bin/python -m helm --demo --preview 120x40
```

- still exactly 18 / 24 / 40 rows, every row exactly 60 / 80 / 120 cells
- no body row at 120 has a non-space cell immediately before `│`
- every footer row ends at or before the rule's last cell
- accent runs per frame: **1** (cursor bar) + at most 1 (today's time)
- done and stale text measured ≥ 4.5:1 against `#0B0C0E`
- keys card labels all start at the same column and no label is cut
- `pytest -q` green, `ruff check` clean, `scripts/tty_check.py` passes at all
  three sizes
