# Architecture (as built)

This document describes what the code actually does — the source of truth for
how the system is wired. For *why* it was built this way, see
[DECISIONS.md](DECISIONS.md); for the original plan and its evolution, see
[../PLAN.md](../PLAN.md) (§17 decisions, §18 append-only decision log).

Stack constraint: **Python 3 stdlib only** — `sqlite3`, `argparse`,
`urllib`, `http.server`, `json`, `re`. No pip installs, no build step, no
frameworks. Every component runs on a bare Python 3.13.

## Pipeline overview

```
 [corpus/seed_tickets.json]      [CSV/JSON helpdesk export]
   71 authored seeds                  |
          |                     IMPORTER (column maps:
          |                     generic / snow / jira / zendesk,
          |                     dry-run, body-hash dedupe)
          v                           v
      GENERATOR ------------> [SQLite: tickets]
   (deterministic seed)            |
                                   v
                          TRIAGE STAGE  (lib/triage.py, prompt triage-v2)
        LLM proposes: category / subcategory / urgency(1-4) / impact(1-4)
                      confidence / rationale  ->  one structured JSON call
                                   |
                          RULES ENGINE  (config/triage_rules.json)
        deterministic overrides: security floor P2 · VIP bump · outage->P1
        priority matrix: u×i -> P1..P4 -> SLA target; every override logged
                                   |
                        [SQLite: triage_results]   (cached by
                                   |               ticket+prompt_version+model)
                                   v
                          KB RETRIEVAL  (lib/kb.py — deterministic)
        keyword scoring over kb/*.md synced to kb_articles:
        title hits ×3 · tag hits ×2 · body hits ×1 (capped) + category bonus
                                   |
                          ADVICE STAGE  (lib/recommend.py, prompt advise-v3)
        LLM synthesizes fix steps citing ONLY retrieved article IDs
        -> ungrounded citations dropped + noted
        deterministic flags (security/VIP/sensitive-data) merged pre-LLM
                                   |
                 [SQLite: advice + recommendations]
                                   |
              ┌────────────────────┼────────────────────┐
              v                    v                    v
        CLI (triage.py)     WEB DASHBOARD          EVAL HARNESS
        argparse views      (lib/dashboard.py +    (lib/eval.py —
                            web/index.html,        golden set -> metrics
                            read-only, gilded)     -> eval_runs history)
```

## Module map

