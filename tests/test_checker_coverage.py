"""Publishing Checker results and coverage, and a clean start without the private catalog.
Synthetic data only. A stand-in checker (a tiny publishing_checker package) prints a report and
exits exactly as the real one does; set BCC_TEST_PUBLISHING_CHECKER to a real Publishing Checker
folder to run the same end-to-end checks against it as well."""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from bookcc import db, logic
from bookcc.seed import seed, seed_present

APP = Path(__file__).resolve().parents[1]

FAKE_MAIN = '''import os, sys
args = sys.argv[1:]
report = os.environ["FAKE_REPORT"]
if "--save-report" in args:
    with open(args[args.index("--save-report") + 1], "w", encoding="utf-8") as f:
        f.write(report)
sys.stdout.write(report)
sys.exit(int(os.environ["FAKE_EXIT"]))
'''


def report(last_line):
    return "PUBLISHING CHECKER REPORT\nSynthetic report body.\n" + (last_line + "\n" if last_line else "")


class CheckerOutcome(unittest.TestCase):
    def test_each_result_is_distinct(self):
        o = logic.checker_outcome
        self.assertEqual(o(0, report("RESULT: PASS")), ("PASS", "full"))
        self.assertEqual(o(0, report("RESULT: PASS (LIMITED COVERAGE)")), ("PASS (LIMITED COVERAGE)", "limited"))
        self.assertEqual(o(1, report("RESULT: DIFFERENCES")), ("DIFFERENCES", "none"))
        self.assertEqual(o(2, report("RESULT: ERROR")), ("ERROR - CHECK INCOMPLETE", "none"))
        self.assertEqual(o(3, ""), ("ERROR (exit 3)", "none"))

    def test_exit_zero_is_never_full_coverage_without_the_result_line(self):
        for text in ("", "no result line\n", report("RESULT: PASS") + "trailing text\n", "RESULT: PASS (LIMITED COVERAGE) extra\n"):
            result, coverage = logic.checker_outcome(0, text)
            self.assertEqual(coverage, "unknown", text)
            self.assertTrue(result.startswith("NOT CERTIFIED"))

    def test_a_quoted_result_line_inside_the_report_does_not_count(self):
        text = "Finding: the manuscript says\nRESULT: PASS\nmore\nRESULT: PASS (LIMITED COVERAGE)\n"
        self.assertEqual(logic.checker_outcome(0, text)[1], "limited")


