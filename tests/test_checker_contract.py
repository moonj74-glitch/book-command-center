"""Publishing Checker's result contract, and starting without the private catalog.

Publishing Checker exits 0 for both "PASS" and "PASS (LIMITED COVERAGE)"; only the report's last
"RESULT:" line tells them apart. A limited-coverage pass must never be recorded as certified.
Uses only synthetic data and Publishing Checker's own example files (no manuscripts or catalog).
Run: py -3 -m unittest tests.test_checker_contract
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))

from bookcc import logic, seed as seedmod          # noqa: E402
from bookcc.db import connect, load_config, meta_get  # noqa: E402

# A Publishing Checker checkout: PUBLISHING_CHECKER_DIR, or one next to this repository.
CHECKER = os.environ.get("PUBLISHING_CHECKER_DIR") or str(APP.parent / "publishing-checker")
HAVE_CHECKER = os.path.isdir(os.path.join(CHECKER, "publishing_checker")) and os.path.isdir(os.path.join(CHECKER, "example"))


class Verdicts(unittest.TestCase):
    """The exact last lines Publishing Checker 1.5.0 writes (publishing_checker/report.py)."""

    def test_full_pass_is_the_only_certifiable_result(self):
        self.assertEqual(logic.checker_verdict(0, "...\nRESULT: PASS\n"), "PASS")
        self.assertEqual(logic.check_outcome("PASS", []), ("PASS", True))

    def test_limited_coverage_is_a_distinct_uncertified_state(self):
        report = ("RESULT: PASS (LIMITED COVERAGE) - the supported text matches, but some content was not checked\n"
                  "...\nRESULT: PASS (LIMITED COVERAGE)\n")
        verdict = logic.checker_verdict(0, report)
        self.assertEqual(verdict, "PASS (LIMITED COVERAGE)")
        result, certified = logic.check_outcome(verdict, [])
        self.assertFalse(certified)
        self.assertTrue(result.startswith("NOT CERTIFIED: PASS (LIMITED COVERAGE)"))

    def test_exit_zero_without_a_result_line_is_not_a_pass(self):
        verdict = logic.checker_verdict(0, "", "something unexpected")
        result, certified = logic.check_outcome(verdict, [])
        self.assertFalse(certified)
        self.assertIn("result is unknown", result)

    def test_failures_and_errors_keep_the_exit_code_contract(self):
        self.assertEqual(logic.checker_verdict(1, "RESULT: DIFFERENCES"), "DIFFERENCES")
        self.assertEqual(logic.checker_verdict(2, "RESULT: ERROR"), "ERROR - CHECK INCOMPLETE")
        self.assertEqual(logic.checker_verdict(9, ""), "ERROR (exit 9)")
        for v in ("DIFFERENCES", "ERROR - CHECK INCOMPLETE"):
            self.assertEqual(logic.check_outcome(v, []), (v, False))

    def test_full_pass_with_incomplete_inputs_stays_uncertified(self):
        result, certified = logic.check_outcome("PASS", ["Chapters found but not accepted yet: 3"])
        self.assertFalse(certified)
        self.assertIn("inputs are incomplete", result)


@unittest.skipUnless(HAVE_CHECKER, f"needs a Publishing Checker checkout at {CHECKER} (or set PUBLISHING_CHECKER_DIR)")
class RealChecker(unittest.TestCase):
    """Runs the real Publishing Checker the way run_check does, on its own example book."""

    def run_checker(self, manuscript: Path, tmp: Path):
        rpt = tmp / f"{manuscript.stem}-report.txt"
        proc = subprocess.run([sys.executable, "-m", "publishing_checker", str(tmp / "example" / "manifest.json"), str(manuscript),
                               "--save-report", str(rpt)], cwd=CHECKER, capture_output=True, text=True, timeout=600)
        return logic.checker_verdict(proc.returncode, rpt.read_text(encoding="utf-8") if rpt.exists() else "", proc.stdout), proc.returncode

    def test_full_pass_limited_coverage_and_differences_are_distinct(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            shutil.copytree(Path(CHECKER) / "example", tmp / "example")
            clean = tmp / "example" / "assembled_clean.docx"
            # The same book with one picture added to its text: the text still matches, but the picture is content the
            # checker cannot compare, so it must say PASS (LIMITED COVERAGE) (as in Publishing Checker's own tests).
            limited = tmp / "example" / "assembled_with_picture.docx"
            with zipfile.ZipFile(clean) as zin, zipfile.ZipFile(limited, "w", zipfile.ZIP_DEFLATED) as zout:
                for item in zin.infolist():
                    data = zin.read(item.filename)
                    if item.filename == "word/document.xml":
                        data = data.replace(b"</w:p>", b"<w:r><w:drawing/></w:r></w:p>", 1)
                    zout.writestr(item, data)
            outcomes = {}
            for name, path in (("clean", clean), ("limited", limited), ("problems", tmp / "example" / "assembled_with_problems.txt")):
                verdict, code = self.run_checker(path, tmp)
                outcomes[name] = (verdict, code, *logic.check_outcome(verdict, []))
            self.assertEqual(outcomes["clean"][:2], ("PASS", 0))
            self.assertTrue(outcomes["clean"][3])
            self.assertEqual(outcomes["limited"][:2], ("PASS (LIMITED COVERAGE)", 0))   # same exit code as a full pass
            self.assertFalse(outcomes["limited"][3])
            self.assertEqual(outcomes["problems"][:2], ("DIFFERENCES", 1))
            self.assertFalse(outcomes["problems"][3])
            self.assertEqual(len({o[2] for o in outcomes.values()}), 3, "three distinct results for the dashboard")


class StartsWithoutCatalog(unittest.TestCase):
    """The private catalog (seed/books.json) is not in the repository: a clean checkout must still start."""

    def test_missing_catalog_starts_an_empty_register_and_says_so_once(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            app = tmp / "app"
            app.mkdir()
            (app / "config.json").write_text(json.dumps({"roots": {}, "data_dir": str(tmp / "data"),
                                                         "export_dir": str(tmp / "data" / "export")}), encoding="utf-8")
            cfg = load_config(app)
            con = connect(cfg)
            with mock.patch.object(seedmod, "SEED", tmp / "no-such-dir" / "books.json"):
                self.assertEqual(seedmod.seed(con), 0)
                self.assertEqual(seedmod.seed(con), 0)                      # a second start is just as quiet
            self.assertEqual(con.execute("SELECT COUNT(*) FROM books").fetchone()[0], 0)
            self.assertIsNone(meta_get(con, "seeded"))                    # the catalog can still be imported later
            self.assertEqual(con.execute("SELECT COUNT(*) FROM events WHERE action='no starting catalog'").fetchone()[0], 1)
            con.close()


if __name__ == "__main__":
    unittest.main()
