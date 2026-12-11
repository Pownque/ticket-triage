# Ticket Triage Assistant — Project Plan

**Status:** COMPLETE — all phases 0–6 shipped (2026-12-11). This file is the historical plan + decision log; the current-state resume point is [PROJECT_STATUS.md](PROJECT_STATUS.md).
**Working name:** Ticket Triage Assistant · dir `D:\AI\ticket-triage\` · display name TBD
**Owner:** Pownque (domain truth + decisions) · Hermes (build + structure)
**Last updated:** 2026-12-11

---

## 1. One-liner

A pseudo helpdesk that ingests IT-support tickets, breaks each one down (category, priority, rationale), and recommends fixes from a knowledge base — a portfolio piece demonstrating AI-assisted tool building for the IT-support → AI-assisted-development move.

## 2. Why this project

Two-track job goal: next job = IT support (stability), target = AI-assisted development / AI-implementation roles. The project must serve **both audiences at once**:

| Audience | What they must see |
|---|---|
| IT support / helpdesk hiring manager | Domain fluency: triage, priority matrix, SLAs, escalation, runbooks — their daily world, done better with AI |
| AI-adjacent / dev hiring manager | Real AI engineering: LLM integration, structured outputs, retrieval, confidence scoring, an eval harness, prompt versioning |
| The interview itself | A 5-minute live demo that runs locally + a documented build process he can narrate |

**Success criteria (v1 "done"):**

1. ≥ 50 tickets ingested (generated and/or imported).
2. One command triages a batch: category, priority + rationale, KB-backed fix recommendations, next steps, flags.
3. Dashboard shows a priority-sorted queue and per-ticket breakdown cards.
4. Golden-set eval reports category/priority accuracy + KB hit-rate, re-runnable after any prompt change.
5. README + demo script let a stranger run the demo cold.

## 3. Users & stories

Actors: a support agent (him), a hiring manager watching a demo.

- As an agent, I import or generate a ticket and get a **triage card**: category/subcategory, P1–P4 priority with rationale, SLA target.
- As an agent, I see **recommended fixes** drawn from the knowledge base with confidence + cited sources, plus next steps; if the ticket is missing detail, I get **"ask the requester"** questions instead of a guess.
- As an agent, the **queue sorts by priority and age**; I can filter by category/status.
- As a demoer, I show: ticket in → breakdown out → KB-cited fix → the eval page proving quality.
- As a maintainer, I add a KB article (markdown) and re-run triage; recommendations improve immediately.

## 4. Scope

**v1 — IN:**

- **Ingestion:** synthetic ticket generator (seeded, reproducible) + CSV/JSON importer with configurable column mapping (ServiceNow/Jira/Zendesk-style exports) + manual `triage add`.
- **Triage pipeline:** normalize → classify → urgency/impact scoring → priority (rules + LLM hybrid) → KB retrieval → grounded fix recommendations → next steps / needs-info questions → flags (security, VIP, sensitive data).
- **Storage:** SQLite — tickets, triage results, KB, recommendations, eval cases/runs.
- **Interfaces:** CLI (argparse) + web dashboard (dark/gold house style, tab-lifecycle server).
- **Evaluation:** golden set (~30–50 labeled tickets) + accuracy harness.
- **Packaging:** README, architecture diagram, demo script, decision log.

**v1 — OUT (stretch backlog, §14):**

- Real helpdesk integrations (Zendesk/Jira APIs), auto-assignment, SLA timers/notifications.
- Embedding-based retrieval (v1 = keyword/TF-IDF).
- Draft customer replies (strong v1.1 candidate).
- Duplicate detection, advanced analytics, multi-user/auth, cloud deployment.

## 5. Architecture

```
 [CSV/JSON export]     [synthetic generator]
        \                    /
         \                  /
      INGESTION  (normalize · map columns · redact · dedupe)
                |
           [SQLite] tickets
                |
        TRIAGE PIPELINE
  normalize → classify → urgency/impact → priority (rules+LLM)
  → KB retrieval → grounded recommendations → flags/questions
                |                  |
         [LLM backend]        [KB store]
   OpenAI-compatible client   markdown runbooks,
   default: local engine      keyword retrieval v1
   :8080, any compatible
                |
        TRIAGE RESULTS (SQLite, versioned)
                |
        ┌───────┴────────┐
       CLI          WEB DASHBOARD
    (argparse)   (stdlib http.server, dark/gold)
                |
        EVAL HARNESS (golden set → metrics → regression check)
