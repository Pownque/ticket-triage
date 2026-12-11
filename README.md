# Ticket Triage Assistant

AI-assisted IT ticket triage — portfolio project. Ingest tickets (synthetic
or a helpdesk CSV/JSON export), break each one down into category, priority
with rationale, knowledge-base-cited fixes, and next steps. Full plan and
decision log: [PLAN.md](PLAN.md).

**Status:** Phases 1–5 complete — ingestion + CLI, triage engine (rules + LLM, versioned), 19-article KB with grounded cited recommendations, read-only dashboard, and the golden-set eval harness (38 cases; one prompt iteration lifted priority-exact 31.6% → 68.4%, within-1 → 100%, category → 100%, advice citation coverage 96%). Portfolio packaging (phase 6) to come.

## Quickstart (Python 3 stdlib only — nothing to install)

    python triage.py generate              # 71 synthetic tickets -> data/tickets.db + exports
    python triage.py list                  # newest first
    python triage.py list --search vpn
    python triage.py show T-0042
    python triage.py add --subject "..." --body "..." --requester "..."
    python triage.py import myexport.csv --map jira --dry-run

    # triage engine + recommendations (needs the local LLM engine up)
    python triage.py engine-check
    python triage.py run T-0042            # one ticket
    python triage.py run --batch --limit 20
    python triage.py queue                 # priority-sorted queue
    python triage.py kb sync               # kb/*.md -> DB
    python triage.py kb search "vpn timeout error 800" --category network
    python triage.py recommend T-0042      # grounded, KB-cited fix
    python triage.py recommend --batch --limit 10

    # evaluation harness (golden set: corpus/golden_set.json)
    python triage.py eval --run                    # score pipeline vs golden labels
    python triage.py eval --run --with-advice      # + KB citation coverage
    python triage.py eval report                   # run history + latest detail

    # dashboard (read-only; stops when the browser tab closes)
    python triage.py serve --open          # http://127.0.0.1:8766
    # ...or double-click StartUp-TriageUI.vbs (hidden launcher: no console
    # window; a second click just re-opens the browser tab, never a second
    # server - the port probe handles it)

Database path: `data/tickets.db` (override with `--db` or env
`TICKET_TRIAGE_DB`). Generated state lives in `data/` and is git-ignored.

## Layout

    triage.py        CLI entry point (argparse subcommands; `serve` = dashboard,
                     `eval` = golden-set harness)
    lib/             db schema, generator, importer, views, llm client,
                     triage + recommend engines, kb store, eval harness,
                     dashboard server
    web/             index.html — single-file gilded dashboard UI
                     (queue / ticket detail / KB browser / eval page)
    kb/              knowledge-base runbooks (markdown, source of truth;
                     `triage.py kb sync` loads them into the DB)
    corpus/          authored synthetic seed tickets + golden_set.json
                     (labeled eval cases; source data, committed)
    config/          llm.json, triage_rules.json, column maps (editable JSON)
    data/            generated: tickets.db, exports/ (git-ignored)
    tests/           stdlib unittest suite — no LLM, no network
    PLAN.md          the project plan, phases, and decision log

## Tests

    python tests/test_phase1.py    # + test_phase2.py … test_phase5.py