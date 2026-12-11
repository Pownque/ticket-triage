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
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from lib import db, generator, importer, views  # noqa: E402
from lib import dashboard  # noqa: E402
from lib import kb as kb_store  # noqa: E402
from lib import llm as llm_client, recommend as reco_engine  # noqa: E402
from lib import simulator as sim_engine_mod  # noqa: E402
from lib import triage as triage_engine  # noqa: E402
from lib import eval as eval_engine  # noqa: E402
from lib import __version__  # noqa: E402

DEFAULT_DB = os.path.join(HERE, "data", "tickets.db")
CORPUS = os.path.join(HERE, "corpus", "seed_tickets.json")
MAPS = os.path.join(HERE, "config", "column_maps.json")
EXPORT_DIR = os.path.join(HERE, "data", "exports")
KB_DIR = os.path.join(HERE, "kb")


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
    res = conn.execute(
        "SELECT * FROM triage_results WHERE ticket_id = ? ORDER BY id DESC LIMIT 1",
        (row["id"],)).fetchone()
    if res is not None:
        print()
        print(views.format_triage_card(
            res, note=f"{res['prompt_version']}, {res['model']}"))
    adv = conn.execute(
        "SELECT * FROM advice WHERE ticket_id = ? ORDER BY id DESC LIMIT 1",
        (row["id"],)).fetchone()
    if adv is not None:
        reco = conn.execute(
            "SELECT * FROM recommendations WHERE ticket_id = ? ORDER BY rank",
            (row["id"],)).fetchall()
        print()
        print(views.format_advice_card(adv, reco))
    conn.close()


def load_rules():
    path = os.path.join(HERE, "config", "triage_rules.json")
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def cmd_engine_check(args):
    cfg = llm_client.load_config()
    print(f"base_url: {cfg['base_url']}")
    print(f"model:    {cfg['model']}")
    try:
        data = llm_client.probe(cfg)
    except llm_client.LLMError as e:
        print(f"ENGINE DOWN: {e}")
        sys.exit(1)
    models = [m.get("id") for m in data.get("data", [])]
    print("ENGINE UP - models: " + (", ".join(models) if models else "(none listed)"))


def cmd_run(args):
    conn, path = open_db(args)
    cfg = llm_client.load_config()
    rules = load_rules()
    model = cfg.get("model")

    def chat_fn(messages):
        return llm_client.chat(messages, cfg)

    if args.batch:
        rows = conn.execute(
            "SELECT * FROM tickets ORDER BY created_at DESC, id DESC").fetchall()
        if not args.force:
            cached_ids = {r["ticket_id"] for r in conn.execute(
                "SELECT DISTINCT ticket_id FROM triage_results"
                " WHERE prompt_version = ? AND model = ?",
                (triage_engine.PROMPT_VERSION, model))}
            rows = [r for r in rows if r["id"] not in cached_ids]
        rows = rows[:args.limit]
        if not rows:
            print("nothing to triage (all cached?) - use --force to re-triage")
            conn.close()
            return
        print(f"triaging {len(rows)} ticket(s) with {model} "
              f"(prompt {triage_engine.PROMPT_VERSION})...")
        results = []
        for n, row in enumerate(rows, 1):
            res, cached = triage_engine.triage_ticket(
                conn, row, chat_fn, rules, model=model, force=args.force)
            tag = "cached" if cached else (res["priority"] or "REVIEW")
            cat = f" ({res['category']})" if res["category"] else ""
            print(f"[{n}/{len(rows)}] {row['id']} -> {tag}{cat}", flush=True)
            results.append((row, res, cached))
        s = triage_engine.summarize(results)
        conf = (f" | avg confidence: {s['avg_confidence']:.2f}"
                if s["avg_confidence"] is not None else "")
        print()
        print(f"summary: {s['total']} ticket(s) | by priority: "
              + ", ".join(f"{k}={v}" for k, v in sorted(s["by_priority"].items()))
              + conf + f" | rule overrides: {s['override_count']} | cached: {s['cached']}")
    else:
        if not args.id:
            print("give a ticket id (e.g. `run T-0042`) or --batch")
            sys.exit(1)
        row = conn.execute("SELECT * FROM tickets WHERE id = ?", (args.id,)).fetchone()
        if row is None and args.id.isdigit():
            row = conn.execute("SELECT * FROM tickets WHERE id = ?",
                               (f"T-{int(args.id):04d}",)).fetchone()
        if row is None:
            print(f"ticket {args.id} not found")
            sys.exit(1)
        res, cached = triage_engine.triage_ticket(
            conn, row, chat_fn, rules, model=model, force=args.force)
        print(views.format_ticket(row))
        print()
        print(views.format_triage_card(
            res, note=f"{triage_engine.PROMPT_VERSION}, {model}"
                      + (", cached" if cached else "")))
    conn.close()