```

**Design principles:**

1. **AI proposes, rules dispose.** The LLM proposes category/priority/recommendations; deterministic rules validate or override on anything safety- or SLA-relevant (security keywords always escalate; P1 requires high impact; VIP bumps one level). Every override is logged. → Trustworthy demo + strong interview talking point.
2. **Every AI output carries confidence + model + prompt_version** → evaluable, debuggable, reproducible.
3. **Provider-agnostic LLM client** (OpenAI-compatible `/v1/chat/completions`): default = local engine, swappable to any compatible endpoint via config. Demo-safe offline; shows architecture skill.
4. **Structured outputs with validation:** JSON-schema-constrained per stage; parse failure → retry → graceful degrade to "needs human review" (never crash the batch).
5. **Cache triage results** keyed by (ticket, prompt_version, model) — batches never recompute; demos survive engine downtime.

## 6. Data model (sketch)

- `tickets(id, source, subject, body, requester, requester_vip, created_at, imported_at, status, raw_json)`
- `triage_results(id, ticket_id, category, subcategory, urgency, impact, priority, sla_target, rationale, confidence, needs_info json, flags json, model, prompt_version, created_at)`
- `kb_articles(id, title, category, tags, body_md, version, updated_at)`
- `recommendations(id, ticket_id, kb_article_id, score, rank, snippet)`
- `eval_cases(id, ticket_id, expected_category, expected_priority, expected_kb, notes)`
- `eval_runs(id, prompt_version, model, run_at, cat_accuracy, pri_accuracy, kb_hit_rate, avg_confidence, notes)`

## 7. Triage pipeline (stages)

1. **Ingest & normalize:** strip signatures/quoted history, normalize whitespace, redact obvious PII patterns (regex mask), flag duplicates by simple similarity.
2. **Classify:** taxonomy v1 — `hardware` (laptop/mobile/peripherals/docks/printers), `software` (apps/OS/licenses/crashes), `network` (VPN/Wi-Fi/remote access), `email-calendar` (Outlook/mail flow/sharing), `access-credentials` (passwords/MFA/lockouts/provisioning), `security` (phishing/compromise/policy — always escalation path), `facilities-other`. LLM output constrained to the list.
3. **Score:** urgency (1–4, how fast) × impact (1–4, how many/how bad) → priority matrix:
   - P1 Critical → SLA 1 h · P2 High → 4 h · P3 Medium → 1 business day · P4 Low → 3 business days (all configurable).
   - Rule overrides on top (security → min P2; VIP → +1 level; company-wide outage signals → P1). Overrides logged with reason.
4. **Retrieve:** keyword/TF-IDF over KB articles (stdlib) → top-k. Embeddings = stretch (local engine can serve them later).
5. **Recommend:** LLM synthesizes fix steps **grounded in retrieved articles** — must cite article IDs; ungrounded advice is down-weighted and flagged. Per-recommendation confidence.
6. **Complete:** next steps, escalation path, needs-info questions when the ticket lacks detail, flags (security / VIP / sensitive data / duplicate-suspect).
7. **Persist** with prompt_version + model stamps for eval.

**Local-engine reality check:** Qwen4 runs thinking-high by default, so batch triage is slower than a cloud API. Mitigations: small stage-specific prompts, per-ticket result cache, batch sizes in the tens, optional engine-side effort tuning. 50–100 tickets is a comfortable demo batch.

## 8. Knowledge base — researched + validated

15–25 seed runbooks on common IT-support problems. Candidate list:

password reset · MFA reset · account lockout · VPN connection failure · Outlook/OST corruption · printer share offline · new-hire onboarding kit · software install/license request · laptop battery/power issues · blue-screen/safe-mode triage · monitor/dock setup · mobile device enrollment (Intune/Entra) · phishing report procedure · access-request workflow · disk-full cleanup · remote-support session request · password-vault access · VIP fast path · after-hours escalation.

- **Format:** one markdown file per article — front matter (title, category, tags, version) + sections: Symptoms / Likely causes / Resolution steps / Escalation / References. KB lives in the repo → versioned and reviewable.
- **Authorship model (REVISED decision §17.5, 2026-12-10):** agent researches and drafts every article from established practices + authoritative public documentation (Microsoft Learn, vendor KB articles, industry guidance); each article carries a References section with source links. He reviews/validates as editor — his support experience is the authenticity check, not the source. Interview line: *"the runbooks are researched from vendor-documented procedures and validated against my years in support; the tool makes them searchable and actionable."*
- **Research standard:** no invented fixes — every resolution step traces to a documented practice or his validated judgment; anything uncertain gets flagged for his review rather than guessed. (Same evidence rule as the job-search postings: real sources, cited.)

## 9. Ingestion

- **Synthetic generator:** seeded script + LLM-authored corpus, target 50–100 tickets across the taxonomy; mix of clean/messy, terse/verbose, complete/missing-detail. Deterministic seed → reproducible demos. Stored as JSON and CSV both ways.
- **CSV/JSON importer:** config-file column mapping (source columns → schema); dry-run preview; import report. Accepts ServiceNow/Jira/Zendesk-style exports → the "plugs into your helpdesk" story without touching a real system.
- **Manual intake:** `triage add` (and a dashboard intake form in the stretch backlog).

## 10. AI backend

- Client: OpenAI-compatible chat-completions over stdlib HTTP (no deps). Config: `base_url`, `model`, temperature, max_tokens, retries.
- **Default:** local engine `http://127.0.0.1:8080/v1` (whatever is loaded — Basalt or llama.cpp fallback). CLI fails gracefully with a clear "engine not up" message; everything except triage works without it.
- **Optional:** any OpenAI-compatible cloud endpoint via config (his call whether to expose; keys via env/config, never committed).
- Prompt strategy: small stage-specific prompts; taxonomy + priority matrix embedded; few-shot examples drawn from the golden set's *non-eval* half (keep eval clean); every prompt stamped with a version.

