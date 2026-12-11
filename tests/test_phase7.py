"""Alpha-0.0.2 acceptance tests - the scheduled auto-triage worker and the
new dashboard data-layer keys. KV-free per house style: settings persistence
(meta table), untriaged selection semantics (current prompt_version+model),
tick behaviour with injected probe/chat_fn/rules, single-flight lock,
degrade counting, loop no-op while disabled, summary version + queue source.

No HTTP server, no LLM, no network - run: python tests/test_phase7.py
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
from lib import autotriage, dashboard, db  # noqa: E402
from lib import llm as llm_client  # noqa: E402
from lib import triage as triage_engine  # noqa: E402

GOOD = json.dumps({"category": "network", "subcategory": "vpn", "urgency": 2,
                   "impact": 2, "confidence": 0.8, "rationale": "fake proposal"})


def good_chat(messages):
    return GOOD


class CallCounter:
    """chat_fn fake that counts calls (the pipeline retries once on garbage)."""

    def __init__(self, resp=GOOD):
        self.resp = resp
        self.calls = 0

    def __call__(self, messages):
        self.calls += 1
        return self.resp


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
    conn.commit()  # make_db closes its own connection - commit or every
    conn.close()   # fixture rolls back (insert_ticket does not commit)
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


# --- settings persistence (meta table) ---
class SettingsTests(TestBase):
    def test_defaults(self):
        path, _ = self.make(0)
        conn = db.connect(path)
        s = autotriage.get_settings(conn)
        self.assertFalse(s["enabled"])
        self.assertEqual(s["interval_s"], 300)
        conn.close()

    def test_set_and_read_back(self):
        path, _ = self.make(0)
        conn = db.connect(path)
        autotriage.set_settings(conn, enabled=True, interval_s=120)
        s = autotriage.get_settings(conn)
        self.assertTrue(s["enabled"])
        self.assertEqual(s["interval_s"], 120)
        conn.close()

    def test_persist_across_connections(self):
        path, _ = self.make(0)
        conn = db.connect(path)
        autotriage.set_settings(conn, enabled=True)
        conn.close()
        conn2 = db.connect(path)
        self.assertTrue(autotriage.get_settings(conn2)["enabled"])
        conn2.close()

    def test_interval_out_of_range_raises(self):
        path, _ = self.make(0)
        conn = db.connect(path)
        for bad in (10, autotriage.INTERVAL_MAX_S + 1):
            with self.assertRaises(ValueError):
                autotriage.set_settings(conn, interval_s=bad)
        # nothing bad persisted
        self.assertEqual(autotriage.get_settings(conn)["interval_s"], 300)
        conn.close()

    def test_interval_clamped_on_read(self):
        path, _ = self.make(0)
        conn = db.connect(path)
        conn.execute("INSERT INTO meta (key, value) VALUES (?, ?)",
                     (autotriage.KEY_INTERVAL, "5"))
        conn.commit()
        self.assertEqual(autotriage.get_settings(conn)["interval_s"],
                         autotriage.INTERVAL_MIN_S)
        conn.execute("UPDATE meta SET value = '99999' WHERE key = ?",
                     (autotriage.KEY_INTERVAL,))
        conn.commit()
        self.assertEqual(autotriage.get_settings(conn)["interval_s"],
                         autotriage.INTERVAL_MAX_S)
        conn.close()


# --- untriaged selection semantics ---
class UntriagedRowsTests(TestBase):
    def setUp(self):
        super().setUp()
        self.path, self.ids = self.make(3)
        self.conn = db.connect(self.path)
        self.model = llm_client.load_config().get("model")

    def tearDown(self):
        self.conn.close()
        super().tearDown()

    def test_skips_current_version_rows(self):
        insert_triage_row(self.conn, "T-0001",
                          prompt_version=triage_engine.PROMPT_VERSION,
                          model=self.model)
        rows = autotriage.untriaged_rows(
            self.conn, triage_engine.PROMPT_VERSION, self.model, 10)
        ids = [r["id"] for r in rows]
        self.assertNotIn("T-0001", ids)
        self.assertEqual(len(ids), 2)

    def test_stale_version_row_still_untriaged(self):
        # a triage-v0 row must not mask the ticket from the current prompt
        insert_triage_row(self.conn, "T-0001", prompt_version="triage-v0",
                          model=self.model)
        rows = autotriage.untriaged_rows(
            self.conn, triage_engine.PROMPT_VERSION, self.model, 10)
        self.assertEqual(len(rows), 3)

    def test_batch_limit_and_floor(self):
        rows = autotriage.untriaged_rows(
            self.conn, triage_engine.PROMPT_VERSION, self.model, 2)
        self.assertEqual(len(rows), 2)
        rows = autotriage.untriaged_rows(
            self.conn, triage_engine.PROMPT_VERSION, self.model, 0)
        self.assertEqual(len(rows), 1)  # batch floors at 1

    def test_newest_first(self):
        rows = autotriage.untriaged_rows(
            self.conn, triage_engine.PROMPT_VERSION, self.model, 10)
        self.assertEqual([r["id"] for r in rows], ["T-0003", "T-0002", "T-0001"])


# --- worker ticking ---
class WorkerTickTests(TestBase):
    def make_worker(self, path, chat=None, probe=None, batch=3):
        return autotriage.AutoTriageWorker(
            path, batch=batch,
            probe=probe or (lambda cfg: {"data": []}),
            chat_fn=chat or good_chat,
            rules={})  # apply_rules .get() defaults cover an empty dict

    def enable(self, path):
        conn = db.connect(path)
        autotriage.set_settings(conn, enabled=True)
        conn.close()

    def row_count(self, path):
        conn = db.connect(path)
        n = conn.execute("SELECT COUNT(*) AS c FROM triage_results").fetchone()["c"]
        conn.close()
        return n

    def test_tick_triages_all_untriaged(self):
        path, _ = self.make(3)
        self.enable(path)
        w = self.make_worker(path)
        res = w.tick()
        self.assertNotIn("skipped", res)
        self.assertEqual(res["triaged"], 3)
        self.assertEqual(res["degraded"], 0)
        self.assertEqual(sorted(res["ticket_ids"]), ["T-0001", "T-0002", "T-0003"])
        self.assertEqual(self.row_count(path), 3)
        # rows carry the current prompt_version + model (cache contract)
        conn = db.connect(path)
        model = llm_client.load_config().get("model")
        n = conn.execute(
            "SELECT COUNT(*) AS c FROM triage_results"
            " WHERE prompt_version = ? AND model = ?",
            (triage_engine.PROMPT_VERSION, model)).fetchone()["c"]
        conn.close()
        self.assertEqual(n, 3)
        # second tick: nothing left to do
        res2 = w.tick()
        self.assertEqual(res2["candidates"], 0)
        self.assertEqual(res2["triaged"], 0)

    def test_disabled_by_default(self):
        path, _ = self.make(2)
        w = self.make_worker(path)
        res = w.tick()
        self.assertEqual(res.get("skipped"), "disabled")
        self.assertEqual(self.row_count(path), 0)

    def test_force_ignores_disabled(self):
        path, _ = self.make(2)
        w = self.make_worker(path)
        res = w.tick(force=True)
        self.assertEqual(res.get("triaged"), 2)

    def test_batch_cap_across_ticks(self):
        path, _ = self.make(5)
        self.enable(path)
        w = self.make_worker(path, batch=3)
        r1 = w.tick()
        r2 = w.tick()
        self.assertEqual((r1["triaged"], r2["triaged"]), (3, 2))

    def test_engine_down_skips_without_writes(self):
        path, _ = self.make(2)
        self.enable(path)

        def down_probe(cfg):
            raise llm_client.LLMError("connection refused")

        w = self.make_worker(path, probe=down_probe)
        res = w.tick()
        self.assertEqual(res.get("skipped"), "engine down")
        self.assertIn("connection refused", res.get("detail", ""))
        self.assertEqual(self.row_count(path), 0)

    def test_degraded_counted_and_retried_once(self):
        path, _ = self.make(2)
        self.enable(path)
        chat = CallCounter(resp="not json at all")
        w = self.make_worker(path, chat=chat)
        res = w.tick()
        self.assertEqual(res.get("degraded"), 2)
        self.assertEqual(res.get("triaged"), 0)
        self.assertEqual(chat.calls, 4)  # one retry per ticket
        conn = db.connect(path)
        rows = conn.execute(
            "SELECT category, rationale FROM triage_results").fetchall()
        conn.close()
        self.assertEqual(len(rows), 2)
        for r in rows:
            self.assertIsNone(r["category"])
            self.assertTrue(r["rationale"].startswith("needs human review"))

    def test_single_flight_lock(self):
        path, _ = self.make(1)
        self.enable(path)
        w = self.make_worker(path)
        self.assertTrue(w._lock.acquire())
        try:
            res = w.tick()
            self.assertEqual(res.get("skipped"), "already running")
        finally:
            w._lock.release()

    def test_state_reports_last_tick(self):
        path, _ = self.make(1)
        w = self.make_worker(path)
        w.tick(force=True)
        st = w.state()
        self.assertEqual(st["batch"], 3)
        self.assertIsNotNone(st["last_tick"])
        self.assertEqual(st["last_tick"].get("triaged"), 1)
        self.assertFalse(st["thread_alive"])  # start() was never called

    def test_tick_error_recorded_not_raised(self):
        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self._paths.append(path)
        # file exists but has no schema -> get_settings raises inside _tick
        w = self.make_worker(path)
        res = w.tick(force=True)
        self.assertEqual(res.get("skipped"), "error")

    def test_loop_no_op_while_disabled(self):
        path, _ = self.make(1)
        w = self.make_worker(path)
        w.start()
        try:
            time.sleep(1.3)  # one loop decision happens within ~1s
            self.assertIsNone(w._last_tick)
            self.assertEqual(self.row_count(path), 0)
        finally:
            w.stop()
            w._thread.join(timeout=2)
        self.assertFalse(w._thread.is_alive())


# --- new dashboard data-layer keys (alpha-0.0.2) ---
class DataLayerTests(TestBase):
    def setUp(self):
        super().setUp()
        self.path, _ = self.make(1)
        self.conn = db.connect(self.path)

    def tearDown(self):
        self.conn.close()
        super().tearDown()

    def test_summary_includes_version(self):
        s = dashboard.summary(self.conn)
        self.assertEqual(s["version"], __version__)

    def test_queue_rows_include_source(self):
        rows = dashboard.queue_rows(self.conn)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["source"], "test")
        self.assertIn("created_at", rows[0])

    def test_queue_triaged_filter_uses_new_view_params(self):
        insert_triage_row(self.conn, "T-0001",
                          prompt_version=triage_engine.PROMPT_VERSION,
                          model="m")
        self.assertEqual(len(dashboard.queue_rows(self.conn, triaged="yes")), 1)
        self.assertEqual(len(dashboard.queue_rows(self.conn, triaged="no")), 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)