"""Usage simulator (alpha-0.0.3, PLAN.md §18).

Simulates a second helpdesk user working the dashboard: ingesting new
tickets from a synthetic intake pool, triaging them through the real
pipeline, advising them, closing (completing) tickets, and reopening
closed ones. Two faces:

- `SimEngine`  - pure tick logic over a connection; every LLM-facing piece
  (probe, chat_fn, advise_chat_fn, rules) is injected so tests never touch
  the network (house style, same as autotriage).
- `SimulatorWorker` - daemon-thread wrapper for the dashboard server, with
  the same lifecycle contract as the auto-triage worker: default OFF,
  settings in the DB `meta` table, single-flight lock, engine-probe skip,
  lives and dies with the tab.

Per-stage token budgets are wired explicitly (the phase-3 truncation
lesson): triage calls get the short cap, advise calls get
`advise_max_tokens`.
"""
from __future__ import annotations

import collections
import datetime
import json
import os
import random
import threading
import time
from collections import deque

from . import db as db_mod
from . import llm as llm_client
from . import recommend as reco_engine
from . import triage as triage_engine

SIM_ENABLED_KEY = "sim_enabled"
SIM_INTERVAL_KEY = "sim_interval_s"
DEFAULTS = {SIM_ENABLED_KEY: "0", SIM_INTERVAL_KEY: "20"}
INTERVAL_MIN_S = 5
INTERVAL_MAX_S = 600
DEFAULT_BATCH = 2          # tickets per triage tick

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INTAKE_PATH = os.path.join(ROOT, "corpus", "sim_intake.json")
RULES_PATH = os.path.join(ROOT, "config", "triage_rules.json")

ACTIONS = ("intake", "triage", "advise", "close", "reopen")
DEFAULT_WEIGHTS = {"intake": 30, "triage": 30, "advise": 15,
                   "close": 20, "reopen": 5}
EVENTS_KEPT = 80           # in-memory activity feed depth
SIM_SOURCE = "sim"         # tickets the simulator ingested are tagged so


def _now():
    return datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


def load_rules(path=None):
    with open(path or RULES_PATH, encoding="utf-8") as f:
        return json.load(f)


def load_intake_pool(path=None):
    """The synthetic intake pool: fresh tickets a 'new user' would submit.

    Each entry: subject, body, requester, vip, category_hint (authoring
    metadata - never stored in the DB, same no-leak rule as the generator).
    """
    with open(path or INTAKE_PATH, encoding="utf-8") as f:
        pool = json.load(f)
    if not isinstance(pool, list) or not pool:
        raise ValueError("sim_intake.json must be a non-empty list")
    for i, e in enumerate(pool):
        if not e.get("subject") or not e.get("body"):
            raise ValueError(f"sim_intake.json entry {i}: needs subject+body")
    return pool


# --- settings (meta table; same contract as autotriage) ---
def get_settings(conn):
    rows = {r["key"]: r["value"] for r in conn.execute(
        "SELECT key, value FROM meta WHERE key IN (?, ?)",
        (SIM_ENABLED_KEY, SIM_INTERVAL_KEY))}
    try:
        interval = int(rows.get(SIM_INTERVAL_KEY, DEFAULTS[SIM_INTERVAL_KEY]))
    except ValueError:
        interval = int(DEFAULTS[SIM_INTERVAL_KEY])
    interval = max(INTERVAL_MIN_S, min(interval, INTERVAL_MAX_S))
    return {"enabled": rows.get(SIM_ENABLED_KEY, DEFAULTS[SIM_ENABLED_KEY]) == "1",
            "interval_s": interval}


