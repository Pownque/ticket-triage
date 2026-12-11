# Changelog

Build history for ticket-triage. Convention (locked in alpha-0.0.2, PLAN.md §18):
every release is a commit on `main` + an annotated git tag + an entry here.
Pre-alpha work is logged in PLAN.md §18 (the append-only decision log).

## [alpha-0.0.3] — 2026-12-11

Owner's second change list: build-label placement, responsive layout, a
Completed-tickets lifecycle, and a usage simulator that drives the real
pipeline like a second helpdesk user. Plus a follow-up ask inside the same
release: auto-triage becomes a pressed button, not a scheduled process.

### Added
- **"Triage now" button** (Untriaged queue strip + Settings): the primary
  auto-triage control. One press runs one batch of up to 3 tickets through
  the real pipeline and streams a live per-ticket feed while it works —
  each row shows the ticket, assigned priority, category, and confidence
  as it lands, then a summary line ("last batch: 3 triaged, 0 degraded —
  press again for the next batch"). The button disables to "Triaging…"
  for the duration; the scheduled worker is demoted to an optional
  "Scheduled mode" toggle in Settings (default OFF), so pressing is the
  demo path and background ticking stays available for hands-off runs.
- **Triage-pool priority**: the worker and simulator now drain tickets with
  no triage history at all before re-triaging stale-row tickets (each tier
  newest first). The dashboard's Untriaged segment counts no-history
  tickets, so every press visibly moves the segment counts — found by
  live smoke when a first batch re-triaged v1-row tickets and the sidebar
  never moved.
- **Build number under the author credit**: the sidebar footer reads
  "Built by Seth Luksik" with "ticket-triage · alpha-0.0.3" directly
  beneath it (bottom-left, every page).
- **Completed segment**: Mark completed on a ticket page (or a simulator
  close) moves the ticket to a new Completed queue segment sorted by close
  time; Reopen returns it to the open queue. Closed tickets leave every
  work queue — auto-triage, advise batches, the CLI queue, the dashboard —
  and are excluded from the open-workload stats.
- **Usage simulator** (`#/sim` page + `triage.py simulate`): a dashboard
  worker that plays a second helpdesk user — one weighted-random action
  per tick (intake 30 / triage 30 / advise 15 / close 20 / reopen 5),
  every write through the real pipeline. New tickets are ingested from a
  28-entry intake pool (`corpus/sim_intake.json`), triaged and advised
  through the cached engine path, worked tickets closed, closed ones
  occasionally reopened. Same contract as the auto-triage worker: default
  OFF, settings persisted in the DB, single-flight lock, engine-probe
  skip, lives and dies with the tab. The page shows a live activity feed
  with per-action chips, totals, and pool usage.
- **Responsive layout (reworked per owner feedback)**: fluid auto table
  layout at every width — the original 16:9 space utilization is back.
  Columns size to their content and stretch with the window; no fixed
  column widths, no breakpoint column-hiding, no clipping. Every column
  is visible at every width: source, requester, category, SLA and
  confidence never shed. Ticket ids, priorities, SLA and source stay
  nowrap (fully readable on one line); the subject column is the fluid
  absorber and wraps instead of pushing the table past the viewport;
  the confidence bar resizes with `clamp(40px, 5vw, 90px)`. As the
  viewport narrows, density gives way instead of columns: tighter
  padding + wrap-able names/stamps/chips at ≤1340px, a contained
  horizontal scroll box at ≤1150px (a scrollbar appears only when the
  table truly cannot fit — the page itself never scrolls sideways),
  compact cells at ≤900px, phone font at ≤519px. Verified by a width
  sweep (1920→414px, untriaged/triaged/completed) + 7-route regression:
  zero page-level overflow, zero hidden or clipped cells, zero wrapped
  ids in every cell; the 8-column triaged table needs no scrollbar down
  to 768px. The eval grid keeps its small metadata shed (model/run_at at
  ≤979px) — a metrics table, not the owner-facing queue. The stacked top
  bar (≤980px, half-split and portrait) gives chips and the footer their
  own full-width lines.

### Changed
- Schema v3 (additive): `tickets.closed_at` stamped on close, cleared on
  reopen; existing databases migrate in place (verified on a 71-ticket
  copy — all tickets, triage and advice rows intact).
- `/api/summary` partitions open vs closed (`untriaged + triaged = open`,
  `open + closed = total`); priority/category breakdowns describe the open
  workload; `advised`/`degraded_advice` stay all-ticket audit counts.
- `/api/queue` accepts `status=closed` for the Completed segment; the
  default and `status=open` views exclude closed tickets.
- New endpoints: `/api/simulate` (GET settings+state, POST toggle /
  interval 5–600 s / run-now) and `/api/ticket/<id>/status` (close/reopen;
  bare ticket numbers resolve).

### Internal
- 48 new phase-8 tests — the suite is now **183 tests** (phases 1–5,
  7–8), still no LLM/network (~9 s).
- Live smoke on a throwaway DB copy at :8767 (the owner's :8766 instance
  untouched): migration preserved 71 tickets; close → Completed segment →
  reopen round-trip; simulator ticks ingested T-0072…T-0075, advised
  T-0009 with 2 citations, closed T-0050 through the real engine, with
  sidebar counts moving live. Triage-now button verified end-to-end:
  press → "Triaging…" → 3 live feed rows → counts 28→25 untriaged /
  46→49 triaged; Settings shows Primary control + Scheduled mode (OFF).
  One bug found+fixed in smoke: `sqlite3.Row` has no `.get()` — the new
  event-recording code crashed the tick (4 phase-7 tests caught it);
  rows are subscripted directly now.

## [alpha-0.0.2] — 2026-12-11

UI/UX pass after the finished alpha: settings + themes, split queues,
scheduled auto-triage, About page, author credit, and build versioning.

### Added
- **Build versioning**: `alpha-0.0.1` tags the finished-alpha baseline; this
  release is `alpha-0.0.2`. This file is the running version log;
  `triage.py --version` and the dashboard (`/api/summary`, sidebar footer)
  report the build.
- **Settings page** (`#/settings`): theme toggle and auto-triage controls.
- **Light theme**: warm-paper palette (no pure white), gold accents darkened
  for contrast. Persisted in localStorage, applied via `<html data-theme>`;
  dark stays the house gilded look.
- **About page** (`#/about`): what the project is, core concepts,
  fundamentals, and the pipeline approach; sourced from README/docs.
- **Author credit**: "Built by Seth Luksik" in the sidebar footer (every
  page) and on the About page.
- **Split queues**: Untriaged and Triaged are separate views with live counts
  in a segmented control (replaces the old "any state" filter).
- **Scheduled auto-triage worker** (default OFF): a dashboard-server thread
  that triages up to 3 untriaged tickets per tick through the existing
  pipeline — same rules matrix, cache, and retry/degrade path as the CLI.
  Engine probe before every tick (skips silently when the engine is down),
  single-flight lock, settings persisted in the DB `meta` table, "Run a tick
  now" on both the Settings page and the Untriaged queue. Lives and dies
  with the tab lifecycle: nothing runs in the background once the dashboard
  is closed. Triage only — the advice stage stays manual.
- **Sidebar app-shell layout**: fixed left rail (nav, live stats, version +
  author footer); content fills the width instead of a centered 1280px
  column. Ticket detail is two-column at wide viewports.

### Changed
- Category chips and the queue's fix (advice-status) column are now beige
  instead of gold — less yellow on the page. P2 priority and VIP chips keep
  gold; the REVIEW chip keeps red.
- The VIP badge sits to the right of the requester name (inline-flex, no
  wrap) in the queue and on the ticket header; row heights unchanged.

### Fixed
- The search field losing focus after each debounced query or Enter: the
  queue/KB toolbars are now persistent and only the results region
  re-renders, so the input is never destroyed mid-typing.

### Internal
- SQLite WAL journal mode — the worker's writes never block UI reads.
- `/api/summary` carries `version`; `/api/queue` rows carry `source`;
  new `/api/autotriage` (GET settings+state, POST update / run-now).
- 22 new worker + settings tests (`tests/test_phase7.py`) — the suite is
  now **135 tests** (phases 1–5, 7).

## [alpha-0.0.1] — 2026-12-10/11

Initial alpha — the finished build this version log starts from (git tag
`alpha-0.0.1` = commit e444a73). PLAN.md phases 0–6, all greenlit:

- **Phase 0 — Planning**: locked decisions (§17), phase-gated plan (§14),
  append-only decision log (§18).
- **Phase 1 — Ingestion**: SQLite schema (8 tables), deterministic
  71-ticket synthetic corpus + generator, CSV/JSON importer (column maps,
  body-hash dedupe, dry-run), CLI `init / generate / import / add /
  list / show`. 15 tests.
- **Phase 2 — Triage engine**: provider-agnostic stdlib LLM client (local
  OpenAI-compatible default), structured JSON proposal → validation →
  retry → degrade-to-human-review; "AI proposes, rules dispose" (outage
  keywords → P1, security floor P2, VIP bump; every override logged);
  urgency × impact → P1–P4 → SLA; results cached by (ticket,
  prompt_version, model). 26 tests.
- **Phase 3 — KB + recommendations**: 19 researched runbooks (cited to
  vendor/public docs), deterministic keyword retrieval, grounded advice
  stage (`advise-v3`) citing only retrieved KB IDs — ungrounded citations
  dropped; needs-info questions + safety flags; `recommend` CLI. 29 tests.
- **Phase 4 — Dashboard**: read-only stdlib http.server with tab lifecycle
  (ping heartbeat / goodbye beacon / backstop), single-file gilded UI:
  queue, ticket detail, KB browser. 20 tests.
- **Phase 5 — Evaluation**: 38-case golden set + harness (`eval --run
  [--with-advice] / report`), category / priority-exact / within-1 /
  KB-hit@3 / calibration metrics, versioned `eval_runs` history, Eval tab.
  One prompt iteration (triage-v1 → v2, anchored scales): priority-exact
  31.6% → 68.4%, within-1 86.8% → 100%, category 97.4% → 100%, KB@3 96%
  stable, advice citation coverage 96% (24/25). 22 tests.
- **Phase 6 — Packaging**: portfolio README, docs/ARCHITECTURE + DEMO +
  DECISIONS, PROJECT_STATUS.md resume point, MIT LICENSE, hidden VBS
  launcher.

State at the tag: 71 tickets · 47 triaged · 41 advised · 19 KB articles ·
113 tests (no LLM, no network) · prompts triage-v2 / advise-v3.