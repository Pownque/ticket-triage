"""Alpha-0.0.3 acceptance tests - completed tickets (schema v3), the status
lifecycle, closed-exclusion across every work queue, and the usage
simulator (SimEngine actions with injected probe/chat_fn/rules, settings
persistence, worker lifecycle). KV-free per house style: no HTTP server,
no LLM, no network - run: python tests/test_phase8.py
"""
import json
import os
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from lib import __version__  # noqa: E402
from lib import autotriage, dashboard, db, recommend, simulator  # noqa: E402
from lib import llm as llm_client  # noqa: E402
from lib import triage as triage_engine  # noqa: E402

GOOD = json.dumps({"category": "network", "subcategory": "vpn", "urgency": 2,
                   "impact": 2, "confidence": 0.8, "rationale": "fake proposal"})
ADVISE_OK = json.dumps({"steps_md": "1. Do the thing.\n2. Verify.",
                        "citations": [], "needs_info": [], "flags": [],
                        "escalation": "escalate to the network team",
                        "confidence": 0.7})


def good_chat(messages):
    return GOOD


def advise_chat(messages):
    return ADVISE_OK


def up_probe(cfg):
    return {"data": []}


def down_probe(cfg):
    raise llm_client.LLMError("connection refused")


def make_db(tickets=3):
    """Temp DB with `tickets` synthetic tickets; returns (path, [ids])."""
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    conn = db.connect(path)
    db.init_db(conn)
    ids = []
    for n in range(tickets):
        ids.append(db.insert_ticket(
            conn, source="test", subject=f"Ticket {n}",
            body=f"Body {n}: VPN times out with error 800.",
            requester=f"User{n}", vip=(n == 0),
            created_at=f"2026-12-0{n + 1}T09:00:00"))
    conn.commit()  # insert_ticket does not commit; fixture closes below
    conn.close()
    return path, ids


def rm_db(path):
    for suffix in ("", "-wal", "-shm"):
        try:
            os.unlink(path + suffix)
        except OSError:
            pass


def insert_triage_row(conn, ticket_id, *, prompt_version, model,
                      category="network", priority="P2"):
    conn.execute(
        "INSERT INTO triage_results (ticket_id, category, subcategory,"
        " urgency, impact, priority, sla_target, rationale, confidence,"
        " model, prompt_version, created_at)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (ticket_id, category, "x", 2, 2, priority, "4 hours", "test row",
         0.5, model, prompt_version, "2026-12-01T10:00:00"))
    conn.commit()


def insert_advice_row(conn, ticket_id, *, model="m", steps="1. Done."):
    conn.execute(
        "INSERT INTO advice (ticket_id, triage_result_id, steps_md,"
        " escalation, needs_info, flags, confidence, notes, model,"
        " prompt_version, created_at)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (ticket_id, None, steps, "", "[]", "[]", 0.5, "", model,
         recommend.PROMPT_VERSION, "2026-12-01T10:00:00"))
    conn.commit()


def make_engine(path, **kw):
    """SimEngine wired for tests: fake cfg model, injected everything."""
    kw.setdefault("probe", up_probe)
    kw.setdefault("chat_fn", good_chat)
    kw.setdefault("advise_chat_fn", advise_chat)
    kw.setdefault("rules", {})
    return simulator.SimEngine(**kw)


class TestBase(unittest.TestCase):
    def setUp(self):
        self._paths = []

    def make(self, tickets=3):
        path, ids = make_db(tickets)
        self._paths.append(path)
        return path, ids

    def tearDown(self):
        for p in self._paths:
            rm_db(p)


