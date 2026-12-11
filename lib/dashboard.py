"""Phase 4: read-only web dashboard over the ticket DB.

Two halves:
- Data layer: pure functions over a sqlite3 connection (summary, queue_rows,
  ticket_detail, kb_list, kb_article) - testable without HTTP.
- Server: stdlib http.server adapted from the house skeleton - pre-bind port
  probe, --open, tab lifecycle (/api/ping heartbeat + /api/goodbye beacon +
  GOODBYE_GRACE + --tab-timeout backstop), pythonw-safe fatal().

Read-only by design: the dashboard never calls the LLM. Everything it shows
was computed by the CLI (run/recommend), so the demo surface works with the
engine down - results come from the cache tables.
"""
from __future__ import annotations

import json
import os
import socket
import sqlite3
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, parse_qs, urlparse

from . import __version__
from . import autotriage
from . import db as db_mod
from . import kb as kb_store
from . import eval as eval_engine
from . import simulator
from . import triage as triage_engine

ROOT = Path(__file__).resolve().parent.parent
INDEX = ROOT / "web" / "index.html"
NO_DIALOG_ENV = "TICKET_TRIAGE_NO_DIALOG"
GOODBYE_GRACE = 6.0
DEFAULT_PORT = 8766

# Set by serve() before the server starts; every request opens its own conn.
DB_PATH = str(ROOT / "data" / "tickets.db")


# --------------------------------------------------------------------------
# Data layer
# --------------------------------------------------------------------------

def _latest_triage_join(alias="tr"):
    """JOIN clause giving the newest triage_results row per ticket."""
    return (f"LEFT JOIN triage_results {alias} ON {alias}.id = (SELECT MAX(id) "
            f"FROM triage_results WHERE ticket_id = tk.id)")


def summary(conn):
    """Aggregated counts for the header chips - all in SQL, never hand-summed.

    alpha-0.0.3 semantics: `untriaged`/`triaged`/`closed` partition the
    tickets exactly like the queue segments (untriaged + triaged = open,
    and open + closed = total); `by_priority`/`by_category` describe the
    OPEN workload. `advised`/`degraded_advice` stay all-ticket audit
    counts (closed tickets keep their history).
    """
    one = lambda sql, p=(): conn.execute(sql, p).fetchone()  # noqa: E731
    tickets = one("SELECT COUNT(*) AS c FROM tickets")["c"]
    closed = one("SELECT COUNT(*) AS c FROM tickets WHERE status = 'closed'")["c"]
    triaged = one("SELECT COUNT(*) AS c FROM tickets tk"
                  " WHERE tk.status != 'closed' AND EXISTS ("
                  "   SELECT 1 FROM triage_results tr"
                  "   WHERE tr.ticket_id = tk.id)")["c"]
    untriaged = tickets - closed - triaged
    advised = one("SELECT COUNT(DISTINCT ticket_id) AS c FROM advice")["c"]
    # latest advice row per ticket - superseded (recovered) degraded rows
    # stay in the table as audit history but must not count as degraded
    # (matches the queue chips, which also read the newest row per ticket)
    degraded = one("SELECT COUNT(*) AS c FROM advice a "
                   "JOIN (SELECT ticket_id, MAX(id) AS mid FROM advice "
                   "     GROUP BY ticket_id) m ON m.mid = a.id "
                   "WHERE a.steps_md LIKE 'needs human review%'")["c"]
    # open-workload distributions: newest triage row per OPEN ticket
    by_priority = {r["priority"]: r["c"] for r in conn.execute(
        "SELECT tr.priority AS priority, COUNT(*) AS c FROM triage_results tr "
        "JOIN (SELECT ticket_id, MAX(id) AS mid FROM triage_results "
        "      GROUP BY ticket_id) m ON m.mid = tr.id "
        "JOIN tickets tk ON tk.id = tr.ticket_id AND tk.status != 'closed' "
        "GROUP BY tr.priority ORDER BY tr.priority")}
    by_category = {r["category"]: r["c"] for r in conn.execute(
        "SELECT tr.category AS category, COUNT(*) AS c FROM triage_results tr "
        "JOIN (SELECT ticket_id, MAX(id) AS mid FROM triage_results "
        "      GROUP BY ticket_id) m ON m.mid = tr.id "
        "JOIN tickets tk ON tk.id = tr.ticket_id AND tk.status != 'closed' "
        "GROUP BY tr.category ORDER BY c DESC")}
    avg_t = one("SELECT AVG(tr.confidence) AS a FROM triage_results tr "
                "JOIN (SELECT ticket_id, MAX(id) AS mid FROM triage_results "
                "      GROUP BY ticket_id) m ON m.mid = tr.id")["a"]
    avg_a = one("SELECT AVG(ad.confidence) AS a FROM advice ad "
                "JOIN (SELECT ticket_id, MAX(id) AS mid FROM advice "
                "     GROUP BY ticket_id) m ON m.mid = ad.id")["a"]
    return {
        "version": __version__,
        "tickets": tickets,
        "triaged": triaged,
        "untriaged": untriaged,
        "closed": closed,
        "open": tickets - closed,
        "advised": advised,
        "degraded_advice": degraded,
        "by_priority": by_priority,
        "by_category": by_category,
        "avg_triage_confidence": round(avg_t, 3) if avg_t is not None else None,
        "avg_advice_confidence": round(avg_a, 3) if avg_a is not None else None,
    }


