"""Phase 5 acceptance tests - KV-free: golden-set validation, scoring,
the eval runner (metrics + eval_runs row + cache behavior), report
rendering, and the dashboard summary feed.

Run: python tests/test_phase5.py

The LLM is never called - fake chat functions are injected, like phases 2/3.
"""
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from lib import db, eval as ev, kb  # noqa: E402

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


def tri_json(category, u, i, conf, rationale="because"):
    return json.dumps({"category": category, "subcategory": "x", "urgency": u,
                       "impact": i, "confidence": conf, "rationale": rationale})


def advice_json(cited_ids, conf=0.8):
    return json.dumps({
        "steps_md": "1. Do the thing.\n2. Verify the fix.",
        "citations": [{"id": kid, "why": "matches the symptom"} for kid in cited_ids],
        "needs_info": ["Which error code appeared?"],
        "flags": ["user-facing"],
        "escalation": "escalate if unresolved",
        "confidence": conf,
    })


def fake_chat_factory(responses):
    """responses: list of strings or Exception instances (raised in order;
    the last entry repeats forever, so a trailing Exception always degrades)."""
    calls = {"n": 0}

    def chat_fn(messages):
        r = responses[min(calls["n"], len(responses) - 1)]
        calls["n"] += 1
        if isinstance(r, Exception):
            raise r
        return r

    chat_fn.calls = calls
    return chat_fn


def insert_tri(conn, tid, category, u, i, priority, conf, rationale="because"):
    cur = conn.execute(
        "INSERT INTO triage_results (ticket_id, category, subcategory, urgency,"
        " impact, priority, sla_target, rationale, confidence, model,"
        " prompt_version, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (tid, category, "x", u, i, priority, "4 hours", rationale, conf,
         "fake-model", "triage-test0", "2026-12-11T00:00:00"))
    conn.commit()
    return conn.execute("SELECT * FROM triage_results WHERE id = ?",
                        (cur.lastrowid,)).fetchone()