class _Library:
    """A synthetic library: book AAA with an accepted chapter C1 and manuscript M, chapter list C1."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.app = self.root / "app"
        self.app.mkdir()
        self.cfg = db.load_config(self.app)
        self.cfg["roots"] = {}
        self.con = db.connect(self.cfg)
        self.addCleanup(self.con.close)
        self.con.execute("INSERT INTO books(code,title) VALUES('AAA','Alpha')")
        self.con.commit()
        vault = Path(self.cfg["_data"]) / "vault" / "AAA"
        vault.mkdir(parents=True)
        self.files = {}
        for unit, text in (("C1", "Chapter 1: Morning\n\nIt was a synthetic morning, and the harbor was quiet.\n"), ("M", "Chapter 1: Morning\n\nIt was a synthetic morning, and the harbor was quiet.\n")):
            p = vault / f"{unit}.txt"
            p.write_text(text, encoding="utf-8")
            self.files[unit] = p
            self.con.execute("INSERT INTO accepted(code,unit,sha256,src_name,vault_path,first_line,accepted_at) VALUES(?,?,?,?,?,?,?)",
                             ("AAA", unit, hashlib.sha256(p.read_bytes()).hexdigest(), p.name, str(p), "Chapter 1: Morning", db.now()))
        self.con.commit()
        logic.set_expected_parts(self.con, "AAA", "C1", cfg=self.cfg)
        fake = self.root / "checker"
        (fake / "publishing_checker").mkdir(parents=True)
        (fake / "publishing_checker" / "__init__.py").write_text("", encoding="utf-8")
        (fake / "publishing_checker" / "__main__.py").write_text(FAKE_MAIN, encoding="utf-8")
        self.cfg["publishing_checker_dir"] = str(fake)


class RunCheck(_Library, unittest.TestCase):
    """run_check end to end, with the (stand-in) checker run as a separate process exactly as in use."""

    def run_fake(self, exit_code, last_line):
        env = {"FAKE_EXIT": str(exit_code), "FAKE_REPORT": report(last_line)}
        old = {k: os.environ.get(k) for k in env}
        os.environ.update(env)
        try:
            return logic.run_check(self.con, self.cfg, "AAA")
        finally:
            for k, v in old.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    def stored(self):
        return self.con.execute("SELECT * FROM checks WHERE code='AAA' ORDER BY id DESC LIMIT 1").fetchone()

    def test_full_pass_is_certified(self):
        r = self.run_fake(0, "RESULT: PASS")
        self.assertEqual((r["result"], r["certified"], r["coverage"]), ("PASS", True, "full"))
        row = self.stored()
        self.assertEqual((row["result"], row["certified"], row["exit_code"]), ("PASS", 1, 0))
        self.assertEqual(json.loads(row["inputs"])["coverage"], "full")

    def test_limited_coverage_pass_is_shown_but_never_certified(self):
        r = self.run_fake(0, "RESULT: PASS (LIMITED COVERAGE)")
        self.assertFalse(r["certified"])
        self.assertEqual(r["coverage"], "limited")
        self.assertIn("PASS (LIMITED COVERAGE)", r["result"])
        self.assertTrue(r["result"].startswith("NOT CERTIFIED"))
        row = self.stored()
        self.assertEqual((row["certified"], row["exit_code"]), (0, 0), "the exit status is kept exactly as given")
        self.assertEqual(json.loads(row["inputs"])["checker_result"], "PASS (LIMITED COVERAGE)")

    def test_full_pass_with_incomplete_inputs_is_not_certified(self):
        logic.set_expected_parts(self.con, "AAA", "C1, C2", cfg=self.cfg)
        r = self.run_fake(0, "RESULT: PASS")
        self.assertFalse(r["certified"])
        self.assertIn("inputs are incomplete", r["result"])

    def test_failures_stay_failures(self):
        self.assertEqual(self.run_fake(1, "RESULT: DIFFERENCES")["result"], "DIFFERENCES")
        self.assertEqual(self.run_fake(2, "RESULT: ERROR")["result"], "ERROR - CHECK INCOMPLETE")
        self.assertFalse(self.stored()["certified"])

    def test_pass_without_a_readable_result_line_is_not_certified(self):
        r = self.run_fake(0, None)
        self.assertFalse(r["certified"])
        self.assertEqual(r["coverage"], "unknown")

    def test_dashboard_shows_limited_coverage_as_not_certified(self):
        from bookcc import web
        self.run_fake(0, "RESULT: PASS (LIMITED COVERAGE)")
        web._con, web._cfg = self.con, self.cfg
        page = web.book_page("AAA") if hasattr(web, "book_page") else None
        if page is None:
            self.skipTest("book page renderer not reachable directly")
        self.assertIn("LIMITED COVERAGE", page)
        self.assertNotIn("· certified complete</span>", page)
        self.assertIn("<b class='warn'>NOT CERTIFIED: PASS (LIMITED COVERAGE)", page)

    def test_earlier_limited_passes_lose_certification_once_and_are_logged(self):
        reports = Path(self.cfg["_data"]) / "reports"
        reports.mkdir(parents=True, exist_ok=True)
        rows = []
        for name, last in (("full", "RESULT: PASS"), ("limited", "RESULT: PASS (LIMITED COVERAGE)"), ("gone", None)):
            p = reports / f"{name}.txt"
            if last:
                p.write_text(report(last), encoding="utf-8")
            cur = self.con.execute("INSERT INTO checks(code,kind,at,result,exit_code,report_path,inputs,certified,problems) "
                                   "VALUES('AAA','Publishing Checker','2026-10-01','PASS',0,?,'{}',1,'[]')", (str(p),))
            rows.append(cur.lastrowid)
        self.con.commit()
        self.assertEqual(logic.recheck_certified(self.con), 1)
        cert = {r["id"]: (r["certified"], r["result"]) for r in self.con.execute("SELECT * FROM checks")}
        self.assertEqual(cert[rows[0]], (1, "PASS"))
        self.assertEqual(cert[rows[1]][0], 0)
        self.assertIn("LIMITED COVERAGE", cert[rows[1]][1])
        self.assertEqual(cert[rows[2]], (1, "PASS"), "a missing report is left as recorded")
        events = [r["action"] for r in self.con.execute("SELECT action FROM events")]
        self.assertIn("withdrew certification", events)
        self.assertIn("could not re-read checker report", events)
        self.assertEqual(logic.recheck_certified(self.con), 0, "runs once")


@unittest.skipUnless(os.environ.get("BCC_TEST_PUBLISHING_CHECKER"), "set BCC_TEST_PUBLISHING_CHECKER to a real Publishing Checker folder")
class RealChecker(_Library, unittest.TestCase):
    """The same run_check path against a real Publishing Checker: a matching text file is a full
    PASS, and a manuscript with a different word is DIFFERENCES."""

    def test_real_full_pass_and_differences(self):
        self.cfg["publishing_checker_dir"] = os.environ["BCC_TEST_PUBLISHING_CHECKER"]
        r = logic.run_check(self.con, self.cfg, "AAA")
        self.assertEqual((r["result"], r["certified"], r["coverage"]), ("PASS", True, "full"), r.get("stdout", "")[-1500:])
        self.files["M"].write_text("Chapter 1: Morning\n\nIt was a synthetic evening, and the harbor was quiet.\n", encoding="utf-8")
        h = hashlib.sha256(self.files["M"].read_bytes()).hexdigest()
        self.con.execute("UPDATE accepted SET sha256=? WHERE unit='M'", (h,))
        self.con.commit()
        r = logic.run_check(self.con, self.cfg, "AAA")
        self.assertEqual((r["result"], r["certified"]), ("DIFFERENCES", False))

    def test_real_limited_coverage_pass_is_not_certified(self):
        """A Word manuscript with a picture: the real checker exits 0 with PASS (LIMITED COVERAGE)."""
        import zipfile
        self.cfg["publishing_checker_dir"] = os.environ["BCC_TEST_PUBLISHING_CHECKER"]
        w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
        body = ("<w:p><w:r><w:t>Chapter 1: Morning</w:t></w:r></w:p>"
                "<w:p><w:r><w:t>It was a synthetic morning, and the harbor was quiet.</w:t></w:r></w:p>"
                "<w:p><w:r><w:drawing/></w:r></w:p>")
        docx = self.files["M"].with_suffix(".docx")
        with zipfile.ZipFile(docx, "w") as z:
            z.writestr("[Content_Types].xml", '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                       '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
                       '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
            z.writestr("_rels/.rels", '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                       '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
            z.writestr("word/document.xml", f'<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="{w}"><w:body>{body}<w:sectPr/></w:body></w:document>')
        h = hashlib.sha256(docx.read_bytes()).hexdigest()
        self.con.execute("UPDATE accepted SET sha256=?, vault_path=?, src_name=? WHERE unit='M'", (h, str(docx), docx.name))
        self.con.commit()
        r = logic.run_check(self.con, self.cfg, "AAA")
        self.assertEqual((r["coverage"], r["certified"]), ("limited", False), r.get("stdout", "")[-800:])
        row = self.con.execute("SELECT * FROM checks ORDER BY id DESC LIMIT 1").fetchone()
        self.assertEqual(row["exit_code"], 0)
        self.assertIn("PASS (LIMITED COVERAGE)", row["result"])


class CleanStart(unittest.TestCase):
    """A fresh app folder from a clean checkout: no private catalog, no settings, no database."""

    def bcc(self, app, *args):
        env = dict(os.environ, BCC_APP_DIR=str(app), PYTHONPATH=str(APP))
        return subprocess.run([sys.executable, "-m", "bookcc", *args], cwd=str(APP), env=env,
                              capture_output=True, text=True, timeout=120)

    def test_clean_checkout_starts_and_backs_up_without_the_catalog(self):
        if seed_present():
            self.skipTest("a private catalog is present here; this checks a clean checkout")
        with tempfile.TemporaryDirectory() as t:
            app = Path(t) / "app"
            app.mkdir()
            r = self.bcc(app, "status")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("No starting catalog", r.stdout)
            r = self.bcc(app, "backup")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("Backup written", r.stdout)
            r = self.bcc(app, "verify")
            self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
            r = self.bcc(app, "api", "/api/books")
            self.assertNotIn("No starting catalog", r.stdout, "api output stays machine-readable")

    def test_missing_catalog_is_noted_once_and_imported_when_added(self):
        with tempfile.TemporaryDirectory() as t:
            cfg = db.load_config(Path(t))
            con = db.connect(cfg)
            try:
                import bookcc.seed as s
                real = s.SEED
                s.SEED = Path(t) / "seed" / "books.json"
                self.assertEqual(seed(con), 0)
                self.assertEqual(seed(con), 0)
                notes = con.execute("SELECT COUNT(*) FROM events WHERE action='started without a starting catalog'").fetchone()[0]
                self.assertEqual(notes, 1)
                self.assertIsNone(db.meta_get(con, "seeded"), "the first import still runs once the catalog arrives")
                s.SEED.parent.mkdir()
                s.SEED.write_text(json.dumps({"books": [{"code": "ZZZ", "title": "Synthetic", "stage": "drafting"}]}), encoding="utf-8")
                self.assertEqual(seed(con), 1)
                self.assertIsNotNone(db.meta_get(con, "seeded"))
            finally:
                s.SEED = real
                con.close()


if __name__ == "__main__":
    unittest.main()