def queue_rows(conn, priority=None, category=None, search=None,
               triaged=None, status=None, limit=200):
    """Priority-sorted queue: triaged first (P1..P4), then untriaged by date.

    Each row carries its newest triage + advice state so the UI can render
    status without a second round trip.

    alpha-0.0.3: `status="closed"` lists the completed tickets (newest
    closed_at first); every other view EXCLUDES closed tickets - completed
    tickets leave the work queue and live in their own segment.
    """
    limit = max(1, min(int(limit), 500))
    q = ("SELECT tk.id, tk.subject, tk.requester, tk.requester_vip, "
         "tk.created_at, tk.status, tk.closed_at, tk.source, "
         "tr.category, tr.subcategory, tr.priority, tr.sla_target, "
         "tr.confidence, tr.model, tr.prompt_version, "
         "ad.id IS NOT NULL AS has_advice, "
         "(ad.steps_md LIKE 'needs human review%') AS advice_degraded, "
         "(SELECT COUNT(*) FROM recommendations r WHERE r.ticket_id = tk.id)"
         "    AS citations "
         "FROM tickets tk " + _latest_triage_join() + " "
         "LEFT JOIN advice ad ON ad.id = (SELECT MAX(id) FROM advice "
         "                               WHERE ticket_id = tk.id) "
         "WHERE 1=1")
    p = []
    if status == "closed":
        q += " AND tk.status = 'closed'"
    else:
        q += " AND tk.status != 'closed'"
        if triaged == "yes":
            q += " AND tr.ticket_id IS NOT NULL"
        elif triaged == "no":
            q += " AND tr.ticket_id IS NULL"
    if priority:
        q += " AND tr.priority = ?"
        p.append(priority)
    if category:
        q += " AND tr.category = ?"
        p.append(category)
    if search:
        q += " AND (tk.subject LIKE ? OR tk.body LIKE ? OR tk.requester LIKE ?)"
        p += [f"%{search}%"] * 3
    if status == "closed":
        # Completed segment: most recently closed first (NULL closed_at -
        # hand-closed legacy rows - sort last, then id descending).
        q += (" ORDER BY tk.closed_at DESC, tk.id DESC "
              "LIMIT ?")
    else:
        # Sort key must stay TEXT throughout: SQLite orders integers before
        # text regardless of value, so a numeric 5 for untriaged would
        # leapfrog '1'-'4'.
        q += (" ORDER BY CASE WHEN tr.priority IS NULL THEN '9' "
              "ELSE substr(tr.priority, 2) END, tk.created_at DESC, tk.id DESC "
              "LIMIT ?")
    p.append(limit)
    rows = [dict(r) for r in conn.execute(q, p).fetchall()]
    for r in rows:
        r["advice_degraded"] = bool(r["advice_degraded"])
        r["requester_vip"] = bool(r["requester_vip"])
    return rows


def _normalize_ticket_id(conn, id_arg):
    return db_mod.lookup_ticket(conn, id_arg)


