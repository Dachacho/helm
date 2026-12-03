# 05 · Competitors — five traditions, one lesson each

Not a survey. Five products chosen because each solves a real piece of the v0.4
problem — one note that sorts itself — and each shows exactly where that piece
breaks. Five different lineages: file-first notes, plain-text views, capture,
calm buckets, terminal.

| Product | Core loop in one line | Steal exactly one thing | Cut exactly one thing | Why it matters for a one-screen terminal app |
|---|---|---|---|---|
| **Obsidian daily notes** | Open today's file, append a thought at the bottom, close. | The *day* is the container: one ever-growing note, newest at top, no inbox/archive split to maintain. | The vault — plugins, graph, sync ceremony, the "system" around the text. | The note **is** the app. A terminal already gives you one buffer, instant open, and no chrome. Adding a second destination would be the only regression. |
| **org-mode agenda** | Type `* TODO` headings in plain text; `C-a a` renders an agenda that is *derived* from them. | The rail is a **projection** of the text, never a second store. One writer, so the text and the rail can never disagree. | The configuration surface — agenda files, custom commands, keybindings — that must be learned before the first useful render. | Recomputing the rail from the note on every keystroke is free at note size (< 2k lines). This is the architecture that makes "sorts itself" honest instead of magical. |
| **Todoist quick add** | One sentence into one box — `call nika tomorrow 4pm #job` — enter, gone. | Parse on capture: no form, no date picker, no project selector, no mode. | Projects, labels, priorities and filters as **required** structure (keep the word `#tag` only if the user types it). | The only input device in a TUI is keystrokes. A form is a screen, and a screen is a pause. Capture must cost exactly one line of typing. |
| **Things 3** | Write it down, give it a *when*, and it appears on the day it should — nothing else to file. | One date sorts everything: dated lines surface on their day; undated lines wait quietly and are never nagged. | The tabs — Today / Upcoming / Anytime / Someday as *places you navigate to*. | Buckets become **sections in one scroll**, not destinations. Zero navigation is the whole point of a 60×18 frame; the rail's headings do the work tabs would. |
| **taskwarrior** | `task add …`, then `task next` ranks by computed urgency you did not assign. | Ranking is **computed from the data**, deterministic, and explainable per row — nothing is manually prioritised. | `.taskrc`, the filter DSL, and the report/column config wall that stands between install and first answer. | Proves a terminal app can rank honestly at keystroke speed — and proves the exact thing that kills terminal tools is setup, not the interface. |

## Nobody does this

Every one of these products owns half the combination and refuses the other half.
Obsidian has the one big note but no sorting — you are the sorter. org-mode has
the derived view but makes you learn a language and a config file first. Todoist
has instant capture but no note: the sentence atomises into a row and the context
around it is lost. Things has calm sorting but hides it behind four tabs. taskwarrior
has honest ranking but needs a `.taskrc` and a filter dialect before it will speak.

Nobody ships **one text buffer that is simultaneously the note and the source of
the sorted rail, in a terminal, with no setup step**. That is the owned
combination: append at the top and you are writing a note; glance left and the
same bytes are a ranked rail; tick a box in the rail and the note text changes in
place, because the rail is not a database — it is a rendering. Add terminal speed
(open in ~50 ms, no browser, no sync, no account) and zero setup (no vault, no
config, no project taxonomy; the first line you type is already the system) and
the combination is not a feature list, it is a category nobody occupies: **the
note that sorts itself, where sorting is a camera angle, not a data entry job.**
The moat is not the parser or the ranker — both are simple and copyable. The moat
is that there is no second place for the truth to live, so there is no
reconciliation, no drift, and nothing to maintain.

## Graveyard — three shared patterns helm must refuse

1. **Setup before first use.** Vault, workspace, `.taskrc`, folder schema, tag
   taxonomy, sync account. Every tradition above charges an entry fee, and the
   fee is paid before any value arrives. *Why it breaks the 10-second promise:*
   the promise is about the decision you make in ten seconds, and a product that
   asks for ten minutes of configuration has already lost the morning. helm opens
   on an empty buffer that is already usable. Anything that must be configured is
   a default, not a question.

2. **Classification at capture.** Choosing a project, list, area, priority, or
   nesting level while the thought is still in your head. *Why it breaks it:* it
   inserts a decision between the thought and the keystroke, and the decision is
   about the tool's structure rather than the work. helm accepts one line and
   classifies nothing at entry — `#tag` if you type it, a date if you say one,
   otherwise it waits. The sorter is allowed to change its mind later; the writer
   is not asked to.

3. **A maintenance screen.** Weekly review, backlog triage, kanban, burndown,
   streak calendar, "inbox zero" queue — a separate place you must visit to keep
   the system from rotting. *Why it breaks it:* it turns the app into a second
   job with its own appointments, and an unvisited screen becomes guilt. helm's
   rescue is not a screen: stale lines rise to the top of the rail on their own,
   and the whole review is one pass of `d`, `⏎`, or delete while scrolling. If it
   needs a visit, it is a dashboard, and v0.4 has no dashboards.
