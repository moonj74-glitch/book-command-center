"""0.4.3: Publishing Checker results. Its exit status 0 means a PASS of either kind, so only the report's
last line tells a full PASS from PASS (LIMITED COVERAGE). Only a full PASS of complete inputs is certified.
Uses a stand-in checker that follows the documented contract; all data is synthetic."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from bookcc import db, logic, seed

STAND_IN = ("import sys, pathlib\n"
            "result, status = pathlib.Path(__file__).with_name('outcome.txt').read_text().split('|')\n"
            "report = sys.argv[sys.argv.index('--save-report') + 1]\n"
            "pathlib.Path(report).write_text('PUBLISHING CHECKER REPORT\\nRESULT: ' + result + ' - headline\\n\\nRESULT: ' + result + '\\n')\n"
            "print('report saved')\n"
            "sys.exit(int(status))\n")


class Outcome(unittest.TestCase):
    def test_last_line_decides_the_kind_of_pass(self):
        o = logic.checker_outcome
        self.assertEqual(o(0, "x\nRESULT: PASS\n"), "PASS")
        self.assertEqual(o(0, "x\nRESULT: PASS (LIMITED COVERAGE)\n"), "PASS (LIMITED COVERAGE)")
        self.assertEqual(o(1, "RESULT: DIFFERENCES"), "DIFFERENCES")
        self.assertEqual(o(2, "RESULT: ERROR\n\n"), "ERROR - CHECK INCOMPLETE")

    def test_a_pass_is_never_assumed(self):
        o = logic.checker_outcome
        self.assertTrue(o(0, "").startswith("ERROR - RESULT UNCONFIRMED"), "exit 0 without a RESULT line")
        self.assertTrue(o(0, "RESULT: DIFFERENCES").startswith("ERROR - RESULT UNCONFIRMED"), "line and exit status disagree")
        self.assertTrue(o(1, "RESULT: PASS").startswith("ERROR - RESULT UNCONFIRMED"))
        self.assertEqual(o(0, "", "report\nRESULT: PASS (LIMITED COVERAGE)\n"), "PASS (LIMITED COVERAGE)", "falls back to the printed report")
        self.assertEqual(o(1, ""), "DIFFERENCES")
        self.assertEqual(o(2, ""), "ERROR - CHECK INCOMPLETE")
        self.assertTrue(o(3, "").startswith("ERROR - RESULT UNCONFIRMED"))


class RunCheck(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        (root / "app").mkdir()
        self.cfg = db.load_config(root / "app")
        self.con = db.connect(self.cfg)
        self.addCleanup(self.con.close)
        self.con.execute("INSERT INTO books(code,title) VALUES('AAA','Alpha')")
        self.con.commit()
        for unit in ("C1", "M"):
            p = Path(self.cfg["_data"]) / "vault" / "AAA" / (unit + ".txt")
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b"Chapter One\nSynthetic text.")
            self.con.execute("INSERT INTO accepted(code,unit,sha256,src_name,vault_path,first_line,accepted_at) VALUES(?,?,?,?,?,?,?)",
                             ("AAA", unit, hashlib.sha256(p.read_bytes()).hexdigest(), p.name, str(p), "Chapter One", db.now()))
        self.con.commit()
        logic.set_expected_parts(self.con, "AAA", "C1")
        pkg = root / "checker" / "publishing_checker"
        pkg.mkdir(parents=True)
        (pkg / "__init__.py").write_text("")
        (pkg / "__main__.py").write_text(STAND_IN)
        self.outcome = pkg / "outcome.txt"
        self.cfg["publishing_checker_dir"] = str(root / "checker")

    def run_with(self, result, status):
        self.outcome.write_text(f"{result}|{status}")
        r = logic.run_check(self.con, self.cfg, "AAA")
        row = self.con.execute("SELECT * FROM checks ORDER BY id DESC LIMIT 1").fetchone()
        return r, row

    def test_full_pass_of_complete_inputs_is_certified(self):
        r, row = self.run_with("PASS", 0)
        self.assertEqual(r["problems"], [])
        self.assertTrue(r["certified"])
        self.assertEqual((r["result"], row["certified"], row["exit_code"]), ("PASS", 1, 0))
        self.assertEqual(logic.check_kind(row), "certified")

    def test_limited_coverage_is_never_certified_and_says_so(self):
        r, row = self.run_with("PASS (LIMITED COVERAGE)", 0)
        self.assertFalse(r["certified"])
        self.assertEqual(row["certified"], 0)
        self.assertEqual(row["exit_code"], 0, "the exit-code contract is stored unchanged")
        self.assertIn("LIMITED COVERAGE", r["result"])
        self.assertIn("NOT CERTIFIED", r["result"])
        self.assertEqual(json.loads(row["inputs"])["checker_result"], "PASS (LIMITED COVERAGE)")
        self.assertEqual(logic.check_kind(row), "limited")

    def test_differences_errors_and_contradictions_are_distinct_failures(self):
        self.assertEqual(logic.check_kind(self.run_with("DIFFERENCES", 1)[1]), "differences")
        r, row = self.run_with("ERROR", 2)
        self.assertEqual((r["result"], logic.check_kind(row)), ("ERROR - CHECK INCOMPLETE", "error"))
        r, row = self.run_with("DIFFERENCES", 0)
        self.assertTrue(r["result"].startswith("ERROR - RESULT UNCONFIRMED"))
        self.assertFalse(r["certified"])

    def test_incomplete_inputs_are_not_certified_even_on_a_full_pass(self):
        logic.set_expected_parts(self.con, "AAA", "C1, C2")
        r, row = self.run_with("PASS", 0)
        self.assertFalse(r["certified"])
        self.assertTrue(r["problems"])
        self.assertEqual(logic.check_kind(row), "incomplete")

    def test_earlier_certifications_are_corrected_from_their_reports(self):
        self.run_with("PASS", 0)
        self.run_with("PASS (LIMITED COVERAGE)", 0)
        rows = self.con.execute("SELECT id, report_path FROM checks ORDER BY id").fetchall()
        # Simulate 0.4.2, which certified every exit status 0.
        self.con.execute("UPDATE checks SET certified=1, result='PASS'")
        self.con.execute("INSERT INTO checks(code,kind,at,result,exit_code,report_path,inputs,certified,problems) "
                         "VALUES('AAA','Publishing Checker','2026-01-01','PASS',0,'/nowhere/gone.txt','{}',1,'[]')")
        self.con.commit()
        self.assertEqual(logic.recheck_certifications(self.con), 1)
        cert = {r["id"]: r["certified"] for r in self.con.execute("SELECT id, certified FROM checks")}
        self.assertEqual(cert[rows[0]["id"]], 1, "a full PASS stays certified")
        self.assertEqual(cert[rows[1]["id"]], 0, "limited coverage loses the certification")
        self.assertEqual(sum(cert.values()), 2, "a check whose report is gone is left as it was")
        self.assertEqual(logic.recheck_certifications(self.con), 0, "nothing to do the second time")


    def test_the_book_page_shows_each_state_differently(self):
        from bookcc import web
        old_con, old_cfg = web._con, getattr(web, "_cfg", None)
        web._con = self.con
        if hasattr(web, "_cfg"):
            web._cfg = self.cfg
        try:
            labels = {}
            for result, status in (("PASS", 0), ("PASS (LIMITED COVERAGE)", 0), ("DIFFERENCES", 1), ("ERROR", 2)):
                self.run_with(result, status)
                html = web.book_page("AAA")
                section = html[html.index("<h2>Publishing Checker</h2>"):]
                labels[result] = section[section.index("<div class='small'>"):].split("</div>")[0]
            self.assertIn("certified complete (full PASS)", labels["PASS"])
            self.assertIn("limited coverage: not certified", labels["PASS (LIMITED COVERAGE)"])
            self.assertNotIn("certified complete", labels["PASS (LIMITED COVERAGE)"])
            self.assertIn("differences found", labels["DIFFERENCES"])
            self.assertIn("check did not finish: not a pass", labels["ERROR"])
        finally:
            web._con = old_con
            if hasattr(web, "_cfg"):
                web._cfg = old_cfg


class CleanCheckout(unittest.TestCase):
    def test_starts_without_the_private_catalog(self):
        """A source checkout has no seed/books.json (the catalog is private). Starting must not need it."""
        with tempfile.TemporaryDirectory() as t:
            cfg = db.load_config(Path(t))
            con = db.connect(cfg)
            try:
                missing = Path(t) / "no-such-catalog.json"
                old, seed.SEED = seed.SEED, missing
                try:
                    self.assertEqual(seed.seed(con), 0)
                    self.assertIsNone(con.execute("SELECT value FROM meta WHERE key='seeded'").fetchone(),
                                      "not marked as seeded, so the catalog is imported once it is added")
                finally:
                    seed.SEED = old
            finally:
                con.close()

    def test_command_line_start_up_works_in_a_fresh_folder(self):
        with tempfile.TemporaryDirectory() as t:
            env = dict(os.environ, BCC_APP_DIR=t, PYTHONPATH=str(Path(__file__).resolve().parent.parent))
            p = subprocess.run([sys.executable, "-m", "bookcc", "folders"], env=env, capture_output=True, text=True, timeout=120)
            self.assertEqual(p.returncode, 0, p.stderr[-2000:])
            if not seed.SEED.is_file():
                self.assertIn("No starting catalog was found", p.stdout)


if __name__ == "__main__":
    unittest.main()
