# v0.4 · Copy / Cut from the plain-text tradition

One note, sorted by a view. Everything below is judged by one question: *can a
line typed in ten seconds still be read in ten seconds a month later?* The
answer is not "more syntax"; it is **less syntax, kept in the line**.

| COPY — steal this | Source tradition | Why it fits a one-screen terminal app | Concrete v0.4 form |
|---|---|---|---|
| **Append-only capture at the top** | Karpathy's notes/worklog; Obsidian daily notes | Zero decisions at the moment of capture. A terminal is fastest when the cursor is already where the new line goes. | `a` inserts above the newest line; nothing is ever reordered by hand, only by the generated rail. |
| **Plain text is the source of truth** | todo.txt, org, everything before it | Users can open, grep, edit, or `git` the file without helm. It also makes helm replaceable — which is what makes it trustworthy. | `~/helm.md`; SQLite is a rebuildable index, never the record. Editing outside helm is a supported path. |
| **Dates live in the line, not in metadata** | todo.txt `due:2026-12-05`; org `SCHEDULED:` (the good half) | One line reads as a sentence, and a date you can see is a date you can fix by retyping. | `dentist tomorrow 14:00` stays literal; the parser lifts it, the file keeps the words you wrote. |
| **Checkbox is the whole state machine** | todo.txt `x 2026-12-03`; org `[ ]` / `[X]` | One glyph, one keystroke, no mode. `d` rewrites `[ ]` to `[x]` in place and the line keeps its position. | `[ ]` todo · `[x]` done (done-date appended once) · no other states; `NEXT` becomes a rail ordering, not a keyword. |
| **Recurrence is a phrase in the line** | org `+1w`; todo.txt `rec:1w` | Habits already repeat in the user's head as words. Keeping it in the line means the rule is visible when the reminder fires. | `every mon,wed gym 18:00`; completing rewrites the due words and leaves the checkbox open. |
| **Flat inline tags, no hierarchy** | todo.txt `+project @context`; org tags | Tags are typing shortcuts, not taxonomy. A terminal has no room for breadcrumbs. | `#health` only, one word, anywhere in the line; tags filter, they never nest or inherit. |
| **Agenda views are generated, never authored** | org agenda; Obsidian query blocks | The rail is the product's opinion; the note is the user's. Deleting the rail must lose nothing. | Rail = pure function of the file + clock: `NOW`, `TODAY`, `OVERDUE`, `LATER`; no view config on disk. |
| **Search by substring over lines** | grep; Obsidian quick switcher | The terminal already has the best search UI ever shipped: type, see matches, press enter. | `/` filters the whole note in place; the rail narrows with it. No query language, no index. |

| CUT — leave it behind | Source tradition | Why it would hurt this app | v0.4 form of the refusal |
|---|---|---|---|
| **Headline tree + TODO keyword cycling** | org | **Kills it #1.** A state machine (`TODO NEXT WAIT DONE`) turns one keystroke into a menu and asks the user to learn a schema before they can write a thought. | No headline levels, no `C-c C-t`; the only state is the checkbox, and ordering comes from the clock. |
| **Folding, promote/demote, subtree ops** | org, folding outliners | **Kills it #2.** Fold state is per-screen state that must be saved, restored, and explained — and it fights a one-screen app whose job is to show one slice. | Flat lines. The rail is the only folding helm ever does: by date, automatically. |
| **Org agenda as a configurable query engine** | org `org-agenda-files`, custom commands, refile, bulk reschedule | **Kills it #3.** Multi-file agenda config is a second product with its own syntax, and it invites the user to tune views instead of doing the work. | One file, four fixed sections, zero configuration; `helm` opens and there is the day. |
| **Property drawers / `:PROPERTIES:` / IDs / links** | org, Logseq | Metadata outside the line is invisible when you read the file, and forces a parser the user can't reason about. | If a fact matters, it is a word in the line; nothing hides behind `:KEY:` or `[[id:…]]`. |
| **Priorities, counters, statistics cookies** | org `[#A]`, `[/]`, `[2/5]` | Borrowed urgency with no source of truth — and it turns the note into a scoring exercise, which is the dashboard this product refuses to be. | No priorities. Order is: overdue, today, later, and nothing else. |
| **Tables, source blocks, babel, LaTeX** | org | The moment the file can execute or render, helm becomes a note editor and loses the ten-second frame. | Prose and checkbox lines only; a `|` table is just a line with pipes and stays one. |
| **Backlinks, graph, plugins, multiple vaults** | Obsidian | The second system starts here. A graph is the opposite of a decision surface. | One file, one path, no plugin surface, no open-in-editor round trip required. |
| **Archive files, monthly pages, done-chore lists** | org archive, journal-per-day | Archiving is a ritual that produces a second place to look; the user is applying for jobs, not curating an archive. | Done lines stay in place and dim after 7 days, off the rail; physical archiving is deliberately not built. |

**The three that would kill it, by name:** TODO keyword cycling, folding/subtree
operations, and `org-agenda` custom views. Each one is a schema the user must
maintain, and each one replaces "what do I do now" with "how is this filed".

---

## Minimum plain-text grammar

```text
Line := "[ ] " | "[x] " | prose | blank        — checkbox optional, blank = separator
Date := today | tomorrow | mon..sun | 14:00 | 9am | 12 dec | 2026-12-05   (literal, anywhere)
Rule := every <day[,day]> | daily | weekly | monthly  ·  #tag  ·  nothing else
```

Everything the parser cannot match stays in the title. No properties, no
priorities, no links, no templates, no nesting — three lines of grammar, and the
fourth thing you want to add is a bug in the design.