def cmd_queue(args):
    conn, path = open_db(args)
    rows = triage_engine.queue_rows(conn, limit=args.limit, category=args.category)
    print(views.format_queue(rows))
    conn.close()


def cmd_kb(args):
    conn, path = open_db(args)
    if args.kb_cmd == "sync":
        ids = kb_store.sync(conn, KB_DIR)
        print(f"synced {len(ids)} article(s) from kb/ into the DB")
    elif args.kb_cmd == "list":
        rows = kb_store.list_articles(conn)
        if not rows:
            print("no KB articles in the DB - run `triage.py kb sync` first")
        for r in rows:
            print(f"{r['id']:<8} v{r['version']}  [{r['category']}]  {r['title']}")
            if r["tags"]:
                print(f"         tags: {r['tags']}")
        print(f"\n{len(rows)} article(s)")
    elif args.kb_cmd == "search":
        hits = kb_store.search(conn, args.query, category=args.category,
                               k=args.limit)
        if not hits:
            print("no KB matches")
        for h in hits:
            print(f"{h['score']:6.1f}  {h['id']:<8} [{h['category']}]  {h['title']}")
            print(f"        matched: {', '.join(h['matched'][:12])}")
    conn.close()


def _lookup_ticket(conn, id_arg):
    row = conn.execute("SELECT * FROM tickets WHERE id = ?", (id_arg,)).fetchone()
    if row is None and id_arg.isdigit():
        row = conn.execute("SELECT * FROM tickets WHERE id = ?",
                           (f"T-{int(id_arg):04d}",)).fetchone()
    return row