# --- schema v2 -> v3 migration ---
class SchemaMigrationTests(TestBase):
    def test_fresh_db_is_v3(self):
        path, _ = self.make(0)
        conn = db.connect(path)
        v = conn.execute("SELECT value FROM meta WHERE key = 'schema_version'"\
                         ).fetchone()["value"]
        cols = {r[1] for r in conn.execute("PRAGMA table_info(tickets)")}
        conn.close()
        self.assertEqual(int(v), db.SCHEMA_VERSION)
        self.assertIn("closed_at", cols)

    def test_v2_db_migrates_additively(self):
        # hand-build a v2-shaped DB: tickets WITHOUT closed_at, version 2
        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self._paths.append(path)
        conn = db.connect(path)
        conn.executescript("""
            CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE tickets (
              id TEXT PRIMARY KEY, source TEXT NOT NULL, subject TEXT NOT NULL,
              body TEXT NOT NULL, body_hash TEXT, requester TEXT,
              requester_vip INTEGER NOT NULL DEFAULT 0, created_at TEXT,
              imported_at TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'new',
              raw_json TEXT);
            INSERT INTO meta (key, value) VALUES ('schema_version', '2');
            INSERT INTO tickets (id, source, subject, body, imported_at)
            VALUES ('T-0001', 'test', 'old ticket', 'old body', 'now');
        """)
        conn.commit()
        db.init_db(conn)  # must add closed_at and bump to 3
        v = conn.execute("SELECT value FROM meta WHERE key = 'schema_version'"\
                         ).fetchone()["value"]
        cols = {r[1] for r in conn.execute("PRAGMA table_info(tickets)")}
        row = conn.execute("SELECT * FROM tickets WHERE id = 'T-0001'"\
                           ).fetchone()
        conn.close()
        self.assertEqual(int(v), 3)
        self.assertIn("closed_at", cols)
        self.assertIsNotNone(row)          # existing row survived
        self.assertIsNone(row["closed_at"])


# --- status lifecycle (db helpers) ---
class StatusLifecycleTests(TestBase):
    def setUp(self):
        super().setUp()
        self.path, self.ids = self.make(3)
        self.conn = db.connect(self.path)

    def tearDown(self):
        self.conn.close()
        super().tearDown()

    def test_close_stamps_closed_at(self):
        t = db.set_ticket_status(self.conn, "T-0001", "closed")
        self.assertEqual(t["status"], "closed")
        self.assertTrue(t["closed_at"])

    def test_reopen_alias_clears(self):
        db.set_ticket_status(self.conn, "T-0001", "closed")
        t = db.set_ticket_status(self.conn, "T-0001", "open")
        self.assertEqual(t["status"], "new")
        self.assertIsNone(t["closed_at"])

    def test_unknown_status_raises(self):
        with self.assertRaises(ValueError):
            db.set_ticket_status(self.conn, "T-0001", "archived")

    def test_missing_ticket_returns_none(self):
        self.assertIsNone(db.set_ticket_status(self.conn, "T-9999", "closed"))

    def test_lookup_bare_number(self):
        row = db.lookup_ticket(self.conn, "1")
        self.assertIsNotNone(row)
        self.assertEqual(row["id"], "T-0001")
        self.assertIsNone(db.lookup_ticket(self.conn, "9999"))