| File | Responsibility |
|---|---|
| `triage.py` | CLI entry point. Subcommands: `init`, `generate`, `import`, `add`, `list`, `show`, `run`, `queue`, `kb` (`sync`/`list`/`search`), `recommend`, `serve`, `eval` (`--run`/`report`), `simulate`. Wires engines to the LLM client; owns per-stage token budgets. |
| `lib/db.py` | Schema (8 tables + migrations v1→v2→v3; v3 adds `tickets.closed_at`, alpha-0.0.3), connection helpers (WAL journal mode since alpha-0.0.2), `lookup_ticket` (bare number → `T-NNNN`) + `set_ticket_status` (close/reopen). |
| `lib/generator.py` | Deterministic seeded ticket generation from `corpus/seed_tickets.json`. `category_hint` is authoring metadata and is **never stored in the DB** (tests enforce no-leak) — it only seeds golden-set ground truth. |
| `lib/importer.py` | CSV/JSON import with configurable column maps, dry-run preview, body-hash dedupe. |
| `lib/views.py` | Terminal formatting (ticket list/detail, triage card, advice card). |
| `lib/llm.py` | Provider-agnostic OpenAI-compatible chat client over `urllib`. Config from `config/llm.json` with `TRIAGE_LLM_*` env overrides. `probe()` for engine health. |
| `lib/triage.py` | Triage stage: prompt (`triage-v2`), taxonomy, response validation, rules matrix application (with override logging), cache, queue rows, JSON extraction. |
| `lib/recommend.py` | Advice stage: prompt (`advise-v3`), retrieval call, citation grounding validation, deterministic flag merge, cache, degrade path, batch candidates. |
| `lib/kb.py` | KB store: front-matter parsing of `kb/*.md`, `sync` upsert into `kb_articles`, deterministic keyword search with scoring weights + stopword list. |
| `lib/eval.py` | Golden-set harness: loads `corpus/golden_set.json`, runs both stages (injected `chat_fn` — tests never touch the network), computes metrics, writes `eval_runs`, renders the report, feeds the dashboard API. |
| `lib/dashboard.py` | Data layer (pure functions over a connection) + hardened `http.server`: pre-bind port probe, `/api/ping` heartbeat, `/api/goodbye` beacon, `--tab-timeout` backstop, auto-triage + simulator worker lifecycles, `/api/autotriage`, `/api/simulate`, `/api/ticket/<id>/status`. |
| `lib/autotriage.py` | Scheduled auto-triage worker (alpha-0.0.2): settings persisted in `meta`, single-flight lock, engine-probe skip, batch triage through the same pipeline/cache/rules as CLI `run --batch`. Default OFF; daemon thread that lives with the server process. |
| `lib/simulator.py` | Usage simulator (alpha-0.0.3): `SimEngine` (injected `probe`/`chat_fn`/`advise_chat_fn`/`rules` — never touches the network itself) + `SimulatorWorker`, a dashboard daemon thread that picks one weighted-random action per tick (intake 30 / triage 30 / advise 15 / close 20 / reopen 5) and writes through the real pipeline. Intake draws from the 28-entry `corpus/sim_intake.json` pool. Same contract as the auto-triage worker: default OFF, `meta`-persisted settings, single-flight lock, engine-probe skip, lives and dies with the tab. |
| `web/index.html` | Single-file gilded UI (dark + warm-paper light theme): hash routing (`#/queue`, `#/ticket/<id>`, `#/kb`, `#/kb/<id>`, `#/eval`, `#/sim`, `#/about`, `#/settings`), fetch-based API client, mini markdown renderer. No build step, no CDN. Responsive: fluid auto table layout — columns size to content and stretch with the window; no fixed widths, no breakpoint column-hiding; the subject column wraps to absorb squeeze; density tiers (wrap-able names/stamps/chips ≤1340px, contained scroll box ≤1150px, compact padding ≤900px, phone font ≤519px); verified page-overflow-free with every column visible 1920px → 414px. |

## Data model

SQLite at `data/tickets.db` (override: `--db` or env `TICKET_TRIAGE_DB`;
`data/` is git-ignored — the DB is generated state, the corpora are source).

| Table | Contents |
|---|---|
| `meta` | schema version (v3), init stamp, auto-triage settings (alpha-0.0.2), simulator settings (alpha-0.0.3) |
| `tickets` | id, source, subject, body, requester, requester_vip, created_at, imported_at, status (`new` = open · `closed` = completed), closed_at (alpha-0.0.3; stamped on close, cleared on reopen), raw_json |
| `triage_results` | ticket_id, category, subcategory, urgency, impact, priority, sla_target, rationale, confidence, needs_info, flags, model, **prompt_version**, created_at |
| `kb_articles` | id (KB-0NN), title, category, tags, body_md, version, updated_at — synced from `kb/*.md` (the markdown files are the source of truth; diffable and reviewable) |
| `recommendations` | ticket_id, kb_article_id, score, rank, snippet — retrieved candidates for a ticket |
| `advice` | ticket_id, triage_result_id, steps_md, escalation, needs_info, flags, confidence, notes, model, **prompt_version**, created_at |
| `eval_cases` | schema mirror of the golden set (the JSON file is the source of truth; the harness reads the file) |
| `eval_runs` | prompt_version, model, run_at, cat_accuracy, pri_accuracy, kb_hit_rate, avg_confidence, notes (full per-case detail JSON) |

**Versioning strategy:** every AI-generated row carries `prompt_version` +
`model`. Caches are keyed by (ticket, prompt_version, model) — so a prompt
change produces new rows instead of invalidating old ones, and eval history
is a clean A/B record. Old versions are kept (audit value); readers always
take `MAX(id)` per ticket.

**Build versioning** (alpha-0.0.2): `lib/__init__.py`'s `__version__` is the
single source of truth for `triage.py --version`, `/api/summary`, and the
UI footer; every release is a commit on `main` + an annotated tag
(`alpha-0.0.1`, `alpha-0.0.2`, …) + a CHANGELOG.md entry.