## 11. Interfaces

**CLI (phases 1–3):**

```
triage.py generate --count 60 --seed 7     # synthetic corpus
triage.py import tickets.csv --map snow    # CSV import via column map
triage.py list --status new [--filter ...]
triage.py show T-0042
triage.py run T-0042                       # triage one ticket
triage.py run --batch --limit 20
triage.py queue                            # priority-sorted queue
triage.py kb add|list|search
triage.py eval --run                       # golden-set eval
triage.py serve                            # dashboard (phase 4)
```

**Web dashboard (phase 4):** single `index.html`, inline CSS/JS, stdlib `http.server`, **gilded dark/gold house style**, tab-lifecycle server (ping/goodbye, port probe, `--tab-timeout` backstop — per the subscriptions-tool pattern). Views: **Queue** (priority-sorted, filters) · **Ticket detail** (triage card + recommendations) · **KB browser** · **Eval results**. The dashboard is the interview demo surface — it must look sharp in ten seconds.

## 12. Evaluation — the differentiator

Most portfolio AI toys generate; almost none **measure**. This one does:

- **Golden set:** 30–50 tickets with human-labeled category + priority + expected KB article(s). Labeled by him (domain truth); agent may draft labels for his review.
- **Metrics:** category accuracy · priority exact + within-1 · KB hit-rate@3 · average confidence · rule-override count · needs-info quality (manual 1–5 rubric).
- **Harness:** `triage eval --run` executes the pipeline over the golden set, writes an `eval_runs` row, prints a table. Re-run after every prompt change → regression safety.
- Interview payload: *"I version prompts and measure accuracy changes — here's the harness."*

## 13. Security & privacy

- Synthetic corpus by default; **no real PII anywhere** in the repo.
- Importer redaction hooks (regex masks for phone/email/ID-like patterns in stored bodies).
- If real exports are ever imported: anonymize before import, documented step.
- No secrets in the repo; config via env/config file; `.gitignore` hygiene from day one.

## 14. Build phases (each ends working and demoable)

| Phase | Deliverable | Acceptance criterion |
|---|---|---|
| **0 — Planning** ✅ | This doc; decisions locked | §17 answered; schema + KB seed list agreed |
| **1 — Skeleton + ingestion** ✅ 12-10 | Repo layout, SQLite schema, generator + importer, `list`/`show` | ≥ 50 tickets in DB, listable/filterable via CLI — **met**: 71 tickets, 15/15 tests, git repo |
| **2 — Triage engine v1** ✅ 12-10 | LLM client; classify + priority stages with rules matrix; results stored versioned | 20 tickets triaged end-to-end with rationale + confidence — **met**: 21/21 w/ rationale+confidence, avg 0.85, 0 review-degraded, 26/26 tests |
| **3 — KB + recommendations** ✅ 12-10 | ≥ 15 seed articles; retrieval; grounded recommendations; needs-info + flags | Top-10 category tickets get cited fixes — **met**: 19 KB articles synced, 10/10 tickets advised w/ 19 valid citations, 0 degraded, 29/29 tests |
| **4 — Dashboard** ✅ 12-10 | Queue + ticket detail + KB browser (gilded, tab lifecycle) | Full demo flow in the browser — **met**: 71-ticket queue w/ filters + advice status, detail w/ triage+advice+scored citations, KB browser; tab-close shutdown verified live (~7s); 20/20 tests |
| **5 — Evaluation** ✅ 12-10 | Golden set + harness + metrics output | Reproducible accuracy report; one prompt iteration measurably improves a metric — **met**: 38-case golden set (drafted labels pending his review), `lib/eval.py` + `eval --run/--with-advice/report`, `eval_runs` history, Eval dashboard tab, 22/22 tests; iteration triage-v1→v2: priority-exact 31.6%→68.4%, within-1 86.8%→100%, category 97.4%→100%, KB hit@3 96% stable, advice citation coverage 96% (24/25) |
| **6 — Portfolio packaging** ✅ 12-11 | README, architecture diagram, demo script, decision-log write-up, repo polish | A stranger can run the demo from the README cold — **met**: README rewritten as portfolio flagship (audience map, architecture, eval results, cold-start quickstart) + docs/ARCHITECTURE.md + docs/DEMO.md (5-min script anchored on T-0058, fallbacks, Q&A) + docs/DECISIONS.md (narrative record) + PROJECT_STATUS.md (fresh-context resume point) + MIT LICENSE; cold-start smoke verified on a throwaway DB |
| **7 — UI/UX + ops pass (alpha-0.0.2)** ✅ 12-11 | Settings + themes, split queues, scheduled auto-triage worker, About page, author credit, build versioning | The owner's change list implemented without breaking the finished alpha — **met**: 135/135 tests (22 new); live smoke on an alt port + throwaway DB copy: two real engine ticks (3+3 triaged, 0 degraded), browser-verified search focus/theme persistence/VIP geometry/full-width layout; tags `alpha-0.0.1` (baseline) + `alpha-0.0.2` |