def ticket_detail(conn, id_arg):
    """Full breakdown payload: ticket + newest triage + newest advice + citations.

    Returns None when the ticket does not exist.
    """
    tk = _normalize_ticket_id(conn, id_arg)
    if tk is None:
        return None
    tid = tk["id"]
    tri = conn.execute(
        "SELECT * FROM triage_results WHERE ticket_id = ? ORDER BY id DESC LIMIT 1",
        (tid,)).fetchone()
    adv = conn.execute(
        "SELECT * FROM advice WHERE ticket_id = ? ORDER BY id DESC LIMIT 1",
        (tid,)).fetchone()
    citations = [dict(r) for r in conn.execute(
        "SELECT r.kb_article_id, r.score, r.rank, r.snippet, "
        "       k.title, k.category "
        "FROM recommendations r LEFT JOIN kb_articles k ON k.id = r.kb_article_id "
        "WHERE r.ticket_id = ? ORDER BY r.rank", (tid,)).fetchall()]
    advice = None
    if adv is not None:
        advice = dict(adv)
        for field in ("needs_info", "flags"):
            try:
                advice[field] = json.loads(advice[field] or "[]")
            except (ValueError, TypeError):
                advice[field] = []
        advice["degraded"] = str(adv["steps_md"] or "").startswith(
            "needs human review")
    return {
        "ticket": dict(tk),
        "triage": dict(tri) if tri is not None else None,
        "advice": advice,
        "citations": citations,
    }


def kb_list(conn, search=None, category=None):
    """KB articles for the browser: search hits when a query is given, else all.

    Unified shape: id, title, category, tags, version (+ score/matched when
    searching).
    """
    if search and search.strip():
        hits = kb_store.search(conn, search, category=category, k=50,
                               min_score=0.5)
        tags = {r["id"]: r["tags"] for r in
                conn.execute("SELECT id, tags FROM kb_articles").fetchall()}
        versions = {r["id"]: r["version"] for r in
                    conn.execute("SELECT id, version FROM kb_articles").fetchall()}
        return [{"id": h["id"], "title": h["title"], "category": h["category"],
                 "tags": tags.get(h["id"]), "version": versions.get(h["id"], 1),
                 "score": h["score"], "matched": h["matched"]} for h in hits]
    rows = conn.execute(
        "SELECT id, title, category, tags, version FROM kb_articles "
        "ORDER BY id").fetchall()
    out = [dict(r) for r in rows]
    if category:
        out = [r for r in out if (r["category"] or "") == category]
    return out


def kb_article(conn, kb_id):
    row = conn.execute("SELECT * FROM kb_articles WHERE id = ?",
                       (kb_id,)).fetchone()
    return dict(row) if row is not None else None


# --------------------------------------------------------------------------
# Server (house skeleton, adapted: read-only, no init_db here)
# --------------------------------------------------------------------------

def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    # WAL (alpha-0.0.2): the auto-triage worker's writes must not block UI
    # reads. journal_mode is persistent per DB file; local disk only.
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def fatal(msg):
    """Surface a startup failure even under pythonw (no console)."""
    if os.environ.get(NO_DIALOG_ENV):
        if sys.stderr is not None:
            print(msg, file=sys.stderr)
        sys.exit(1)
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, msg, "Ticket Triage", 0x10)
    except Exception:
        pass
    sys.exit(1)


def port_open(host, port):
    """True if something already accepts connections on host:port.

    Windows SO_REUSEADDR lets a second bind silently succeed on a port another
    process already owns, so the OSError guard alone never fires there.
    """
    try:
        with socket.create_connection((host, port), timeout=0.5):
            return True
    except OSError:
        return False


def tab_watchdog(srv, timeout):
    """Stop when no tab has signalled life for `timeout` seconds."""
    while True:
        time.sleep(1.0)
        deadline = GOODBYE_GRACE if Handler.tab_gone else timeout
        if time.time() - Handler.last_ping > deadline:
            srv.shutdown()
            return