## LLM integration

- **Client:** stdlib `urllib` against any OpenAI-compatible
  `/v1/chat/completions` endpoint. Default: local engine
  `http://127.0.0.1:8080/v1`, model `Qwen4-35B-A3B`, temperature 0.2.
- **Config:** `config/llm.json` (`base_url`, `model`, `temperature`,
  `max_tokens`, `advise_max_tokens`, `timeout_s`, `retries`), every key
  env-overridable (`TRIAGE_LLM_BASE_URL`, `_MODEL`, `_API_KEY`,
  `_TEMPERATURE`, `_MAX_TOKENS`, `_ADVISE_MAX_TOKENS`, `_TIMEOUT`).
- **Per-stage token budgets:** triage JSON is short (`max_tokens` 2048);
  advice JSON is structurally longer (`advise_max_tokens` 4096). Any code
  path that runs the advice stage must wire the advise budget — the CLI
  passes a dedicated `advise_chat_fn` for exactly this reason (a past bug:
  the eval path silently reused the 2048 cap and truncated advice JSON
  mid-batch; pinned by a regression test).
- **Failure handling:** structured JSON extraction with brace-matching +
  code-fence fallback → parse/validation failure retries → degrade to a
  "needs human review" row (never crash the batch). Degraded rows are
  auto-retried once with `force` by the batch runners, so a cached-degraded
  row self-heals on the next run.

## "AI proposes, rules dispose"

The LLM never has the final say on anything safety- or SLA-relevant:

1. **Priority matrix** (`config/triage_rules.json`): urgency × impact →
   P1–P4 → SLA targets (P1 = 1 hour, P2 = 4 hours, P3 = 1 business day,
   P4 = 3 business days).
2. **Deterministic overrides on top:** security category floors at P2;
   VIP requesters bump one level; outage keywords in the body force P1.
   Every override is logged with its reason on the result row.
3. **Citation grounding:** advice may cite only KB article IDs that the
   deterministic retrieval step returned; ungrounded citations are dropped
   and noted.
4. **Flags:** security / VIP / sensitive-data flags are computed
   deterministically *before* the LLM call and merged with model-suggested
   flags — safety labeling never depends on the model.

Prompt `triage-v2` explicitly tells the model that the rules engine — not
the prompt — owns VIP/category adjustments, and anchors every urgency and
impact level with examples and caps (see DECISIONS.md §6 for the calibration
story this produced).

## Retrieval

Deterministic keyword scoring over KB articles (no embeddings — stdlib
constraint, and it is honest about what v1 needs):

- title token hits ×3, tag hits ×2, body hits ×1 (capped), category bonus
  when the triaged category matches the article category, stopword list.
- `triage.py kb search "<query>" [--category X]` exposes it directly.
- Known limitation (documented by the eval): the category bonus can
  outrank a better-matching article from a neighboring category
  (golden case T-0023). The eval's gap chips turn these into a KB backlog.

## Evaluation harness

- **Golden set:** `corpus/golden_set.json` — 38 labeled cases, stratified
  across all 7 taxonomy categories, committed as the source of truth.
  Labels are agent-drafted and marked pending the owner's editor review.
  `expected_kb: []` marks documented KB gaps: excluded from hit-rate and
  reported as "write these articles next".
- **Metrics:** category accuracy · priority exact + within-1 · KB
  hit-rate@3 · average confidence · rule-override count · calibration
  (avg confidence when correct vs incorrect) · advice citation coverage
  (`--with-advice`).
- **Runs:** `triage.py eval --run` scores the set (cached stages make
  same-version re-runs free), writes an `eval_runs` row with full per-case
  detail, prints the report. `eval report` reprints history. The dashboard
  `/api/eval` + `#/eval` tab render the same data.
- **Discipline:** re-run after every prompt change; a prompt version bump
  without an eval run is a regression risk. The v1→v2 iteration
  (priority-exact 31.6% → 68.4%) is the worked example.

## Dashboard

