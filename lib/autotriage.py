"""Scheduled auto-triage worker (alpha-0.0.2, PLAN.md §18).

Drains the untriaged queue on an interval while the dashboard server runs:
probe the engine, then triage up to `batch` uncached tickets per tick
through the same pipeline the CLI uses (lib/triage.py - same rules matrix,
same cache, same retry/degrade path).

alpha-0.0.3 addendum: the primary control is the queue's "Triage now"
button (owner's demo request) - each tick records per-ticket events in a
ring buffer plus a `running` flag, both exposed via state() so the button
can show live progress while the batch runs. The schedule stays as an
optional hands-off mode (default OFF).

Design constraints (owner decisions, 2026-12-11):
- Default OFF; enabled + interval persist in the DB `meta` table so the
  settings survive server restarts.
- Lives and dies with the server: the tab-lifecycle model means nothing
  runs in the background once the dashboard tab is closed.
- Single-flight: ticks never overlap (non-blocking lock acquire).
- Engine down -> the tick is skipped and recorded, never retried hot.
- Triage only; the advice stage stays manual (CLI `recommend`).
- Degraded rows ("needs human review") count as cached and are not retried
  here - same semantics as CLI `run --batch` without `--force`.

Everything LLM-facing is injected (probe, chat_fn, rules) so tests never
touch the network - house style.
"""
from __future__ import annotations

import datetime
import json
import os
import threading
import time
from collections import deque

from . import db as db_mod
from . import llm as llm_client
from . import triage as triage_engine

KEY_ENABLED = "autotriage_enabled"
KEY_INTERVAL = "autotriage_interval_s"
DEFAULTS = {KEY_ENABLED: "0", KEY_INTERVAL: "300"}
INTERVAL_MIN_S = 30
INTERVAL_MAX_S = 3600
DEFAULT_BATCH = 3
EVENTS_KEPT = 60   # activity-feed ring per server session (alpha-0.0.3)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RULES_PATH = os.path.join(ROOT, "config", "triage_rules.json")


def _now():
    return datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


def load_rules(path=None):
    with open(path or RULES_PATH, encoding="utf-8") as f:
        return json.load(f)


def get_settings(conn):
    """Persisted worker settings, with defaults and clamping."""
    rows = {r["key"]: r["value"] for r in conn.execute(
        "SELECT key, value FROM meta WHERE key IN (?, ?)",
        (KEY_ENABLED, KEY_INTERVAL))}
    try:
        interval = int(rows.get(KEY_INTERVAL, DEFAULTS[KEY_INTERVAL]))
    except ValueError:
        interval = int(DEFAULTS[KEY_INTERVAL])
    interval = max(INTERVAL_MIN_S, min(interval, INTERVAL_MAX_S))
    return {"enabled": rows.get(KEY_ENABLED, DEFAULTS[KEY_ENABLED]) == "1",
            "interval_s": interval}