class Handler(BaseHTTPRequestHandler):
    server_ref = None
    worker_ref = None
    sim_ref = None
    last_ping = time.time()
    tab_gone = False

    def log_message(self, fmt, *args):
        pass  # quiet

    # --- plumbing ---
    def _send(self, code, body, ctype="application/json"):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj))

    # --- routes ---
    def do_GET(self):
        try:
            self._route_get()
        except Exception as e:  # DB locked/corrupt/etc: JSON 500, not a dead socket
            try:
                self._send(500, json.dumps({"error": str(e)}))
            except Exception:
                pass

    def _route_get(self):
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)
        if path in ("/", "/index.html"):
            try:
                self._send(200, INDEX.read_text(encoding="utf-8"),
                           "text/html; charset=utf-8")
            except OSError as e:
                self._send(500, json.dumps({"error": str(e)}))
        elif path == "/api/ping":
            Handler.last_ping = time.time()
            Handler.tab_gone = False
            self._json({"ok": True})
        elif path == "/api/summary":
            with get_conn() as conn:
                self._json(summary(conn))
        elif path == "/api/queue":
            with get_conn() as conn:
                self._json(queue_rows(
                    conn,
                    priority=(qs.get("priority") or [None])[0],
                    category=(qs.get("category") or [None])[0],
                    search=(qs.get("search") or [None])[0],
                    triaged=(qs.get("triaged") or [None])[0],
                    status=(qs.get("status") or [None])[0],
                    limit=int((qs.get("limit") or ["200"])[0] or 200)))
        elif path.startswith("/api/ticket/"):
            tid = unquote(path[len("/api/ticket/"):]).strip()
            if not tid or "/" in tid or len(tid) > 32:
                return self._json({"error": "bad ticket id"}, 400)
            with get_conn() as conn:
                detail = ticket_detail(conn, tid)
            if detail is None:
                return self._json({"error": f"ticket {tid} not found"}, 404)
            self._json(detail)
        elif path == "/api/kb":
            with get_conn() as conn:
                self._json(kb_list(
                    conn,
                    search=(qs.get("search") or [None])[0],
                    category=(qs.get("category") or [None])[0]))
        elif path.startswith("/api/kb/"):
            kb_id = unquote(path[len("/api/kb/"):]).strip()
            if not kb_id or "/" in kb_id or len(kb_id) > 64:
                return self._json({"error": "bad article id"}, 400)
            with get_conn() as conn:
                art = kb_article(conn, kb_id)
            if art is None:
                return self._json({"error": f"article {kb_id} not found"}, 404)
            self._json(art)
        elif path == "/api/eval":
            with get_conn() as conn:
                self._json(eval_engine.eval_summary(
                    conn, limit=int((qs.get("limit") or ["10"])[0] or 10)))
        elif path == "/api/autotriage":
            with get_conn() as conn:
                settings = autotriage.get_settings(conn)
            worker = Handler.worker_ref
            state = (worker.state() if worker is not None
                     else {"batch": None, "last_tick": None,
                           "thread_alive": False})
            self._json({"settings": settings, "state": state,
                        "version": __version__})
        elif path == "/api/simulate":
            with get_conn() as conn:
                settings = simulator.get_settings(conn)
                worker = Handler.sim_ref
                state = (worker.state(conn) if worker is not None
                         else {"totals": {}, "events": [],
                               "last_event": None, "last_tick": None,
                               "thread_alive": False,
                               "pool": {"total": 0, "used": 0}})
            self._json({"settings": settings, "state": state,
                        "version": __version__})
        else:
            self._json({"error": "not found"}, 404)

    def do_POST(self):
        try:
            self._route_post()
        except Exception as e:
            try:
                self._send(500, json.dumps({"error": str(e)}))
            except Exception:
                pass

    def _route_post(self):
        path = urlparse(self.path).path
        if path == "/api/goodbye":
            # Beacon from a closing tab: short grace, then stop. A reload
            # re-pings within the grace and cancels this.
            Handler.tab_gone = True
            self._send(200, "", "text/plain")
        elif path == "/api/shutdown":
            self._json({"ok": True, "message": "server shutting down"})
            if self.server_ref is not None:
                threading.Timer(0.3, self.server_ref.shutdown).start()
        elif path == "/api/autotriage":
            length = int(self.headers.get("Content-Length") or 0)
            try:
                body = json.loads(self.rfile.read(length)) if length else {}
            except ValueError:
                return self._json({"error": "bad JSON body"}, 400)
            if not isinstance(body, dict):
                return self._json({"error": "bad JSON body"}, 400)
            with get_conn() as conn:
                try:
                    settings = autotriage.set_settings(
                        conn,
                        enabled=(body["enabled"]
                                 if isinstance(body.get("enabled"), bool)
                                 else None),
                        interval_s=(body["interval_s"]
                                    if body.get("interval_s") is not None
                                    else None))
                except (ValueError, TypeError) as e:
                    return self._json({"error": str(e)}, 400)
            started = False
            if body.get("run_now") and Handler.worker_ref is not None:
                # Async so a slow engine call never hangs the UI button;
                # the worker records the outcome in state().last_tick.
                threading.Timer(0.1, Handler.worker_ref.tick,
                                kwargs={"force": True}).start()
                started = True
            self._json({"ok": True, "settings": settings,
                        "tick_started": started})
        elif path.startswith("/api/ticket/") and path.endswith("/status"):
            # alpha-0.0.3: close / reopen a ticket (completed section)
            tid = unquote(path[len("/api/ticket/"):-len("/status")]).strip()
            if not tid or "/" in tid or len(tid) > 32:
                return self._json({"error": "bad ticket id"}, 400)
            length = int(self.headers.get("Content-Length") or 0)
            try:
                body = json.loads(self.rfile.read(length)) if length else {}
            except ValueError:
                return self._json({"error": "bad JSON body"}, 400)
            if not isinstance(body, dict):
                return self._json({"error": "bad JSON body"}, 400)
            status = body.get("status")
            if status not in db_mod.VALID_STATUSES + db_mod.OPEN_ALIASES:
                return self._json(
                    {"error": "status must be 'closed' or 'open'"}, 400)
            with get_conn() as conn:
                try:
                    ticket = db_mod.set_ticket_status(conn, tid, status)
                except ValueError as e:
                    return self._json({"error": str(e)}, 400)
            if ticket is None:
                return self._json({"error": f"ticket {tid} not found"}, 404)
            self._json({"ok": True,
                        "ticket": {"id": ticket["id"],
                                   "status": ticket["status"],
                                   "closed_at": ticket["closed_at"]}})
        elif path == "/api/simulate":
            length = int(self.headers.get("Content-Length") or 0)
            try:
                body = json.loads(self.rfile.read(length)) if length else {}
            except ValueError:
                return self._json({"error": "bad JSON body"}, 400)
            if not isinstance(body, dict):
                return self._json({"error": "bad JSON body"}, 400)
            with get_conn() as conn:
                try:
                    settings = simulator.set_settings(
                        conn,
                        enabled=(body["enabled"]
                                 if isinstance(body.get("enabled"), bool)
                                 else None),
                        interval_s=(body["interval_s"]
                                    if body.get("interval_s") is not None
                                    else None))
                except (ValueError, TypeError) as e:
                    return self._json({"error": str(e)}, 400)
            started = False
            if body.get("run_now") and Handler.sim_ref is not None:
                # Async like the auto-triage worker: the UI button never
                # hangs on an engine call; poll /api/simulate for the event.
                threading.Timer(0.1, Handler.sim_ref.tick,
                                kwargs={"force": True}).start()
                started = True
            self._json({"ok": True, "settings": settings,
                        "tick_started": started})
        else:
            self._json({"error": "not found"}, 404)