# --- summary partition + queue status filters ---
class CompletedSectionTests(TestBase):
    def setUp(self):
        super().setUp()
        self.path, self.ids = self.make(4)
        self.conn = db.connect(self.path)
        model = "m"
        # T-0001: closed (was triaged + advised)
        insert_triage_row(self.conn, "T-0001",
                          prompt_version=triage_engine.PROMPT_VERSION,
                          model=model, priority="P1")
        insert_advice_row(self.conn, "T-0001", model=model)
        db.set_ticket_status(self.conn, "T-0001", "closed")
        # T-0002: open, triaged
        insert_triage_row(self.conn, "T-0002",
                          prompt_version=triage_engine.PROMPT_VERSION,
                          model=model, priority="P2")
        # T-0003: open, triaged + advised
        insert_triage_row(self.conn, "T-0003",
                          prompt_version=triage_engine.PROMPT_VERSION,
                          model=model, priority="P3")
        insert_advice_row(self.conn, "T-0003", model=model)
        # T-0004: open, untriaged

    def tearDown(self):
        self.conn.close()
        super().tearDown()

    def test_summary_partition(self):
        s = dashboard.summary(self.conn)
        self.assertEqual(s["tickets"], 4)
        self.assertEqual(s["closed"], 1)
        self.assertEqual(s["open"], 3)
        self.assertEqual(s["triaged"], 2)
        self.assertEqual(s["untriaged"], 1)
        # partition identities the UI segments rely on
        self.assertEqual(s["untriaged"] + s["triaged"], s["open"])
        self.assertEqual(s["open"] + s["closed"], s["tickets"])
        # advised stays an all-ticket audit count (closed keeps history)
        self.assertEqual(s["advised"], 2)

    def test_summary_distributions_open_only(self):
        s = dashboard.summary(self.conn)
        # T-0001 (P1) is closed: open workload is P2 + P3 only
        self.assertNotIn("P1", s["by_priority"])
        self.assertEqual(s["by_priority"].get("P2"), 1)
        self.assertEqual(s["by_priority"].get("P3"), 1)

    def test_queue_default_excludes_closed(self):
        rows = dashboard.queue_rows(self.conn)
        ids = [r["id"] for r in rows]
        self.assertNotIn("T-0001", ids)
        self.assertEqual(len(ids), 3)

    def test_queue_closed_segment(self):
        rows = dashboard.queue_rows(self.conn, status="closed")
        self.assertEqual([r["id"] for r in rows], ["T-0001"])
        self.assertEqual(rows[0]["status"], "closed")
        self.assertTrue(rows[0]["closed_at"])

    def test_queue_open_explicit_excludes_closed(self):
        rows = dashboard.queue_rows(self.conn, status="open", triaged="yes")
        ids = [r["id"] for r in rows]
        self.assertEqual(sorted(ids), ["T-0002", "T-0003"])

    def test_closed_excluded_from_worker_queue(self):
        rows = autotriage.untriaged_rows(
            self.conn, triage_engine.PROMPT_VERSION, "m", 10)
        self.assertEqual([r["id"] for r in rows], ["T-0004"])

    def test_closed_excluded_from_advise_batch(self):
        # a different model than the stored advice: T-0003 becomes a
        # candidate again; T-0001 must stay out (closed) regardless
        rows = recommend.batch_candidates(self.conn, recommend.PROMPT_VERSION,
                                          "m2", limit=10)
        ids = [r["id"] for r in rows]
        self.assertNotIn("T-0001", ids)   # closed despite being advised
        self.assertIn("T-0003", ids)

    def test_closed_excluded_from_cli_queue(self):
        rows = triage_engine.queue_rows(self.conn)
        ids = [r["id"] for r in rows]
        self.assertNotIn("T-0001", ids)
        self.assertEqual(sorted(ids), ["T-0002", "T-0003"])

    def test_closed_newest_first(self):
        db.set_ticket_status(self.conn, "T-0002", "closed")
        time.sleep(1.05)  # closed_at has second resolution
        db.set_ticket_status(self.conn, "T-0003", "closed")
        rows = dashboard.queue_rows(self.conn, status="closed")
        self.assertEqual([r["id"] for r in rows], ["T-0003", "T-0002", "T-0001"])


# --- intake pool file integrity ---
class IntakePoolTests(unittest.TestCase):
    def test_pool_file_valid(self):
        pool = simulator.load_intake_pool()
        self.assertGreaterEqual(len(pool), 20)
        for e in pool:
            self.assertTrue(e.get("subject") and e.get("body"))

    def test_pool_hashes_unique(self):
        # intake dedupes by body_hash: duplicate entries would silently skip
        pool = simulator.load_intake_pool()
        hashes = {db.body_hash(e["subject"], e["body"]) for e in pool}
        self.assertEqual(len(hashes), len(pool))


