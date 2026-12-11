# Ticket Triage Assistant

An IT helpdesk that thinks: ingest tickets (synthetic corpus or a
ServiceNow/Jira/Zendesk-style export), and each one comes back broken
down into **category, priority with rationale and SLA, knowledge-base-cited
fix steps, questions to ask the requester, and safety flags** — with an
evaluation harness that measures the whole pipeline against a golden set
and re-runs after every prompt change.

Built as a portfolio piece for the IT-support → AI-assisted-development
move: it demonstrates domain fluency (triage, priority matrices, SLAs,
runbooks) and real AI engineering (LLM integration, structured outputs,
retrieval grounding, prompt versioning, eval discipline) in one system.
Python 3 stdlib only — no pip installs, no build step, no framework.

## What this demonstrates

| Audience | Evidence in this repo |
|---|---|
| **IT support / helpdesk** | 7-category taxonomy · P1–P4 priority matrix with SLA targets (1 h / 4 h / 1 bd / 3 bd) · escalation paths · 19 KB runbooks researched from vendor-documented procedures (every article cited) · "ask the requester" questions when a ticket lacks detail · security-floor and VIP rules |
| **AI / development** | Provider-agnostic LLM client (stdlib `urllib`, local-default, any OpenAI-compatible endpoint) · structured JSON outputs with validation → retry → graceful degrade · deterministic rules layer over model output ("AI proposes, rules dispose", every override logged) · citation grounding (ungrounded KB citations dropped) · prompt versioning + result caching · golden-set eval harness with calibration metrics · 183 tests, no network required |
| **Process** | Phase-gated plan with acceptance criteria · append-only decision log · per-phase live acceptance against the real engine · documented build process (`docs/DECISIONS.md`, `PLAN.md` §18) — the AI-assisted workflow is itself the artifact |

## Architecture

```
 [synthetic corpus / CSV-JSON helpdesk export]
                 |
          INGESTION (column maps · dedupe · dry-run)
                 |
            [SQLite: tickets]
                 |
          TRIAGE  (LLM: category, urgency×impact, confidence,
                 |   rationale — one structured call, triage-v2)
        RULES ENGINE (security floor · VIP bump · outage→P1 ·
                 |   u×i → P1–P4 → SLA; overrides logged)
                 v
        [triage_results — cached by ticket+prompt_version+model]
                 |
   KB RETRIEVAL (deterministic keyword scoring over kb/*.md)
                 |
   ADVICE (LLM synthesizes steps citing ONLY retrieved KB IDs —
                 |   ungrounded citations dropped; deterministic
                 v   safety flags merged pre-LLM; advise-v3)
        [advice + recommendations]
                 |
     ┌───────────┼─────────────┐
     v           v             v
    CLI      WEB DASHBOARD   EVAL HARNESS
  (argparse) (read-only,     (38-case golden set →
              gilded UI,      accuracy metrics →
              tab-lifecycle)  versioned run history)
```

Full detail: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). Design reasoning:
[docs/DECISIONS.md](docs/DECISIONS.md).

## Eval results (the differentiator)

Most portfolio AI toys generate; almost none **measure**. This one versions
its prompts and re-runs a 38-case golden set (`corpus/golden_set.json`)
after every prompt change. The worked example — one calibration iteration:

| Metric | `triage-v1` baseline | `triage-v2` (anchored scales) |
|---|---|---|
| Category accuracy | 97.4% | **100%** |
| Priority exact | 31.6% | **68.4%** |
| Priority within-1 | 86.8% | **100%** |
| KB hit-rate@3 | 96.0% | 96.0% |
| P1 count (expected: 2) | 12 ← inflation caught | **2** |
| Advice citation coverage | — | **96%** (24/25) |

The baseline's failure mode was measured, not guessed: the model inflated
urgency even when its own rationale acknowledged a workaround. The v2
prompt anchors every scale level with examples and caps. Remaining
within-1 boundaries are listed for label review; calibration that didn't
improve is reported as-is. Run history lives in `eval_runs` and on the
dashboard's Eval tab (`#/eval`).

## Quickstart (Python 3 stdlib only — nothing to install)

Prerequisites: Python 3.10+ and, for the live AI stages, any
OpenAI-compatible LLM engine (a local one by default — see
`config/llm.json` / `TRIAGE_LLM_*` env overrides). Everything else works
without an engine: results are cached and the dashboard is read-only.

    # 1. build the database (deterministic 71-ticket corpus)
    python triage.py init
    python triage.py generate
    python triage.py kb sync

    # 2. browse
    python triage.py list --search vpn
    python triage.py show T-0042

    # 3. AI stages (needs the engine up)
    python triage.py engine-check
    python triage.py run T-0042              # one ticket
    python triage.py run --batch --limit 20  # batch (cached: free on re-run)
    python triage.py queue                   # priority-sorted worklist
    python triage.py kb search "vpn timeout error 800" --category network
    python triage.py recommend T-0042        # grounded, KB-cited fix
    python triage.py recommend --batch --limit 10

    # 4. measure
    python triage.py eval --run              # score vs golden set
    python triage.py eval --run --with-advice  # + citation coverage
    python triage.py eval report             # run history

    # 5. dashboard (stops when the browser tab closes; the Settings page
    #    holds the theme toggle + the auto-triage worker, default OFF)
    python triage.py serve --open            # http://127.0.0.1:8766
    # ...or double-click StartUp-TriageUI.vbs (hidden launcher: no console
    # window; a second click just re-opens the browser tab — the port probe
    # handles it)

    # 6. simulate a second helpdesk user (alpha-0.0.3): weighted-random
    #    actions through the real pipeline — ingest, triage, advise, close,
    #    reopen. Same worker the dashboard's #/sim page drives.
    python triage.py simulate --ticks 5 --interval 2