def serve(host="127.0.0.1", port=DEFAULT_PORT, tab_timeout=90,
          db_path=None, open_browser=False):
    global DB_PATH
    if db_path:
        DB_PATH = db_path
    url = f"http://{host}:{port}"
    if port_open(host, port):
        # Something is already serving here (launcher clicked twice, etc.)
        if open_browser:
            webbrowser.open(url)
            return
        fatal(f"Port {port} is already in use.")
    try:
        srv = ThreadingHTTPServer((host, port), Handler)
    except OSError:
        # Backstop for a race between the probe and the bind.
        if open_browser:
            webbrowser.open(url)
            return
        fatal(f"Port {port} is already in use.")
    Handler.server_ref = srv
    Handler.last_ping = time.time()
    Handler.tab_gone = False
    # Auto-triage worker (alpha-0.0.2): runs only while the server lives;
    # default OFF - enable it from Settings (#/settings) or POST /api/autotriage.
    Handler.worker_ref = autotriage.AutoTriageWorker(DB_PATH)
    Handler.worker_ref.start()
    # Usage simulator (alpha-0.0.3): same lifecycle contract - default OFF,
    # enable from the Simulation page (#/sim) or POST /api/simulate.
    Handler.sim_ref = simulator.SimulatorWorker(DB_PATH)
    Handler.sim_ref.start()
    if open_browser:
        webbrowser.open(url)
    if tab_timeout > 0:
        threading.Thread(target=tab_watchdog, args=(srv, tab_timeout),
                         daemon=True).start()
    if sys.stdout is not None:
        print(f"ticket-triage dashboard: {url} "
              f"(stops when the tab closes; backstop {tab_timeout}s)")
        print("No shutdown button: close the tab and the server stops by itself.")
        print("Auto-triage worker: OFF by default - enable in Settings (#/settings).")
        print("Usage simulator: OFF by default - start it on the Simulation page (#/sim).")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if Handler.worker_ref is not None:
            Handler.worker_ref.stop()
        if Handler.sim_ref is not None:
            Handler.sim_ref.stop()
        srv.server_close()
    if sys.stdout is not None:
        print("Stopped.")