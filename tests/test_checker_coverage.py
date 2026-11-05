"""Publishing Checker results in Book Command Center: FULL PASS, PASS (LIMITED COVERAGE) and a real failure
must stay distinct. Both kinds of pass exit 0 (the checker's established contract), so certification is
decided from the report's "RESULT:" line, never from the exit status alone. Synthetic data only.

Also: a clean checkout (no private seed/books.json) starts with an empty register instead of failing."""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from bookcc import db, logic, seed, web

APP = Path(__file__).resolve().parent.parent
REAL_CHECKER = os.environ.get("PUBLISHING_CHECKER_DIR") or str(APP.parent / "publishing-checker")
HAS_REAL_CHECKER = os.path.isdir(os.path.join(REAL_CHECKER, "publishing_checker"))

FAKE = textwrap.dedent('''
    """Stand-in Publishing Checker: prints a report ending in the RESULT line it is told to, and exits."""
    import os, sys
    line, code = os.environ.get("FAKE_RESULT", ""), int(os.environ.get("FAKE_EXIT", "0"))
    text = "PUBLISHING CHECKER REPORT (stand-in)\\n" + ("RESULT: " + line + "\\n" if line else "no result line\\n")
    sys.stdout.write(text)
    args = sys.argv[1:]
    if "--save-report" in args:
        open(args[args.index("--save-report") + 1], "w", encoding="utf-8").write(text)
    sys.exit(code)
''')
CT = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
      '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
      '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
RELS = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')


def docx(path, paragraphs, comment_after=None):
    """A minimal Word file; a comment mark after one paragraph is content the checker cannot check."""
    body = "".join(f'<w:p><w:r><w:t xml:space="preserve">{p}</w:t></w:r>'
                   + ('<w:r><w:commentReference w:id="0"/></w:r>' if i == comment_after else '') + '</w:p>'
                   for i, p in enumerate(paragraphs))
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("[Content_Types].xml", CT)
        z.writestr("_rels/.rels", RELS)
        z.writestr("word/document.xml", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document '
                   f'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>{body}</w:body></w:document>')


CH1 = ["Chapter 1: The Start", "It began on a quiet morning.", "Nobody expected the letter."]
CH2 = ["Chapter 2: The Letter", "The letter was short.", "It said only: come home."]


class Outcome(unittest.TestCase):
    def test_the_report_line_decides_never_the_exit_status_alone(self):
        rep = lambda line: f"PUBLISHING CHECKER REPORT\nRESULT: {line} - headline\n...\n\nRESULT: {line}\n"
        self.assertEqual(logic.checker_outcome(0, rep("PASS")), ("PASS", True))
        self.assertEqual(logic.checker_outcome(0, rep("PASS (LIMITED COVERAGE)")), ("PASS (LIMITED COVERAGE)", False))
        self.assertEqual(logic.checker_outcome(1, rep("DIFFERENCES")), ("DIFFERENCES", False))
        self.assertEqual(logic.checker_outcome(2, rep("ERROR")), ("ERROR - CHECK INCOMPLETE", False))
        self.assertEqual(logic.checker_outcome(9, ""), ("ERROR (exit 9)", False))
        # exit 0 with no RESULT line (an older or broken checker): not a certifiable pass
        self.assertEqual(logic.checker_outcome(0, "Report saved"), ("PASS (COVERAGE NOT REPORTED)", False))
        # exit 0 contradicting the report: treated as an incomplete check
        r, full = logic.checker_outcome(0, rep("DIFFERENCES"))
        self.assertFalse(full)
        self.assertTrue(r.startswith("ERROR - CHECK INCOMPLETE"))
        # the saved report counts when stdout was lost
        self.assertEqual(logic.checker_outcome(0, "", rep("PASS (LIMITED COVERAGE)")), ("PASS (LIMITED COVERAGE)", False))


