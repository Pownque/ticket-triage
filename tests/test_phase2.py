"""Phase 2 acceptance tests - KV-free: rule layer, validation, caching, queue.

Run: python tests/test_phase2.py

The LLM itself is never called - tests inject a fake chat function, so the
suite stays fast and model-free like the rest of the harness.
"""
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from lib import db, llm, triage as engine  # noqa: E402

with open(os.path.join(ROOT, "config", "triage_rules.json"), encoding="utf-8") as f:
    RULES = json.load(f)

VALID = json.dumps({
    "category": "network", "subcategory": "vpn timeout", "urgency": 3,
    "impact": 2, "confidence": 0.9,
    "rationale": "Time-bound client call; single user blocked from remote work.",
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


class RulesCase(unittest.TestCase):
    def test_matrix(self):
        self.assertEqual(engine.matrix_priority(4, 4), "P1")
        self.assertEqual(engine.matrix_priority(3, 3), "P1")
        self.assertEqual(engine.matrix_priority(3, 2), "P2")
        self.assertEqual(engine.matrix_priority(2, 3), "P2")
        self.assertEqual(engine.matrix_priority(4, 1), "P2")
        self.assertEqual(engine.matrix_priority(2, 2), "P3")
        self.assertEqual(engine.matrix_priority(2, 1), "P4")
        self.assertEqual(engine.matrix_priority(1, 1), "P4")

    def test_security_floor(self):
        out = engine.apply_rules("security", False, "phishing email report", 1, 1, RULES)
        self.assertEqual(out["priority"], "P2")
        self.assertTrue(any("security floor" in n for n in out["override_notes"]))

    def test_vip_bump(self):
        out = engine.apply_rules("software", True, "excel broken", 2, 2, RULES)
        self.assertEqual(out["priority"], "P2")
        self.assertTrue(any("VIP" in n for n in out["override_notes"]))

    def test_vip_no_bump_at_p1(self):
        out = engine.apply_rules("software", True, "everything is down", 4, 4, RULES)
        self.assertEqual(out["priority"], "P1")
        self.assertEqual(out["override_notes"], [])

    def test_outage_keyword(self):
        out = engine.apply_rules("network", False,
                                 "the whole office internet crawled this morning",
                                 2, 2, RULES)
        self.assertEqual(out["priority"], "P1")
        self.assertTrue(any("outage" in n for n in out["override_notes"]))

    def test_sla_targets(self):
        self.assertEqual(engine.apply_rules("hardware", False, "x", 4, 4, RULES)["sla_target"], "1 hour")
        self.assertEqual(engine.apply_rules("hardware", False, "x", 3, 2, RULES)["sla_target"], "4 hours")
        self.assertEqual(engine.apply_rules("hardware", False, "x", 2, 2, RULES)["sla_target"], "1 business day")
        self.assertEqual(engine.apply_rules("hardware", False, "x", 1, 1, RULES)["sla_target"], "3 business days")

    def test_rules_stack(self):
        # security + VIP + u2/i2: matrix P3 -> security floor P2 -> VIP bump P1
        out = engine.apply_rules("security", True, "phishing", 2, 2, RULES)
        self.assertEqual(out["priority"], "P1")
        self.assertEqual(len(out["override_notes"]), 2)


class ValidationCase(unittest.TestCase):
    def test_valid(self):
        p = engine.validate_proposal(json.loads(VALID))
        self.assertEqual(p["category"], "network")
        self.assertEqual(p["urgency"], 3)

    def test_bad_category(self):
        bad = json.loads(VALID); bad["category"] = "vibes"
        with self.assertRaises(ValueError):
            engine.validate_proposal(bad)

    def test_out_of_range(self):
        bad = json.loads(VALID); bad["urgency"] = 9
        with self.assertRaises(ValueError):
            engine.validate_proposal(bad)

    def test_bool_rejected(self):
        bad = json.loads(VALID); bad["impact"] = True
        with self.assertRaises(ValueError):
            engine.validate_proposal(bad)

    def test_confidence_range(self):
        bad = json.loads(VALID); bad["confidence"] = 1.5
        with self.assertRaises(ValueError):
            engine.validate_proposal(bad)

    def test_empty_rationale(self):
        bad = json.loads(VALID); bad["rationale"] = "  "
        with self.assertRaises(ValueError):
            engine.validate_proposal(bad)

    def test_extract_json_plain(self):
        self.assertEqual(engine.extract_json(VALID)["category"], "network")

    def test_extract_json_fenced(self):
        text = "Here you go:\n```json\n" + VALID + "\n```\nHope that helps!"
        self.assertEqual(engine.extract_json(text)["category"], "network")

    def test_extract_json_chatter(self):
        self.assertEqual(engine.extract_json("Sure! " + VALID + " Let me know.")["urgency"], 3)

    def test_extract_json_none(self):
        with self.assertRaises(ValueError):
            engine.extract_json("no json here")


class LLMConfigCase(unittest.TestCase):
    def test_defaults_and_file(self):
        cfg = llm.load_config(os.path.join(tempfile.gettempdir(), "definitely-missing.json"))
        self.assertEqual(cfg["base_url"], llm.DEFAULTS["base_url"])

    def test_env_overrides_win(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "llm.json")
            with open(p, "w", encoding="utf-8") as f:
                json.dump({"model": "file-model", "max_tokens": 999}, f)
            os.environ["TRIAGE_LLM_MODEL"] = "env-model"
            os.environ["TRIAGE_LLM_MAX_TOKENS"] = "512"
            try:
                cfg = llm.load_config(p)
                self.assertEqual(cfg["model"], "env-model")
                self.assertEqual(cfg["max_tokens"], 512)
            finally:
                del os.environ["TRIAGE_LLM_MODEL"]
                del os.environ["TRIAGE_LLM_MAX_TOKENS"]


class PipelineCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.conn = db.connect(os.path.join(self._tmp.name, "test.db"))
        db.init_db(self.conn)
        self.addCleanup(self.conn.close)
        self.tid = db.insert_ticket(
            self.conn, source="test", subject="VPN down",
            body="Cannot connect to the VPN, it times out every time.",
            requester="T Person", created_at="2026-12-05T09:00:00")
        self.row = self.conn.execute("SELECT * FROM tickets WHERE id = ?",
                                     (self.tid,)).fetchone()

    def _add_ticket(self, subject, body, vip=0, created="2026-12-05T09:00:00"):
        tid = db.insert_ticket(self.conn, source="test", subject=subject,
                               body=body, requester="R", vip=bool(vip),
                               created_at=created)
        return self.conn.execute("SELECT * FROM tickets WHERE id = ?", (tid,)).fetchone()

    def test_full_triage_writes_result(self):
        chat = fake_chat_factory([VALID])
        res, cached = engine.triage_ticket(self.conn, self.row, chat, RULES,
                                           model="fake-model")
        self.assertFalse(cached)
        self.assertEqual(res["category"], "network")
        self.assertEqual(res["subcategory"], "vpn timeout")
        self.assertEqual(res["priority"], "P2")  # u3 i2
        self.assertEqual(res["sla_target"], "4 hours")
        self.assertAlmostEqual(res["confidence"], 0.9)
        self.assertIn("Time-bound", res["rationale"])
        self.assertEqual(res["prompt_version"], engine.PROMPT_VERSION)
        self.assertEqual(res["model"], "fake-model")

    def test_cache_hit_skips_llm(self):
        chat = fake_chat_factory([VALID])
        engine.triage_ticket(self.conn, self.row, chat, RULES, model="fake-model")
        res2, cached2 = engine.triage_ticket(self.conn, self.row, chat, RULES,
                                             model="fake-model")
        self.assertTrue(cached2)
        self.assertEqual(chat.calls["n"], 1)
        n = self.conn.execute("SELECT COUNT(*) AS c FROM triage_results").fetchone()["c"]
        self.assertEqual(n, 1)

    def test_retry_then_degrade(self):
        chat = fake_chat_factory(["not json at all"])
        res, cached = engine.triage_ticket(self.conn, self.row, chat, RULES,
                                           model="fake-model")
        self.assertFalse(cached)
        self.assertEqual(chat.calls["n"], 2)  # one retry, then give up
        self.assertIsNone(res["category"])
        self.assertIsNone(res["priority"])
        self.assertEqual(res["confidence"], 0.0)
        self.assertIn("needs human review", res["rationale"])

    def test_transient_error_then_success(self):
        chat = fake_chat_factory([llm.LLMError("connection reset"), VALID])
        res, _ = engine.triage_ticket(self.conn, self.row, chat, RULES,
                                      model="fake-model")
        self.assertEqual(res["category"], "network")
        self.assertEqual(chat.calls["n"], 2)

    def test_force_bypasses_cache(self):
        chat = fake_chat_factory([VALID, VALID.replace('"network"', '"software"')])
        engine.triage_ticket(self.conn, self.row, chat, RULES, model="fake-model")
        res2, cached2 = engine.triage_ticket(self.conn, self.row, chat, RULES,
                                             model="fake-model", force=True)
        self.assertFalse(cached2)
        self.assertEqual(res2["category"], "software")
        n = self.conn.execute("SELECT COUNT(*) AS c FROM triage_results").fetchone()["c"]
        self.assertEqual(n, 2)  # history kept

    def test_queue_order(self):
        a = self._add_ticket("A critical", "u4i4 ticket", created="2026-12-01T08:00:00")
        b = self._add_ticket("B minor", "u2i2 ticket", created="2026-12-02T08:00:00")
        c = self._add_ticket("C phishing", "security u1i1 ticket", created="2026-12-03T08:00:00")
        resp_a = json.dumps({"category": "network", "subcategory": "x", "urgency": 4,
                             "impact": 4, "confidence": 0.9, "rationale": "r"})
        resp_b = json.dumps({"category": "software", "subcategory": "x", "urgency": 2,
                             "impact": 2, "confidence": 0.9, "rationale": "r"})
        resp_c = json.dumps({"category": "security", "subcategory": "x", "urgency": 1,
                             "impact": 1, "confidence": 0.9, "rationale": "r"})
        chat = fake_chat_factory([resp_a, resp_b, resp_c])
        engine.triage_ticket(self.conn, a, chat, RULES, model="fake-model")
        engine.triage_ticket(self.conn, b, chat, RULES, model="fake-model")
        engine.triage_ticket(self.conn, c, chat, RULES, model="fake-model")
        rows = engine.queue_rows(self.conn)
        # self.row (untouched) must not appear; order: P1 (a), P2 (c floor), P3 (b)
        ids = [r["id"] for r in rows]
        self.assertEqual(ids, [a["id"], c["id"], b["id"]])
        self.assertEqual(rows[0]["priority"], "P1")
        self.assertEqual(rows[1]["priority"], "P2")  # security floor on c
        self.assertEqual(rows[2]["priority"], "P3")

    def test_summarize(self):
        chat = fake_chat_factory([VALID])
        res, _ = engine.triage_ticket(self.conn, self.row, chat, RULES, model="fake-model")
        s = engine.summarize([(self.row, res, False)])
        self.assertEqual(s["total"], 1)
        self.assertEqual(s["by_priority"], {"P2": 1})
        self.assertAlmostEqual(s["avg_confidence"], 0.9)
        self.assertEqual(s["override_count"], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)