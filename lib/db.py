"""SQLite schema + helpers for ticket-triage.

Schema mirrors PLAN.md section 6. Phase 1 uses: meta, tickets.
Later phases populate: triage_results, kb_articles, recommendations,
eval_cases, eval_runs - all tables are created up front so later phases
only insert.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import re
import sqlite3

SCHEMA_VERSION = 3

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
  key   TEXT PRIMARY KEY,
  value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tickets (
  id            TEXT PRIMARY KEY,
  source        TEXT NOT NULL,
  subject       TEXT NOT NULL,
  body          TEXT NOT NULL,
  body_hash     TEXT,
  requester     TEXT,
  requester_vip INTEGER NOT NULL DEFAULT 0,
  created_at    TEXT,
  imported_at   TEXT NOT NULL,
  status        TEXT NOT NULL DEFAULT 'new',
  closed_at     TEXT,
  raw_json      TEXT
);
CREATE INDEX IF NOT EXISTS idx_tickets_status  ON tickets(status);
CREATE INDEX IF NOT EXISTS idx_tickets_created ON tickets(created_at);
CREATE INDEX IF NOT EXISTS idx_tickets_hash    ON tickets(body_hash);

CREATE TABLE IF NOT EXISTS triage_results (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  ticket_id      TEXT NOT NULL REFERENCES tickets(id),
  category       TEXT,
  subcategory    TEXT,
  urgency        INTEGER,
  impact         INTEGER,
  priority       TEXT,
  sla_target     TEXT,
  rationale      TEXT,
  confidence     REAL,
  needs_info     TEXT,
  flags          TEXT,
  model          TEXT,
  prompt_version TEXT,
  created_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_triage_ticket ON triage_results(ticket_id);

CREATE TABLE IF NOT EXISTS kb_articles (
  id         TEXT PRIMARY KEY,
  title      TEXT NOT NULL,
  category   TEXT,
  tags       TEXT,
  body_md    TEXT NOT NULL,
  version    INTEGER NOT NULL DEFAULT 1,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS recommendations (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  ticket_id     TEXT NOT NULL REFERENCES tickets(id),
  kb_article_id TEXT NOT NULL REFERENCES kb_articles(id),
  score         REAL,
  rank          INTEGER,
  snippet       TEXT
);
CREATE INDEX IF NOT EXISTS idx_reco_ticket ON recommendations(ticket_id);

-- Phase 3: grounded recommendation results (PLAN.md §7-8). One row per
-- (ticket, prompt_version, model) advise run; needs_info/flags stored as
-- JSON arrays. The triage_results.needs_info/flags columns stay reserved.
CREATE TABLE IF NOT EXISTS advice (
  id               INTEGER PRIMARY KEY AUTOINCREMENT,
  ticket_id        TEXT NOT NULL REFERENCES tickets(id),
  triage_result_id INTEGER,
  steps_md         TEXT NOT NULL,
  escalation       TEXT,
  needs_info       TEXT,
  flags            TEXT,
  confidence       REAL,
  notes            TEXT,
  model            TEXT,
  prompt_version   TEXT,
  created_at       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_advice_ticket ON advice(ticket_id);

CREATE TABLE IF NOT EXISTS eval_cases (
  id                INTEGER PRIMARY KEY AUTOINCREMENT,
  ticket_id         TEXT NOT NULL REFERENCES tickets(id),
  expected_category TEXT,
  expected_priority TEXT,
  expected_kb       TEXT,
  notes             TEXT
);

CREATE TABLE IF NOT EXISTS eval_runs (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  prompt_version TEXT,
  model          TEXT,
  run_at         TEXT NOT NULL,
  cat_accuracy   REAL,
  pri_accuracy   REAL,
  kb_hit_rate    REAL,
  avg_confidence REAL,
  notes          TEXT
);
"""


