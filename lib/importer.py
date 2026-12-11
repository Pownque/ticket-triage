"""CSV/JSON ticket import with configurable column mapping (PLAN.md section 9).

Column maps live in config/column_maps.json; --map picks one (generic, snow,
jira, zendesk). Mapping is case-insensitive and underscore-insensitive; first
candidate column wins. Dedupe is by body_hash, so re-importing the same file
is a no-op. One bad row never kills the batch - it is reported and skipped.
"""
from __future__ import annotations

import csv
import json
import os

from . import db


def load_column_maps(path):
    with open(path, encoding="utf-8") as f:
        maps = json.load(f)
    if not isinstance(maps, dict) or not maps:
        raise ValueError(f"column maps {path}: expected a non-empty JSON object")
    return maps


def _norm(name):
    return " ".join(str(name).lower().replace("_", " ").split())


def resolve_mapping(row_fields, map_def):
    """Map logical fields -> actual column names present in the row.

    Returns {logical_field: original_column_name_or_None}.
    """
    norm_fields = {_norm(f): f for f in row_fields}
    resolved = {}
    for logical, candidates in map_def.items():
        found = None
        for cand in candidates:
            hit = norm_fields.get(_norm(cand))
            if hit is not None:
                found = hit
                break
        resolved[logical] = found
    return resolved


def _read_rows(path):
    ext = os.path.splitext(path)[1].lower()
    if ext == ".csv":
        with open(path, encoding="utf-8-sig", newline="") as f:
            return list(csv.DictReader(f))
    if ext == ".json":
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, list):
            raise ValueError(f"{path}: JSON import expects an array of objects")
        return data
    raise ValueError(f"{path}: unsupported extension '{ext}' (use .csv or .json)")


def import_file(conn, path, maps, map_name="generic", dry_run=False):
    """Import a CSV/JSON export into the DB.

    Returns a report dict: {total, imported, skipped_dup, skipped_missing,
    errors, ids}. With dry_run=True nothing is written.
    """
    if map_name not in maps:
        raise ValueError(f"unknown column map '{map_name}' (have: {', '.join(sorted(maps))})")
    map_def = maps[map_name]
    rows = _read_rows(path)
    report = {"total": len(rows), "imported": 0, "skipped_dup": 0,
              "skipped_missing": 0, "errors": [], "ids": []}
    for i, row in enumerate(rows, start=1):
        try:
            resolved = resolve_mapping(row.keys(), map_def)

            def field(logical):
                col = resolved.get(logical)
                if col is None:
                    return ""
                v = row.get(col)
                if v is None:
                    return ""
                return v.strip() if isinstance(v, str) else str(v).strip()

            subject, body = field("subject"), field("body")
            if not subject or not body:
                report["skipped_missing"] += 1
                report["errors"].append(f"row {i}: missing subject/body after mapping")
                continue
            if db.find_by_hash(conn, db.body_hash(subject, body)):
                report["skipped_dup"] += 1
                continue
            vip_raw = field("requester_vip").lower()
            if not dry_run:
                tid = db.insert_ticket(
                    conn, source=f"import:{os.path.basename(path)}",
                    subject=subject, body=body,
                    requester=field("requester") or None,
                    vip=vip_raw in ("1", "true", "yes", "y"),
                    created_at=field("created_at") or None,
                    raw={"import_row": i, "map": map_name},
                )
                report["ids"].append(tid)
            report["imported"] += 1
        except Exception as e:  # one bad row must not kill the batch
            report["skipped_missing"] += 1
            report["errors"].append(f"row {i}: {e}")
    if not dry_run:
        conn.commit()
    return report