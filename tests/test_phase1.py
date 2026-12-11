"""Phase 1 acceptance tests - stdlib unittest, no LLM, no network.

Run:  python tests/test_phase1.py  (from anywhere)

Covers PLAN.md phase-1 acceptance: schema up, generator deterministic and
deduping, importer maps/dedupes/dry-runs, manual add, list/show flow.
"""
import contextlib
import csv
import io
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from lib import db, generator, importer  # noqa: E402
import triage  # noqa: E402

SEEDS = os.path.join(ROOT, "corpus", "seed_tickets.json")
MAPS = os.path.join(ROOT, "config", "column_maps.json")


def run_cli(*argv):
    """Invoke the CLI with stdout captured; returns nothing, raises on error."""
    with contextlib.redirect_stdout(io.StringIO()):
        triage.main(list(argv))


class TempDbCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.db_path = os.path.join(self._tmp.name, "test.db")
        self.conn = db.connect(self.db_path)
        db.init_db(self.conn)
        self.addCleanup(self.conn.close)

    def _fresh_conn(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        conn = db.connect(os.path.join(tmp.name, "other.db"))
        db.init_db(conn)
        self.addCleanup(conn.close)
        return conn


class TestSchema(TempDbCase):
    def test_all_tables_created(self):
        names = {r["name"] for r in self.conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        for t in ("meta", "tickets", "triage_results", "kb_articles",
                  "recommendations", "eval_cases", "eval_runs"):
            self.assertIn(t, names)

    def test_schema_version_recorded(self):
        row = self.conn.execute(
            "SELECT value FROM meta WHERE key='schema_version'").fetchone()
        self.assertEqual(row["value"], str(db.SCHEMA_VERSION))


class TestGenerate(TempDbCase):
    def test_generates_at_least_50(self):
        inserted, skipped, used, exports = generator.generate(self.conn, SEEDS)
        self.assertGreaterEqual(len(inserted), 50)
        self.assertEqual(db.count_tickets(self.conn), len(inserted))
        self.assertIsNone(exports)

    def test_deterministic_same_seed(self):
        generator.generate(self.conn, SEEDS, count=20, seed=7)
        other = self._fresh_conn()
        generator.generate(other, SEEDS, count=20, seed=7)
        q = "SELECT id, subject, body_hash, created_at FROM tickets ORDER BY id"
        self.assertEqual([tuple(r) for r in self.conn.execute(q)],
                         [tuple(r) for r in other.execute(q)])

    def test_different_seed_differs(self):
        generator.generate(self.conn, SEEDS, count=20, seed=7)
        other = self._fresh_conn()
        generator.generate(other, SEEDS, count=20, seed=99)
        q = "SELECT created_at FROM tickets ORDER BY id"
        self.assertNotEqual([r[0] for r in self.conn.execute(q)],
                            [r[0] for r in other.execute(q)])

    def test_rerun_skips_duplicates(self):
        generator.generate(self.conn, SEEDS, count=10, seed=7)
        before = db.count_tickets(self.conn)
        inserted, skipped, _, _ = generator.generate(self.conn, SEEDS, count=10, seed=7)
        self.assertEqual(inserted, [])
        self.assertEqual(len(skipped), 10)
        self.assertEqual(db.count_tickets(self.conn), before)

    def test_exports_written(self):
        with tempfile.TemporaryDirectory() as d:
            inserted, _, _, exports = generator.generate(
                self.conn, SEEDS, count=5, export_dir=d)
            self.assertIsNotNone(exports)
            self.assertTrue(os.path.exists(exports[0]))
            self.assertTrue(os.path.exists(exports[1]))
            with open(exports[0], encoding="utf-8") as f:
                self.assertEqual(len(json.load(f)), len(inserted))
            with open(exports[1], encoding="utf-8", newline="") as f:
                self.assertEqual(len(list(csv.DictReader(f))), len(inserted))

    def test_no_category_leak_into_tickets(self):
        generator.generate(self.conn, SEEDS, count=5)
        cols = {r["name"] for r in self.conn.execute("PRAGMA table_info(tickets)")}
        self.assertNotIn("category_hint", cols)
        for (raw,) in self.conn.execute("SELECT raw_json FROM tickets"):
            self.assertNotIn("category_hint", raw or "")


class TestImport(TempDbCase):
    def _write_csv(self, d, name, fieldnames, rows):
        p = os.path.join(d, name)
        with open(p, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=fieldnames)
            w.writeheader()
            w.writerows(rows)
        return p

    def test_jira_map(self):
        with tempfile.TemporaryDirectory() as d:
            p = self._write_csv(d, "jira.csv",
                ["Issue Key", "Summary", "Description", "Reporter", "Created"],
                [{"Issue Key": "HELP-1", "Summary": "VPN timeout",
                  "Description": "Cannot connect, times out.",
                  "Reporter": "A B", "Created": "2026-12-01 09:00"}])
            maps = importer.load_column_maps(MAPS)
            rep = importer.import_file(self.conn, p, maps, map_name="jira")
            self.assertEqual(rep["imported"], 1)
            row = self.conn.execute("SELECT * FROM tickets").fetchone()
            self.assertEqual(row["subject"], "VPN timeout")
            self.assertEqual(row["requester"], "A B")
            self.assertEqual(row["created_at"], "2026-12-01 09:00")
            self.assertTrue(row["source"].startswith("import:"))

    def test_dedup_on_reimport(self):
        with tempfile.TemporaryDirectory() as d:
            p = self._write_csv(d, "t.csv", ["Subject", "Description"],
                [{"Subject": "S1", "Description": "B1"},
                 {"Subject": "S2", "Description": "B2"}])
            maps = importer.load_column_maps(MAPS)
            self.assertEqual(importer.import_file(self.conn, p, maps)["imported"], 2)
            rep2 = importer.import_file(self.conn, p, maps)
            self.assertEqual(rep2["imported"], 0)
            self.assertEqual(rep2["skipped_dup"], 2)

    def test_missing_fields_skipped(self):
        with tempfile.TemporaryDirectory() as d:
            p = self._write_csv(d, "t.csv", ["Subject", "Description"],
                [{"Subject": "S1", "Description": ""},
                 {"Subject": "", "Description": "B2"}])
            maps = importer.load_column_maps(MAPS)
            rep = importer.import_file(self.conn, p, maps)
            self.assertEqual(rep["imported"], 0)
            self.assertEqual(rep["skipped_missing"], 2)

    def test_dry_run_writes_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            p = self._write_csv(d, "t.csv", ["Subject", "Description"],
                [{"Subject": "S1", "Description": "B1"}])
            maps = importer.load_column_maps(MAPS)
            rep = importer.import_file(self.conn, p, maps, dry_run=True)
            self.assertEqual(rep["imported"], 1)
            self.assertEqual(rep["ids"], [])
            self.assertEqual(db.count_tickets(self.conn), 0)

    def test_json_import_generic_map(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "t.json")
            with open(p, "w", encoding="utf-8") as f:
                json.dump([{"subject": "J1", "body": "BJ1", "requester": "R",
                            "created_at": "2026-12-02T08:00:00"}], f)
            maps = importer.load_column_maps(MAPS)
            rep = importer.import_file(self.conn, p, maps)
            self.assertEqual(rep["imported"], 1)
            row = self.conn.execute("SELECT * FROM tickets").fetchone()
            self.assertEqual(row["subject"], "J1")


class TestCliFlow(TempDbCase):
    def test_add_list_show_and_dedupe(self):
        run_cli("--db", self.db_path, "add", "--subject", "CLI test ticket",
                "--body", "Body of the CLI test ticket.",
                "--requester", "Test Person")
        run_cli("--db", self.db_path, "add", "--subject", "CLI test ticket",
                "--body", "Body of the CLI test ticket.",
                "--requester", "Test Person")  # duplicate -> not added
        self.conn.commit()
        row = self.conn.execute(
            "SELECT * FROM tickets WHERE source='manual'").fetchone()
        self.assertIsNotNone(row)
        self.assertEqual(row["requester"], "Test Person")
        run_cli("--db", self.db_path, "list", "--search", "CLI test")
        run_cli("--db", self.db_path, "show", row["id"])
        run_cli("--db", self.db_path, "show", row["id"].split("-")[1])  # numeric form

    def test_import_via_cli(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "export.csv")
            with open(p, "w", encoding="utf-8", newline="") as f:
                w = csv.writer(f)
                w.writerow(["Ticket Title", "Body", "Requester Name", "Created At"])
                w.writerow(["CLI import ticket", "Imported body.",
                            "Cli Person", "2026-12-03"])
            run_cli("--db", self.db_path, "import", p, "--map", "generic")
            self.conn.commit()
            row = self.conn.execute(
                "SELECT * FROM tickets WHERE source LIKE 'import:%'").fetchone()
            self.assertIsNotNone(row)
            self.assertEqual(row["subject"], "CLI import ticket")
            self.assertEqual(row["requester"], "Cli Person")


if __name__ == "__main__":
    unittest.main(verbosity=2)