A pre-built demo database ships with this workspace (`data/tickets.db`,
git-ignored): 71 tickets, 47 triaged, 41 advised, three eval runs — the
dashboard and every read command work immediately, engine or not. On a
fresh clone, steps 1–3 rebuild everything (the generator is deterministic).
Interview walkthrough: [docs/DEMO.md](docs/DEMO.md).

Ingesting a real-style export: `python triage.py import myexport.csv
--map snow|jira|zendesk|generic --dry-run` (column maps in
`config/column_maps.json`; body-hash dedupe; dry-run preview).

Database path: `data/tickets.db` (override with `--db` or env
`TICKET_TRIAGE_DB`). Generated state lives in `data/` and is git-ignored.

## Screenshot

Dashboard queue (dark gilded theme; responsive from 1920px down to phone width):

![Ticket Triage dashboard — queue view](docs/img/dashboard-queue.png)

## Design principles

1. **AI proposes, rules dispose.** The LLM never has the final say on
   anything safety- or SLA-relevant: security floors at P2, VIP bumps one
   level, outage keywords force P1, citations must trace to retrieved KB
   articles. Every override and every dropped citation is logged.
2. **Everything versioned, nothing cached blind.** Each AI row carries
   `prompt_version` + `model`; caches key on (ticket, prompt_version,
   model) — prompt changes create new rows, and eval history is a clean
   A/B record.
3. **Degrade, never crash.** Invalid model output retries, then degrades
   to a "needs human review" row; degraded rows auto-retry on the next
   run. Batches never die mid-flight.
4. **Measure, including the unflattering parts.** The eval reports
   calibration that didn't improve and within-1 boundaries left on the
   table — with the iteration that fixed the real problem documented
   next to the one that didn't.
5. **Zero-dependency demo surface.** Stdlib server, single-file UI,
   read-only by design: the demo works with the engine down. The opt-in
   auto-triage worker (Settings, default OFF) is the one write path — off
   by default, so the demo surface stays engine-free.

## Documentation map

| Doc | What it is |
|---|---|
| [PLAN.md](PLAN.md) | The phase-gated plan, locked decisions (§17), append-only decision log (§18) |
| [PROJECT_STATUS.md](PROJECT_STATUS.md) | Resume point: current state, open items, conventions, pitfalls |
| [CHANGELOG.md](CHANGELOG.md) | Build history + version convention (tagged releases: alpha-0.0.1 baseline, alpha-0.0.2, …) |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | As-built wiring: modules, schema, caching, rules, retrieval, eval, tests |
| [docs/DECISIONS.md](docs/DECISIONS.md) | Narrative decision record — choice, alternative, what happened after shipping |
| [docs/DEMO.md](docs/DEMO.md) | The 5-minute interview demo, audience mapping, fallbacks, anticipated Q&A |
| [corpus/golden_set.json](corpus/golden_set.json) | The 38 labeled eval cases (source of truth for the harness) |

## Layout

    triage.py        CLI entry point (argparse; `serve` = dashboard, `eval` = harness,
                     `--version` = build label)
    lib/             db schema · generator · importer · views · llm client ·
                     triage + recommend engines · kb store · eval harness ·
                     dashboard · auto-triage worker · usage simulator
    web/             index.html — single-file gilded dashboard UI
                     (queue / ticket detail / KB browser / eval / simulation /
                     settings / about; dark + warm-paper light theme;
                     responsive from 1920px down to phone width)
    kb/              knowledge-base runbooks (markdown, source of truth; `kb sync`)
    corpus/          authored seed tickets + golden_set.json (committed source data)
    config/          llm.json · triage_rules.json · column_maps.json (editable JSON)
    docs/            architecture · demo script · decision record
    data/            generated: tickets.db, exports/ (git-ignored)
    tests/           stdlib unittest suite — 183 tests, no LLM, no network

## Tests

    python tests/test_phase1.py    # …through test_phase8.py

183 tests covering schema, ingestion, rules matrix, caching, grounding,
degrade paths, eval scoring, dashboard queries, the auto-triage worker,
and the completed-ticket lifecycle + usage simulator — all with injected
fake chat functions, so the suite runs in ~9 seconds with no engine.

## Data & privacy

Synthetic corpus by design; **no real PII anywhere in the repo**. The
importer carries redaction hooks for real exports; no secrets are
committed (`data/`, logs, and caches are git-ignored).

## License

MIT — see [LICENSE](LICENSE).