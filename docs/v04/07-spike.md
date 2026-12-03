# 07 — Spike: a 50,000-line note in one terminal widget + FTS5

**Status:** throwaway spike, v0.4. Code lives in `spike/` in this worktree only,
never wired into `src/helm`. The numbers are the deliverable.

**Environment:** Textual **8.2.8**, Rich (bundled), Python **3.13.2**,
SQLite 3.x with FTS5, macOS (darwin), Apple Silicon.
Interpreter: `/Users/mr.mgeli/Desktop/helm/.venv/bin/python`.

**Question:** can ONE note of 50,000 lines be the app — rendered in a
virtualized 60×18 Textual view (no 50k widgets), jumpable, cursor-tracked, and
searchable incrementally with SQLite FTS5 — at a 60fps-ish budget?

---

## What was built (spike/, ~230 lines)

| File | What it does |
|---|---|
| `spike/note.py` | deterministic 50k-line note (tasks, times, headings, tags, rare words) |
| `spike/docview.py` | `DocView(ScrollView)`: `virtual_size = Size(0, 50_000)`, one `render_line(y)`, cursor line, `jump_to(n)`, vim keys, per-frame compose timer |
| `spike/fts.py` | SQLite FTS5 (`content='notes'`) over the same lines, prefix `MATCH`, `snippet()` |
| `spike/bench.py` | the harness: cold start, jumps, scrolls, FTS, RSS |
| `spike/coldstart.py` | child process for the cold-start-to-first-paint measurement |
| `spike/frame.py` | dumps a real 60×18 frame (proof of correctness) |

The document widget creates **one** widget and renders **18 lines** per frame,
regardless of note length. No per-line widget, no `RichLog`, no `pre-rendered`
full-document renderable.

---

## Exact commands run

```bash
cd /Users/mr.mgeli/.local/share/opencode/worktree/70e1bc/v04-spike

# full bench at three note sizes (5 runs each, 20 jumps + 20 scrolls per run)
SPIKE_N=2000   /Users/mr.mgeli/Desktop/helm/.venv/bin/python -m spike.bench
SPIKE_N=50000  /Users/mr.mgeli/Desktop/helm/.venv/bin/python -m spike.bench
SPIKE_N=200000 /Users/mr.mgeli/Desktop/helm/.venv/bin/python -m spike.bench

# same 50k note with Textual's 60fps cap removed, to expose real frame cost
TEXTUAL_FPS=1000 SPIKE_N=50000 /Users/mr.mgeli/Desktop/helm/.venv/bin/python -m spike.bench

# proof the view actually renders the right lines at 60x18
/Users/mr.mgeli/Desktop/helm/.venv/bin/python -m spike.frame
```

Raw output is kept beside this file: `lab/spike-runs/n2000.txt`,
`n50000.txt`, `n200000.txt`, `n50000-fps1000.txt`, `frame-text.txt`.

Measurement notes: `time.perf_counter()` / `perf_counter_ns()` throughout.
A "jump" is `view.jump_to(line)` → the next painted frame
(`call_after_refresh` + an `asyncio.Event`), i.e. end-to-end, not just our code.
"compose" is the sum of the 18 `render_line()` calls that build that frame —
the part that could scale with N. Headless `run_test(size=(60,18))`; Textual's
default `MAX_FPS = 60` throttles refreshes to one screen tick (16.7 ms), which is
why the capped frame numbers sit on that floor.

---

## Raw output (50,000 lines, the run that matters)

```text
# textual 8.2.8 · python 3.13.2
# note=50000 lines · tmp=/var/folders/.../helm-spike-...
# generated 50000 lines · 2.5 MB · 189 ms
# fts5 build 181 ms · 5.2 MB
# first query (warm-up) 5.29 ms · hits 8
# cold run 1: wall 288 ms · {'total_ms': 183.1, 'import_ms': 108.0, 'read_50k_ms': 5.4,
#   'fts_open_ms': 9.0, 'first_paint_ms': 60.7, 'lines': 50000, 'wall_ms': 288.2}
# cold run 2: wall 274 ms · {'total_ms': 182.2, 'import_ms': 107.6, 'read_50k_ms': 5.4,
#   'fts_open_ms': 8.9, 'first_paint_ms': 60.2, 'lines': 50000, 'wall_ms': 274.1}
# cold run 3: wall 285 ms · {'total_ms': 192.1, 'import_ms': 108.3, 'read_50k_ms': 5.5,
#   'fts_open_ms': 9.0, 'first_paint_ms': 69.3, 'lines': 50000, 'wall_ms': 285.3}
# cold run 4: wall 276 ms · {'total_ms': 183.4, 'import_ms': 108.6, 'read_50k_ms': 5.5,
#   'fts_open_ms': 9.0, 'first_paint_ms': 60.3, 'lines': 50000, 'wall_ms': 276.4}
# cold run 5: wall 278 ms · {'total_ms': 184.2, 'import_ms': 109.2, 'read_50k_ms': 5.5,
#   'fts_open_ms': 9.1, 'first_paint_ms': 60.4, 'lines': 50000, 'wall_ms': 277.6}
# rss before frame runs 56 MB · after 35 MB
{
 "kind": "frames",
 "n": 100,
 "jump_p50": 16.730,
 "jump_p95": 19.553,
 "jump_max": 134.446,
 "scroll_p50": 16.633,
 "scroll_p95": 23.134,
 "compose_p50": 0.654,
 "compose_p95": 1.572,
 "compose_n": 205,
 "rss_mb": 35.27
}
# fts run 1: p50 5.03 ms · p95 14.00 ms · max 17.16 · hits 120
# fts run 2: p50 4.94 ms · p95  9.89 ms · max 10.18 · hits 120
# fts run 3: p50 4.99 ms · p95  9.74 ms · max 10.14 · hits 120
# fts run 4: p50 4.94 ms · p95  9.75 ms · max 10.02 · hits 120
# fts run 5: p50 5.03 ms · p95 10.16 ms · max 10.24 · hits 120
{
 "kind": "fts",
 "n": 100,
 "queries": 20,
 "p50": 4.936,
 "p95": 10.139,
 "max": 17.160,
 "mean": 3.263
}
# sample snippets:
#   845: 00845 scroll attention plants [flashattention]
#   885: 00885 agenda notes midterm [flashattention]
#   2068: 02068 cursor final virtual [flashattention]
{
 "kind": "cold",
 "n": 5,
 "wall_p50": 277.580,
 "wall_p95": 288.198,
 "total_p50": 183.404,
 "paint_p50": 60.374,
 "read_p50": 5.495,
 "rss_mb": 40.31
}
```

