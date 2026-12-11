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

## Snapshot (2026-12-11, alpha-0.0.2)

- **All 7 phases (0–6) complete, plus the alpha-0.0.2 UI/UX & ops pass**
  (settings + themes, split queues, auto-triage worker, About page,
  author credit, versioning). Feature-complete for v1.
- Repo: `D:\AI\ticket-triage\` — standalone git repo, branch `main`.
  Everything (code, DB, corpus, KB, tests, docs, launcher) lives in this one
  folder per the owner's one-folder rule.
- DB `data/tickets.db` (git-ignored, generated): 71 tickets · 47 triaged ·
  41 advised · 19 KB articles · 38-case golden set fully advised, 0 degraded.
- Prompt versions: **triage-v2** (current; triage-v1 rows still cached for
  A/B) · **advise-v3**. Engine: Qwen4-35B-A3B at `http://127.0.0.1:8080/v1`.
- Tests: **135/135** (15+26+29+21+22+22 across phases 1–5, 7; phase 6 is
  packaging, no tests), stdlib unittest, no LLM/network — run in ~8 s.
- Eval history (`eval_runs`): id 1 = triage-v1 baseline · id 2 = triage-v2 ·
  id 6 = canonical v2 + advice run (citation coverage 96%, 24/25 eligible).
- Headline result: one prompt iteration lifted priority-exact **31.6% →
  68.4%**, within-1 → **100%**, category → **100%**, KB hit@3 **96%**.
- Dashboard: user instance on port **8766** (hidden pythonw; stops when the
  tab closes). `StartUp-TriageUI.vbs` is the double-click launcher.
  **The running 8766 instance is still alpha-0.0.1 code** — close the tab
  and relaunch the .vbs to pick up alpha-0.0.2 (new UI, auto-triage worker,
  WAL mode).
- Latest commit: see `git log --oneline` (phase commits: 77476ef P1 ·
  d624ec4 P2 · d7788f9 P3 · f1f6e3b P4 · f387f61 launcher · 2c6b696 P5 ·
  phase-6 packaging · alpha-0.0.2 release commits at HEAD). Annotated tags:
  **alpha-0.0.1** (e444a73, finished-alpha baseline) · **alpha-0.0.2**
  (UI/UX + ops pass). Build history: CHANGELOG.md.

## How to run / verify

    cd D:\AI\ticket-triage
    python tests/test_phase1.py        # …through test_phase7.py (or loop)
    python triage.py engine-check      # local LLM engine health
    python triage.py --version         # build label (alpha-0.0.2)
    python triage.py serve --open      # dashboard :8766 (or double-click the .vbs)
    python triage.py eval --run        # re-score golden set (cached: free)
    python triage.py eval --run --with-advice   # + citation coverage
    python triage.py eval report       # run history

Full cold-start (fresh machine, no DB): `init` → `generate` → `kb sync` →
engine-check → `run --batch` → `recommend --batch` → `eval --run
--with-advice`. See README.md Quickstart.

**Interpreter note:** tests/CLI were verified on both the Hermes venv python
and the stable user install `C:\Users\seth8\AppData\Local\Programs\Python\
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
3. **Git identity before any GitHub push** — repo-local placeholder
   identity (seth8 / seth8@localhost). He must set real `user.name` /
   `user.email` before pushing; publicness/timing is his call.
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
   server gets killed at timeout, leaving a half-dead socket.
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