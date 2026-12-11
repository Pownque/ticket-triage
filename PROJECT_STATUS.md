# PROJECT STATUS — resume point for a fresh context

**Read this first in any new session working on this project.** It is the
clean handoff: where things stand, how to run everything, what is open, and
the conventions to follow. Deeper references: [PLAN.md](PLAN.md) (the plan +
§18 append-only decision log), [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
(as-built wiring), [docs/DECISIONS.md](docs/DECISIONS.md) (reasoning),
[docs/DEMO.md](docs/DEMO.md) (the interview walkthrough). The harness-level
state file `D:\AI\experience\STATE.md` carries the NEXT bullet for this
project and points here.

---

## Snapshot (2026-12-11, alpha-0.0.3)

- **All 7 phases (0–6) complete, plus two owner change-list passes**:
  alpha-0.0.2 (settings + themes, split queues, auto-triage worker, About
  page, author credit, versioning) and alpha-0.0.3 (build label under the
  credit, fluid responsive layout verified 1920→414px (no column ever
  hidden or clipped), Completed-ticket
  lifecycle, usage simulator, and the "Triage now" button addendum —
  pressing replaces scheduled ticking as the primary auto-triage control,
  with a live per-ticket feed). Feature-complete for v1.
- Repo: `D:\AI\ticket-triage\` — standalone git repo, branch `main`.
  Everything (code, DB, corpus, KB, tests, docs, launcher) lives in this one
  folder per the owner's one-folder rule.
- DB `data/tickets.db` (git-ignored, generated): 71 tickets · 47 triaged ·
  41 advised · 19 KB articles · 38-case golden set fully advised, 0 degraded.
  Schema is v3 as of alpha-0.0.3 (`tickets.closed_at`); the real DB still
  carries v2 rows and migrates in place the first time 0.0.3 code opens it
  (migration verified on a 71-ticket copy).
- Prompt versions: **triage-v2** (current; triage-v1 rows still cached for
  A/B) · **advise-v3**. Engine: Qwen4-35B-A3B at `http://127.0.0.1:8080/v1`.
- Tests: **183/183** (15+26+29+21+22+22+48 across phases 1–5, 7–8; phase 6
  is packaging, no tests), stdlib unittest, no LLM/network — run in ~9 s.
- Eval history (`eval_runs`): id 1 = triage-v1 baseline · id 2 = triage-v2 ·
  id 6 = canonical v2 + advice run (citation coverage 96%, 24/25 eligible).
- Headline result: one prompt iteration lifted priority-exact **31.6% →
  68.4%**, within-1 → **100%**, category → **100%**, KB hit@3 **96%**.
- Dashboard: user instance on port **8766** (hidden pythonw; stops when the
  tab closes). `StartUp-TriageUI.vbs` is the double-click launcher.
  **The running 8766 instance predates alpha-0.0.2** — close the tab and
  relaunch the .vbs to pick up alpha-0.0.3 (responsive UI + build label,
  Completed segment, usage simulator, auto-triage worker, WAL mode,
  schema v3 migration).
- Annotated tags: **alpha-0.0.1** (e444a73, finished-alpha baseline) ·
  **alpha-0.0.2** (UI/UX + ops pass) · **alpha-0.0.3** (responsive +
  completed lifecycle + simulator). Build history: CHANGELOG.md.

## How to run / verify

    cd D:\AI\ticket-triage
    python tests/test_phase1.py        # …through test_phase8.py (or loop)
    python triage.py engine-check      # local LLM engine health
    python triage.py --version         # build label (alpha-0.0.3)
    python triage.py serve --open      # dashboard :8766 (or double-click the .vbs)
    python triage.py eval --run        # re-score golden set (cached: free)
    python triage.py eval --run --with-advice   # + citation coverage
    python triage.py eval report       # run history
    python triage.py simulate --ticks 5 --interval 2   # usage simulator (headless)

Full cold-start (fresh machine, no DB): `init` → `generate` → `kb sync` →
engine-check → `run --batch` → `recommend --batch` → `eval --run
--with-advice`. See README.md Quickstart.

**Interpreter note:** tests/CLI were verified on both the Hermes venv python
and the stable user install `%LOCALAPPDATA%\Programs\Python\
Python313\python.exe` (3.13.3). The VBS launcher pins that absolute path —
never bare `python` from PATH (first hit is the Hermes venv and drifts).

## Open items (owner decisions — none block anything)

1. **Golden-set label review** — `corpus/golden_set.json` labels are
   agent-drafted and marked pending his editor review (same deferral
   pattern as the KB). The 12 within-1 priority boundaries are listed in
   PLAN.md §18 / the eval report's notable-errors for his judgment.
2. **KB editor pass** — all 19 articles carry draft-status lines; he
   deferred ("placeholder for now"). The eval's 13 KB-gap chips are the
   prioritized "write these next" backlog; KB-019 tag strengthening
   (loaner/spare/swap) is the known T-0023 retrieval fix candidate.
3. **Git identity — RESOLVED 2026-12-11 (portfolio phase 0)** — global +
   repo-local identity is now the GitHub noreply pair (Pownque /
   <id>+Pownque@users.noreply.github.com); all 16 commits re-cut to it
   before any push (tags alpha-0.0.1/2/3 re-pointed; messages, author
   dates, and tagger dates preserved). Pre-push leftover: the VBS
   launcher still pins a local-user interpreter path — genericize +
   owner double-click verify before the repo goes public.
4. **Stretch backlog (explicitly out of v1):** draft customer replies
   (v1.1 candidate) · duplicate detection · embedding retrieval ·
   analytics view · intake form · cloud-backend demo mode · public repo.

## Conventions for continuing work

- **Phase gates:** the owner greenlights each phase ("start phase N");
  build to the acceptance criterion, then stop and report. PLAN.md §14
  holds the table; §18 is the append-only decision log — append entries,
  never rewrite history.
- **One folder:** everything stays under `D:\AI\ticket-triage\`.
- **Stdlib-first:** no pip installs; house conventions per the
  `local-tool-builder` skill (gilded dark/gold UI, tab-lifecycle server,
  hidden .vbs launcher).
- **Single-engine constraint:** this machine runs ONE local serving engine
  at a time (localhost:8080, 1 slot). Agent batch work runs one at a time;
  long batches can ride the idle-gated scheduler
  (`python D:\AI\scheduler\scheduler.py enqueue "<task>"`).
- **The agent can never execute `StartUp-*.vbs`** (owner deny rule
  `'> *[Ss]tartup*'`) — verify launcher behavior via direct pythonw
  invocation; the owner double-clicks the .vbs for real use.
- **No real PII, no secrets** anywhere in the repo; `data/`, `__pycache__/`,
  `*.pyc`, `server.log` are git-ignored.
- **Prompt changes:** bump the prompt version, re-run the eval, and never
  let degraded rows stick (batch runners auto-retry them; metrics count
  latest-row-per-ticket).

## Project-specific pitfalls (learned the hard way — all in PLAN.md §18)

1. **Per-stage token budgets must be wired on every call path.** The eval
   CLI once reused the triage 2048-token cap for advice calls → truncated
   JSON → 7/38 degraded. Fixed with a dedicated `advise_chat_fn` + a
   regression test that pins routing.
2. **SQLite orders integers before text** regardless of value — queue sort
   keys must be one type (text `'9'`, not numeric `5`).
3. **Hash-navigation SPAs need a real `location.reload()`** after editing
   index.html — a hash-only change never refetches the document.
4. **Trust served bytes** over browser-reported metadata when they
   disagree (curl the file / grep the source before chasing ghosts).
5. **Servers run `background=true`** in agent terminals — a foreground
   server gets killed at timeout, leaving a half-dead socket. Even
   background sessions can be reaped mid-conversation; for long verification
   runs, detach instead: `powershell Start-Process ... -WindowStyle Hidden
   -RedirectStandardOutput log -RedirectStandardError errlog` (logs under
   the scratch dir) so the server survives independently of the terminal.
6. **Large authored data files are built by script** (execute_code +
   json.dump + pre-write assertions), never hand-written JSON blobs.
7. **`eval report` NULL-limit:** sqlite3 rejects binding NULL into
   `LIMIT ?` — `eval_summary` coerces `int(limit or 10)`.
8. **Literals assigned to KEY-ish identifiers can arrive masked as `***`
   through agent tool channels** (alpha-0.0.2: `THEME_KEY`, `KEY_ENABLED`)
   — after agent edits, grep for `***` and verify on disk; the test suite
   caught it here.
9. **`--db` and `--version` are top-level flags**: `triage.py --db PATH
   serve`, never `serve --db PATH` (argparse rejects the subcommand form).
10. **Responsive CSS must come after the base rules it overrides** — media
    queries add no specificity, so a later base rule (e.g. `.evaltbl`'s
    grid) silently wins against an earlier `@media` block at equal
    specificity. The alpha-0.0.3 sweep caught the eval grid keeping 8
    tracks at 414px because of exactly this.
11. **The browser caches the dashboard HTML** — the server re-reads
    index.html per request, but a stale browser copy made fixes look
    ineffective. Append a cache-busting query (`?cb=N#/route`) before
    concluding a UI fix "didn't work".

## Where the truth lives (map)

| Question | Source |
|---|---|
| What was decided, when, why | PLAN.md §17 (locked) + §18 (append-only log) |
| Build history + version convention | CHANGELOG.md + annotated git tags |
| How the code is wired | docs/ARCHITECTURE.md + the modules themselves |
| Why a choice was made (narrative) | docs/DECISIONS.md |
| Current state / counts / open items | this file |
| Harness-level state (what the agent reads first) | D:\AI\experience\STATE.md NEXT bullet |
| Demo / interview walkthrough | docs/DEMO.md |
| Eval metrics history | `eval_runs` table + dashboard `#/eval` |
| Golden labels | corpus/golden_set.json (pending owner review) |
| KB articles | kb/*.md (source of truth; `kb sync` loads into DB) |