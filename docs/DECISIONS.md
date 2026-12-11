# Decision record — what was decided, why, and what it cost

A narrative companion to [../PLAN.md](../PLAN.md) §17 (locked decisions) and
§18 (append-only decision log). Written for a reader who wants the *reasoning*,
not the timeline. Every entry: the choice, the alternative, and what actually
happened after shipping it.

## 1. The five foundation decisions (locked 2026-12-10, before any code)

### 1.1 Corpus: synthetic + generic importer
**Chose:** an authored 71-ticket synthetic corpus (deterministic generator)
plus a CSV/JSON importer with configurable column maps (generic /
ServiceNow / Jira / Zendesk styles).
**Alternative:** scrape or generate tickets on the fly from a live helpdesk.
**Why:** self-contained, zero privacy exposure, reproducible demos, and the
importer still carries the "plugs into your helpdesk" story without touching
a real system.
**After shipping:** the importer round-tripped 71/71 duplicates on re-import
(body-hash dedupe) on day one. The synthetic mix (terse/verbose,
complete/missing-detail, VIP/non-VIP) is what made the eval meaningful.

### 1.2 Backend: provider-agnostic, local default
**Chose:** stdlib `urllib` client against any OpenAI-compatible
`/v1/chat/completions`; default `http://127.0.0.1:8080/v1`.
**Alternative:** vendor SDK pinned to one provider.
**Why:** the demo must survive offline interviews and provider churn;
swapping backends is a config change (`config/llm.json` + `TRIAGE_LLM_*`
env overrides), never a code change.
**After shipping:** zero provider-specific code exists. The engine was
swapped mid-project (different local model) with no code change — only the
`model` field, and results re-stamped with the new model name.

### 1.3 Stack: Python stdlib only
**Chose:** `sqlite3`, `argparse`, `http.server`, `urllib`. Zero pip installs.
**Alternative:** FastAPI/uvicorn + a requirements.txt.
**Why:** nothing to break across venv churn and reboots; a stranger (or a
hiring manager) can run it with bare Python 3. House convention for local
tools on this machine.
**After shipping:** the entire system is ~5k lines with no dependency
surface. The one place the constraint bit: retrieval is keyword-scored,
not embeddings — accepted, measured (96% hit-rate@3), and documented as
the v1.1 stretch.

### 1.4 Output scope: the full breakdown, replies deferred
**Chose:** all four outputs in v1 — classification, priority + rationale +
SLA, KB-cited recommendations, needs-info questions + flags. Draft customer
replies → v1.1.
**Why:** the owner asked for a plain-language walkthrough of what each
output means for a support agent; the full set is what makes the triage
card a *worklist* rather than a label.
**After shipping:** needs-info questions proved to be the most
domain-credible output (T-0058 asks about MFA codes, attachments, and
campaign spread — questions a real analyst asks).

