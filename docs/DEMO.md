# Demo script — 5 minutes, two audiences

The interview demo: ticket in → breakdown out → KB-cited fix → eval page
proving quality. Everything runs locally; the only prerequisite is Python 3
(stdlib only) and, for live AI stages, any OpenAI-compatible LLM engine
(a local one by default). **Cached results mean the demo works even with
the engine down** — the dashboard is read-only and never calls the LLM.

## Before the demo (once)

    cd D:\AI\ticket-triage
    python triage.py engine-check        # engine up? (optional — see fallback)
    python triage.py serve --open        # or double-click StartUp-TriageUI.vbs

The bundled DB already contains 71 tickets, 47 triaged, 41 advised, and
three eval runs. Nothing else to prepare.

## The script

### 0:00 — Frame it (30 s, README or this page)

> "It's an IT ticket triage assistant. It takes a helpdesk ticket — or a
> ServiceNow/Jira/Zendesk-style export — and produces a triage card:
> category, priority with rationale and SLA, knowledge-base-cited fix
> steps, questions to ask the requester when the ticket lacks detail,
> and safety flags. Two design ideas hold it together: the LLM *proposes*,
> deterministic *rules dispose* on anything safety- or SLA-relevant; and
> every AI output is versioned and *measured* by an eval harness."

### 0:30 — The queue (60 s, dashboard `#/queue`)

- 71 tickets, sorted P1-first; filter chips by priority / category / state;
  search box. Point at the two P1s (both security).
- Advice-status chips per row: "which of these already have a grounded
  fix ready?" — the queue is a worklist, not a log.

### 1:30 — One ticket, end to end (90 s, open **T-0058**)

> "Someone clicked a fake DocuSign link and typed their password."

Walk the detail page top to bottom:

1. **Triage card** — category `security` / subcategory *phishing
   credential submission*, **P1, SLA 1 hour**, confidence 0.90, and the
   rationale in plain language ("single account's credential compromise is
   a severe org-level outcome, so impact is 3 even though only one person
   is affected"). Note the version stamps: `triage-v2`, model name —
   every result is reproducible.
2. **Recommended fix** — steps that *cite KB article IDs* (KB-015 phishing
   incident path, KB-003 lockout loop, KB-006 stale credentials), each
   with its retrieval score. Point out the honest gap note in the
   escalation line: the model says the retrieved KBs don't cover
   notifying the manager — it would rather flag a gap than invent a step.
3. **Needs-info questions** — "Did she also enter an MFA code? Was any
   attachment opened? Did colleagues get the same email?" — the tool asks
   instead of guessing.
4. **Flags** — `security`, `active-credential-compromise`,
   `session-revocation-required`, `possible-mass-phishing` — computed
   deterministically, merged with model-suggested flags.

### 3:00 — The terminal, same data (60 s)

    python triage.py show T-0058          # triage + advice card in terminal
    python triage.py kb search "phishing credential" --category security
    python triage.py queue                # priority-sorted worklist
    python triage.py recommend --batch --limit 10   # (if engine up) batch run

One sentence for the KB: "The runbooks are markdown files in the repo —
researched and drafted from vendor-documented procedures (every article
carries its References), validated against my years in support. Add an
article, re-sync, recommendations improve immediately."

### 3:30 — The eval page (60 s, dashboard `#/eval`)

> "Most portfolio AI toys generate. Almost none measure. This one versions
> its prompts and re-runs a golden set of 38 labeled tickets after every
> prompt change."

- Stat chips from the latest run: **category 100% · priority exact 68.4% ·
  within-1 100% · KB hit-rate@3 96% · citation coverage 96%**.
- The iteration story (run history shows both): baseline `triage-v1`
  scored priority-exact **31.6%** and produced 12 P1s where 2 were
  expected — the model inflated urgency. One anchored prompt revision
  (`triage-v2`: concrete scale definitions, caps like "workaround exists →
  impact ≤2") lifted exact to **68.4%** with every remaining miss within
  one level. "I can show you the two runs side by side."
- Notable-errors list + KB gap chips: "the eval doubles as a backlog — 13
  tickets have no KB article yet; that's literally my next writing list."

### 4:30 — Close (30 s)

> "The whole build is documented as a process: a phase-gated plan with
> acceptance criteria, an append-only decision log, 113 tests that need no
> network, and a decision record for every non-obvious choice. That
> document trail is the AI-assisted-development story — here's how I work
> with an AI assistant to ship a measured tool."

## Audience mapping

| Audience | What to emphasize |
|---|---|
| IT support / helpdesk manager | Domain fluency: taxonomy, P1–P4 + SLA matrix, escalation paths, runbooks, "ask the requester" questions, security floor rules. T-0058 walkthrough is the whole story. |
| AI / dev manager | LLM integration (provider-agnostic client), structured outputs + validation + retry/degrade, deterministic rules layer over model output, citation grounding, prompt versioning + cache keying, eval harness with calibration metrics, 113 KV-free tests via dependency injection. |
| Process / anything | The build itself: PLAN.md phases with acceptance criteria, §18 append-only decision log, docs/DECISIONS.md narrative, PROJECT_STATUS.md for handoff. |

## Fallbacks

- **Engine down:** everything except live triage/advice works — cached
  results serve the dashboard and `show`/`queue`/`kb` commands. Say so
  openly: "the demo surface is a pure view; AI stages are batch jobs."
- **Fresh clone, no DB:** `python triage.py init && python triage.py
  generate` rebuilds the 71-ticket corpus deterministically; then
  `engine-check`, `run --batch --limit 20`, `kb sync`, `recommend --batch
  --limit 10`, `eval --run --with-advice`. (Takes a few minutes on a local
  engine; the committed DB is the fast path.)
- **Asked "why keyword retrieval, not embeddings?"** — stdlib-only
  constraint for a zero-dependency tool, and the eval proves it's good
  enough (96% hit-rate@3) with the misses turned into a KB backlog.
  Embeddings are the documented v1.1 stretch.

## Anticipated questions

- **"How do you stop hallucinated fixes?"** — grounding validation: advice
  may cite only retrieved KB IDs; ungrounded citations are dropped and
  noted. Steps must trace to an article. Plus deterministic safety flags
  computed before the LLM call.
- **"What if the model outputs garbage?"** — JSON extraction → validation
  → retry → degrade to a "needs human review" row; batches never crash.
  Degraded rows auto-retry on the next run.
- **"Is any of this real customer data?"** — no. Synthetic corpus by
  design; the importer has redaction hooks; no PII anywhere in the repo.
- **"Why a local engine?"** — provider-agnostic client; local default keeps
  the demo offline-safe and costs nothing. Any OpenAI-compatible endpoint
  is a config change (env overrides included).