def cmd_recommend(args):
    conn, path = open_db(args)
    cfg = llm_client.load_config()
    model = cfg.get("model")

    def chat_fn(messages):
        return llm_client.chat(messages, cfg,
                               max_tokens=cfg.get("advise_max_tokens"))

    if args.batch:
        rows = reco_engine.batch_candidates(
            conn, reco_engine.PROMPT_VERSION, model, limit=args.limit)
        if not rows:
            print("nothing to recommend (all triaged tickets have advice for "
                  f"{model}/{reco_engine.PROMPT_VERSION}?)")
            conn.close()
            return
        print(f"recommending for {len(rows)} ticket(s) with {model} "
              f"(prompt {reco_engine.PROMPT_VERSION})...")
        results = []
        for n, row in enumerate(rows, 1):
            try:
                adv, cached = reco_engine.advise_ticket(
                    conn, row, chat_fn, model=model, force=args.force)
            except ValueError as e:
                print(f"[{n}/{len(rows)}] {row['id']} -> SKIP ({e})", flush=True)
                continue
            n_cit = conn.execute(
                "SELECT COUNT(*) AS c FROM recommendations WHERE ticket_id = ?",
                (row["id"],)).fetchone()["c"]
            tag = "cached" if cached else (
                "REVIEW" if reco_engine.is_degraded(adv) else f"{n_cit} citation(s)")
            print(f"[{n}/{len(rows)}] {row['id']} -> {tag}", flush=True)
            results.append((adv, cached, n_cit))
        s = reco_engine.summarize_advice(results)
        conf = (f" | avg confidence: {s['avg_confidence']:.2f}"
                if s["avg_confidence"] is not None else "")
        print()
        print(f"summary: {s['total']} advised | with citations: {s['with_citations']}"
              f" | needs review: {s['needs_review']} | cached: {s['cached']}"
              f" | flags raised: {s['total_flags']} | needs-info Qs: {s['total_needs_info']}"
              f"{conf}"
              + (f" | ungrounded-citation notes: {s['ungrounded_notes']}"
                 if s["ungrounded_notes"] else ""))
    else:
        if not args.id:
            print("give a ticket id (e.g. `recommend T-0042`) or --batch")
            sys.exit(1)
        row = _lookup_ticket(conn, args.id)
        if row is None:
            print(f"ticket {args.id} not found")
            sys.exit(1)
        try:
            adv, cached = reco_engine.advise_ticket(
                conn, row, chat_fn, model=model, force=args.force)
        except ValueError as e:
            print(str(e))
            sys.exit(1)
        print(views.format_ticket(row))
        res = conn.execute(
            "SELECT * FROM triage_results WHERE ticket_id = ? ORDER BY id DESC"
            " LIMIT 1", (row["id"],)).fetchone()
        if res is not None:
            print()
            print(views.format_triage_card(
                res, note=f"{res['prompt_version']}, {res['model']}"))
        reco = conn.execute(
            "SELECT * FROM recommendations WHERE ticket_id = ? ORDER BY rank",
            (row["id"],)).fetchall()
        print()
        print(views.format_advice_card(adv, reco))
        if cached:
            print()
            print("(cached - use --force to re-run)")
    conn.close()


def cmd_eval(args):
    conn, path = open_db(args)
    if args.command == "report":
        data = eval_engine.eval_summary(conn, limit=args.limit)
        if not data["runs"]:
            print("no eval runs yet - use `triage.py eval --run`")
            conn.close()
            return
        print(f"{'id':>3}  {'prompt':<12} {'model':<20} {'run_at':<19} "
              f"{'cat':>6} {'pri':>6} {'kb@3':>6} {'conf':>6}")
        for r in data["runs"]:
            f2 = lambda x: f"{x:.2f}" if isinstance(x, (int, float)) else " n/a"
            print(f"{r['id']:>3}  {r['prompt_version']:<12} {(r['model'] or '?'):<20} "
                  f"{r['run_at']:<19}{f2(r['cat_accuracy']):>6}{f2(r['pri_accuracy']):>6}"
                  f"{f2(r['kb_hit_rate']):>6}{f2(r['avg_confidence']):>6}")
        latest = data["latest"]
        if latest:
            d = latest["detail"]
            print()
            print(f"latest run detail (#{latest['run']['id']}):")
            print(f"  priority within-1: {d.get('pri_within1')}")
            print(f"  calibration correct/incorrect: {d.get('calibration_correct')}"
                  f" / {d.get('calibration_incorrect')}")
            print(f"  overrides: {d.get('overrides')} | degraded: {d.get('n_degraded')}"
                  f" | missing: {d.get('n_missing')}")
            ne = d.get("notable_errors") or []
            if ne:
                print(f"  notable errors ({len(ne)}):")
                for e in ne[:15]:
                    if "expected" in e:
                        print(f"    {e['ticket_id']} {e['kind']}: expected {e['expected']},"
                              f" got {e.get('got', e.get('detail', ''))}")
                    else:
                        print(f"    {e['ticket_id']} {e['kind']}: {e.get('detail', '')}")
            if d.get("kb_gaps"):
                print(f"  KB gaps ({len(d['kb_gaps'])}): {', '.join(d['kb_gaps'])}")
        conn.close()
        return

    if not args.run:
        print("give --run (execute the harness) or `eval report` (run history)")
        conn.close()
        return
    cfg = llm_client.load_config()
    rules = load_rules()

    def chat_fn(messages):
        return llm_client.chat(messages, cfg)

    def advise_chat_fn(messages):
        # advice JSON is structurally longer than triage JSON - it gets its
        # own token budget (same wiring as cmd_recommend; the phase-3
        # truncation fix must not be lost on this path)
        return llm_client.chat(messages, cfg,
                               max_tokens=cfg.get("advise_max_tokens"))

    try:
        golden = eval_engine.load_golden(args.golden)
    except eval_engine.GoldenError as e:
        print(f"golden set error: {e}")
        sys.exit(1)
    result = eval_engine.run_eval(
        conn, chat_fn, prompt_version=args.prompt_version,
        advise_version=args.advise_version, with_advice=args.with_advice,
        limit=args.limit, golden=golden, model=cfg.get("model"), rules=rules,
        write_row=not args.no_write, advise_chat_fn=advise_chat_fn)
    print()
    print(eval_engine.render_report(result))
    conn.close()