Real frame, `DocView` jumped to line 31,337, 60×18 (from `spike/frame.py`):

```text
31321 nika daily embedding gym query morning
31322 ### dentist agenda descent weekly descent snippet pas…
31323 ### desk review cursor attention spec weekly
31324 descent broke rotting midterm attention gym dentist r…
31325 jobs.ge quiz passport fts query gradient virtual lear…
31328 evening job quiz descent dentist stale jobs.ge shipped
31331 attention index tinygpt editor transformer embedding
31333 - [ ] cursor monthly review index @8
31337 prep broke coffee embedding taxes apply chapter
```

The 2-char-prefix queries are the slow tail: `st` = 17.2 ms, `fl` = 14.0 ms;
3+ chars all land at 5–10 ms. `p95 = 10.1 ms` is broad-prefix masquerading as a
distribution.

---

## Results

| Metric (50,000 lines unless noted) | p50 | p95 | max |
|---|---:|---:|---:|
| Cold start, process wall clock | **277.6 ms** | 288.2 ms | — |
| …of which Python + Textual import | 108.0 ms | — | — |
| …of which read 2.5 MB note file | 5.5 ms | — | — |
| …of which open + count FTS5 db | 9.0 ms | — | — |
| …of which Textual start → first frame | 60.4 ms | — | — |
| Jump to line, end-to-end @ 60 fps cap | 16.73 ms | 19.55 ms | 134.4 ms |
| Jump to line, end-to-end, cap removed (1000 fps) | **2.53 ms** | 3.30 ms | 4.17 ms |
| Scroll 1 line, end-to-end, cap removed | 1.63 ms | 2.85 ms | — |
| **Visible-window compose (18 lines)** | **0.65 ms** | **1.57 ms** | — |
| FTS5 prefix query + snippets (120 hits) | 4.94 ms | 10.14 ms | 17.16 ms |
| RSS, 50k lines + FTS db open | 35–56 MB | — | — |

Scaling — the point of the spike (same code, only N changes):

| N | compose p50 | jump p50 (60 fps cap) | FTS p95 | cold wall p50 | RSS |
|---:|---:|---:|---:|---:|---:|
| 2,000 | 0.56 ms | 16.68 ms | 0.65 ms | 260 ms | 39 MB |
| 50,000 | 0.65 ms | 16.73 ms | 10.14 ms | 278 ms | 40 MB |
| 200,000 | 0.83 ms | 16.63 ms | 44.09 ms | 317 ms | 86–93 MB |

View cost is flat (+0.18 ms from 2k → 200k). Search cost is linear-ish
(0.65 ms → 10.1 ms → 44.1 ms p95). **The note size is not the constraint; the
FTS query breadth is.**

---

## Headline number

> **0.65 ms** — the p50 cost to compose a 60×18 frame of a 50,000-line note,
> i.e. **3.9 % of a 60 fps frame budget**, and 0.09 ms more than the same code
> renders a 2,000-line note.

Rendering a 50k-line note is free. The only number that can hurt is FTS, and
only for 2-character prefixes.

---

## Verdict

1. **Yes.** A 50,000-line note + FTS5 fits 60×18 at 60 fps with ~96 % of every
   frame unspent: 18 rendered lines per frame, jump anywhere in 0.65 ms of work.
2. Measured jump-to-frame is 2.5 ms uncapped and sits exactly on Textual's
   16.7 ms tick when capped — the update loop, not the document, is the floor.
3. Search needs one product rule: **don't query below 3 characters, and
   debounce ~120 ms**; at 3+ chars FTS5 is 5–10 ms p95, at 2 chars it is 17 ms.
4. Cold start is 278 ms wall (108 ms import, 60 ms Textual, 15 ms for the 50k
   note) — under the 300 ms human-noticeable line; a 200k note would push it.
5. **Risk:** only FTS breadth and one 134 ms jump outlier (GC / first-jump
   warm-up, not reproducible in the uncapped run). 50k is safe; 200k is safe to
   *render* but search must then be async or capped. Nothing here blocks v0.4.

---

## Independent re-run (same day, by the synthesis owner)

```bash
cd ~/.local/share/opencode/worktree/70e1bc/v04-spike
SPIKE_N=50000 /Users/mr.mgeli/Desktop/helm/.venv/bin/python -m spike.bench
```

Result: `compose_p50 0.673 ms`, `compose_p95 1.914 ms`, `cold wall_p50 290.9 ms`,
`FTS p95 10.13 ms`, 205 composed frames, 5 runs. The original numbers reproduce
within noise; the conclusion does not change.