def set_settings(conn, *, enabled=None, interval_s=None):
    """Validate + persist; returns the new settings dict.

    Raises ValueError on an out-of-range interval.
    """
    if enabled is not None:
        conn.execute(
            "INSERT INTO meta (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (KEY_ENABLED, "1" if enabled else "0"))
    if interval_s is not None:
        interval = int(interval_s)
        if not INTERVAL_MIN_S <= interval <= INTERVAL_MAX_S:
            raise ValueError(
                f"interval_s must be {INTERVAL_MIN_S}..{INTERVAL_MAX_S}")
        conn.execute(
            "INSERT INTO meta (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (KEY_INTERVAL, str(interval)))
    conn.commit()
    return get_settings(conn)


def untriaged_rows(conn, prompt_version, model, batch):
    """Tickets lacking a triage row for the current prompt_version+model.

    Two tiers, each newest first (alpha-0.0.3 addendum): tickets with NO
    triage history at all come before tickets whose only rows are stale
    (older prompt_version or model). Rationale: the dashboard's Untriaged
    segment counts tickets with no triage rows, so the Triage-now button
    must drain that pool first - every press visibly moves tickets from
    Untriaged to Triaged. Stale-row tickets (the re-triage-after-a-prompt-
    change pool) fill the remaining slots; `triage.py run --batch` still
    re-triages them in plain created_at order. Closed (completed) tickets
    are out of the work queue (alpha-0.0.3).
    """
    return conn.execute(
        "SELECT tk.* FROM tickets tk WHERE tk.status != 'closed'"
        " AND NOT EXISTS ("
        "  SELECT 1 FROM triage_results tr WHERE tr.ticket_id = tk.id"
        "   AND tr.prompt_version = ? AND tr.model = ?)"
        " ORDER BY (EXISTS (SELECT 1 FROM triage_results tr0"
        "            WHERE tr0.ticket_id = tk.id)) ASC,"
        "          tk.created_at DESC, tk.id DESC LIMIT ?",
        (prompt_version, model, max(1, int(batch)))).fetchall()


class AutoTriageWorker:
    """Daemon-thread worker; one instance per server process."""

    def __init__(self, db_path, *, batch=DEFAULT_BATCH, probe=None,
                 chat_fn=None, rules=None):
        self.db_path = db_path
        self.batch = max(1, int(batch))
        self._probe = probe          # cfg -> data; raises on engine down
        self._chat_fn = chat_fn      # messages -> str
        self._rules = rules          # dict; None -> load from config file
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None
        self._last_tick = None
        # alpha-0.0.3 addendum: live-feed support for the Triage-now button
        self._events = deque(maxlen=EVENTS_KEPT)
        self._running = False

    def _record(self, event):
        """One activity-feed event (alpha-0.0.3): {at, ticket_id?, ok,
        detail} or a skip {at, ok: False, skipped, detail}. Ring-capped."""
        event.setdefault("at", _now())
        self._events.append(event)

    # --- lifecycle ---
    def start(self):
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True,
                                        name="autotriage")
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
                # OFF: lazy re-check while idle, no engine calls at all.
                next_due = time.monotonic() + 15
                continue
            self.tick()  # records itself in _last_tick
            next_due = time.monotonic() + settings["interval_s"]

    # --- ticking ---
    def tick(self, *, force=False):
        """One tick. force=True ignores the enabled flag (Settings 'Run now').

        Never raises: failures come back as a recorded skip reason. Every
        completed tick lands in state()["last_tick"]; an "already running"
        skip is not recorded (it would clobber the live tick's record).
        """
        if not self._lock.acquire(blocking=False):
            return {"at": _now(), "skipped": "already running"}
        self._running = True
        try:
            try:
                result = self._tick(force=force)
            except Exception as e:  # DB gone/corrupt: record, never kill the loop
                result = {"at": _now(), "skipped": "error",
                          "detail": str(e)[:200]}
                self._record({"ok": False, "skipped": "error",
                              "detail": result["detail"]})
            self._last_tick = result
            return result
        finally:
            self._running = False
            self._lock.release()

    def _tick(self, *, force):
        conn = db_mod.connect(self.db_path)
        try:
            settings = get_settings(conn)
            if not force and not settings["enabled"]:
                return {"at": _now(), "skipped": "disabled"}
            cfg = llm_client.load_config()
            model = cfg.get("model")
            probe = self._probe or llm_client.probe
            try:
                probe(cfg)
            except Exception as e:
                self._record({"ok": False, "skipped": "engine down",
                              "detail": str(e)[:200]})
                return {"at": _now(), "skipped": "engine down",
                        "detail": str(e)[:200]}
            rules = self._rules if self._rules is not None else load_rules()
            chat = self._chat_fn
            if chat is None:
                chat = lambda messages: llm_client.chat(messages, cfg)  # noqa: E731
            rows = untriaged_rows(conn, triage_engine.PROMPT_VERSION,
                                  model, self.batch)
            triaged = degraded = 0
            ids = []
            for row in rows:
                res, _cached = triage_engine.triage_ticket(
                    conn, row, chat, rules, model=model)
                ids.append(row["id"])
                if res["category"] is None:
                    degraded += 1
                    self._record({"ticket_id": row["id"], "ok": False,
                                  "detail": "degraded - needs human review"})
                else:
                    triaged += 1
                    # res is a sqlite3.Row (no .get) - subscript directly
                    conf = res["confidence"]
                    conf_s = (f" · conf {conf:.2f}"
                              if isinstance(conf, (int, float)) else "")
                    detail = "{} · {}{}".format(
                        res["priority"] or "?", res["category"] or "?", conf_s)
                    self._record({"ticket_id": row["id"], "ok": True,
                                  "detail": detail})
            return {"at": _now(), "engine": "up", "candidates": len(rows),
                    "triaged": triaged, "degraded": degraded,
                    "ticket_ids": ids, "interval_s": settings["interval_s"],
                    "batch": self.batch}
        finally:
            conn.close()

    def state(self):
        return {"batch": self.batch,
                "last_tick": self._last_tick,
                "thread_alive": bool(self._thread and self._thread.is_alive()),
                "running": self._running,
                "events": list(self._events)}