### 1.5 KB authorship: agent-researched and cited, owner validates as editor
**Chose:** the assistant researched and drafted all 19 runbooks from
authoritative public documentation (Microsoft Learn, vendor KBs); every
article carries a References section and a draft-status line; the owner
reviews as editor.
**Alternative (original):** owner supplies fixes, agent structures them.
**Why revised:** this is a conceptual portfolio project — the KB doesn't
need to come from the owner's ground truth; his support experience is the
authenticity check, not the source.
**Research standard enforced:** no invented fixes — every resolution step
traces to a documented practice or a cited source; anything uncertain is
flagged, not guessed. Same evidence rule as the job-search pipeline.
**After shipping:** the owner deferred the formal editor pass ("placeholder
for now") — the draft-status lines stay on all 19 articles, and the deferral
is documented rather than silently dropped. The eval's KB-gap chips
(13 tickets with no article) are the prioritized writing backlog for that
review.

## 2. AI proposes, rules dispose

The LLM proposes category, urgency, impact, confidence, rationale, and fix
steps. Deterministic rules own everything safety- or SLA-relevant:
security category floors at P2, VIP requesters bump one level, outage
keywords force P1, and the u×i matrix maps to P1–P4 + SLA targets. Every
override is logged with its reason. Citation grounding works the same way:
advice may cite only KB IDs the retrieval step returned; ungrounded
citations are dropped and noted. Safety flags are computed *before* the LLM
call and merged with model-suggested flags.

**Why:** a trustworthy demo needs one component that cannot hallucinate its
way into a wrong SLA or a missed security escalation. It is also the single
strongest interview talking point — the architecture diagram has a rules
layer between the model and the result.

## 3. Everything versioned, nothing cached blind

Every AI row carries `prompt_version` + `model`; caches key on
(ticket, prompt_version, model). Prompt changes create new rows instead of
invalidating old ones.

**Paid for itself immediately:** the triage-v1 → v2 eval iteration is a
clean A/B — the v1 rows stayed cached and comparable while v2 was measured
alongside. Run history in `eval_runs` (and on the dashboard's Eval tab) is
the evidence.

## 4. Degrade, never crash — and don't let bad rows stick

Parse failure → retry → degrade to a "needs human review" row; batches
never crash. Two hard-won refinements:

- **Degraded rows must not be served from cache forever.** Batch runners
  now auto-retry a degraded row once with `force`, so a cached-degraded row
  self-heals on the next run. Superseded degraded rows stay as audit
  history, but every metric counts only the *latest* row per ticket.
- **Token budgets are per stage, and a budget only works where it is
  wired.** The advice stage needs 4096 tokens; the eval CLI initially
  reused the triage path's 2048 cap and truncated advice JSON mid-batch
  (7/38 degraded, "no JSON object found"). Fixed with a dedicated
  `advise_chat_fn` and a regression test that pins the routing. Lesson
  recorded in the house skill: duplicated chat closures drift silently.

## 5. The golden set is a file, not a table

`corpus/golden_set.json` — 38 cases, stratified across all 7 categories,
committed, diffable, reviewable. The DB `eval_cases` table exists as a
schema mirror; the harness reads the file.

- **Forced inclusions:** the three P1-calibration watch-ins spotted during
  Phase 2, plus the VIP hinge cases — the set was designed to catch the
  failure modes already suspected, not just to be representative.
- **Labels pending editor review:** agent-drafted, marked as such in the
  file — same deferral pattern as the KB. One correction was made during
  Phase 5 (T-0039: the written taxonomy classes conference-room AV under
  facilities-other; the stale generator hint said network; taxonomy won,
  documented in the case note).
- **Gap cases double as a backlog:** `expected_kb: []` cases are excluded
  from hit-rate and reported as "write these articles next" — the eval
  produces a KB writing list for free.

## 6. The calibration story (why triage-v2 exists)

Phase 2 flagged a suspicion: some P1s looked generous. Phase 5 measured it:
baseline `triage-v1` scored priority-exact **31.6%** and produced **12 P1s
where 2 were expected** — the model inflated urgency even when its own
rationale acknowledged a workaround ("printer jam, but user can work
around it" → still P1), and the VIP bump compounded it.

One prompt iteration, `triage-v2`:

- anchored every urgency/impact level with concrete examples,
- explicit caps: workaround exists → impact ≤2 unless org-wide;
  degradation → ≤2 unless org-wide; policy/how-to/planning questions →
  urgency ≤2; credential compromise / data exposure → 3; lost device with
  a clear containment path → 2,
- a merit-scoring clause: *do not inflate for VIP status or emotional
  language — the rules engine owns those adjustments*,
- confidence ≤0.7 when the ticket lacks detail to judge impact.

Result: priority-exact **31.6% → 68.4%**, within-1 **→ 100%**, category
**→ 100%**, KB hit@3 stable at 96%, and the P1 count landed at exactly 2.
Stopping rule: the acceptance criterion was "one iteration measurably
improves a metric" — met, so iteration stopped. The 12 remaining exact
misses are all within-one-level judgment boundaries (printer-workaround
floor rule, VIP hinges, planning cases); they are listed for the owner's
golden-label review rather than chased. Calibration honestly did *not*
improve (0.857 correct vs 0.883 incorrect confidence) and is reported
as-is — the metric exists to tell the truth, including unflattering ones.

## 7. The dashboard is a pure view

Read-only by design: no LLM calls from the web layer. AI stages are batch
CLI jobs; the dashboard renders cached results.

**Why:** the demo surface must work with the engine down, and a read-only
server has a much smaller failure/attack surface. Server lifecycle is tied
to the browser tab (ping/goodbye beacon, ~7 s stop after the last tab
closes, `--tab-timeout` backstop) so no headless server lingers.

## 8. Process as evidence

The build method is itself a deliverable for an "AI-assisted development"
portfolio:

- **Phase gates:** phases 0–6, each with an acceptance criterion; no phase
  starts without an explicit greenlight; every phase ends working and
  demoable.
- **Append-only decision log:** PLAN.md §18 records every decision,
  revision, and post-mortem as it happened — including failures (the
  Phase-3 truncation batch, the Phase-5 wiring bug). Nothing is rewritten;
  the log is the process evidence.
- **Tests without the network:** all 113 tests inject fake chat functions —
  the suite runs in ~7 seconds with no engine, which is what makes
  "re-run after every prompt change" realistic.
- **Live acceptance per phase:** each phase was verified against the real
  engine and real DB (counts, citations, degraded rows, browser DOM), not
  just unit tests.
- **Handoff docs:** PROJECT_STATUS.md is the fresh-context resume point;
  the harness-level STATE.md points at it.

## 9. Known limitations (documented, not hidden)

1. Keyword retrieval, no embeddings — measured at 96% hit-rate@3; the
   category bonus can outrank a better neighboring-category match
   (golden case T-0023). Fix candidate: strengthen KB-019 tags after the
   KB editor review.
2. Calibration didn't improve with v2 — reported as-is.
3. 12 within-1 priority boundaries remain — listed for label review.
4. KB articles carry draft-status lines pending the owner's editor pass.
5. Golden-set labels are agent-drafted pending the same review.
6. Single-user, local-only: no auth, no multi-tenant (explicitly out of v1).