# --- simulator settings (meta table) ---
class SimSettingsTests(TestBase):
    def test_defaults(self):
        path, _ = self.make(0)
        conn = db.connect(path)
        s = simulator.get_settings(conn)
        self.assertFalse(s["enabled"])
        self.assertEqual(s["interval_s"], 20)
        conn.close()

    def test_set_and_persist(self):
        path, _ = self.make(0)
        conn = db.connect(path)
        simulator.set_settings(conn, enabled=True, interval_s=10)
        conn.close()
        conn2 = db.connect(path)
        s = simulator.get_settings(conn2)
        conn2.close()
        self.assertTrue(s["enabled"])
        self.assertEqual(s["interval_s"], 10)

    def test_interval_out_of_range_raises(self):
        path, _ = self.make(0)
        conn = db.connect(path)
        for bad in (simulator.INTERVAL_MIN_S - 1, simulator.INTERVAL_MAX_S + 1):
            with self.assertRaises(ValueError):
                simulator.set_settings(conn, interval_s=bad)
        conn.close()

    def test_interval_clamped_on_read(self):
        path, _ = self.make(0)
        conn = db.connect(path)
        conn.execute("INSERT INTO meta (key, value) VALUES (?, ?)",
                     (simulator.SIM_INTERVAL_KEY, "1"))
        conn.commit()
        self.assertEqual(simulator.get_settings(conn)["interval_s"],
                         simulator.INTERVAL_MIN_S)
        conn.close()


