"""Publishing Checker coverage: FULL PASS, LIMITED COVERAGE and failure stay distinct, and a clean checkout starts.
Synthetic data only. The checker is a stand-in program that writes a chosen report and exits with a chosen status, so the
exit-status contract (0 for BOTH kinds of pass) is tested exactly, plus an optional run against the real Publishing Checker."""
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from bookcc import db, logic, seed, web

STUB = '''import os, sys
a = sys.argv[1:]
rpt = a[a.index("--save-report") + 1]
open(rpt, "w", encoding="utf-8").write(os.environ.get("STUB_REPORT", "RESULT: PASS") + "\\n")
sys.exit(int(os.environ.get("STUB_EXIT", "0")))
'''


class Interpret(unittest.TestCase):
    """The exit status alone cannot tell the two passes apart; the report's last RESULT line can."""
    CASES = [
        (0, "head\nRESULT: PASS", "PASS", "full"),
        (0, "head\nRESULT: PASS (LIMITED COVERAGE)\n", "PASS (LIMITED COVERAGE)", "limited"),
        (1, "RESULT: DIFFERENCES", "DIFFERENCES", "none"),
        (2, "RESULT: ERROR", "ERROR - CHECK INCOMPLETE", "none"),
        (3, "", "ERROR (exit 3)", "none"),
    ]

    def test_documented_results(self):
        for code, text, want, cov in self.CASES:
            with self.subTest(code=code, text=text):
                self.assertEqual(logic.interpret_checker(code, text), (want, cov))

    def test_an_earlier_pass_line_cannot_override_the_last_line(self):
        r, cov = logic.interpret_checker(0, "RESULT: PASS\nmore\nRESULT: PASS (LIMITED COVERAGE)")
        self.assertEqual((r, cov), ("PASS (LIMITED COVERAGE)", "limited"))

    def test_exit_zero_with_no_or_unknown_result_line_is_not_a_pass(self):
        for text in ("", "all good", "RESULT: DIFFERENCES", "RESULT: PASSED", "result: pass"):
            with self.subTest(text=text):
                r, cov = logic.interpret_checker(0, text)
                self.assertEqual(cov, "none")
                self.assertTrue(r.startswith("ERROR"), r)

    def test_exit_one_with_a_pass_line_is_an_error_not_a_pass(self):
        r, cov = logic.interpret_checker(1, "RESULT: PASS")
        self.assertEqual(cov, "none")
        self.assertTrue(r.startswith("ERROR"))

    def test_stdout_is_used_only_when_the_report_has_no_result(self):
        self.assertEqual(logic.interpret_checker(0, "", "x\nRESULT: PASS (LIMITED COVERAGE)"), ("PASS (LIMITED COVERAGE)", "limited"))


