"""Phase 4 acceptance tests - KV-free: dashboard data layer (summary SQL,
queue ordering/filters, ticket detail assembly, KB list/search) + serve CLI
wiring. No HTTP server, no LLM - the data functions take a connection.

Run: python tests/test_phase4.py
"""
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from lib import dashboard, db  # noqa: E402

VPN_BODY = "VPN times out with error 800 when I connect from home."
PRINTER_BODY = "Printer on floor 2 shows offline and jobs are stuck."


def build_conn():
    """Temp DB with 3 tickets: 2 triaged (one with advice+reco, one degraded),
    1 untriaged. T-0001 also carries an older stale triage row (P2) to prove
    'newest per ticket' semantics."""
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    conn = db.connect(path)
    db.init_db(conn)
    db.insert_ticket(conn, source="test", subject="VPN timeout from home",
                     body=VPN_BODY, requester="Dana", vip=True,
                     created_at="2026-12-01T09:00:00")
    db.insert_ticket(conn, source="test", subject="Printer offline floor 2",
                     body=PRINTER_BODY, requester="Sam",
                     created_at="2026-12-02T09:00:00")
    db.insert_ticket(conn, source="test", subject="New hire laptop request",
                     body="Starts Monday, needs a laptop.", requester="Riley",
                     created_at="2026-12-03T09:00:00")
    # stale triage row for T-0001 (superseded)
    conn.execute(
        "INSERT INTO triage_results (ticket_id, category, subcategory, urgency,"
        " impact, priority, sla_target, rationale, confidence, model,"
        " prompt_version, created_at)"
        " VALUES ('T-0001','network','old',2,2,'P2','4 hours','stale',0.5,"
        " 'm','triage-v0','2026-12-01T10:00:00')")
    conn.execute(
        "INSERT INTO triage_results (ticket_id, category, subcategory, urgency,"
        " impact, priority, sla_target, rationale, confidence, model,"
        " prompt_version, created_at)"
        " VALUES ('T-0001','network','vpn timeout',3,3,'P1','1 hour','outage-ish',"
        " 0.9,'m','triage-v1','2026-12-01T11:00:00')")
    conn.execute(
        "INSERT INTO triage_results (ticket_id, category, subcategory, urgency,"
        " impact, priority, sla_target, rationale, confidence, model,"
        " prompt_version, created_at)"
        " VALUES ('T-0002','hardware','printer',2,2,'P3','1 business day','single floor',"
        " 0.6,'m','triage-v1','2026-12-02T10:00:00')")
    conn.execute(
        "INSERT INTO kb_articles (id, title, category, tags, body_md, version,"
        " updated_at) VALUES"
        " ('KB-900','VPN connection failure','network','vpn, timeout, error 800',"
        " '## Steps\n1. Check the tunnel.',1,'2026-12-01T00:00:00')")
    conn.execute(
        "INSERT INTO kb_articles (id, title, category, tags, body_md, version,"
        " updated_at) VALUES"
        " ('KB-901','Printer offline','hardware','printer, spooler',"
        " '## Steps\n1. Restart spooler.',1,'2026-12-01T00:00:00')")
    conn.execute(
        "INSERT INTO advice (ticket_id, triage_result_id, steps_md, escalation,"
        " needs_info, flags, confidence, notes, model, prompt_version,"
        " created_at) VALUES"
        " ('T-0001',2,'1. Check the tunnel.','network team',?,?,"
        " 0.8,NULL,'m','advise-v3','2026-12-01T12:00:00')",
        (json.dumps(["Which error code?"]), json.dumps(["security-sensitive"])))
    conn.execute(
        "INSERT INTO advice (ticket_id, triage_result_id, steps_md, escalation,"
        " needs_info, flags, confidence, notes, model, prompt_version,"
        " created_at) VALUES"
        " ('T-0002',3,'needs human review: engine error',NULL,'[]','[]',NULL,"
        " 'boom','m','advise-v3','2026-12-02T11:00:00')")
    conn.execute(
        "INSERT INTO recommendations (ticket_id, kb_article_id, score, rank,"
        " snippet) VALUES ('T-0001','KB-900',25.0,1,'tunnel checks'),"
        " ('T-0001','KB-901',4.0,2,'shared device')")
    conn.commit()
    return conn, path


class SummaryCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.conn, cls.path = build_conn()

    @classmethod
    def tearDownClass(cls):
        cls.conn.close()
        os.unlink(cls.path)

    def test_counts(self):
        s = dashboard.summary(self.conn)
        self.assertEqual(s["tickets"], 3)
        self.assertEqual(s["triaged"], 2)
        self.assertEqual(s["untriaged"], 1)
        self.assertEqual(s["advised"], 2)
        self.assertEqual(s["degraded_advice"], 1)

    def test_degraded_counts_latest_row_per_ticket(self):
        # A recovered ticket (stale degraded row + newer healthy row) must not
        # count as degraded - same latest-per-ticket semantics as queue chips.
        conn, path = build_conn()
        try:
            conn.execute(
                "INSERT INTO advice (ticket_id, triage_result_id, steps_md,"
                " escalation, needs_info, flags, confidence, notes, model,"
                " prompt_version, created_at) VALUES"
                " ('T-0002',3,'1. Restart spooler.','printer team',?,?,"
                " 0.7,NULL,'m','advise-v3','2026-12-02T12:00:00')",
                (json.dumps([]), json.dumps([])))
            conn.commit()
            s = dashboard.summary(conn)
            self.assertEqual(s["degraded_advice"], 0)
            self.assertEqual(s["advised"], 2)
        finally:
            conn.close()
            os.unlink(path)

    def test_by_priority_uses_newest_row_per_ticket(self):
        s = dashboard.summary(self.conn)
        self.assertEqual(s["by_priority"], {"P1": 1, "P3": 1})

    def test_confidence_averages(self):
        s = dashboard.summary(self.conn)
        # newest triage: 0.9 + 0.6 -> 0.75 ; advice: 0.8 + NULL -> 0.8
        self.assertAlmostEqual(s["avg_triage_confidence"], 0.75)
        self.assertAlmostEqual(s["avg_advice_confidence"], 0.8)


class QueueCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.conn, cls.path = build_conn()

    @classmethod
    def tearDownClass(cls):
        cls.conn.close()
        os.unlink(cls.path)

    def test_order_triaged_by_priority_then_untriaged(self):
        rows = dashboard.queue_rows(self.conn)
        self.assertEqual([r["id"] for r in rows], ["T-0001", "T-0002", "T-0003"])

    def test_newest_triage_wins(self):
        rows = dashboard.queue_rows(self.conn)
        self.assertEqual(rows[0]["priority"], "P1")
        self.assertEqual(rows[0]["confidence"], 0.9)

    def test_advice_state_columns(self):
        rows = {r["id"]: r for r in dashboard.queue_rows(self.conn)}
        self.assertTrue(rows["T-0001"]["has_advice"])
        self.assertFalse(rows["T-0001"]["advice_degraded"])
        self.assertEqual(rows["T-0001"]["citations"], 2)
        self.assertTrue(rows["T-0002"]["advice_degraded"])
        self.assertFalse(rows["T-0003"]["has_advice"])
        self.assertTrue(rows["T-0001"]["requester_vip"])

    def test_filters(self):
        self.assertEqual(len(dashboard.queue_rows(self.conn, priority="P3")), 1)
        self.assertEqual(dashboard.queue_rows(self.conn, priority="P3")[0]["id"],
                         "T-0002")
        self.assertEqual(len(dashboard.queue_rows(self.conn, category="network")), 1)
        self.assertEqual(len(dashboard.queue_rows(self.conn, search="800")), 1)
        self.assertEqual(len(dashboard.queue_rows(self.conn, triaged="no")), 1)
        self.assertEqual(dashboard.queue_rows(self.conn, triaged="no")[0]["id"],
                         "T-0003")
        combined = dashboard.queue_rows(self.conn, category="network",
                                        search="nothing-matches-this")
        self.assertEqual(combined, [])

    def test_limit_clamped(self):
        self.assertEqual(len(dashboard.queue_rows(self.conn, limit=1)), 1)
        self.assertEqual(len(dashboard.queue_rows(self.conn, limit=0)), 1)
        self.assertLessEqual(len(dashboard.queue_rows(self.conn, limit=9999)), 3)


class TicketDetailCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.conn, cls.path = build_conn()

    @classmethod
    def tearDownClass(cls):
        cls.conn.close()
        os.unlink(cls.path)

    def test_full_detail(self):
        d = dashboard.ticket_detail(self.conn, "T-0001")
        self.assertEqual(d["ticket"]["id"], "T-0001")
        self.assertEqual(d["triage"]["priority"], "P1")  # newest, not stale P2
        a = d["advice"]
        self.assertFalse(a["degraded"])
        self.assertEqual(a["needs_info"], ["Which error code?"])
        self.assertEqual(a["flags"], ["security-sensitive"])
        self.assertEqual([c["kb_article_id"] for c in d["citations"]],
                         ["KB-900", "KB-901"])
        self.assertEqual(d["citations"][0]["title"], "VPN connection failure")

    def test_degraded_advice_flagged(self):
        d = dashboard.ticket_detail(self.conn, "T-0002")
        self.assertTrue(d["advice"]["degraded"])
        self.assertEqual(d["citations"], [])

    def test_untriaged_ticket(self):
        d = dashboard.ticket_detail(self.conn, "T-0003")
        self.assertIsNone(d["triage"])
        self.assertIsNone(d["advice"])

    def test_numeric_id_normalized(self):
        d = dashboard.ticket_detail(self.conn, "1")
        self.assertEqual(d["ticket"]["id"], "T-0001")

    def test_missing_ticket_returns_none(self):
        self.assertIsNone(dashboard.ticket_detail(self.conn, "T-9999"))

    def test_malformed_advice_json_falls_back_to_empty(self):
        # Own DB: this test mutates T-0003, and method order is alphabetical -
        # test_untriaged_ticket runs after it on the shared fixture.
        conn, path = build_conn()
        try:
            conn.execute(
                "INSERT INTO advice (ticket_id, triage_result_id, steps_md,"
                " needs_info, flags, confidence, model, prompt_version,"
                " created_at) VALUES ('T-0003',NULL,'steps','not json','{bad',"
                " 0.5,'m','advise-v3','2026-12-03T10:00:00')")
            conn.commit()
            d = dashboard.ticket_detail(conn, "T-0003")
            self.assertEqual(d["advice"]["needs_info"], [])
            self.assertEqual(d["advice"]["flags"], [])
        finally:
            conn.close()
            os.unlink(path)


class KbBrowseCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.conn, cls.path = build_conn()

    @classmethod
    def tearDownClass(cls):
        cls.conn.close()
        os.unlink(cls.path)

    def test_list_all(self):
        arts = dashboard.kb_list(self.conn)
        self.assertEqual([a["id"] for a in arts], ["KB-900", "KB-901"])

    def test_list_category_filter(self):
        arts = dashboard.kb_list(self.conn, category="hardware")
        self.assertEqual([a["id"] for a in arts], ["KB-901"])

    def test_search_returns_score_matched_tags(self):
        arts = dashboard.kb_list(self.conn, search="vpn timeout error 800")
        self.assertEqual(arts[0]["id"], "KB-900")
        self.assertGreater(arts[0]["score"], 0)
        self.assertIn("vpn", arts[0]["matched"])
        self.assertEqual(arts[0]["tags"], "vpn, timeout, error 800")

    def test_article_lookup(self):
        a = dashboard.kb_article(self.conn, "KB-900")
        self.assertIn("Check the tunnel", a["body_md"])
        self.assertIsNone(dashboard.kb_article(self.conn, "KB-999"))


class ServeCliCase(unittest.TestCase):
    def test_serve_subcommand_parses(self):
        import triage as cli
        p = cli.build_parser()
        args = p.parse_args(["serve"])
        self.assertEqual(args.fn, cli.cmd_serve)
        self.assertEqual(args.port, dashboard.DEFAULT_PORT)
        self.assertFalse(args.open)
        args = p.parse_args(["serve", "--port", "9111", "--open",
                             "--tab-timeout", "5"])
        self.assertEqual(args.port, 9111)
        self.assertTrue(args.open)
        self.assertEqual(args.tab_timeout, 5)

    def test_index_exists_and_wired(self):
        index = dashboard.INDEX
        self.assertTrue(index.exists(), "web/index.html missing")
        text = index.read_text(encoding="utf-8")
        for marker in ("/api/queue", "/api/ticket/", "/api/kb",
                       "/api/ping", "/api/goodbye", "d4af37"):
            self.assertIn(marker, text, f"index.html missing {marker}")


if __name__ == "__main__":
    unittest.main(verbosity=2)