class Fixture(unittest.TestCase):
    """Temp DB + temp KB dir (KB-900 network, KB-901 hardware) + real rules."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.conn = db.connect(os.path.join(self._tmp.name, "test.db"))
        db.init_db(self.conn)
        self.addCleanup(self.conn.close)
        self.kb_dir = os.path.join(self._tmp.name, "kb")
        os.makedirs(self.kb_dir)
        for name, art in (("KB-900.md", VPN_ARTICLE), ("KB-901.md", PRINTER_ARTICLE)):
            with open(os.path.join(self.kb_dir, name), "w", encoding="utf-8") as f:
                f.write(art)
        kb.sync(self.conn, self.kb_dir)
        self.rules = ev.load_rules()

    def add_ticket(self, subject, body, vip=False):
        tid = db.insert_ticket(self.conn, source="test", subject=subject,
                               body=body, requester="T Person", vip=vip,
                               created_at="2026-12-05T09:00:00")
        return tid

    def row(self, tid):
        return self.conn.execute("SELECT * FROM tickets WHERE id = ?",
                                 (tid,)).fetchone()


class GoldenFileCase(unittest.TestCase):
    """Validation of the committed golden set + rejection of bad files."""

    BASE_CASE = {"ticket_id": "T-0001", "category": "network", "priority": "P2",
                 "expected_kb": ["KB-001"], "priority_rationale": "test"}

    def write_golden(self, cases, tmpdir):
        path = os.path.join(tmpdir, "golden.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"version": "t", "cases": cases}, f)
        return path

    def test_real_golden_valid(self):
        data = ev.load_golden()  # committed corpus/golden_set.json
        self.assertTrue(30 <= len(data["cases"]) <= 50)
        self.assertIn("version", data)
        for c in data["cases"]:
            self.assertIn(c["category"], ev.triage_engine.TAXONOMY)
            self.assertIn(c["priority"], ev.PRI_ORDER)
            self.assertTrue(c["priority_rationale"].strip())

    def test_missing_file(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ev.GoldenError):
                ev.load_golden(os.path.join(d, "nope.json"))

    def test_out_of_range_count(self):
        with tempfile.TemporaryDirectory() as d:
            path = self.write_golden([self.BASE_CASE, self.BASE_CASE], d)
            with self.assertRaises(ev.GoldenError):
                ev.load_golden(path)

    def test_bad_category(self):
        bad = dict(self.BASE_CASE, category="vibes")
        with tempfile.TemporaryDirectory() as d:
            cases = [bad] + [dict(self.BASE_CASE, ticket_id=f"T-{i:04d}")
                             for i in range(2, 32)]
            with self.assertRaises(ev.GoldenError):
                ev.load_golden(self.write_golden(cases, d))

    def test_bad_priority(self):
        bad = dict(self.BASE_CASE, priority="P9")
        with tempfile.TemporaryDirectory() as d:
            cases = [bad] + [dict(self.BASE_CASE, ticket_id=f"T-{i:04d}")
                             for i in range(2, 32)]
            with self.assertRaises(ev.GoldenError):
                ev.load_golden(self.write_golden(cases, d))

    def test_unknown_kb_id(self):
        bad = dict(self.BASE_CASE, expected_kb=["KB-999"])
        with tempfile.TemporaryDirectory() as d:
            cases = [bad] + [dict(self.BASE_CASE, ticket_id=f"T-{i:04d}")
                             for i in range(2, 32)]
            with self.assertRaises(ev.GoldenError):
                ev.load_golden(self.write_golden(cases, d))

    def test_duplicate_ticket_id(self):
        with tempfile.TemporaryDirectory() as d:
            cases = [dict(self.BASE_CASE)] * 31
            with self.assertRaises(ev.GoldenError):
                ev.load_golden(self.write_golden(cases, d))

    def test_missing_rationale(self):
        bad = dict(self.BASE_CASE, priority_rationale="  ")
        with tempfile.TemporaryDirectory() as d:
            cases = [bad] + [dict(self.BASE_CASE, ticket_id=f"T-{i:04d}")
                             for i in range(2, 32)]
            with self.assertRaises(ev.GoldenError):
                ev.load_golden(self.write_golden(cases, d))


class ScoreCase(Fixture):
    """score_case: exact/within-1 priority, kb hit, citation coverage,
    degraded handling, override detection."""

    def test_exact_match(self):
        tid = self.add_ticket("VPN times out", "vpn timeout error 800")
        tri = insert_tri(self.conn, tid, "network", 3, 2, "P2", 0.9)
        case = {"ticket_id": tid, "category": "network", "priority": "P2",
                "expected_kb": ["KB-900"], "priority_rationale": "x"}
        r = ev.score_case(case, tri, ["KB-900", "KB-901"])
        self.assertTrue(r["cat_ok"] and r["pri_exact"] and r["pri_within1"])
        self.assertTrue(r["kb_hit"])
        self.assertFalse(r["degraded"])

    def test_within1_both_directions(self):
        tid = self.add_ticket("printer offline", "printer offline jobs stuck")
        case = {"ticket_id": tid, "category": "hardware", "priority": "P2",
                "expected_kb": [], "priority_rationale": "x"}
        for got, exact, w1 in (("P1", False, True), ("P3", False, True),
                               ("P4", False, False)):
            tri = insert_tri(self.conn, tid, "hardware", 2, 2, got, 0.5)
            r = ev.score_case(case, tri, [])
            self.assertEqual((r["pri_exact"], r["pri_within1"]), (exact, w1), got)
            self.assertIsNone(r["kb_hit"])  # expected_kb [] -> not eligible

    def test_degraded(self):
        tid = self.add_ticket("x", "y")
        tri = insert_tri(self.conn, tid, None, None, None, None, 0.0,
                         rationale="needs human review: boom")
        case = {"ticket_id": tid, "category": "network", "priority": "P2",
                "expected_kb": ["KB-900"], "priority_rationale": "x"}
        r = ev.score_case(case, tri, [])
        self.assertEqual(r["status"], "degraded")
        self.assertTrue(r["degraded"])
        for key in ("cat_ok", "pri_exact", "pri_within1", "kb_hit", "cit_cov"):
            self.assertIsNone(r[key], key)
        self.assertIsNone(r["confidence"])

    def test_citation_coverage(self):
        tid = self.add_ticket("VPN times out", "vpn timeout error 800")
        tri = insert_tri(self.conn, tid, "network", 3, 2, "P2", 0.9)
        case = {"ticket_id": tid, "category": "network", "priority": "P2",
                "expected_kb": ["KB-900"], "priority_rationale": "x"}
        r = ev.score_case(case, tri, ["KB-900"], cited_ids=["KB-900"])
        self.assertTrue(r["cit_cov"])
        r2 = ev.score_case(case, tri, ["KB-900"], cited_ids=["KB-901"])
        self.assertFalse(r2["cit_cov"])
        r3 = ev.score_case(case, tri, ["KB-900"])  # no advice run
        self.assertIsNone(r3["cit_cov"])

    def test_override_detection(self):
        tid = self.add_ticket("printer offline", "printer offline", vip=True)
        tri = insert_tri(self.conn, tid, "hardware", 2, 2, "P2", 0.5,
                         rationale="because\nRules: VIP requester: P3 -> P2")
        case = {"ticket_id": tid, "category": "hardware", "priority": "P2",
                "expected_kb": [], "priority_rationale": "x"}
        self.assertTrue(ev.score_case(case, tri, [])["override"])


class RunEvalCase(Fixture):
    """End-to-end runner: metrics, eval_runs row, cache, limit, missing."""

    def golden(self, tids):
        a, b, c, d = tids
        return {"version": "test-golden", "cases": [
            {"ticket_id": a, "category": "network", "priority": "P2",
             "expected_kb": ["KB-900"], "priority_rationale": "time-bound block"},
            {"ticket_id": b, "category": "hardware", "priority": "P2",
             "expected_kb": ["KB-901"], "priority_rationale": "vip bump"},
            {"ticket_id": c, "category": "access-credentials", "priority": "P2",
             "expected_kb": [], "priority_rationale": "routine"},
            {"ticket_id": d, "category": "network", "priority": "P2",
             "expected_kb": ["KB-900"], "priority_rationale": "degraded test"},
        ]}

    def test_end_to_end_metrics(self):
        ta = self.add_ticket("VPN times out", "vpn timeout error 800")
        tb = self.add_ticket("Printer offline", "printer offline jobs stuck",
                             vip=True)
        tc = self.add_ticket("Payroll portal", "need help with payroll portal")
        td = self.add_ticket("Outlook stuck", "outlook disconnected never recovers")
        chat = fake_chat_factory([
            tri_json("network", 3, 2, 0.9),          # A -> P2 exact, cat ok
            tri_json("hardware", 2, 2, 0.7),         # B -> P3 + VIP bump -> P2
            tri_json("network", 2, 2, 0.6),          # C -> cat miss, P3 vs P2 (w1)
            RuntimeError("boom"),                    # D -> degraded after 2 tries
        ])
        res = ev.run_eval(self.conn, chat, prompt_version="triage-test1",
                          model="fake-model", rules=self.rules,
                          golden=self.golden((ta, tb, tc, td)),
                          write_row=True, verbose=False)
        s = res["summary"]
        self.assertEqual((s["n_cases"], s["n_scored"], s["n_degraded"]), (4, 3, 1))
        self.assertAlmostEqual(s["cat_accuracy"], 2 / 3, places=3)
        self.assertAlmostEqual(s["pri_accuracy"], 2 / 3, places=3)
        self.assertEqual(s["pri_within1"], 1.0)
        self.assertEqual(s["kb_hit_rate"], 1.0)       # A, B hit; C not eligible
        self.assertEqual(s["kb_eligible"], 2)
        self.assertAlmostEqual(s["avg_confidence"], 0.733, places=2)
        self.assertEqual(s["overrides"], 1)           # B vip bump
        self.assertAlmostEqual(s["calibration_correct"], 0.8, places=2)
        self.assertAlmostEqual(s["calibration_incorrect"], 0.6, places=2)
        self.assertEqual(s["kb_gaps"], [tc])
        kinds = {(e["ticket_id"], e["kind"]) for e in s["notable_errors"]}
        self.assertIn((tc, "category"), kinds)
        self.assertIn((tc, "priority-within1-only"), kinds)
        self.assertIn((td, "degraded"), kinds)

        row = self.conn.execute("SELECT * FROM eval_runs").fetchone()
        self.assertEqual(row["prompt_version"], "triage-test1")
        self.assertEqual(row["model"], "fake-model")
        self.assertAlmostEqual(row["cat_accuracy"], 2 / 3, places=3)
        self.assertAlmostEqual(row["kb_hit_rate"], 1.0, places=3)
        notes = json.loads(row["notes"])
        self.assertEqual(notes["pri_within1"], 1.0)
        self.assertEqual(notes["overrides"], 1)

    def test_rerun_is_cached_and_free(self):
        ta = self.add_ticket("VPN times out", "vpn timeout error 800")
        tb = self.add_ticket("Printer offline", "printer offline", vip=True)
        tc = self.add_ticket("Payroll portal", "payroll portal help")
        td = self.add_ticket("Outlook stuck", "outlook disconnected")
        chat = fake_chat_factory([
            tri_json("network", 3, 2, 0.9), tri_json("hardware", 2, 2, 0.7),
            tri_json("network", 2, 2, 0.6), RuntimeError("boom"),
        ])
        g = self.golden((ta, tb, tc, td))
        kw = dict(prompt_version="triage-test1", model="fake-model",
                  rules=self.rules, golden=g, write_row=False, verbose=False)
        ev.run_eval(self.conn, chat, **kw)
        n_after_first = chat.calls["n"]
        res2 = ev.run_eval(self.conn, chat, **kw)
        self.assertEqual(chat.calls["n"], n_after_first)  # zero new LLM calls
        self.assertTrue(all(c["cached"] for c in res2["cases"]))
        self.assertEqual(self.conn.execute(
            "SELECT COUNT(*) FROM eval_runs").fetchone()[0], 0)  # no_write

    def test_missing_ticket(self):
        ta = self.add_ticket("VPN times out", "vpn timeout error 800")
        chat = fake_chat_factory([tri_json("network", 3, 2, 0.9)])
        g = {"version": "t", "cases": [
            {"ticket_id": "T-9999", "category": "network", "priority": "P2",
             "expected_kb": ["KB-900"], "priority_rationale": "x"},
            {"ticket_id": ta, "category": "network", "priority": "P2",
             "expected_kb": ["KB-900"], "priority_rationale": "x"},
        ]}
        res = ev.run_eval(self.conn, chat, prompt_version="triage-test1",
                          model="fake-model", rules=self.rules, golden=g,
                          write_row=False, verbose=False)
        self.assertEqual(res["summary"]["n_missing"], 1)
        self.assertEqual(res["summary"]["n_scored"], 1)
        kinds = {e["kind"] for e in res["summary"]["notable_errors"]}
        self.assertIn("missing-ticket", kinds)

    def test_limit(self):
        ta = self.add_ticket("VPN times out", "vpn timeout error 800")
        tb = self.add_ticket("Printer offline", "printer offline")
        chat = fake_chat_factory([tri_json("network", 3, 2, 0.9)] * 2)
        g = self.golden((ta, tb, ta, tb))
        res = ev.run_eval(self.conn, chat, prompt_version="triage-test1",
                          model="fake-model", rules=self.rules, golden=g,
                          limit=2, write_row=False, verbose=False)
        self.assertEqual(res["summary"]["n_cases"], 2)

    def test_degraded_advice_auto_recovers(self):
        """A transiently degraded advice row gets one fresh retry, and a
        cached-degraded row self-heals on re-run (live: 7/38 degraded in
        one batch from engine wobble; 'no JSON object found')."""
        ta = self.add_ticket("VPN times out", "vpn timeout error 800")
        chat = fake_chat_factory([
            tri_json("network", 3, 2, 0.9),        # triage ok
            RuntimeError("e1"), RuntimeError("e2"),  # advise: both attempts fail
            advice_json(["KB-900"]),                # auto-retry (force) succeeds
        ])
        g = {"version": "t", "cases": [
            {"ticket_id": ta, "category": "network", "priority": "P2",
             "expected_kb": ["KB-900"], "priority_rationale": "x"},
        ]}
        kw = dict(prompt_version="triage-test1", advise_version="advise-test1",
                  with_advice=True, model="fake-model", rules=self.rules,
                  golden=g, write_row=False, verbose=False)
        res = ev.run_eval(self.conn, chat, **kw)
        self.assertTrue(res["cases"][0]["cit_cov"])
        latest = self.conn.execute(
            "SELECT steps_md FROM advice WHERE ticket_id = ? ORDER BY id DESC",
            (ta,)).fetchone()
        self.assertFalse(latest["steps_md"].startswith("needs human review"))
        # second pass: cached-degraded gone; recovered advice served from cache
        n_before = chat.calls["n"]
        res2 = ev.run_eval(self.conn, chat, **kw)
        self.assertTrue(res2["cases"][0]["cit_cov"])
        self.assertEqual(chat.calls["n"], n_before)  # zero new LLM calls

    def test_advise_chat_fn_is_used_for_advice_stage(self):
        """The CLI passes a separate chat fn with the advise_max_tokens budget;
        run_eval must route ONLY the advice stage through it (the phase-3
        truncation lesson: advice JSON at the triage 2048 cap degrades)."""
        ta = self.add_ticket("VPN times out", "vpn timeout error 800")
        tri_chat = fake_chat_factory([tri_json("network", 3, 2, 0.9)])
        adv_chat = fake_chat_factory([advice_json(["KB-900"])])
        g = {"version": "t", "cases": [
            {"ticket_id": ta, "category": "network", "priority": "P2",
             "expected_kb": ["KB-900"], "priority_rationale": "x"},
        ]}
        res = ev.run_eval(self.conn, tri_chat, prompt_version="triage-test1",
                          advise_version="advise-test1", with_advice=True,
                          model="fake-model", rules=self.rules, golden=g,
                          write_row=False, verbose=False,
                          advise_chat_fn=adv_chat)
        self.assertEqual(tri_chat.calls["n"], 1)   # triage stage only
        self.assertEqual(adv_chat.calls["n"], 1)   # advice stage only
        self.assertTrue(res["cases"][0]["cit_cov"])

    def test_with_advice_citation_coverage(self):
        ta = self.add_ticket("VPN times out", "vpn timeout error 800")
        tb = self.add_ticket("VPN error 800 again", "vpn timeout error 800 please")
        chat = fake_chat_factory([
            tri_json("network", 3, 2, 0.9), advice_json(["KB-900"]),
            tri_json("network", 3, 2, 0.9), advice_json(["KB-900"]),
        ])
        g = {"version": "t", "cases": [
            {"ticket_id": ta, "category": "network", "priority": "P2",
             "expected_kb": ["KB-900"], "priority_rationale": "x"},
            {"ticket_id": tb, "category": "network", "priority": "P2",
             "expected_kb": ["KB-901"], "priority_rationale": "x"},
        ]}
        res = ev.run_eval(self.conn, chat, prompt_version="triage-test1",
                          advise_version="advise-test1", with_advice=True,
                          model="fake-model", rules=self.rules, golden=g,
                          write_row=False, verbose=False)
        s = res["summary"]
        self.assertEqual(s["cit_eligible"], 2)
        self.assertAlmostEqual(s["cit_coverage"], 0.5, places=3)
        kinds = {(e["ticket_id"], e["kind"]) for e in s["notable_errors"]}
        self.assertIn((tb, "citation-miss"), kinds)


class ReportCase(Fixture):
    """render_report + eval_summary (dashboard feed)."""

    def test_render_and_summary(self):
        ta = self.add_ticket("VPN times out", "vpn timeout error 800")
        chat = fake_chat_factory([tri_json("network", 3, 2, 0.9)])
        g = {"version": "t", "cases": [
            {"ticket_id": ta, "category": "network", "priority": "P2",
             "expected_kb": ["KB-901"], "priority_rationale": "x"},
        ]}
        res = ev.run_eval(self.conn, chat, prompt_version="triage-test1",
                          model="fake-model", rules=self.rules, golden=g,
                          write_row=True, verbose=False)
        text = ev.render_report(res)
        for marker in ("EVAL REPORT", "category accuracy", "priority exact",
                       "KB hit-rate@3", "calibration", ta, "kb-miss", "KB-900"):
            self.assertIn(marker, text)
        self.assertIn("manual 1-5 rubric", text)

        data = ev.eval_summary(self.conn)
        self.assertEqual(len(data["runs"]), 1)
        self.assertEqual(data["runs"][0]["prompt_version"], "triage-test1")
        self.assertIsNotNone(data["latest"])
        self.assertIn("pri_within1", data["latest"]["detail"])

    def test_summary_empty(self):
        data = ev.eval_summary(self.conn)
        self.assertEqual(data["runs"], [])
        self.assertIsNone(data["latest"])
        self.assertEqual(ev.eval_summary(self.conn, limit=None)["runs"], [])


if __name__ == "__main__":
    unittest.main(verbosity=2)