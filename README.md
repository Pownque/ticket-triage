# Ticket Triage Assistant

AI-assisted IT ticket triage — portfolio project. Ingest tickets (synthetic
or a helpdesk CSV/JSON export), break each one down into category, priority
with rationale, knowledge-base-cited fixes, and next steps. Full plan and
decision log: [PLAN.md](PLAN.md).

**Status:** Phases 1–3 complete — ingestion + CLI, triage engine (rules + LLM, versioned), 19-article KB with grounded cited recommendations. Dashboard (phase 4), eval harness (5), and portfolio packaging (6) to come.

## Quickstart (Python 3 stdlib only — nothing to install)

    python triage.py generate              # 71 synthetic tickets -> data/tickets.db + exports
    python triage.py list                  # newest first
    python triage.py list --search vpn
    python triage.py show T-0042
    python triage.py add --subject "..." --body "..." --requester "..."
    python triage.py import myexport.csv --map jira --dry-run

Database path: `data/tickets.db` (override with `--db` or env
`TICKET_TRIAGE_DB`). Generated state lives in `data/` and is git-ignored.

## Layout

    triage.py        CLI entry point (argparse subcommands)
    lib/             db schema, generator, importer, views
    corpus/          authored synthetic seed tickets (source data, committed)
    config/          column maps for helpdesk CSV/JSON exports (editable JSON)
    data/            generated: tickets.db, exports/ (git-ignored)
    tests/           stdlib unittest suite — no LLM, no network
    PLAN.md          the project plan, phases, and decision log

## Tests

    python tests/test_phase1.py