Pacing: sessions, not deadlines — each phase is 1–3 working sessions; any phase leaves a working increment. Long batch triage can ride the idle-gated scheduler if it ever collides with live sessions.

**Stretch backlog:** draft customer replies · duplicate detection · embedding retrieval · analytics view · intake form · cloud-backend demo mode · public GitHub repo with clean history.

## 15. Portfolio packaging & job-search integration

- README: overview, architecture diagram (ASCII is fine), quickstart, **"what this demonstrates"** mapped to job requirements.
- 5-minute demo script: queue → top ticket → breakdown → KB-cited fix → eval page.
- Interview talking points (drafted in phase 6): the domain→AI bridge story; "AI proposes, rules dispose"; eval discipline; documented AI-assisted build process.
- **The build process is itself evidence:** this plan + the decision log (§18) record how he works with an AI assistant — that's the meta-demonstration for "AI-assisted development."
- Repo/version control: decision at phase 1 — a standalone git repo inside `D:\AI\ticket-triage\` (does not touch the harness-root "no git yet" rule), optionally pushed to GitHub when polished. His call on timing/publicness.
- Resume/portfolio line: his call, when the repo is presentable. (Resume file itself stays untouched per his rule.)
- Optional: a short write-up / LinkedIn post about building it with AI assistance.

## 16. Risks & mitigations

| Risk | Mitigation |
|---|---|
| Scope creep (the big one) | v1 list frozen (§4); stretch items live in the backlog; phase acceptance criteria gate progress |
| Demo depends on the local engine | Everything except triage runs engine-free; triage results cached; pre-triaged demo batch |
| LLM output instability | Structured outputs + validation + retry + graceful degrade; prompt versioning + eval catch regressions |
| KB authorship burden | Start with 15 articles from the top ticket categories; template makes additions cheap |
| Batch triage slow on local engine | Small prompts, caching, batch sizes in the tens, optional effort tuning |
| Time/energy during job hunt | Phases are small; every increment is demoable; no fixed deadline |

## 17. Decisions & defaults

**ALL CONFIRMED by user (2026-12-10):**

1. **Ticket corpus:** synthetic LLM-generated corpus + generic CSV importer (ServiceNow/Jira/Zendesk-style column mapping). Self-contained, no privacy issues, real ingestion story.
2. **AI backend:** provider-agnostic OpenAI-compatible client; local engine default (`:8080`), any compatible endpoint configurable via config.
3. **Web/UI stack:** Python stdlib-first (house convention: sqlite3 + argparse + http.server, zero pip installs). Alt was FastAPI/uvicorn.
4. **Output scope:** full breakdown set confirmed — classification · priority + rationale + SLA · KB-cited recommendations · next steps/escalation · needs-info questions · flags. Draft customer replies deferred to v1.1.
5. **KB authorship (REVISED 2026-12-10):** agent researches + drafts all runbooks from established practices and authoritative public docs (Microsoft Learn, vendor KBs), cited; he reviews/validates as editor. Conceptual project — KB need not come from his ground truth; his support experience is the authenticity check, not the source.

## 18. Decision log

*(append-only — this is the AI-assisted-process evidence)*

- 2026-12-10 — Plan drafted. Planning-only per his instruction; no code until decisions §17 are confirmed.
- 2026-12-10 — Decisions 1–2 CONFIRMED by user: synthetic corpus + CSV importer; provider-agnostic backend, local default.
- 2026-12-10 — Decisions 3–5 unanswered (decision form timed out): proceeding on recommended defaults as PROVISIONAL — stdlib-first stack; full output set (draft replies = v1.1); he supplies KB fixes, agent structures them. Changeable anytime (§17).
- 2026-12-10 — Re-asked 3–5: #3 stack CONFIRMED stdlib-first; #5 KB authorship CONFIRMED (he supplies fixes, agent structures). #4 output scope: he asked for a plain-language rephrase — example walkthrough given, awaiting answer; full-set default still provisional.
- 2026-12-10 — #4 CONFIRMED after plain-language walkthrough: all four breakdown outputs in v1 (draft replies stay v1.1). ALL FIVE DECISIONS FINAL — planning phase complete; awaiting greenlight to start Phase 1.
- 2026-12-10 — #5 REVISED by user: KB authorship flips from "he supplies fixes, agent structures" to "agent researches + drafts from vendor/public docs (cited), he validates as editor." Conceptual project; ground-truth sourcing not required. §8 updated to match; research standard added (no invented fixes, everything traced or flagged).
- 2026-12-10 — PHASE 1 complete (greenlit): schema, 71-seed corpus, generator, importer, CLI, 15/15 tests, git repo 77476ef. PHASE 2 complete same day (greenlit): provider-agnostic LLM client (local :8080 default, config/llm.json + env overrides), classify+priority pipeline (prompt `triage-v1`: category/subcategory/urgency/impact/confidence/rationale), rules matrix with logged overrides (outage keywords→P1, security floor P2, VIP bump; config/triage_rules.json), cache by (ticket, prompt_version, model), retry→degrade-to-human-review path, CLI run/--batch/queue/engine-check, triage card in show. 26/26 phase-2 tests + 15/15 regression. LIVE acceptance: 21 tickets triaged with rationale+confidence (avg 0.85; P1=5, P2=14, P4=2; 1 rule override; 0 review-degraded). Phase-5 calibration watch: a few P1s look generous (single-floor printer jam; a VPN-policy question) — urgency/impact scoring generosity to calibrate against the golden set.
- 2026-12-10 — PHASE 3 complete (greenlit): 19 agent-researched KB articles (kb/, cited to Microsoft Learn/vendor docs, all marked draft-pending-his-editor-review); deterministic keyword retrieval (lib/kb.py: title×3/tags×2/body×1+category bonus, stoplist — no embeddings, stdlib-only per decision #3); grounded advice stage (lib/recommend.py, prompt `advise-v3`): LLM synthesizes steps citing only retrieved article IDs, ungrounded citations dropped+noted, deterministic flags (security/VIP/sensitive-data) merged with LLM flags, needs-info questions, advice cache, degrade path. Schema v2 (additive `advice` table + migration). 29/29 phase-3 tests, 70/70 total. LIVE acceptance: 10/10 tickets advised, 19/19 citations resolve to real KB articles, 0 degraded, 0 ungrounded, avg confidence 0.70. Fix during acceptance: first live batch (advise-v1) degraded 10/10 — root cause was response truncation at max_tokens=2048 (advise output is longer than triage JSON); fixed with dedicated `advise_max_tokens=4096` config + conciseness rule in prompt; prompt versions bumped v1→v2→v3 and degraded rows cleared rather than cached. KB review (his editor pass) is the one open Phase-3 follow-up: all 19 articles carry the draft-status line — he deferred the review ("placeholder for now, edit later if needed").
- 2026-12-10 — PHASE 4 complete (greenlit): read-only dashboard — `lib/dashboard.py` (data layer: summary/queue_rows/ticket_detail/kb_list/kb_article, pure functions over a connection) + hardened stdlib server from the house skeleton (pre-bind port probe, --open, tab lifecycle: /api/ping heartbeat + /api/goodbye beacon + GOODBYE_GRACE + --tab-timeout backstop, pythonw-safe fatal). `web/index.html`: single-file gilded UI, hash routing, mini markdown renderer. Views: Queue (priority-sorted, priority/category/state/search filters, advice-status chips) · Ticket detail (request body, triage card, recommendations w/ scored citations + grounded steps + needs-info + flags) · KB browser (search/category filter + article view w/ draft-status callout). Read-only by design: no LLM calls from the web — the demo surface works with the engine down (cached results). `triage.py serve` subcommand, default port 8766. 20/20 phase-4 tests (90/90 total). LIVE acceptance: all endpoints curl-verified against the real DB (71/21/10 counts, P1-first ordering, KB-005 top of search), browser DOM verified (queue rows, detail sections, gold headings), tab-close shutdown proven (close tab → server exits ~7s). Bug found+fixed: SQLite orders integers before text regardless of value — the queue sort key mixed numeric 5 (untriaged) with text '1'-'4' and leapfrogged P1s; unified to text '9'.
- 2026-12-10/11 — PHASE 5 complete (greenlit): golden set `corpus/golden_set.json` — 38 stratified cases across all 7 categories (forced inclusion of the three Phase-2 P1-calibration watch-ins + the VIP hinge; labels agent-drafted pending his editor review — same deferral pattern as kb/; `expected_kb: []` = documented KB gap, excluded from hit-rate and reported as "write these articles next"). Harness `lib/eval.py` + `triage.py eval --run [--with-advice] [--limit N] [--golden path] [--no-write]` / `eval report`: category accuracy, priority exact + within-1, KB hit-rate@3, avg confidence, rule overrides, calibration (confidence when correct vs incorrect), optional advice citation coverage; every run writes an `eval_runs` row (metrics + full detail JSON); dashboard Eval tab (#/eval, /api/eval) with run history, latest-run chips, per-category, notable errors, gap chips. 22/22 phase-5 tests (113/113 total). LIVE results: baseline triage-v1 = category 97.4% / priority-exact 31.6% / within-1 86.8% / KB@3 96% — the P1-generosity watch quantified (12 P1s vs 2 expected; u3/i3 inflation even when the rationale itself acknowledged a workaround; VIP bump compounded it). One prompt iteration → triage-v2 (anchored scale definitions with explicit caps — workaround/degradation → impact ≤2 unless org-wide; policy/how-to/future-planning → urgency ≤2; compromise/data-exposure → 3; lost-device-with-containment → 2; merit-scoring clause: the rules engine, not the prompt, owns VIP/category adjustments; confidence ≤0.7 when the ticket lacks detail): **priority-exact 31.6% → 68.4%, within-1 → 100%, category → 100%, KB@3 96% stable, citation coverage 96% (24/25)**; output distribution P1=2/P2=16/P3=13/P4=7 vs expected 2/18/15/3. Stopped at one iteration per acceptance; the 12 remaining misses are all within-1 judgment boundaries (floor-rule printer workarounds; VIP i1-vs-i2 hinges; planning i1-vs-i2) — listed for his golden-label review rather than chased. Calibration did not improve (0.857 correct / 0.883 incorrect) — reported as-is. Golden-label correction: T-0039 network→facilities-other (taxonomy explicitly classes conference-room AV there; the generator hint was stale authoring metadata; model right, hint wrong — taxonomy wins, documented in the case note). Findings: (1) T-0023 kb-miss + citation-miss — expected KB-019 (loaner swap) but retrieval returned KB-013/011/012; the category bonus favors hardware diagnostics; candidate fix after his KB review: strengthen KB-019 tags (loaner/spare/swap/temporary device). (2) Advice-stage transient degradation (7/38 in one batch, "no JSON object found in model response") traced to a wiring gap: the eval CLI's chat_fn used the triage 2048-token cap for advice calls — the phase-3 `advise_max_tokens=4096` fix was only wired into `cmd_recommend`. Fixed with a dedicated `advise_chat_fn` (+ regression test pinning the routing) and `run_eval` now auto-retries degraded advice once with force, so cached-degraded rows self-heal on re-runs. Final state: 38/38 golden advised, 0 degraded, 64 golden citation rows; eval_runs keeps 3 rows (v1 baseline, v2, v2+advice canonical). Needs-info quality stays a manual 1–5 rubric (PLAN §12) reviewed via dashboard advice cards. Also: dashboard summary `degraded_advice` now counts the latest advice row per ticket — recovered stale rows stay in the table as audit history but are invisible to the UI (matches queue-chip semantics; test-pinned).

- 2026-12-11 — PHASE 6 complete (portfolio packaging; greenlit with an explicit documentation emphasis — "clean pickup on a fresh context without confusion"): README.md rewritten as the portfolio flagship (overview · "What this demonstrates" audience mapping · as-built architecture diagram · eval-results table · cold-start quickstart · design principles · doc map · MIT LICENSE). New `docs/ARCHITECTURE.md` (as-built wiring: module map, 8-table schema, versioning+cache strategy, rules engine, retrieval scoring, eval harness, dashboard lifecycle, test strategy), `docs/DEMO.md` (5-minute interview script anchored on T-0058 phishing→P1 — triage card, grounded citations KB-015/003/006, needs-info, flags, eval-page iteration story; audience mapping; engine-down + fresh-clone fallbacks; anticipated Q&A), `docs/DECISIONS.md` (narrative decision record: the five foundation decisions + engineering decisions, each with its alternative and "what happened after shipping"; honest limitations section). New `PROJECT_STATUS.md` = the fresh-context resume point (snapshot, run/verify commands, open items, continuation conventions, project-specific pitfalls, truth-map); the STATE.md bullet slimmed to a pointer there to cut per-session context load. Cold-start smoke verified on a throwaway DB (init/generate/kb sync/list/show/queue/eval report — engine-free). Phase-table row 6 ✅.

- 2026-12-11 — ALPHA-0.0.2 complete (owner's change list; planned, then greenlit). **Versioning convention**: `alpha-0.0.1` tags the finished-alpha baseline (e444a73); CHANGELOG.md starts the running log (release = commit + annotated tag + entry); `lib/__init__.py __version__` is the single source of truth feeding `triage.py --version`, `/api/summary`, and the sidebar footer. **UI rewrite** (web/index.html): sidebar app shell replaces the centered 1280px column — content fills the viewport (verified 100% width at 1600px; two-column ticket detail); About page (core concepts/fundamentals/approach) + "Built by Seth Luksik" credit in the sidebar footer and on About; Settings page; warm-paper light theme (no pure white; localStorage-persisted via `<html data-theme>`, dark stays gilded); split Untriaged/Triaged queues with live counts (replaces the any-state filter); search-focus fix (persistent toolbars, results-only re-render — the input is never destroyed mid-typing); VIP badge inline right of the requester name (zero row-height growth); category + advice-status chips beige, P2/VIP keep gold, REVIEW keeps red. **Scheduled auto-triage** (lib/autotriage.py): dashboard-server worker — default OFF, settings in the DB `meta` table (interval clamped 30–3600 s), single-flight lock, engine probe before every tick (down → skip + record, never hot-retry), batch 3, triage only, degraded rows count as cached (same semantics as CLI `run --batch`); `/api/autotriage` GET/POST; "Run a tick now" on Settings and the Untriaged strip; lives and dies with the tab lifecycle. **Infra**: WAL journal mode (worker writes never block UI reads); queue rows carry `source`; 22 new phase-7 tests (135 total). Live smoke on an alt port + throwaway DB copy: two real engine ticks (3+3 triaged, 0 degraded), endpoint + browser verification (focus retention, theme persistence, VIP geometry, layout width), clean goodbye-beacon shutdown. Owner decisions honored: default OFF; "the fixed column" read as the queue's fix/advice-status column; automation stays triage-only in v1 (advice stays manual).

- 2026-12-11 — ALPHA-0.0.3 complete (owner's change list; planned, then greenlit). **Build label placement**: sidebar footer stacks "Built by Seth Luksik" over "ticket-triage · alpha 0.0.3" (bottom-left, every page). **Responsive pass** (CSS-only, no JS resize logic): queue tables shed columns at fixed breakpoints (≤1279 sla+conf · ≤1149 requester · ≤979 stacked-regime re-show requester/hide source + eval grid to 6 tracks · ≤899 category+created · ≤639 requester + tighter padding · ≤519 fix + full-width inputs + tightened eval grid) with `table-layout: fixed` + widthed `col-*` classes so the nowrap subject column ellipsizes instead of pushing the table past the viewport; generic `.stats` flex+wrap (the sidebar-only flex rule left eval/about chip rows overflowing — concatenated chips give inline flow no soft-wrap opportunity); KB tag tokens break (`overflow-wrap: anywhere` — tag lists are single comma-delimited tokens); stacked top bar gives chips/footer full-width lines at ≤639. Verified by a 12-width (1920→414) × 7-route browser sweep with fresh reloads + cache-busting: zero horizontal overflow in every cell. Two bugs found+fixed during verification: the responsive @media block had to move AFTER the base `.evaltbl` rule (media queries add no specificity — a later base rule won and the eval grid kept 8 tracks at 414px), and the browser's HTML cache made fixes look ineffective until a cache-busting query forced refetch. **Completed lifecycle**: schema v3 — additive `tickets.closed_at` in the schema string + guarded ALTER migration (verified on a 71-ticket copy: all tickets/triage/advice rows intact), `lookup_ticket` (bare number → T-NNNN) + `set_ticket_status` (close stamps closed_at; reopen clears it, status back to 'new'; ValueError otherwise), `/api/ticket/<id>/status`, Completed queue segment (ORDER BY closed_at DESC), Mark completed/Reopen on the ticket page with OPEN/COMPLETED chip, closed tickets excluded from auto-triage candidates, advise batch candidates, CLI queue, and dashboard queue; summary() partitions untriaged+triaged=open, open+closed=total (smoke-verified 47+24=71), priority/category describe open workload, advised/degraded stay all-ticket. **Usage simulator** (`lib/simulator.py`, `#/sim`, `triage.py simulate`): SimEngine with injected probe/chat_fn/advise_chat_fn/rules (KV-free per house style — no test or worker path touches the network directly) + SimulatorWorker mirroring the auto-triage contract (default OFF, meta-table settings sim_enabled/sim_interval_s clamped 5–600s default 20, single-flight lock, engine-probe skip with recorded reasons, tab lifecycle); weighted-random action per tick (intake 30 / triage 30 / advise 15 / close 20 / reopen 5 — weighted random, not round-robin); 28-entry `corpus/sim_intake.json` pool script-built with assertions (unique body hashes + subjects, 4 VIPs, 7 categories, SI-1xx ids); intake marks source='sim'; availability gate reports "nothing to do" before per-action candidate skips (test-pinned); run-now is async (threading.Timer) so the UI never hangs on an engine call; activity feed keeps 80 events, UI polls /api/simulate every 1.5s after run-now and every 4s on the page. 44 phase-8 tests (179 total, ~9s). LIVE smoke on a throwaway DB copy at :8767 via detached Start-Process (the owner's :8766 instance untouched): schema migration on the live 71-ticket DB; close T-0058 → Completed segment (count 1, correct columns) → reopen round-trip (segment empties, sidebar stats move); single tick closed T-0050 "triaged + advised" with feed/status/counts repaint; START at 5s interval → 5 events in 24s (3 intakes T-0073–T-0075, 1 advise T-0009 with 2 citations, 1 close) → STOP; sidebar live-updated to 75 tickets / 46 triaged / 42 advised / 1 completed. Cosmetic fix during smoke: the sim toggle label went stale after STOP (refreshSim skips disabled buttons) — label now set from the posted state. Owner note: the running :8766 instance predates alpha-0.0.2 — tab-close + .vbs relaunch picks up everything.