class EndToEnd(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.cfg = {"_data": str(root / "data")}
        self.checker = root / "checker"
        (self.checker / "publishing_checker").mkdir(parents=True)
        (self.checker / "publishing_checker" / "__main__.py").write_text(STUB, encoding="utf-8")
        (self.checker / "publishing_checker" / "__init__.py").write_text("", encoding="utf-8")
        self.cfg["publishing_checker_dir"] = str(self.checker)
        self.con = db.connect(self.cfg)
        self.addCleanup(self.con.close)                     # before the folder is removed (Windows)
        self.con.execute("INSERT INTO books(code,title) VALUES('TST','Synthetic book')")
        import hashlib
        ms = Path(self.cfg["_data"]) / "vault" / "TST" / "m.txt"
        ms.parent.mkdir(parents=True, exist_ok=True)
        ms.write_bytes(b"synthetic manuscript")
        self.con.execute("INSERT INTO accepted(code,unit,sha256,vault_path,accepted_at) VALUES('TST','M',?,?,?)",
                         (hashlib.sha256(b"synthetic manuscript").hexdigest(), str(ms), "2026-01-01"))
        self.con.commit()
        self.problems = []

    def run_stub(self, exit_code, report, problems=None):
        manifest = {"path": str(Path(self.tmp.name) / "manifest.json"), "chapters": 1, "problems": problems or []}
        env = {"STUB_EXIT": str(exit_code), "STUB_REPORT": report}
        with patch.object(logic, "build_manifest", return_value=manifest), patch.dict(os.environ, env):
            return logic.run_check(self.con, self.cfg, "TST")

    def test_full_pass_is_certified(self):
        r = self.run_stub(0, "RESULT: PASS")
        self.assertEqual((r["result"], r["certified"], r["coverage"]), ("PASS", True, "full"))

    def test_limited_coverage_pass_is_not_certified_and_says_why(self):
        r = self.run_stub(0, "Not covered by this PASS\nRESULT: PASS (LIMITED COVERAGE)")
        self.assertFalse(r["certified"])
        self.assertEqual(r["coverage"], "limited")
        self.assertIn("LIMITED COVERAGE", r["result"])
        self.assertIn("NOT CERTIFIED", r["result"])
        row = self.con.execute("SELECT * FROM checks ORDER BY id DESC LIMIT 1").fetchone()
        self.assertEqual((row["certified"], row["exit_code"]), (0, 0))
        self.assertEqual(logic.check_coverage(row), "limited")

    def test_full_pass_with_an_incomplete_chapter_list_is_still_not_certified(self):
        r = self.run_stub(0, "RESULT: PASS", problems=["Parts on the chapter list but not accepted yet: C3"])
        self.assertFalse(r["certified"])
        self.assertIn("NOT CERTIFIED", r["result"])

    def test_limited_coverage_with_incomplete_inputs_mentions_both(self):
        r = self.run_stub(0, "RESULT: PASS (LIMITED COVERAGE)", problems=["x"])
        self.assertFalse(r["certified"])
        self.assertIn("inputs are also incomplete", r["result"])

    def test_differences_and_error_are_not_certified(self):
        d = self.run_stub(1, "RESULT: DIFFERENCES")
        e = self.run_stub(2, "RESULT: ERROR")
        self.assertEqual((d["result"], d["certified"]), ("DIFFERENCES", False))
        self.assertEqual((e["result"], e["certified"]), ("ERROR - CHECK INCOMPLETE", False))

    def test_the_three_outcomes_read_differently_on_the_dashboard(self):
        shown = {}
        for name, code, rep in (("full", 0, "RESULT: PASS"), ("limited", 0, "RESULT: PASS (LIMITED COVERAGE)"), ("fail", 1, "RESULT: DIFFERENCES")):
            self.run_stub(code, rep)
            c = self.con.execute("SELECT * FROM checks ORDER BY id DESC LIMIT 1").fetchone()
            shown[name] = (c["result"], logic.check_coverage(c), c["certified"])
        self.assertEqual(len({v[0] for v in shown.values()}), 3, shown)
        self.assertEqual([shown[k][2] for k in ("full", "limited", "fail")], [1, 0, 0])

    def test_a_check_stored_before_coverage_was_recorded_is_judged_from_its_report(self):
        rpt = Path(self.tmp.name) / "old report.txt"
        rpt.write_text("x\nRESULT: PASS (LIMITED COVERAGE)\n", encoding="utf-8")
        self.con.execute("INSERT INTO checks(code,kind,at,result,exit_code,report_path,inputs,certified,problems) VALUES('TST','Publishing Checker','t','PASS',0,?,'{}',1,'[]')", (str(rpt),))
        c = self.con.execute("SELECT * FROM checks ORDER BY id DESC LIMIT 1").fetchone()
        self.assertEqual(c["certified"], 1)
        self.assertEqual(logic.check_coverage(c), "limited")   # the old flag said certified; the report says otherwise

    @unittest.skipUnless(os.environ.get("PUBLISHING_CHECKER_DIR"), "set PUBLISHING_CHECKER_DIR to a real Publishing Checker checkout to run this")
    def test_against_the_real_publishing_checker_both_passes_exit_zero_and_are_told_apart(self):
        """The premise of the fix, checked against the real product: a plain PASS and a LIMITED COVERAGE pass both exit 0."""
        real = os.environ["PUBLISHING_CHECKER_DIR"]
        import importlib.util
        spec = importlib.util.spec_from_file_location("pc_docx_builder", Path(real) / "tests" / "docx_builder.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)   # the checker's own synthetic Word-file builder
        DOC_RELS, make_docx = mod.DOC_RELS, mod.make_docx
        d = Path(self.tmp.name)
        lines = ["Chapter 1: Morning", "Anna opened the shutters.", "The ferry was late."]
        (d / "c1.txt").write_text("\n\n".join(lines[1:]) + "\n", encoding="utf-8")
        man = d / "m.json"
        man.write_text(json.dumps({"manifest_version": 1, "title": "t", "sources_include_heading": False,
                                   "chapters": [{"heading": lines[0], "source": "c1.txt", "protected": False}]}), encoding="utf-8")
        w = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
        hdr = f'<w:hdr {w}><w:p><w:r><w:t>RUNNING HEAD</w:t></w:r></w:p></w:hdr>'
        rels = DOC_RELS.replace("</Relationships>", '<Relationship Id="rId9" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/header" Target="header1.xml"/></Relationships>')
        make_docx(d / "plain.docx", lines)
        make_docx(d / "limited.docx", lines, doc_rels=rels, extra_parts={"word/header1.xml": hdr})
        out = {}
        for name in ("plain", "limited"):
            p = subprocess.run([sys.executable, "-m", "publishing_checker", str(man), str(d / f"{name}.docx"), "--save-report", str(d / f"{name}.txt")],
                               cwd=real, capture_output=True, text=True)
            out[name] = (p.returncode, logic.interpret_checker(p.returncode, (d / f"{name}.txt").read_text(encoding="utf-8")))
        self.assertEqual(out["plain"], (0, ("PASS", "full")))
        self.assertEqual(out["limited"], (0, ("PASS (LIMITED COVERAGE)", "limited")))   # the same exit status, a different result


class CleanCheckout(unittest.TestCase):
    """A fresh checkout has no private seed/books.json. The program must start and say so, not crash."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cfg = {"_data": str(Path(self.tmp.name) / "data")}
        self.con = db.connect(self.cfg)
        self.addCleanup(self.con.close)                     # before the folder is removed (Windows)
        self.missing = Path(self.tmp.name) / "nope" / "books.json"

    def test_seed_without_the_file_starts_with_an_empty_catalog_and_says_so(self):
        with patch.dict(os.environ, {"BCC_SEED": str(self.missing)}):
            self.assertTrue(seed.seed_missing())
            self.assertEqual(seed.seed(self.con), 0)
            self.assertEqual(seed.seed(self.con), 0)   # and again: no crash, no duplicate note
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM books").fetchone()[0], 0)
        notes = self.con.execute("SELECT note FROM events WHERE action='no starting catalog file'").fetchall()
        self.assertEqual(len(notes), 1)
        self.assertIn("seed/books.example.json", notes[0][0])
        self.assertFalse(db.meta_get(self.con, "seeded"), "the first real import must still happen when the file arrives")

    def test_the_catalog_is_picked_up_when_the_file_arrives_later(self):
        with patch.dict(os.environ, {"BCC_SEED": str(self.missing)}):
            seed.seed(self.con)
        example = Path(seed.EXAMPLE)
        with patch.dict(os.environ, {"BCC_SEED": str(example)}):
            n = seed.seed(self.con)
        self.assertEqual(n, 2)
        self.assertEqual(sorted(r[0] for r in self.con.execute("SELECT code FROM books")), ["EXB", "EXC"])

    def test_the_dashboard_explains_an_empty_catalog(self):
        web._con, web._cfg = self.con, self.cfg
        with patch.dict(os.environ, {"BCC_SEED": str(self.missing)}):
            html = web.home()
        self.assertIn("No books yet", html if isinstance(html, str) else html[0] if isinstance(html, tuple) else str(html))

    def test_the_command_line_starts_and_prints_the_note(self):
        from bookcc import cli
        app = Path(self.tmp.name) / "app"
        app.mkdir()
        buf = io.StringIO()
        with patch.dict(os.environ, {"BCC_APP_DIR": str(app), "BCC_SEED": str(self.missing)}), redirect_stdout(buf):
            try:
                cli.main(["folders"])
            except SystemExit:
                pass
        self.assertIn("starting catalog", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
