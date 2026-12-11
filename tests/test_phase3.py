"""Phase 3 acceptance tests - KV-free: KB parsing/search, grounded advice
pipeline, flags, caching, degradation, batch ordering, schema migration.

Run: python tests/test_phase3.py

The LLM is never called - a fake chat function is injected, like phase 2.
"""
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from lib import db, kb, recommend as reco  # noqa: E402

VPN_ARTICLE = """---
id: KB-900
title: VPN connection failure
category: network
tags: vpn, timeout, error 800
version: 1
---

## Symptoms
The VPN connection times out or fails with error 800.

## Resolution steps
1. Confirm general internet works with the VPN off.
2. Verify connection settings against IT-provided values.
"""

PRINTER_ARTICLE = """---
id: KB-901
title: Printer offline and stuck jobs
category: hardware
tags: printer, offline, spooler
version: 1
---

## Symptoms
Printer shows offline; jobs stuck in the queue.

## Resolution steps
1. Restart the Print Spooler service.
"""

ADVICE = json.dumps({
    "steps_md": "1. Check VPN settings.\n2. Test the protocol path.",
    "citations": [{"id": "KB-900", "why": "matches the VPN timeout symptom"}],
    "needs_info": ["Which error code appeared?"],
    "flags": ["user-facing"],
    "escalation": "network team if the port test fails",
    "confidence": 0.8,
})


def fake_chat_factory(responses):
    """responses: list of strings or Exception instances (raised in order)."""
    calls = {"n": 0}

    def chat_fn(messages):
        r = responses[min(calls["n"], len(responses) - 1)]
        calls["n"] += 1
        if isinstance(r, Exception):
            raise r
        return r

    chat_fn.calls = calls
    return chat_fn


class KbParseCase(unittest.TestCase):
    def test_parse_valid(self):
        a = kb.parse_article_text(VPN_ARTICLE)
        self.assertEqual(a["id"], "KB-900")
        self.assertEqual(a["category"], "network")
        self.assertEqual(a["tags"], ["vpn", "timeout", "error 800"])
        self.assertEqual(a["version"], 1)
        self.assertIn("## Symptoms", a["body_md"])

    def test_missing_frontmatter(self):
        with self.assertRaises(kb.KBArticleError):
            kb.parse_article_text("# no front matter here\nbody")

    def test_missing_required_field(self):
        bad = "---\nid: KB-X\ntitle: t\n---\nbody"
        with self.assertRaises(kb.KBArticleError):
            kb.parse_article_text(bad)

    def test_bad_version(self):
        bad = ("---\nid: KB-X\ntitle: t\ncategory: network\nversion: one\n"
               "---\nbody")
        with self.assertRaises(kb.KBArticleError):
            kb.parse_article_text(bad)

    def test_duplicate_ids_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            for name in ("a.md", "b.md"):
                with open(os.path.join(d, name), "w", encoding="utf-8") as f:
                    f.write(VPN_ARTICLE)
            with self.assertRaises(kb.KBArticleError):
                kb.load_articles(d)

    def test_tokenize_strips_stopwords(self):
        self.assertEqual(kb.tokenize("The VPN is down for me"),
                         ["vpn", "down"])


class KbSyncSearchCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.kb_dir = os.path.join(self._tmp.name, "kb")
        os.makedirs(self.kb_dir)
        with open(os.path.join(self.kb_dir, "KB-900.md"), "w",
                  encoding="utf-8") as f:
            f.write(VPN_ARTICLE)
        with open(os.path.join(self.kb_dir, "KB-901.md"), "w",
                  encoding="utf-8") as f:
            f.write(PRINTER_ARTICLE)
        self.conn = db.connect(os.path.join(self._tmp.name, "test.db"))
        db.init_db(self.conn)
        self.addCleanup(self.conn.close)

    def test_sync_idempotent(self):
        ids = kb.sync(self.conn, self.kb_dir)
        self.assertEqual(sorted(ids), ["KB-900", "KB-901"])
        kb.sync(self.conn, self.kb_dir)  # second run must not duplicate
        n = self.conn.execute("SELECT COUNT(*) AS c FROM kb_articles").fetchone()["c"]
        self.assertEqual(n, 2)

    def test_sync_updates_version(self):
        kb.sync(self.conn, self.kb_dir)
        bumped = VPN_ARTICLE.replace("version: 1", "version: 2")
        with open(os.path.join(self.kb_dir, "KB-900.md"), "w",
                  encoding="utf-8") as f:
            f.write(bumped)
        kb.sync(self.conn, self.kb_dir)
        row = self.conn.execute("SELECT * FROM kb_articles WHERE id = 'KB-900'").fetchone()
        self.assertEqual(row["version"], 2)

    def test_search_ranking_and_category_bonus(self):
        kb.sync(self.conn, self.kb_dir)
        hits = kb.search(self.conn, "vpn connection timeout error",
                         category="network")
        self.assertEqual(hits[0]["id"], "KB-900")
        # category bonus applied (network == network)
        self.assertGreaterEqual(hits[0]["score"], 5)
        # printer article must not appear for a vpn-only query at min_score
        ids = [h["id"] for h in hits]
        self.assertNotIn("KB-901", ids)

    def test_search_no_terms_no_hits(self):
        kb.sync(self.conn, self.kb_dir)
        self.assertEqual(kb.search(self.conn, "zebra quantum flux"), [])
        self.assertEqual(kb.search(self.conn, ""), [])


