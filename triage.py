#!/usr/bin/env python3
"""ticket-triage - AI-assisted IT ticket triage (portfolio project).

Phase 1: SQLite schema + ingestion (synthetic generator, CSV/JSON importer,
manual add) + list/show views. The triage engine, knowledge base, dashboard
and eval harness land in later phases - see PLAN.md.

Stdlib only, by house convention. Everything lives in this one directory
under D:\\AI; generated state goes to data/ (git-ignored).
"""
from __future__ import annotations

import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from lib import db, generator, importer, views  # noqa: E402

DEFAULT_DB = os.path.join(HERE, "data", "tickets.db")
CORPUS = os.path.join(HERE, "corpus", "seed_tickets.json")
MAPS = os.path.join(HERE, "config", "column_maps.json")
EXPORT_DIR = os.path.join(HERE, "data", "exports")


def open_db(args):
    path = args.db or os.environ.get("TICKET_TRIAGE_DB") or DEFAULT_DB
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    conn = db.connect(path)
    db.init_db(conn)
    return conn, path


def cmd_init(args):
    conn, path = open_db(args)
    conn.close()
    print(f"schema v{db.SCHEMA_VERSION} ready at {path}")


def cmd_generate(args):
    conn, path = open_db(args)
    inserted, skipped, used, exports = generator.generate(
        conn, CORPUS, count=args.count, seed=args.seed,
        export_dir=None if args.no_export else EXPORT_DIR,
    )
    print(f"generated {len(inserted)} ticket(s) from {used} seed(s), seed={args.seed}")
    if skipped:
        shown = ", ".join(skipped[:8]) + ("..." if len(skipped) > 8 else "")
        print(f"skipped {len(skipped)} duplicate(s): {shown}")
    if exports:
        print(f"exports: {exports[0]}")
        print(f"         {exports[1]}")
    print(f"DB total: {db.count_tickets(conn)} ticket(s) at {path}")
    conn.close()


def cmd_import(args):
    conn, path = open_db(args)
    maps = importer.load_column_maps(MAPS)
    rep = importer.import_file(conn, args.file, maps, map_name=args.map,
                               dry_run=args.dry_run)
    verb = "would import" if args.dry_run else "imported"
    print(f"{verb} {rep['imported']} ticket(s) from {args.file} "
          f"(map: {args.map}, {rep['total']} row(s) read)")
    if rep["skipped_dup"]:
        print(f"  skipped {rep['skipped_dup']} duplicate(s)")
    if rep["skipped_missing"]:
        print(f"  skipped {rep['skipped_missing']} row(s): missing subject/body or bad row")
    for e in rep["errors"][:5]:
        print(f"  ! {e}")
    if len(rep["errors"]) > 5:
        print(f"  ! ...and {len(rep['errors']) - 5} more error(s)")
    if rep["ids"]:
        print(f"  ids: {rep['ids'][0]} .. {rep['ids'][-1]}" if len(rep["ids"]) > 1
              else f"  id: {rep['ids'][0]}")
    conn.close()


def cmd_add(args):
    conn, path = open_db(args)
    if db.find_by_hash(conn, db.body_hash(args.subject, args.body)):
        print("duplicate of an existing ticket (same subject+body) - not added")
        conn.close()
        return
    tid = db.insert_ticket(conn, source="manual", subject=args.subject,
                           body=args.body, requester=args.requester,
                           vip=args.vip, created_at=args.created_at)
    conn.commit()
    print(f"added {tid}")
    conn.close()


def cmd_list(args):
    conn, path = open_db(args)
    q = "SELECT * FROM tickets WHERE 1=1"
    p = []
    if args.status:
        q += " AND status = ?"
        p.append(args.status)
    if args.search:
        q += " AND (subject LIKE ? OR body LIKE ? OR requester LIKE ?)"
        p += [f"%{args.search}%"] * 3
    q += " ORDER BY created_at DESC, id DESC"
    if not args.all:
        q += f" LIMIT {int(args.limit)}"
    rows = conn.execute(q, p).fetchall()
    note = ""
    if not args.all:
        note = f"(showing {len(rows)} of {db.count_tickets(conn)} - use --all for everything)"
    print(views.format_ticket_list(rows, note))
    conn.close()


def cmd_show(args):
    conn, path = open_db(args)
    row = conn.execute("SELECT * FROM tickets WHERE id = ?", (args.id,)).fetchone()
    if row is None and args.id.isdigit():
        row = conn.execute("SELECT * FROM tickets WHERE id = ?",
                           (f"T-{int(args.id):04d}",)).fetchone()
    if row is None:
        print(f"ticket {args.id} not found")
        sys.exit(1)
    print(views.format_ticket(row))
    conn.close()


def build_parser():
    p = argparse.ArgumentParser(
        prog="triage.py",
        description="AI-assisted IT ticket triage - phase 1: ingestion + views",
    )
    p.add_argument("--db", help=f"SQLite path (default {DEFAULT_DB}; env TICKET_TRIAGE_DB)")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("init", help="create/upgrade the database schema")
    s.set_defaults(fn=cmd_init)

    s = sub.add_parser("generate", help="generate synthetic tickets from the seed corpus")
    s.add_argument("--count", type=int, default=None, help="seeds to use (default: all)")
    s.add_argument("--seed", type=int, default=7, help="RNG seed, default 7 (reproducible)")
    s.add_argument("--no-export", action="store_true", help="skip JSON/CSV export")
    s.set_defaults(fn=cmd_generate)

    s = sub.add_parser("import", help="import a CSV/JSON ticket export")
    s.add_argument("file", help="path to .csv or .json export")
    s.add_argument("--map", default="generic",
                   help="column map: generic|snow|jira|zendesk (config/column_maps.json)")
    s.add_argument("--dry-run", action="store_true", help="report without writing")
    s.set_defaults(fn=cmd_import)

    s = sub.add_parser("add", help="add one ticket manually")
    s.add_argument("--subject", required=True)
    s.add_argument("--body", required=True)
    s.add_argument("--requester")
    s.add_argument("--vip", action="store_true")
    s.add_argument("--created-at", dest="created_at", help="ISO timestamp (optional)")
    s.set_defaults(fn=cmd_add)

    s = sub.add_parser("list", help="list tickets, newest first")
    s.add_argument("--status", help="filter by status")
    s.add_argument("--search", help="substring match on subject/body/requester")
    s.add_argument("--limit", type=int, default=25)
    s.add_argument("--all", action="store_true", help="ignore --limit")
    s.set_defaults(fn=cmd_list)

    s = sub.add_parser("show", help="show one ticket in full")
    s.add_argument("id", help="ticket id, e.g. T-0042 or just 42")
    s.set_defaults(fn=cmd_show)
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    args.fn(args)


if __name__ == "__main__":
    main()