# --- SimEngine actions (all LLM-facing pieces injected) ---
class SimEngineTests(TestBase):
    def setUp(self):
        super().setUp()
        self.path, self.ids = self.make(0)
        self.conn = db.connect(self.path)
        self.cfg = {"model": "fake-model"}

    def tearDown(self):
        self.conn.close()
        super().tearDown()

    def count(self, table):
        return self.conn.execute(f"SELECT COUNT(*) AS c FROM {table}"
                                 ).fetchone()["c"]

    def test_intake_inserts_and_tracks_pool(self):
        eng = make_engine(self.path, actions=["intake"], seed=7)
        eng._pool = [{"subject": "Sim A", "body": "body a",
                      "requester": "RA", "vip": False},
                     {"subject": "Sim B", "body": "body b",
                      "requester": "RB", "vip": True}]
        e1 = eng.tick(self.conn, cfg=self.cfg)
        self.assertTrue(e1["ok"])
        self.assertEqual(e1["action"], "intake")
        self.assertEqual(self.count("tickets"), 1)
        row = self.conn.execute("SELECT * FROM tickets WHERE id = ?",
                                (e1["ticket_id"],)).fetchone()
        self.assertEqual(row["source"], simulator.SIM_SOURCE)
        self.assertEqual(row["status"], "new")
        self.assertIsNone(row["closed_at"])
        e2 = eng.tick(self.conn, cfg=self.cfg)
        self.assertTrue(e2["ok"])
        e3 = eng.tick(self.conn, cfg=self.cfg)   # pool exhausted
        self.assertFalse(e3["ok"])
        # availability gate: with intake the only action and the pool empty,
        # the tick reports "nothing to do" before _do_intake runs
        self.assertEqual(e3["skipped"], "nothing to do")
        self.assertEqual(self.count("tickets"), 2)
        stats = eng.pool_stats(self.conn)
        self.assertEqual(stats["total"], 2)
        self.assertEqual(stats["used"], 2)

    def test_intake_dedupes_by_hash(self):
        # an identical ticket already in the DB must not be re-ingested
        db.insert_ticket(self.conn, source="test", subject="Sim A",
                         body="body a", requester="RA")
        self.conn.commit()
        eng = make_engine(self.path, actions=["intake"], seed=7)
        eng._pool = [{"subject": "Sim A", "body": "body a",
                      "requester": "RA", "vip": False}]
        e = eng.tick(self.conn, cfg=self.cfg)
        self.assertFalse(e["ok"])
        self.assertEqual(e["skipped"], "nothing to do")
        self.assertEqual(self.count("tickets"), 1)   # the original stays

    def test_triage_action_runs_pipeline(self):
        db.insert_ticket(self.conn, source="test", subject="VPN down",
                         body="Error 800 since morning.", requester="U1")
        self.conn.commit()
        eng = make_engine(self.path, actions=["triage"], seed=1)
        e = eng.tick(self.conn, cfg=self.cfg)
        self.assertTrue(e["ok"])
        self.assertEqual(e["action"], "triage")
        self.assertIn("T-0001", e["ticket_ids"])
        self.assertEqual(self.count("triage_results"), 1)
        row = self.conn.execute("SELECT * FROM triage_results").fetchone()
        self.assertEqual(row["prompt_version"], triage_engine.PROMPT_VERSION)
        self.assertEqual(row["model"], "fake-model")

    def test_triage_skips_when_engine_down(self):
        db.insert_ticket(self.conn, source="test", subject="VPN down",
                         body="Error 800.", requester="U1")
        self.conn.commit()
        eng = make_engine(self.path, actions=["triage"], probe=down_probe,
                          seed=1)
        e = eng.tick(self.conn, cfg=self.cfg)
        self.assertFalse(e["ok"])
        self.assertEqual(e["skipped"], "engine down")
        self.assertIn("connection refused", e["detail"])
        self.assertEqual(self.count("triage_results"), 0)

    def test_triage_ignores_closed_tickets(self):
        db.insert_ticket(self.conn, source="test", subject="VPN down",
                         body="Error 800.", requester="U1")
        self.conn.commit()
        db.set_ticket_status(self.conn, "T-0001", "closed")
        eng = make_engine(self.path, actions=["triage"], seed=1)
        e = eng.tick(self.conn, cfg=self.cfg)
        self.assertFalse(e["ok"])   # closed tickets are out of the work queue
        self.assertEqual(self.count("triage_results"), 0)

    def test_advise_action(self):
        db.insert_ticket(self.conn, source="test", subject="VPN down",
                         body="Error 800.", requester="U1")
        self.conn.commit()
        insert_triage_row(self.conn, "T-0001",
                          prompt_version=triage_engine.PROMPT_VERSION,
                          model="fake-model")
        eng = make_engine(self.path, actions=["advise"], seed=1)
        e = eng.tick(self.conn, cfg=self.cfg)
        self.assertTrue(e["ok"])
        self.assertEqual(e["action"], "advise")
        adv = self.conn.execute("SELECT * FROM advice").fetchone()
        self.assertIsNotNone(adv)
        self.assertFalse(recommend.is_degraded(adv))
        self.assertEqual(adv["model"], "fake-model")

    def test_advise_skips_when_engine_down(self):
        db.insert_ticket(self.conn, source="test", subject="VPN down",
                         body="Error 800.", requester="U1")
        self.conn.commit()
        insert_triage_row(self.conn, "T-0001",
                          prompt_version=triage_engine.PROMPT_VERSION,
                          model="fake-model")
        eng = make_engine(self.path, actions=["advise"], probe=down_probe,
                          seed=1)
        e = eng.tick(self.conn, cfg=self.cfg)
        self.assertFalse(e["ok"])
        self.assertEqual(e["skipped"], "engine down")
        self.assertEqual(self.count("advice"), 0)

    def test_close_tier_order(self):
        # T-0001 untouched, T-0002 triaged, T-0003 triaged + advised
        for n in range(3):
            db.insert_ticket(self.conn, source="test", subject=f"Ticket {n}",
                             body=f"Body {n}.", requester=f"U{n}")
        self.conn.commit()
        insert_triage_row(self.conn, "T-0002",
                          prompt_version=triage_engine.PROMPT_VERSION,
                          model="m")
        insert_triage_row(self.conn, "T-0003",
                          prompt_version=triage_engine.PROMPT_VERSION,
                          model="m")
        insert_advice_row(self.conn, "T-0003", model="m")
        eng = make_engine(self.path, actions=["close"], seed=1)
        e1 = eng.tick(self.conn, cfg=self.cfg)
        self.assertEqual(e1["ticket_id"], "T-0003")   # advised first
        self.assertIn("advised", e1["detail"])
        e2 = eng.tick(self.conn, cfg=self.cfg)
        self.assertEqual(e2["ticket_id"], "T-0002")   # then triaged
        e3 = eng.tick(self.conn, cfg=self.cfg)
        self.assertEqual(e3["ticket_id"], "T-0001")   # then untouched
        e4 = eng.tick(self.conn, cfg=self.cfg)
        self.assertFalse(e4["ok"])
        # every candidate gone -> the availability gate reports "nothing
        # to do" before any action runs
        self.assertEqual(e4["skipped"], "nothing to do")

    def test_reopen_action(self):
        db.insert_ticket(self.conn, source="test", subject="VPN down",
                         body="Error 800.", requester="U1")
        self.conn.commit()
        db.set_ticket_status(self.conn, "T-0001", "closed")
        eng = make_engine(self.path, actions=["reopen"], seed=1)
        e = eng.tick(self.conn, cfg=self.cfg)
        self.assertTrue(e["ok"])
        self.assertEqual(e["action"], "reopen")
        row = self.conn.execute("SELECT * FROM tickets WHERE id = 'T-0001'"
                                ).fetchone()
        self.assertEqual(row["status"], "new")
        self.assertIsNone(row["closed_at"])

    def test_nothing_to_do(self):
        eng = make_engine(self.path, actions=["triage"], seed=1)
        e = eng.tick(self.conn, cfg=self.cfg)
        self.assertFalse(e["ok"])
        self.assertEqual(e["skipped"], "nothing to do")

    def test_unknown_action_raises(self):
        with self.assertRaises(ValueError):
            simulator.SimEngine(actions=["teleport"])

    def test_pick_action_respects_availability(self):
        eng = make_engine(self.path, seed=1)
        for _ in range(20):
            self.assertEqual(eng._pick_action({"intake": True, "triage": False}),
                             "intake")
        self.assertIsNone(eng._pick_action({"intake": False}))

    def test_state_shape_and_totals(self):
        eng = make_engine(self.path, actions=["intake"], seed=7)
        eng._pool = [{"subject": "Sim A", "body": "body a",
                      "requester": "RA", "vip": False}]
        eng.tick(self.conn, cfg=self.cfg)
        st = eng.state()
        for key in ("actions", "weights", "totals", "events", "last_event"):
            self.assertIn(key, st)
        self.assertNotIn("pool", st)          # pool needs a conn
        self.assertEqual(st["totals"].get("intake"), 1)
        self.assertEqual(st["last_event"]["action"], "intake")
        st2 = eng.state(self.conn)
        self.assertIn("pool", st2)

    def test_tick_never_raises_on_schemaless_db(self):
        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self._paths.append(path)
        conn = db.connect(path)   # file exists, no schema
        eng = make_engine(self.path, seed=1)
        e = eng.tick(conn, cfg=self.cfg)
        conn.close()
        self.assertFalse(e["ok"])
        self.assertEqual(e["skipped"], "error")