- 2026-12-11 — ALPHA-0.0.3 ADDENDUM (owner ask, same release): "I want the auto triage to be a button that I press instead of a scheduled process to be able to demonstrate that it's triaging when I'm looking at it." **Triage-now button**: the Untriaged strip's auto-triage control becomes a pressed button — one press = one batch (≤3) through the real pipeline, with a live per-ticket feed (ticket · priority · category · confidence as each lands, then a summary line); button disables to "Triaging…" while the batch runs (polls /api/autotriage every 1.2 s; completion = batch stopped + last_tick moved). The scheduled worker is NOT deleted — demoted to an optional "Scheduled mode" toggle in Settings (default OFF), labeled "Primary control: Triage now", so the demo path is pressing and hands-off ticking stays available; empty-state and ticket-detail hints now point at the button. Worker extended for the feed: 60-event ring + `running` flag in `state()` (test-pinned). **Pool-priority fix found by smoke**: the first verified batch re-triaged v1-row tickets and the sidebar counts never moved — the Untriaged segment counts tickets with NO triage rows, but the candidate query was pure created_at over the stale-version pool. Both `autotriage.untriaged_rows` and `simulator.untriaged_open_rows` now order by two tiers (no-history first, then stale-row; each newest first) so every press visibly drains the segment; 4 new tests pin the ordering. **Bug found+fixed**: the event-recording code called `.get()` on `sqlite3.Row` (no such method) — tick crashed, 4 phase-7 tests caught it; direct subscripting now. Suite 183/183 (~9 s). Button verified end-to-end on the :8767 smoke copy: press → live rows T-0075/T-0074/T-0073 → counts 28→25 / 46→49 → summary line → button restored; Settings card reads Primary control + Scheduled mode (OFF) + interval + status.

