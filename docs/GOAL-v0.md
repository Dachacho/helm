# GOAL — helm v0

## Mission

Make helm v0 feel like a tool a human actually wants to open every morning: **one screen, obvious, fast, beautiful.** Not a feature demo. A daily driver.

## Read first

1. `AGENTS.md`
2. `docs/SPEC.md`
3. `docs/ROADMAP.md`
4. `research/helm/DOSSIER.md`
5. `research/helm/DESIGN.md`
6. `research/helm/PRODUCT.md`

If a TUI design skill is provided, read it and treat it as authoritative for visual and interaction decisions. Otherwise `DESIGN.md` is.

## The bar

A stranger opens helm and within **5 seconds** knows:

1. What's happening today.
2. The one thing to do now.
3. What's slipping.
4. How to act (`d` / `r` / `q`) and how to get help (`?`).

No instructions. No config required beyond defaults.

## Priorities, in order

1. **Intuition over features.** Cut anything that doesn't help the 5-second read.
2. **Designed empty and error states.** Blank panes are bugs.
3. **One accent, aligned columns, no boxes.** Calm, not busy.
4. **One-keystroke actions.** No chords, no hidden modes.
5. **Fast.** < 150 ms paint, no blocking I/O in the UI.
6. **80×24 minimum**, 120×40 comfortable.

## UX checklist

- [ ] Every section label is plain language, not jargon.
- [ ] Every key is visible in the footer or `?` help.
- [ ] Every empty state explains what to do next.
- [ ] Every error says what failed and what still works.
- [ ] Every action gives feedback (toast or visible change).
- [ ] No hidden modes. No modal traps.
- [ ] No meaning conveyed by color alone (symbols + text too).
- [ ] No layout jump when data changes.
- [ ] A first-time user can add an event/task without reading docs.
- [ ] The screen reads top-to-bottom: today → now → next → slipping → momentum.

## Scope

Implement the unchecked **v0** items in `docs/ROADMAP.md`, in order. Suggested sequence:

1. In-TUI `a` add task, `n` note (modal input)
2. `?` help overlay
3. Tests for `flow.py`
4. `helm now` one-liner
5. Background weather refresh (non-blocking, cached fallback)
6. `helm init` config wizard
7. Snapshot tests at 80×24 and 120×40
8. Design polish: spacing, empty states, errors

Do **not** add: AI, job tracker, note editor, planner with priorities/tags, habit streaks, accounts, sync, native/web/mobile app, or new dependencies without asking.

## Rules

- One roadmap item per commit.
- Smallest change. No unrelated refactors.
- Run `helm --dump-state` and the TUI at 80×24 and 120×40 after every change.
- Update `docs/SPEC.md` and `docs/ROADMAP.md` when behaviour changes.
- Never edit `research/` or publish its contents.
- If a design skill conflicts with `DESIGN.md`: the skill wins for visuals, `DESIGN.md` wins for scope.

## Definition of done

- [ ] All v0 roadmap items checked.
- [ ] `helm` runs from a clean config with no crashes.
- [ ] `d`, `r`, `q`, `?`, `a`, `n` work.
- [ ] Empty states: no events, no tasks, no weather, no inbox.
- [ ] Error states: missing files, offline weather, unreadable progress.
- [ ] No blocking calls in `app.py`.
- [ ] 80×24 and 120×40 verified (snapshot or screenshot).
- [ ] README updated with keys and one screenshot.