# --- SimulatorWorker (dashboard lifecycle contract) ---
class SimulatorWorkerTests(TestBase):
    def make_worker(self, path, **kw):
        return simulator.SimulatorWorker(path, **kw)

    def test_disabled_by_default(self):
        path, _ = self.make(2)
        w = self.make_worker(path, probe=up_probe, chat_fn=good_chat,
                             rules={}, actions=["intake"])
        res = w.tick()
        self.assertEqual(res.get("skipped"), "disabled")
        conn = db.connect(path)
        n = conn.execute("SELECT COUNT(*) AS c FROM tickets").fetchone()["c"]
        conn.close()
        self.assertEqual(n, 2)

    def test_force_ticks_despite_disabled(self):
        path, _ = self.make(0)
        w = self.make_worker(path, probe=up_probe, chat_fn=good_chat,
                             rules={}, actions=["intake"])
        res = w.tick(force=True)
        self.assertNotIn("skipped", res)
        self.assertEqual(res.get("action"), "intake")

    def test_single_flight_lock(self):
        path, _ = self.make(1)
        w = self.make_worker(path, probe=up_probe, chat_fn=good_chat,
                             rules={}, actions=["intake"])
        self.assertTrue(w._lock.acquire())
        try:
            res = w.tick(force=True)
            self.assertEqual(res.get("skipped"), "already running")
        finally:
            w._lock.release()

    def test_engine_down_skip(self):
        path, _ = self.make(1)
        w = self.make_worker(path, probe=down_probe, chat_fn=good_chat,
                             rules={}, actions=["triage"])
        res = w.tick(force=True)
        ev = w.engine.events[-1]
        self.assertEqual(ev.get("skipped"), "engine down")
        self.assertIsNotNone(res)

    def test_state_keys(self):
        path, _ = self.make(1)
        w = self.make_worker(path, probe=up_probe, chat_fn=good_chat,
                             rules={}, actions=["intake"])
        conn = db.connect(path)
        st = w.state(conn)
        conn.close()
        for key in ("actions", "weights", "totals", "events", "last_event",
                    "last_tick", "thread_alive", "pool"):
            self.assertIn(key, st)
        self.assertFalse(st["thread_alive"])   # start() was never called
        self.assertIsNone(st["last_tick"])

    def test_tick_error_recorded_not_raised(self):
        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self._paths.append(path)   # file exists but has no schema
        w = self.make_worker(path, probe=up_probe, chat_fn=good_chat,
                             rules={}, actions=["intake"])
        res = w.tick(force=True)
        self.assertEqual(res.get("skipped"), "error")

    def test_loop_no_op_while_disabled(self):
        path, _ = self.make(1)
        w = self.make_worker(path, probe=up_probe, chat_fn=good_chat,
                             rules={}, actions=["intake"])
        w.start()
        try:
            time.sleep(1.3)  # one loop decision happens within ~1s
            self.assertIsNone(w._last_tick)
            conn = db.connect(path)
            n = conn.execute("SELECT COUNT(*) AS c FROM tickets").fetchone()["c"]
            conn.close()
            self.assertEqual(n, 1)   # nothing ingested while OFF
        finally:
            w.stop()
            w._thread.join(timeout=2)
        self.assertFalse(w._thread.is_alive())