Read-only by default: the web layer never calls the LLM unless the owner
enables the opt-in auto-triage worker (Settings, default OFF). AI stages are
batch CLI jobs; the dashboard is a pure view over cached results, so the
demo works with the engine down.

- Endpoints: `/api/summary`, `/api/queue` (`status=open|closed`),
  `/api/ticket/<id>`, `/api/ticket/<id>/status` (close/reopen),
  `/api/kb`, `/api/kb/<id>`, `/api/eval`, `/api/autotriage`,
  `/api/simulate`, `/api/ping`, `/api/goodbye`.
- Server lifecycle is tied to the browser tab: `/api/ping` heartbeat every
  5 s from the page; `pagehide` fires a `/api/goodbye` beacon; the server
  stops ~7 s after the last tab closes; `--tab-timeout` (default 90 s)
  is the crash backstop. Pre-bind port probe makes a second
  `serve --open` just re-open the browser instead of double-binding.
- **Auto-triage worker** (alpha-0.0.2, `lib/autotriage.py`): a daemon thread
  inside the server process. Each tick probes the engine (down → skip +
  record, never hot-retry), then triages up to 3 tickets through the same
  pipeline the CLI uses, prioritizing tickets with no triage history at all
  (the dashboard's Untriaged pool) over stale-version re-triages, each tier
  newest first — so a press visibly moves the segment counts. Settings
  (enabled, interval clamped 30–3600 s) persist in `meta`; a single-flight
  lock prevents overlap; degraded rows count as cached. It lives and dies
  with the tab lifecycle — nothing runs in the background once the dashboard
  tab closes. Since the alpha-0.0.3 addendum the primary control is the
  **"Triage now" button** (Untriaged strip + Settings): one press runs one
  batch and streams a live per-ticket feed (60-event ring + `running` flag
  in `state()`; UI polls every 1.2 s). The scheduled worker is demoted to
  an optional "Scheduled mode" toggle (default OFF). `/api/autotriage` GET
  returns settings + state; POST updates settings or triggers an async
  forced tick (`run_now`).
- **Usage simulator** (alpha-0.0.3, `lib/simulator.py`): a second daemon
  thread with the same lifecycle contract as the auto-triage worker. Each
  tick picks one weighted-random action — intake a ticket from the
  `corpus/sim_intake.json` pool, triage, advise, close, or reopen — and
  writes through the real pipeline, so the Queue and Completed segments
  move while it runs. Intake/close/reopen never need the engine;
  triage/advise ticks are skipped + recorded when it is down. Default OFF;
  `/api/simulate` GET returns settings + state (totals, pool usage, event
  feed), POST toggles, sets the interval (5–600 s), or triggers a forced
  tick. The `#/sim` page shows the live feed; `triage.py simulate` runs
  the same worker headlessly.
- `StartUp-TriageUI.vbs` (repo root) is the hidden double-click launcher:
  runs `pythonw.exe triage.py serve --open` with no console window, using
  the absolute path of a stable user-installed Python (never bare `python`
  from PATH).

## Tests

`tests/test_phase1.py` … `test_phase8.py` — 179 tests, stdlib `unittest`,
**no LLM, no network, no engine**: every AI-dependent component takes an
injected `chat_fn`, so the whole suite runs in ~9 seconds with fake chat
functions that return canned JSON. Coverage includes: schema + no-leak of
authoring metadata, importer dedupe/column maps, rules matrix + override
logging, cache keying, citation grounding + ungrounded-drop, degrade paths,
auto-retry self-heal, eval scoring math (exact vs within-1, hit-rate
eligibility, calibration), dashboard queries (including latest-row-per-
ticket semantics), report rendering, auto-triage worker semantics
(settings persistence + clamping, untriaged selection by current
prompt_version+model, single-flight lock, degrade counting,
disabled-by-default loop), completed-ticket lifecycle (close/reopen
stamp+clear, queue + worklist exclusions, summary open/closed partition),
and simulator semantics (weighted action selection, pool exhaustion,
skip precedence, worker contract).

Run: `python tests/test_phase1.py` (and phase2…phase8), or loop:

    for t in tests/test_phase*.py; do python "$t"; done