class ValidateAdviceCase(unittest.TestCase):
    def test_valid(self):
        a = reco.validate_advice(json.loads(ADVICE), {"KB-900"})
        self.assertEqual(a["citations"][0]["id"], "KB-900")
        self.assertAlmostEqual(a["confidence"], 0.8)
        self.assertEqual(a["needs_info"], ["Which error code appeared?"])
        self.assertEqual(a["dropped_citations"], [])

    def test_ungrounded_citation_dropped(self):
        obj = json.loads(ADVICE)
        obj["citations"].append({"id": "KB-999", "why": "made up"})
        a = reco.validate_advice(obj, {"KB-900"})
        self.assertEqual([c["id"] for c in a["citations"]], ["KB-900"])
        self.assertEqual(a["dropped_citations"], ["KB-999"])

    def test_citation_as_bare_string(self):
        obj = json.loads(ADVICE)
        obj["citations"] = ["KB-900"]
        a = reco.validate_advice(obj, {"KB-900"})
        self.assertEqual(a["citations"][0]["id"], "KB-900")

    def test_empty_steps_rejected(self):
        obj = json.loads(ADVICE)
        obj["steps_md"] = "   "
        with self.assertRaises(ValueError):
            reco.validate_advice(obj, {"KB-900"})

    def test_bad_confidence_rejected(self):
        obj = json.loads(ADVICE)
        obj["confidence"] = 1.5
        with self.assertRaises(ValueError):
            reco.validate_advice(obj, {"KB-900"})

    def test_no_citations_allowed(self):
        obj = json.loads(ADVICE)
        obj["citations"] = []
        a = reco.validate_advice(obj, set())
        self.assertEqual(a["citations"], [])


class FlagsCase(unittest.TestCase):
    class _Row(dict):
        __getitem__ = dict.__getitem__

    def _row(self, vip=False):
        return {"requester_vip": 1 if vip else 0,
                "subject": "s", "body": "b"}

    def test_security_and_vip_and_llm_merge(self):
        tri = {"category": "security"}
        flags = reco.compute_flags(self._row(vip=True), tri,
                                   ["vip", "data-handling"])
        self.assertEqual(flags, ["security", "vip", "data-handling"])

    def test_sensitive_ssn_flag(self):
        row = self._row()
        row["body"] = "my ssn is 123-45-6789 please help"
        flags = reco.compute_flags(row, {"category": "network"}, [])
        self.assertIn("sensitive-data", flags)

    def test_no_false_flag_on_normal_text(self):
        flags = reco.compute_flags(self._row(), {"category": "network"}, [])
        self.assertEqual(flags, [])


class AdvisePipelineCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.kb_dir = os.path.join(self._tmp.name, "kb")
        os.makedirs(self.kb_dir)
        with open(os.path.join(self.kb_dir, "KB-900.md"), "w",
                  encoding="utf-8") as f:
            f.write(VPN_ARTICLE)
        with open(os.path.join(self.kb_dir, "KB-901.md"), "w",
                  encoding="utf-8") as f:
            f.write(PRINTER_ARTICLE)
        self.conn = db.connect(os.path.join(self._tmp.name, "test.db"))
        db.init_db(self.conn)
        self.addCleanup(self.conn.close)
        kb.sync(self.conn, self.kb_dir)
        self.tid = db.insert_ticket(
            self.conn, source="test", subject="VPN down",
            body="Cannot connect to the VPN, it times out every time.",
            requester="T Person", created_at="2026-12-05T09:00:00")
        self.row = self.conn.execute("SELECT * FROM tickets WHERE id = ?",
                                     (self.tid,)).fetchone()

    def _triage(self, category="network", priority="P2", vip_row=None):
        now = "2026-12-05T09:05:00"
        self.conn.execute(
            "INSERT INTO triage_results (ticket_id, category, subcategory,"
            " urgency, impact, priority, sla_target, rationale, confidence,"
            " model, prompt_version, created_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (self.tid, category, "x", 3, 2, priority, "4 hours",
             "test rationale", 0.9, "fake-model", "triage-v1", now))
        self.conn.commit()

    def test_requires_triage_first(self):
        chat = fake_chat_factory([ADVICE])
        with self.assertRaises(ValueError):
            reco.advise_ticket(self.conn, self.row, chat, model="fake-model")
        self.assertEqual(chat.calls["n"], 0)

    def test_full_advise_writes_rows(self):
        self._triage()
        chat = fake_chat_factory([ADVICE])
        adv, cached = reco.advise_ticket(self.conn, self.row, chat,
                                         model="fake-model")
        self.assertFalse(cached)
        self.assertIn("Check VPN settings", adv["steps_md"])
        self.assertAlmostEqual(adv["confidence"], 0.8)
        self.assertEqual(json.loads(adv["needs_info"]),
                         ["Which error code appeared?"])
        self.assertEqual(json.loads(adv["flags"]), ["user-facing"])
        reco_rows = self.conn.execute(
            "SELECT * FROM recommendations WHERE ticket_id = ? ORDER BY rank",
            (self.tid,)).fetchall()
        self.assertEqual(len(reco_rows), 1)
        self.assertEqual(reco_rows[0]["kb_article_id"], "KB-900")
        self.assertEqual(reco_rows[0]["rank"], 1)
        self.assertIn("matches the VPN timeout", reco_rows[0]["snippet"])

    def test_cache_hit_skips_llm(self):
        self._triage()
        chat = fake_chat_factory([ADVICE])
        reco.advise_ticket(self.conn, self.row, chat, model="fake-model")
        adv2, cached2 = reco.advise_ticket(self.conn, self.row, chat,
                                           model="fake-model")
        self.assertTrue(cached2)
        self.assertEqual(chat.calls["n"], 1)
        n = self.conn.execute("SELECT COUNT(*) AS c FROM advice").fetchone()["c"]
        self.assertEqual(n, 1)

    def test_retry_then_degrade_keeps_deterministic_flags(self):
        self._triage(category="security")
        chat = fake_chat_factory(["not json at all"])
        adv, cached = reco.advise_ticket(self.conn, self.row, chat,
                                         model="fake-model")
        self.assertFalse(cached)
        self.assertEqual(chat.calls["n"], 2)  # one retry, then give up
        self.assertTrue(reco.is_degraded(adv))
        self.assertAlmostEqual(adv["confidence"], 0.0)
        self.assertIn("needs human review", adv["steps_md"])
        # deterministic flags survive the degrade path
        self.assertIn("security", json.loads(adv["flags"]))
        n = self.conn.execute(
            "SELECT COUNT(*) AS c FROM recommendations WHERE ticket_id = ?",
            (self.tid,)).fetchone()["c"]
        self.assertEqual(n, 0)

    def test_ungrounded_citation_noted(self):
        self._triage()
        obj = json.loads(ADVICE)
        obj["citations"].append({"id": "KB-999", "why": "invented"})
        chat = fake_chat_factory([json.dumps(obj)])
        adv, _ = reco.advise_ticket(self.conn, self.row, chat,
                                    model="fake-model")
        self.assertIn("dropped ungrounded citation", adv["notes"])
        self.assertIn("KB-999", adv["notes"])
        n = self.conn.execute(
            "SELECT COUNT(*) AS c FROM recommendations WHERE ticket_id = ?",
            (self.tid,)).fetchone()["c"]
        self.assertEqual(n, 1)  # only the grounded one kept

    def test_no_kb_match_still_advises(self):
        # a ticket whose text matches nothing: search returns [], prompt says
        # NONE retrieved, model may cite nothing
        self.tid2 = db.insert_ticket(
            self.conn, source="test", subject="zebra quantum flux",
            body="completely unrelated novel problem xylophone",
            requester="R", created_at="2026-12-05T10:00:00")
        row2 = self.conn.execute("SELECT * FROM tickets WHERE id = ?",
                                 (self.tid2,)).fetchone()
        self.conn.execute(
            "INSERT INTO triage_results (ticket_id, category, subcategory,"
            " urgency, impact, priority, sla_target, rationale, confidence,"
            " model, prompt_version, created_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (self.tid2, "facilities-other", "x", 1, 1, "P4", "3 business days",
             "r", 0.5, "fake-model", "triage-v1", "2026-12-05T10:05:00"))
        self.conn.commit()
        no_cite = json.dumps({"steps_md": "No runbook matches this ticket.",
                              "citations": [], "needs_info": [], "flags": [],
                              "escalation": "", "confidence": 0.3})
        chat = fake_chat_factory([no_cite])
        adv, _ = reco.advise_ticket(self.conn, row2, chat, model="fake-model")
        self.assertFalse(reco.is_degraded(adv))
        self.assertIn("No runbook matches", adv["steps_md"])

    def _add_triaged(self, subject, priority, created):
        tid = db.insert_ticket(self.conn, source="test", subject=subject,
                               body="b", requester="R", created_at=created)
        self.conn.execute(
            "INSERT INTO triage_results (ticket_id, category, subcategory,"
            " urgency, impact, priority, sla_target, rationale, confidence,"
            " model, prompt_version, created_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (tid, "network", "x", 2, 2, priority, "x", "r", 0.9,
             "fake-model", "triage-v1", created))
        self.conn.commit()
        return self.conn.execute("SELECT * FROM tickets WHERE id = ?",
                                 (tid,)).fetchone()

    def test_batch_candidates_priority_order_and_exclusion(self):
        self._add_triaged("low", "P3", "2026-12-01T08:00:00")
        self._add_triaged("top", "P1", "2026-12-02T08:00:00")
        self._add_triaged("mid", "P2", "2026-12-03T08:00:00")
        rows = reco.batch_candidates(self.conn, reco.PROMPT_VERSION,
                                     "fake-model", limit=10)
        ids = [r["id"] for r in rows]
        self.assertEqual(ids[0], self.conn.execute(
            "SELECT id FROM tickets WHERE subject = 'top'").fetchone()["id"])
        # self.tid (VPN) has no triage result yet -> not a candidate
        self.assertNotIn(self.tid, ids)
        # advise the top one, then it must drop out of candidates
        top = self.conn.execute("SELECT * FROM tickets WHERE id = ?",
                                (ids[0],)).fetchone()
        self._triage_for(top["id"])
        chat = fake_chat_factory([ADVICE])
        reco.advise_ticket(self.conn, top, chat, model="fake-model")
        rows2 = reco.batch_candidates(self.conn, reco.PROMPT_VERSION,
                                      "fake-model", limit=10)
        self.assertNotIn(ids[0], [r["id"] for r in rows2])

    def _triage_for(self, ticket_id, category="network", priority="P1"):
        self.conn.execute(
            "INSERT INTO triage_results (ticket_id, category, subcategory,"
            " urgency, impact, priority, sla_target, rationale, confidence,"
            " model, prompt_version, created_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (ticket_id, category, "x", 4, 4, priority, "1 hour", "r", 0.9,
             "fake-model", "triage-v1", "2026-12-04T08:00:00"))
        self.conn.commit()

    def test_summarize(self):
        self._triage()
        chat = fake_chat_factory([ADVICE])
        adv, _ = reco.advise_ticket(self.conn, self.row, chat,
                                    model="fake-model")
        s = reco.summarize_advice([(adv, False, 1)])
        self.assertEqual(s["total"], 1)
        self.assertEqual(s["with_citations"], 1)
        self.assertEqual(s["needs_review"], 0)
        self.assertAlmostEqual(s["avg_confidence"], 0.8)
        self.assertEqual(s["total_flags"], 1)
        self.assertEqual(s["total_needs_info"], 1)


class MigrationCase(unittest.TestCase):
    def test_v1_db_upgrades_to_v2(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "old.db")
            conn = db.connect(path)
            db.init_db(conn)
            conn.execute("UPDATE meta SET value = '1' WHERE key = 'schema_version'")
            conn.commit()
            conn.close()
            conn2 = db.connect(path)
            db.init_db(conn2)
            ver = conn2.execute(
                "SELECT value FROM meta WHERE key = 'schema_version'").fetchone()["value"]
            self.assertEqual(int(ver), db.SCHEMA_VERSION)
            cols = [r["name"] for r in conn2.execute("PRAGMA table_info(advice)")]
            self.assertIn("steps_md", cols)
            conn2.close()

    def test_newer_db_refused(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "future.db")
            conn = db.connect(path)
            db.init_db(conn)
            conn.execute("UPDATE meta SET value = '99' WHERE key = 'schema_version'")
            conn.commit()
            with self.assertRaises(RuntimeError):
                db.init_db(conn)
            conn.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