def cmd_serve(args):
    conn, path = open_db(args)
    conn.close()
    dashboard.serve(host=args.host, port=args.port,
                    tab_timeout=args.tab_timeout, db_path=path,
                    open_browser=args.open)


def cmd_simulate(args):
    """Headless run of the usage simulator: N ticks of simulated
    dashboard usage (intake / triage / advise / close / reopen)."""
    conn, path = open_db(args)
    cfg = llm_client.load_config()
    actions = None
    if args.actions:
        actions = [a.strip() for a in args.actions.split(",") if a.strip()]
    try:
        engine = sim_engine_mod.SimEngine(
            seed=args.seed, actions=actions,
            chat_fn=lambda messages: llm_client.chat(messages, cfg),
            advise_chat_fn=lambda messages: llm_client.chat(
                messages, cfg, max_tokens=cfg.get("advise_max_tokens")))
    except ValueError as e:
        print(str(e))
        conn.close()
        sys.exit(1)
    seed_label = args.seed if args.seed is not None else "random"
    print(f"simulating helpdesk usage: {args.ticks} tick(s), seed={seed_label}, "
          f"actions={','.join(engine._actions)}")
    for n in range(1, args.ticks + 1):
        ev = engine.tick(conn, cfg=cfg)
        tag = ev.get("action") or "idle"
        line = f"[{n}/{args.ticks}] {ev.get('at', '')} {tag}"
        if ev.get("skipped"):
            line += f" SKIPPED ({ev['skipped']})"
            if ev.get("detail"):
                line += f": {ev['detail']}"
        elif ev.get("detail"):
            line += f" - {ev['detail']}"
        print(line, flush=True)
        if args.interval > 0 and n < args.ticks:
            time.sleep(args.interval)
    s = engine.state(conn)
    totals = s["totals"]
    print()
    if totals:
        print("totals: " + ", ".join(f"{k}={v}" for k, v in sorted(totals.items())))
    else:
        print("totals: no successful actions")
    pool = s.get("pool") or {}
    if pool:
        print(f"intake pool: {pool['used']}/{pool['total']} used")
    print(f"DB now: {db.count_tickets(conn)} ticket(s) at {path}")
    conn.close()