def set_settings(conn, *, enabled=None, interval_s=None):
    """Validate + persist; returns the new settings dict.

    Raises ValueError on an out-of-range interval.
    """
    if enabled is not None:
        conn.execute(
            "INSERT INTO meta (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (SIM_ENABLED_KEY, "1" if enabled else "0"))
    if interval_s is not None:
        interval = int(interval_s)
        if not INTERVAL_MIN_S <= interval <= INTERVAL_MAX_S:
            raise ValueError(
                f"interval_s must be {INTERVAL_MIN_S}..{INTERVAL_MAX_S}")
        conn.execute(
            "INSERT INTO meta (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (SIM_INTERVAL_KEY, str(interval)))
    conn.commit()
    return get_settings(conn)


# --- candidate queries (all exclude closed tickets: completed tickets are
# --- out of the work queue; the simulator only reopens them deliberately)
def untriaged_open_rows(conn, prompt_version, model, batch):
    # Same two-tier priority as autotriage.untriaged_rows: no-triage-history
    # tickets first (they move the dashboard's Untriaged count), then
    # stale-row tickets; each tier newest first.
    return conn.execute(
        "SELECT tk.* FROM tickets tk"
        " WHERE tk.status != 'closed' AND NOT EXISTS ("
        "   SELECT 1 FROM triage_results tr WHERE tr.ticket_id = tk.id"
        "    AND tr.prompt_version = ? AND tr.model = ?)"
        " ORDER BY (EXISTS (SELECT 1 FROM triage_results tr0"
        "           WHERE tr0.ticket_id = tk.id)) ASC,"
        "          tk.created_at DESC, tk.id DESC LIMIT ?",
        (prompt_version, model, max(1, int(batch)))).fetchall()


def advise_candidate(conn, prompt_version, model):
    """One open, triaged ticket lacking advice for this (prompt, model)."""
    return conn.execute(
        "SELECT t.* FROM tickets t"
        " JOIN triage_results r ON r.ticket_id = t.id"
        "  AND r.id = (SELECT MAX(id) FROM triage_results r2"
        "              WHERE r2.ticket_id = t.id)"
        " WHERE t.status != 'closed'"
        " AND NOT EXISTS (SELECT 1 FROM advice a WHERE a.ticket_id = t.id"
        "                 AND a.prompt_version = ? AND a.model = ?)"
        " ORDER BY t.created_at DESC LIMIT 1",
        (prompt_version, model)).fetchone()


def close_candidate(conn):
    """The open ticket an agent would close first: fully worked (advised)
    before triaged before untouched; oldest-created within a tier."""
    return conn.execute(
        "SELECT t.* FROM tickets t WHERE t.status != 'closed'"
        " ORDER BY (SELECT COUNT(*) FROM advice a"
        "           WHERE a.ticket_id = t.id) > 0 DESC,"
        "          (SELECT COUNT(*) FROM triage_results r"
        "           WHERE r.ticket_id = t.id) > 0 DESC,"
        "          t.created_at ASC LIMIT 1").fetchone()


def reopen_candidate(conn):
    return conn.execute(
        "SELECT * FROM tickets WHERE status = 'closed'"
        " ORDER BY closed_at DESC, id DESC LIMIT 1").fetchone()


def _has_untriaged_open(conn, prompt_version, model):
    return conn.execute(
        "SELECT 1 FROM tickets tk"
        " WHERE tk.status != 'closed' AND NOT EXISTS ("
        "   SELECT 1 FROM triage_results tr WHERE tr.ticket_id = tk.id"
        "    AND tr.prompt_version = ? AND tr.model = ?) LIMIT 1",
        (prompt_version, model)).fetchone() is not None


def _has_advise_candidate(conn, prompt_version, model):
    return advise_candidate(conn, prompt_version, model) is not None


class SimEngine:
    """Pure simulation logic: one tick = one weighted user action.

    Actions (weights configurable): intake (ingest a pool ticket), triage
    (batch through the real pipeline), advise (grounded recommendations),
    close (complete a worked ticket), reopen (a closed ticket comes back).
    Engine-dependent actions probe first and record a skip when the engine
    is down - intake/close/reopen never need the engine.
    """

    def __init__(self, *, probe=None, chat_fn=None, advise_chat_fn=None,
                 rules=None, seed=None, actions=None, batch=DEFAULT_BATCH,
                 weights=None):
        self._probe = probe
        self._chat_fn = chat_fn
        self._advise_chat_fn = advise_chat_fn
        self._rules = rules
        self.batch = max(1, int(batch))
        if actions is not None:
            unknown = [a for a in actions if a not in ACTIONS]
            if unknown:
                raise ValueError(f"unknown action(s): {unknown}")
            self._actions = tuple(actions) or ACTIONS
        else:
            self._actions = ACTIONS
        self._weights = dict(DEFAULT_WEIGHTS)
        if weights:
            self._weights.update(weights)
        self.rng = random.Random(seed)
        self.events = deque(maxlen=EVENTS_KEPT)
        self.totals = collections.Counter()
        self._pool = None            # lazy-loaded intake pool
        self._pool_used = 0          # entries already ingested (by hash)

    # --- pool ---
    def _get_pool(self):
        if self._pool is None:
            self._pool = load_intake_pool()
        return self._pool

    def pool_stats(self, conn):
        pool = self._get_pool()
        used_hashes = {r["body_hash"] for r in
                       conn.execute("SELECT body_hash FROM tickets")}
        used = sum(1 for p in pool
                   if db_mod.body_hash(p["subject"], p["body"]) in used_hashes)
        self._pool_used = used
        return {"total": len(pool), "used": used}

    # --- action selection ---
    def _available(self, conn, cfg):
        model = cfg.get("model")
        return {
            "intake": any(
                db_mod.body_hash(p["subject"], p["body"]) not in
                {r["body_hash"] for r in conn.execute(
                    "SELECT body_hash FROM tickets")}
                for p in self._get_pool()),
            "triage": _has_untriaged_open(conn, triage_engine.PROMPT_VERSION,
                                          model),
            "advise": _has_advise_candidate(conn, reco_engine.PROMPT_VERSION,
                                            model),
            "close": close_candidate(conn) is not None,
            "reopen": reopen_candidate(conn) is not None,
        }

    def _pick_action(self, available):
        pool = [a for a in self._actions if available.get(a)]
        if not pool:
            return None
        weights = [max(1, self._weights.get(a, 1)) for a in pool]
        r = self.rng.random() * sum(weights)
        acc = 0.0
        for a, w in zip(pool, weights):
            acc += w
            if r <= acc:
                return a
        return pool[-1]

    # --- ticking ---
    def tick(self, conn, *, cfg=None, rules=None):
        """One simulated user action. Never raises: failures come back as a
        recorded skip event. Returns the event dict (also appended to
        self.events and counted in self.totals when it succeeds)."""
        at = _now()
        try:
            if cfg is None:
                cfg = llm_client.load_config()
            available = self._available(conn, cfg)
            action = self._pick_action(available)
            if action is None:
                return self._record({"at": at, "action": None, "ok": False,
                                     "skipped": "nothing to do",
                                     "detail": "pool exhausted, queue clear,"
                                               " or every candidate cached"})
            runner = getattr(self, f"_do_{action}")
            event = runner(conn, cfg, rules, at)
        except Exception as e:  # DB gone/corrupt: record, never kill the loop
            event = {"at": at, "action": None, "ok": False,
                     "skipped": "error", "detail": str(e)[:200]}
        return self._record(event)

    def _record(self, event):
        self.events.append(event)
        if event.get("ok"):
            self.totals[event.get("action") or "?"] += 1
        return event

    def _skip(self, action, at, reason, detail=""):
        return {"at": at, "action": action, "ok": False,
                "skipped": reason, "detail": detail[:200]}

    def _engine_up(self, cfg):
        probe = self._probe or llm_client.probe
        try:
            probe(cfg)
            return None
        except Exception as e:
            return str(e)[:200]

    def _chat(self, cfg):
        if self._chat_fn is not None:
            return self._chat_fn
        return lambda messages: llm_client.chat(messages, cfg)

    def _advise_chat(self, cfg):
        if self._advise_chat_fn is not None:
            return self._advise_chat_fn
        # advise JSON is structurally longer - dedicated token budget
        # (the phase-3 truncation lesson; same wiring as cmd_recommend)
        return lambda messages: llm_client.chat(
            messages, cfg, max_tokens=cfg.get("advise_max_tokens"))

    # --- actions ---
    def _do_intake(self, conn, cfg, rules, at):
        pool = self._get_pool()
        used_hashes = {r["body_hash"] for r in
                       conn.execute("SELECT body_hash FROM tickets")}
        unused = [p for p in pool
                  if db_mod.body_hash(p["subject"], p["body"]) not in used_hashes]
        if not unused:
            return self._skip("intake", at, "intake pool exhausted",
                              f"{len(pool)} entr(ies) all ingested")
        pick = self.rng.choice(unused)
        tid = db_mod.insert_ticket(
            conn, source=SIM_SOURCE, subject=pick["subject"],
            body=pick["body"], requester=pick.get("requester"),
            vip=bool(pick.get("vip")), created_at=at)
        conn.commit()
        return {"at": at, "action": "intake", "ok": True, "ticket_id": tid,
                "detail": f"{tid} '{pick['subject'][:60]}' from "
                          f"{pick.get('requester') or 'anonymous'}"}

    def _do_triage(self, conn, cfg, rules, at):
        down = self._engine_up(cfg)
        if down:
            return self._skip("triage", at, "engine down", down)
        model = cfg.get("model")
        rows = untriaged_open_rows(conn, triage_engine.PROMPT_VERSION,
                                   model, self.batch)
        if not rows:
            return self._skip("triage", at, "nothing untriaged")
        if rules is None:
            rules = self._rules if self._rules is not None else load_rules()
        chat = self._chat(cfg)
        parts, ids, degraded = [], [], 0
        for row in rows:
            res, _cached = triage_engine.triage_ticket(
                conn, row, chat, rules, model=model)
            ids.append(row["id"])
            if res["category"] is None:
                degraded += 1
                parts.append(f"{row['id']} REVIEW")
            else:
                parts.append(f"{row['id']} {res['priority']}"
                             f" ({res['category']})")
        detail = ", ".join(parts) + (f" | {degraded} degraded" if degraded else "")
        return {"at": at, "action": "triage", "ok": True,
                "ticket_ids": ids, "detail": detail}

    def _do_advise(self, conn, cfg, rules, at):
        down = self._engine_up(cfg)
        if down:
            return self._skip("advise", at, "engine down", down)
        model = cfg.get("model")
        row = advise_candidate(conn, reco_engine.PROMPT_VERSION, model)
        if row is None:
            return self._skip("advise", at, "nothing to advise")
        chat = self._advise_chat(cfg)
        try:
            adv, _cached = reco_engine.advise_ticket(
                conn, row, chat, model=model)
        except ValueError as e:
            return self._skip("advise", at, "not triaged", str(e))
        n_cit = conn.execute(
            "SELECT COUNT(*) AS c FROM recommendations WHERE ticket_id = ?",
            (row["id"],)).fetchone()["c"]
        if reco_engine.is_degraded(adv):
            detail = f"{row['id']} degraded - needs human review"
        else:
            detail = f"{row['id']} advised, {n_cit} citation(s)"
        return {"at": at, "action": "advise", "ok": True,
                "ticket_id": row["id"], "detail": detail}

    def _do_close(self, conn, cfg, rules, at):
        row = close_candidate(conn)
        if row is None:
            return self._skip("close", at, "no open tickets")
        n_adv = conn.execute(
            "SELECT COUNT(*) AS c FROM advice WHERE ticket_id = ?",
            (row["id"],)).fetchone()["c"]
        n_tri = conn.execute(
            "SELECT COUNT(*) AS c FROM triage_results WHERE ticket_id = ?",
            (row["id"],)).fetchone()["c"]
        updated = db_mod.set_ticket_status(conn, row["id"], "closed")
        tier = ("triaged + advised" if n_adv and n_tri
                else "triaged" if n_tri else "closed without triage")
        return {"at": at, "action": "close", "ok": True,
                "ticket_id": row["id"],
                "detail": f"{row['id']} completed ({tier})",
                "closed_at": updated["closed_at"] if updated else None}

    def _do_reopen(self, conn, cfg, rules, at):
        row = reopen_candidate(conn)
        if row is None:
            return self._skip("reopen", at, "no closed tickets")
        updated = db_mod.set_ticket_status(conn, row["id"], "open")
        return {"at": at, "action": "reopen", "ok": True,
                "ticket_id": row["id"],
                "detail": f"{row['id']} reopened (was closed "
                          f"{row['closed_at'] or 'earlier'})",
                "closed_at": updated["closed_at"] if updated else None}

    # --- state ---
    def state(self, conn=None):
        out = {
            "actions": list(self._actions),
            "weights": {a: self._weights.get(a, 1) for a in self._actions},
            "totals": dict(self.totals),
            "events": [dict(e) for e in list(self.events)[-40:]],
            "last_event": dict(self.events[-1]) if self.events else None,
        }
        if conn is not None:
            out["pool"] = self.pool_stats(conn)
        return out


class SimulatorWorker:
    """Daemon-thread worker for the dashboard server (same lifecycle
    contract as AutoTriageWorker: default OFF, meta-table settings,
    single-flight, dies with the server process)."""

    def __init__(self, db_path, **engine_kwargs):
        self.db_path = db_path
        self._engine = SimEngine(**engine_kwargs)
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None
        self._last_tick = None

    @property
    def engine(self):
        return self._engine

    # --- lifecycle ---
    def start(self):
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True,
                                        name="simulator")
        self._thread.start()

    def stop(self):
        self._stop.set()

    def _loop(self):
        next_due = time.monotonic()
        while not self._stop.is_set():
            if self._stop.wait(1.0):
                return
            now = time.monotonic()
            if now < next_due:
                continue
            try:
                conn = db_mod.connect(self.db_path)
                settings = get_settings(conn)
                conn.close()
            except Exception:
                next_due = time.monotonic() + 15
                continue
            if not settings["enabled"]:
                # OFF: lazy re-check while idle, no simulation at all.
                next_due = time.monotonic() + 15
                continue
            self.tick()  # records itself in _last_tick
            next_due = time.monotonic() + settings["interval_s"]

    # --- ticking ---
    def tick(self, *, force=False):
        """One tick. force=True ignores the enabled flag (UI 'Run a tick
        now'). Never raises; an 'already running' skip is not recorded."""
        if not self._lock.acquire(blocking=False):
            return {"at": _now(), "skipped": "already running"}
        try:
            try:
                conn = db_mod.connect(self.db_path)
                try:
                    settings = get_settings(conn)
                    if not force and not settings["enabled"]:
                        result = {"at": _now(), "skipped": "disabled"}
                    else:
                        result = self._engine.tick(conn)
                finally:
                    conn.close()
            except Exception as e:  # DB gone/corrupt: record, never crash
                result = {"at": _now(), "skipped": "error",
                          "detail": str(e)[:200]}
            self._last_tick = result
            return result
        finally:
            self._lock.release()

    def state(self, conn=None):
        out = self._engine.state(conn)
        out["last_tick"] = self._last_tick
        out["thread_alive"] = bool(self._thread and self._thread.is_alive())
        return out