# --- version (single source of truth for the build label) ---
class VersionTests(unittest.TestCase):
    def test_version(self):
        self.assertEqual(__version__, "alpha-0.0.3")


# --- triage-now pool priority (alpha-0.0.3 addendum) ---
# The Untriaged segment counts tickets with NO triage rows, so the worker
# and the simulator must drain that pool first - otherwise pressing
# "Triage now" re-triages stale-row tickets and the segment counts never
# move (the demo the button exists for).
class PoolPriorityTests(TestBase):
    def setUp(self):
        super().setUp()
        self.path, self.ids = self.make(3)
        self.conn = db.connect(self.path)
        self.model = llm_client.load_config().get("model")
        # T-0001 (oldest) gets a stale-version row -> tier 1 candidate
        insert_triage_row(self.conn, "T-0001", prompt_version="triage-v0",
                          model=self.model)

    def tearDown(self):
        self.conn.close()
        super().tearDown()

    def ids_of(self, rows):
        return [r["id"] for r in rows]

    def test_worker_no_history_tickets_first(self):
        rows = autotriage.untriaged_rows(
            self.conn, triage_engine.PROMPT_VERSION, self.model, 10)
        # tier 0 (no rows at all) newest first, stale-row ticket last
        self.assertEqual(self.ids_of(rows), ["T-0003", "T-0002", "T-0001"])

    def test_worker_batch_cap_prefers_no_history(self):
        rows = autotriage.untriaged_rows(
            self.conn, triage_engine.PROMPT_VERSION, self.model, 2)
        self.assertEqual(self.ids_of(rows), ["T-0003", "T-0002"])

    def test_simulator_same_priority(self):
        rows = simulator.untriaged_open_rows(
            self.conn, triage_engine.PROMPT_VERSION, self.model, 2)
        self.assertEqual(self.ids_of(rows), ["T-0003", "T-0002"])

    def test_closed_still_excluded_in_both_tiers(self):
        db.set_ticket_status(self.conn, "T-0003", "closed")
        rows = autotriage.untriaged_rows(
            self.conn, triage_engine.PROMPT_VERSION, self.model, 10)
        self.assertEqual(self.ids_of(rows), ["T-0002", "T-0001"])


if __name__ == "__main__":
    unittest.main(verbosity=2)