def build_parser():
    p = argparse.ArgumentParser(
        prog="triage.py",
        description="AI-assisted IT ticket triage: ingestion, triage + "
                    "grounded recommendations, dashboard, eval harness",
    )
    p.add_argument("--version", action="version",
                   version=f"ticket-triage {__version__}")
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

    s = sub.add_parser("engine-check", help="probe the configured LLM engine")
    s.set_defaults(fn=cmd_engine_check)

    s = sub.add_parser("run", help="triage one ticket, or a batch of untriaged ones")
    s.add_argument("id", nargs="?", help="ticket id (e.g. T-0042 or 42)")
    s.add_argument("--batch", action="store_true",
                   help="triage untriaged tickets (newest first)")
    s.add_argument("--limit", type=int, default=20, help="batch size (default 20)")
    s.add_argument("--force", action="store_true", help="re-triage even if cached")
    s.set_defaults(fn=cmd_run)

    s = sub.add_parser("queue", help="priority-sorted queue of triaged tickets")
    s.add_argument("--category", help="filter by category")
    s.add_argument("--limit", type=int, default=50)
    s.set_defaults(fn=cmd_queue)

    s = sub.add_parser("kb", help="knowledge base: sync markdown runbooks, list, search")
    kb_sub = s.add_subparsers(dest="kb_cmd", required=True)
    s2 = kb_sub.add_parser("sync", help="upsert kb/*.md into the DB")
    s2.set_defaults(fn=cmd_kb)
    s2 = kb_sub.add_parser("list", help="list KB articles in the DB")
    s2.set_defaults(fn=cmd_kb)
    s2 = kb_sub.add_parser("search", help="keyword-search KB articles")
    s2.add_argument("query", help="free text to match against titles/tags/bodies")
    s2.add_argument("--category", help="category bonus (same taxonomy as triage)")
    s2.add_argument("--limit", type=int, default=5, help="max hits (default 5)")
    s2.set_defaults(fn=cmd_kb)

    s = sub.add_parser("recommend",
                       help="grounded KB recommendations for one triaged ticket, or a batch")
    s.add_argument("id", nargs="?", help="ticket id (e.g. T-0042 or 42)")
    s.add_argument("--batch", action="store_true",
                   help="recommend for triaged tickets lacking advice (priority order)")
    s.add_argument("--limit", type=int, default=10, help="batch size (default 10)")
    s.add_argument("--force", action="store_true", help="re-recommend even if cached")
    s.set_defaults(fn=cmd_recommend)

    s = sub.add_parser("simulate",
                       help="simulate dashboard usage: ingest, triage, advise,"
                            " close, reopen (headless)")
    s.add_argument("--ticks", type=int, default=8,
                   help="simulated user actions to run (default 8)")
    s.add_argument("--interval", type=float, default=2.0,
                   help="seconds between ticks for pacing (default 2; 0 = no pause)")
    s.add_argument("--seed", type=int, default=None,
                   help="RNG seed for reproducible runs (default: random)")
    s.add_argument("--actions", default=None,
                   help="comma-separated action subset: intake,triage,advise,"
                        "close,reopen (default: all)")
    s.set_defaults(fn=cmd_simulate)

    s = sub.add_parser("serve",
                       help="dashboard web UI (stops when the tab closes)")
    s.add_argument("--port", type=int, default=dashboard.DEFAULT_PORT,
                   help=f"port (default {dashboard.DEFAULT_PORT})")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--open", action="store_true",
                   help="open the browser on start; if a server is already "
                        "running on the port, just re-open the browser")
    s.add_argument("--tab-timeout", type=int, default=90,
                   help="backstop: stop after N seconds without a tab heartbeat "
                        "(0 disables; default 90)")
    s.set_defaults(fn=cmd_serve)

    s = sub.add_parser("eval",
                       help="Phase 5: golden-set evaluation harness (PLAN §12)")
    s.add_argument("command", nargs="?", choices=[None, "report"],
                   help="report: show eval run history + latest-run detail")
    s.add_argument("--run", action="store_true",
                   help="execute the pipeline over the golden set and score it")
    s.add_argument("--prompt-version", dest="prompt_version", default=None,
                   help=f"triage prompt version (default {triage_engine.PROMPT_VERSION})")
    s.add_argument("--advise-version", dest="advise_version", default=None,
                   help=f"advice prompt version (default {reco_engine.PROMPT_VERSION})")
    s.add_argument("--with-advice", dest="with_advice", action="store_true",
                   help="also run the advice stage; score KB citation coverage")
    s.add_argument("--limit", type=int, default=None,
                   help="with --run: first N golden cases; with report: N runs to show")
    s.add_argument("--golden", default=None,
                   help="golden set path (default corpus/golden_set.json)")
    s.add_argument("--no-write", dest="no_write", action="store_true",
                   help="score but do not write an eval_runs row (iteration dry-run)")
    s.set_defaults(fn=cmd_eval)
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    args.fn(args)


if __name__ == "__main__":
    main()