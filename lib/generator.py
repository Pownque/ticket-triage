"""Synthetic ticket generation from the authored seed corpus.

Deterministic: the same --seed reproduces the same selection and the same
created_at spread (anchored to BASE_DATE). category_hint in the seed file is
authoring metadata ONLY - it is never stored on the ticket, so triage has to
classify blind (PLAN.md section 7).
"""
from __future__ import annotations

import csv
import datetime
import json
import os
import random

from . import db

BASE_DATE = datetime.date(2026, 12, 1)  # fixed anchor -> reproducible spread
SPREAD_DAYS = 13                        # tickets spread over ~2 weeks

REQUIRED_SEED_FIELDS = {"id", "subject", "body", "requester", "category_hint"}


def load_seeds(path):
    with open(path, encoding="utf-8") as f:
        seeds = json.load(f)
    if not isinstance(seeds, list) or not seeds:
        raise ValueError(f"seed corpus {path}: expected a non-empty JSON array")
    for s in seeds:
        missing = REQUIRED_SEED_FIELDS - set(s)
        if missing:
            raise ValueError(f"seed {s.get('id', '?')}: missing fields {sorted(missing)}")
    return seeds


def select_seeds(seeds, count, rng):
    if count is None or count >= len(seeds):
        return list(seeds)
    if count <= 0:
        raise ValueError("count must be positive (or omitted for all seeds)")
    return rng.sample(seeds, count)


def generate(conn, seeds_path, *, count=None, seed=7, export_dir=None):
    """Generate tickets into the DB from the seed corpus.

    Returns (inserted_ids, skipped_seed_ids, seeds_used, export_paths).
    Tickets whose body_hash already exists are skipped, so re-running never
    duplicates the corpus.
    """
    rng = random.Random(seed)
    seeds = select_seeds(load_seeds(seeds_path), count, rng)
    inserted, skipped = [], []
    for s in seeds:
        if db.find_by_hash(conn, db.body_hash(s["subject"], s["body"])):
            skipped.append(s["id"])
            continue
        day = BASE_DATE + datetime.timedelta(days=rng.randint(0, SPREAD_DAYS))
        created = datetime.datetime(
            day.year, day.month, day.day, rng.randint(7, 19), rng.randint(0, 59)
        ).strftime("%Y-%m-%dT%H:%M:%S")
        inserted.append(db.insert_ticket(
            conn, source="synthetic", subject=s["subject"], body=s["body"],
            requester=s.get("requester"), vip=bool(s.get("vip", False)),
            created_at=created, raw={"seed_id": s["id"]},
        ))
    conn.commit()
    exports = export_tickets(conn, inserted, export_dir) if export_dir else None
    return inserted, skipped, len(seeds), exports


def export_tickets(conn, ticket_ids, export_dir):
    """Write the given tickets to export_dir as JSON + CSV (PLAN.md section 9:
    corpus is stored both ways). Returns (json_path, csv_path)."""
    if not ticket_ids:
        return None
    os.makedirs(export_dir, exist_ok=True)
    qmarks = ",".join("?" * len(ticket_ids))
    rows = conn.execute(
        "SELECT id, source, subject, body, requester, requester_vip, created_at,"
        " imported_at, status FROM tickets WHERE id IN (" + qmarks + ") ORDER BY id",
        ticket_ids,
    ).fetchall()
    fields = ["id", "source", "subject", "body", "requester", "requester_vip",
              "created_at", "imported_at", "status"]
    base = os.path.join(export_dir, "generated_tickets")
    with open(base + ".json", "w", encoding="utf-8") as f:
        json.dump([dict(r) for r in rows], f, indent=2, ensure_ascii=False)
    with open(base + ".csv", "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for r in rows:
            w.writerow(dict(r))
    return base + ".json", base + ".csv"