def connect(db_path):
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    # WAL (alpha-0.0.2): writers (CLI batches, auto-triage worker) must not
    # block the dashboard's readers. Persistent per DB file; local disk.
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def init_db(conn):
    """Create/upgrade schema; record schema_version in meta."""
    conn.executescript(SCHEMA)
    row = conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
    if row is None:
        conn.execute("INSERT INTO meta (key, value) VALUES ('schema_version', ?)",
                     (str(SCHEMA_VERSION),))
    else:
        current = int(row["value"])
        if current > SCHEMA_VERSION:
            raise RuntimeError(
                f"DB schema version {row['value']} is newer than this code "
                f"({SCHEMA_VERSION}); upgrade ticket-triage before use")
        if current < SCHEMA_VERSION:
            # Additive-only upgrades: SCHEMA is all CREATE ... IF NOT EXISTS,
            # so the executescript above already added any new tables.
            # v2 -> v3 (alpha-0.0.3): tickets.closed_at for the completed
            # tickets section - ALTER on existing DBs (CREATE IF NOT EXISTS
            # never touches a table that already exists).
            if current < 3:
                cols = {r[1] for r in
                        conn.execute("PRAGMA table_info(tickets)")}
                if "closed_at" not in cols:
                    conn.execute("ALTER TABLE tickets ADD COLUMN closed_at TEXT")
            conn.execute("UPDATE meta SET value = ? WHERE key = 'schema_version'",
                         (str(SCHEMA_VERSION),))
    conn.commit()


def body_hash(subject, body):
    """Normalized SHA-256 of subject+body - used for cross-source dedupe."""
    norm = re.sub(r"\s+", " ", f"{subject}\n{body}".lower()).strip()
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()


def find_by_hash(conn, h):
    row = conn.execute("SELECT id FROM tickets WHERE body_hash = ?", (h,)).fetchone()
    return row["id"] if row else None


def next_ticket_id(conn):
    row = conn.execute(
        "SELECT MAX(CAST(substr(id, 3) AS INTEGER)) AS m FROM tickets WHERE id LIKE 'T-%'"
    ).fetchone()
    return f"T-{(row['m'] or 0) + 1:04d}"


def insert_ticket(conn, *, source, subject, body, requester=None, vip=False,
                  created_at=None, status="new", raw=None):
    """Insert one ticket; returns its new id.

    Does NOT check duplicates - callers must dedupe first via find_by_hash.
    """
    now = datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    tid = next_ticket_id(conn)
    conn.execute(
        "INSERT INTO tickets (id, source, subject, body, body_hash, requester,"
        " requester_vip, created_at, imported_at, status, raw_json)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (tid, source, subject, body, body_hash(subject, body), requester,
         1 if vip else 0, created_at, now, status,
         json.dumps(raw) if raw is not None else None),
    )
    return tid


def count_tickets(conn):
    return conn.execute("SELECT COUNT(*) AS c FROM tickets").fetchone()["c"]


# --- ticket status lifecycle (alpha-0.0.3: completed tickets section) ---
# 'new' is the open state; 'closed' is completed. The API also accepts the
# alias 'open' for the open state so callers can speak in lifecycle terms.
VALID_STATUSES = ("new", "closed")
OPEN_ALIASES = ("new", "open")


def _now_iso():
    return datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


def lookup_ticket(conn, id_arg):
    """Ticket row by id; bare numbers normalize to the T-NNNN form."""
    row = conn.execute("SELECT * FROM tickets WHERE id = ?", (id_arg,)).fetchone()
    if row is None and str(id_arg).isdigit():
        row = conn.execute("SELECT * FROM tickets WHERE id = ?",
                           (f"T-{int(id_arg):04d}",)).fetchone()
    return row


def set_ticket_status(conn, id_arg, status):
    """Close or reopen a ticket. Returns the updated ticket dict, or None
    when the ticket does not exist. Raises ValueError on an unknown status.

    Closing stamps closed_at; reopening clears it (status back to 'new').
    """
    if status == "closed":
        new_status, closed_at = "closed", _now_iso()
    elif status in OPEN_ALIASES:
        new_status, closed_at = "new", None
    else:
        raise ValueError(
            f"status must be 'closed' or one of {OPEN_ALIASES}, got {status!r}")
    row = lookup_ticket(conn, id_arg)
    if row is None:
        return None
    conn.execute("UPDATE tickets SET status = ?, closed_at = ? WHERE id = ?",
                 (new_status, closed_at, row["id"]))
    conn.commit()
    return dict(lookup_ticket(conn, row["id"]))