- 2026-12-11 — ALPHA-0.0.3 RESPONSIVE REWORK (owner feedback, same release, before the tag re-cut): the fixed-breakpoint column-shed pass described in the 0.0.3 entry was rejected — "I prefer the original sixteen by nine space utilization before the change. Ideally the column should dynamically resize based on the window size, not have fixed shrink sizes… I can't even fully read the word in the source column… the ticket IDs don't even fit cleanly onto one row… the category descriptions are getting cut off by the SLA numbers." Root cause of all three symptoms: the `table-layout: fixed` + widthed `col-*` system (source clipped at 86px; the 62px id column forced "T-NNNN" to wrap; the 134px category column clipped against SLA) plus the ≤1279–519 column-hiding ladder. **Fix**: fixed layout removed entirely — fluid **auto** table layout (columns size to content, `width:100%` stretches with the window = original 16:9 utilization restored); every column visible at every width, nothing hidden or clipped; token columns (id/.tid, pri, sla, conf, source, created/closed) nowrap so they are always fully readable on one line; the subject column is the fluid absorber (`white-space: normal; overflow-wrap: anywhere` — wraps, and may shrink below its longest word when truly squeezed; the old nowrap subject's min-content was the root cause of the pre-0.0.3 overflow, not auto layout itself); `.confbar` → `clamp(40px, 5vw, 90px)` (dynamic resize, no JS). Density tiers replace the hiding ladder: ≤1340px tighter padding + wrap-able requester names (flex-wrap), created/closed stamps, category/advice chips (spaces and hyphens are natural break points); ≤1150px contained horizontal scroll box on `#q-results` (scrollbar only when the table truly cannot fit; page never scrolls sideways; trade-off: sticky headers suspend inside the box at these widths); ≤900px compact padding; ≤519px compact font. Render tweaks: untriaged created cell renders `fmtStamp` (narrower token), completed cell carries `.col-closed`. Eval grid keeps its metadata shed (model/run_at ≤979px) — a metrics table, not the owner-facing queue; owner offered the same rework there if wanted. Verified: 14-width (1920→414) × 3-view sweep + 7-route × 2-width regression — zero page-level overflow in every cell, zero hidden columns, zero clipped cells, zero wrapped ids; the 8-column triaged table needs no scrollbar down to 768px (contained scroll appears only ≤639). Suite 183/183 unchanged (CSS-only rework + one render tweak).

## 19. Conventions & references

- House conventions: `D:\AI` workspace; one dir per tool; local-tool-builder skill (stdlib-first, SQLite, gilded dark/gold UI, tab-lifecycle server, hidden `.vbs` launchers).
- LLM engine: OpenAI-compatible at `localhost:8080` (see AGENTS.md + strata skill; single-engine constraint — long batches can ride the idle-gated scheduler).
- Handoff context: `D:\AI\experience\STATE.md`.