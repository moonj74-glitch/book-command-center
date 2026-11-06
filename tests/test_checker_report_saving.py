"""Publishing Checker refuses to save a report into a folder other accounts can change (it exits 2 and says
REPORT NOT SAVED). Book Command Center keeps its reports folder private and, if a report still cannot be saved,
says so instead of "check incomplete" with a link to a file that does not exist. Synthetic data only."""
import hashlib
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bookcc import db, logic

NO_SAVE_STUB = '''import sys
print("PUBLISHING CHECKER REPORT\\nRESULT: PASS")
print("REPORT NOT SAVED: Could not safely save the report: Choose a private report directory/file owned by your account, without other writers.", file=sys.stderr)
sys.exit(2)
'''


class ReportSaving(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.cfg = {"_data": str(self.root / "data")}
        self.con = db.connect(self.cfg)
        self.addCleanup(self.con.close)                     # before the folder is removed (Windows)
        self.con.execute("INSERT INTO books(code,title) VALUES('TST','Synthetic book')")
        book = b"Chapter 1\n\nThe ferry was late again.\n"
        ms = Path(self.cfg["_data"]) / "vault" / "TST" / "m.txt"
        ms.parent.mkdir(parents=True, exist_ok=True)
        ms.write_bytes(book)
        self.con.execute("INSERT INTO accepted(code,unit,sha256,vault_path,accepted_at) VALUES('TST','M',?,?,?)",
                         (hashlib.sha256(book).hexdigest(), str(ms), "2026-01-01"))
        self.con.commit()
        (self.root / "c1.txt").write_text("The ferry was late again.\n", encoding="utf-8")
        self.manifest = {"path": str(self.root / "manifest.json"), "chapters": 1, "problems": []}
        Path(self.manifest["path"]).write_text(json.dumps({"manifest_version": 1, "sources_include_heading": False,
            "chapters": [{"heading": "Chapter 1", "source": "c1.txt", "protected": False}]}), encoding="utf-8")

    def run_with(self, checker_dir):
        self.cfg["publishing_checker_dir"] = str(checker_dir)
        with patch.object(logic, "build_manifest", return_value=self.manifest):
            return logic.run_check(self.con, self.cfg, "TST")

    def test_an_unsaved_report_is_explained_and_never_certified(self):
        stub = self.root / "stub"
        (stub / "publishing_checker").mkdir(parents=True)
        (stub / "publishing_checker" / "__init__.py").write_text("", encoding="utf-8")
        (stub / "publishing_checker" / "__main__.py").write_text(NO_SAVE_STUB, encoding="utf-8")
        r = self.run_with(stub)
        self.assertFalse(r["certified"])
        self.assertEqual(r["coverage"], "none")
        self.assertTrue(r["result"].startswith("ERROR - REPORT NOT SAVED"), r["result"])
        self.assertIn("Choose a private report directory", r["result"])
        self.assertIsNone(r["report"])                       # no link to a file that was never written
        row = self.con.execute("SELECT * FROM checks ORDER BY id DESC LIMIT 1").fetchone()
        self.assertEqual((row["certified"], row["exit_code"]), (0, 2))
        self.assertEqual(logic.check_coverage(row), "unknown")

    @unittest.skipUnless(os.name == "posix", "POSIX folder permissions")
    @unittest.skipUnless(os.environ.get("PUBLISHING_CHECKER_DIR"), "set PUBLISHING_CHECKER_DIR to a real Publishing Checker checkout to run this")
    def test_the_real_checker_can_save_into_a_reports_folder_that_was_group_writable(self):
        reports = Path(self.cfg["_data"]) / "reports"
        reports.mkdir(parents=True)
        os.chmod(reports, 0o775)                              # as a group-writable umask would leave it
        r = self.run_with(os.environ["PUBLISHING_CHECKER_DIR"])
        self.assertEqual((r["result"], r["certified"], r["coverage"]), ("PASS", True, "full"), r.get("stderr"))
        self.assertTrue(Path(r["report"]).read_text(encoding="utf-8").rstrip().endswith("RESULT: PASS"))
        self.assertEqual(stat.S_IMODE(os.stat(reports).st_mode) & 0o077, 0)


if __name__ == "__main__":
    unittest.main()