class Book(unittest.TestCase):
    """A synthetic book with two accepted chapters, an accepted manuscript and a chapter list."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "app").mkdir()
        self.cfg = db.load_config(self.root / "app")
        self.cfg["roots"] = {}
        self.con = db.connect(self.cfg)
        self.addCleanup(self.con.close)
        self.con.execute("INSERT INTO books(code,title) VALUES('AAA','Alpha')")
        self.vault = Path(self.cfg["_data"]) / "vault" / "AAA"
        self.vault.mkdir(parents=True)
        self.accept("C1", "c1.docx", CH1)
        self.accept("C2", "c2.docx", CH2)
        logic.set_expected_parts(self.con, "AAA", "C1, C2")
        self.con.commit()

    def accept(self, unit, name, paragraphs, comment_after=None):
        p = self.vault / name
        docx(p, paragraphs, comment_after)
        self.con.execute("UPDATE accepted SET superseded_at='now' WHERE code='AAA' AND unit=? AND superseded_at IS NULL", (unit,))
        self.con.execute("INSERT INTO accepted(code,unit,sha256,src_name,vault_path,first_line,accepted_at) VALUES(?,?,?,?,?,?,?)",
                         ("AAA", unit, hashlib.sha256(p.read_bytes()).hexdigest(), name, str(p), paragraphs[0], "2026-11-05 09:00"))
        self.con.commit()

    def checker(self):
        d = self.root / "fake-checker"
        (d / "publishing_checker").mkdir(parents=True, exist_ok=True)
        (d / "publishing_checker" / "__init__.py").write_text("")
        (d / "publishing_checker" / "__main__.py").write_text(FAKE)
        return str(d)


class RunCheck(Book):
    def run_fake(self, line, code):
        self.cfg["publishing_checker_dir"] = self.checker()
        with patch.dict(os.environ, {"FAKE_RESULT": line, "FAKE_EXIT": str(code)}):
            return logic.run_check(self.con, self.cfg, "AAA")

    def stored(self):
        return self.con.execute("SELECT result, certified, exit_code FROM checks ORDER BY id DESC LIMIT 1").fetchone()

    def test_full_pass_is_certified(self):
        self.accept("M", "m.docx", CH1 + CH2)
        r = self.run_fake("PASS", 0)
        self.assertEqual((r["result"], r["certified"], r["checker_result"]), ("PASS", True, "PASS"))
        self.assertEqual(tuple(self.stored()), ("PASS", 1, 0))

    def test_limited_coverage_passes_but_is_not_certified(self):
        self.accept("M", "m.docx", CH1 + CH2)
        r = self.run_fake("PASS (LIMITED COVERAGE)", 0)
        self.assertFalse(r["certified"])
        self.assertTrue(r["result"].startswith("PASS (LIMITED COVERAGE) - NOT CERTIFIED"))
        self.assertEqual(self.stored()["certified"], 0)
        self.assertEqual(json.loads(self.con.execute("SELECT inputs FROM checks").fetchone()[0])["checker_result"], "PASS (LIMITED COVERAGE)")

    def test_failures_and_unreported_coverage_are_not_certified(self):
        self.accept("M", "m.docx", CH1 + CH2)
        for line, code, want in (("DIFFERENCES", 1, "DIFFERENCES"), ("ERROR", 2, "ERROR - CHECK INCOMPLETE"), ("", 0, logic.UNREPORTED_TEXT)):
            r = self.run_fake(line, code)
            self.assertEqual((r["result"], r["certified"]), (want, False), line)

    def test_the_dashboard_shows_three_different_states(self):
        self.accept("M", "m.docx", CH1 + CH2)
        web._con, web._cfg = self.con, self.cfg
        looks = {}
        for line, code in (("PASS", 0), ("PASS (LIMITED COVERAGE)", 0), ("DIFFERENCES", 1)):
            self.run_fake(line, code)
            html = web.book_page("AAA")
            newest = html[html.index("<h2>Publishing Checker</h2>"):]
            newest = newest[newest.index("<div class='small'>"):]
            newest = newest[:newest.index("</div>")]
            looks[line] = newest
        self.assertIn("class='ok'", looks["PASS"])
        self.assertIn("certified complete", looks["PASS"])
        self.assertIn("class='warn'", looks["PASS (LIMITED COVERAGE)"])
        self.assertNotIn("certified complete", looks["PASS (LIMITED COVERAGE)"])
        self.assertIn("NOT CERTIFIED", looks["PASS (LIMITED COVERAGE)"])
        self.assertIn("class='bad'", looks["DIFFERENCES"])

    def test_an_old_limited_pass_stored_as_certified_is_withdrawn_once(self):
        reports = Path(self.cfg["_data"]) / "reports"
        reports.mkdir(parents=True)
        rows = {}
        for name, line in (("limited", "PASS (LIMITED COVERAGE)"), ("full", "PASS")):
            p = reports / f"{name}.txt"
            p.write_text(f"PUBLISHING CHECKER REPORT\n\nRESULT: {line}\n", encoding="utf-8")
            rows[name] = self.con.execute("INSERT INTO checks(code,kind,at,result,exit_code,report_path,inputs,certified,problems) "
                                          "VALUES('AAA','Publishing Checker','then','PASS',0,?,'{}',1,'[]')", (str(p),)).lastrowid
        outside = self.root / "elsewhere.txt"
        outside.write_text("RESULT: PASS (LIMITED COVERAGE)\n", encoding="utf-8")
        rows["outside"] = self.con.execute("INSERT INTO checks(code,kind,at,result,exit_code,report_path,inputs,certified,problems) "
                                           "VALUES('AAA','Publishing Checker','then','PASS',0,?,'{}',1,'[]')", (str(outside),)).lastrowid
        self.con.commit()
        self.assertEqual(logic.recheck_old_certifications(self.con, self.cfg), 1)
        cert = {k: self.con.execute("SELECT certified FROM checks WHERE id=?", (v,)).fetchone()[0] for k, v in rows.items()}
        self.assertEqual(cert, {"limited": 0, "full": 1, "outside": 1})   # a report outside the data folder is not read
        self.assertEqual(logic.recheck_old_certifications(self.con, self.cfg), 0)   # once only


@unittest.skipUnless(HAS_REAL_CHECKER, f"Publishing Checker not found at {REAL_CHECKER} (set PUBLISHING_CHECKER_DIR)")
class RealChecker(Book):
    """The actual Publishing Checker, end to end: its exit status and RESULT line as Book Command Center reads them."""

    def setUp(self):
        super().setUp()
        self.cfg["publishing_checker_dir"] = REAL_CHECKER

    def test_full_limited_and_failed_checks_stay_distinct(self):
        self.accept("M", "m.docx", CH1 + CH2)
        full = logic.run_check(self.con, self.cfg, "AAA")
        self.accept("M", "m2.docx", CH1 + CH2, comment_after=4)
        limited = logic.run_check(self.con, self.cfg, "AAA")
        self.accept("M", "m3.docx", CH1 + ["Chapter 2: The Letter", "The letter was long.", "It said only: come home."])
        failed = logic.run_check(self.con, self.cfg, "AAA")
        self.assertEqual((full["checker_result"], full["certified"]), ("PASS", True), full.get("stdout"))
        self.assertEqual((limited["checker_result"], limited["certified"]), ("PASS (LIMITED COVERAGE)", False), limited.get("stdout"))
        self.assertEqual((failed["checker_result"], failed["certified"]), ("DIFFERENCES", False), failed.get("stdout"))
        codes = [r[0] for r in self.con.execute("SELECT exit_code FROM checks ORDER BY id")]
        self.assertEqual(codes, [0, 0, 1])   # the checker's exit-code contract, unchanged


class CleanCheckout(unittest.TestCase):
    """seed/books.json is personal and not in the repository: starting without it must work."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_seed_without_a_catalog_starts_empty_and_imports_it_later(self):
        (self.root / "app").mkdir()
        cfg = db.load_config(self.root / "app")
        con = db.connect(cfg)
        self.addCleanup(con.close)
        missing = self.root / "seed" / "books.json"
        with patch.object(seed, "SEED", missing):
            self.assertEqual(seed.seed(con), 0)
            self.assertEqual(seed.seed(con), 0)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM books").fetchone()[0], 0)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM events WHERE action='no starting catalog'").fetchone()[0], 1)
        missing.parent.mkdir()
        missing.write_text(json.dumps({"books": [{"code": "AAA", "title": "Alpha", "stage": "drafting"}]}), encoding="utf-8")
        with patch.object(seed, "SEED", missing):
            self.assertEqual(seed.seed(con), 1)            # put in place later: imported then
        self.assertEqual(con.execute("SELECT title FROM books WHERE code='AAA'").fetchone()[0], "Alpha")

    @unittest.skipIf((APP / "seed" / "books.json").exists(), "this checkout has the private catalog")
    def test_the_program_starts_from_a_clean_checkout(self):
        (self.root / "app").mkdir()
        p = subprocess.run([sys.executable, "-m", "bookcc", "status"], cwd=str(APP), capture_output=True, text=True, timeout=120,
                           env=dict(os.environ, BCC_APP_DIR=str(self.root / "app")))
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("No Book Catalog found", p.stdout)
        self.assertNotIn("Traceback", p.stderr)


if __name__ == "__main__":
    unittest.main()
