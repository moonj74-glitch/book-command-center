"""0.4.13: production results kept separate (Pitch and Plan v2 §5.5): EPUBCheck, Jason's reading inspection and his release
approval of one exact file, beside source fidelity. No result opens another. Synthetic files; EPUBCheck itself is mocked."""
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))

from bookcc import logic, production, web                   # noqa: E402
from tests.fixture import make_docx                         # noqa: E402
from tests.test_release_0412 import C1, C2, FidelityBase, make_epub   # noqa: E402

FINE = {k: "fine" for k, _ in production.INSPECTION}
PASS = "Validating using EPUB version 3.3 rules.\nNo errors or warnings detected.\nMessages: 0 fatals / 0 errors / 1 warning / 0 infos\nEPUBCheck completed\n"
FAIL = "ERROR(RSC-005): book.epub/OEBPS/c0.xhtml(1,1): Error while parsing file\nMessages: 0 fatals / 2 errors / 0 warnings / 0 infos\n"


class Production(FidelityBase):
    def setUp(self):
        super().setUp()
        jar = Path(self.tmp.name) / "epubcheck.jar"
        jar.write_bytes(b"stand-in")
        self.cfg["epubcheck_jar"] = str(jar)
        self.f = self.epub([C1, C2])

    def epubcheck(self, out, f=None):
        done = subprocess.CompletedProcess([], 0, stdout="EPUBCheck v5.1.0\n" + out, stderr="")
        with mock.patch.object(production.subprocess, "run", return_value=done) as run:
            r = production.run_epubcheck(self.con, self.cfg, f or self.f)
        self.assertEqual(run.call_args[0][0][:3], ["java", "-jar", self.cfg["epubcheck_jar"]])
        return r

    def approve(self, **kw):
        return production.approve(self.con, self.cfg, self.f, "ready", **kw)

    def test_all_four_results_then_approval_which_lapses_when_a_part_changes(self):
        r = self.epubcheck(PASS)
        self.assertEqual((r["result"], r["version"], r["warnings"]), ("pass", "5.1.0", 1))
        production.record_inspection(self.con, self.cfg, self.f, FINE)
        rid = self.approve()
        st = production.status(self.con, self.f)
        self.assertEqual((st["release"]["id"], st["release_current"]), (rid, True))
        make_docx(self.book / "EXB C2v4 - Middles.docx", C2[:2] + ["A new closing paragraph."])
        self.scan()
        logic.accept(self.con, self.cfg, self.row("EXB C2v4 - Middles.docx")["id"], "newer")
        st = production.status(self.con, self.f)
        self.assertFalse(st["release_current"])
        self.assertIn("changed since it was approved", st["release_lapsed"])

    def test_no_result_stands_in_for_another(self):
        with self.assertRaises(ValueError) as ex:
            self.approve()
        self.assertIn("EPUBCheck hasn't been run", str(ex.exception))
        self.assertIn("reading inspection hasn't been recorded", str(ex.exception))
        self.epubcheck(FAIL)
        production.record_inspection(self.con, self.cfg, self.f, FINE)
        with self.assertRaises(ValueError) as ex:
            self.approve()
        self.assertIn("EPUBCheck hasn't passed", str(ex.exception))
        self.epubcheck(PASS)
        production.record_inspection(self.con, self.cfg, self.f, dict(FINE, notes="problem"), "note 4 goes nowhere")
        with self.assertRaisesRegex(ValueError, "reading inspection found problems"):
            self.approve()

    def test_a_file_whose_text_differs_cannot_be_approved(self):
        self.f = self.epub([C1, C2[:2]], "EXB - short.epub")
        self.epubcheck(PASS)
        production.record_inspection(self.con, self.cfg, self.f, FINE)
        with self.assertRaisesRegex(ValueError, "source fidelity: the text differs"):
            self.approve()

    def test_punctuation_differences_need_jasons_tick(self):
        self.f = self.epub([[C1[0].replace(":", "")] + C1[1:], C2], "EXB - minor.epub")
        self.epubcheck(PASS)
        production.record_inspection(self.con, self.cfg, self.f, FINE)
        with self.assertRaisesRegex(ValueError, "tick the box"):
            self.approve()
        self.approve(accept_minor=True)
        self.assertTrue(production.status(self.con, self.f)["release_current"])

    def test_results_belong_to_the_exact_file(self):
        self.epubcheck(PASS)
        production.record_inspection(self.con, self.cfg, self.f, FINE)
        make_epub(self.book / self.f["name"], [C1, C2, ["About the author"]])          # edited after the scan
        with self.assertRaisesRegex(ValueError, "changed since the last scan"):
            self.approve()
        self.scan()
        f2 = self.row(self.f["name"])
        st = production.status(self.con, f2)
        self.assertEqual((st["format"], st["inspection"]), (None, None))              # the new version starts with nothing

    def test_an_approval_of_an_earlier_version_shows_as_lapsed(self):
        self.epubcheck(PASS)
        production.record_inspection(self.con, self.cfg, self.f, FINE)
        self.approve()
        make_epub(self.book / self.f["name"], [C1, C2, ["About the author, now longer"]])
        self.scan()
        st = production.status(self.con, self.row(self.f["name"]))
        self.assertEqual(st["release_current"], False)
        self.assertIn("the file changed", st["release_lapsed"])

    def test_inspection_rules(self):
        with self.assertRaisesRegex(ValueError, "Answer every item"):
            production.record_inspection(self.con, self.cfg, self.f, dict(FINE, order=None))
        with self.assertRaisesRegex(ValueError, "Say what the problem is"):
            production.record_inspection(self.con, self.cfg, self.f, dict(FINE, images="problem"))

    def test_epubcheck_not_set_up_or_unreadable_records_nothing(self):
        self.cfg["epubcheck_jar"] = None
        with self.assertRaisesRegex(ValueError, "isn't set up"):
            production.run_epubcheck(self.con, self.cfg, self.f)
        self.cfg["epubcheck_jar"] = str(Path(self.tmp.name) / "epubcheck.jar")
        with self.assertRaisesRegex(ValueError, "couldn't be read"):
            self.epubcheck("java.lang.OutOfMemoryError")
        with mock.patch.object(production.subprocess, "run", side_effect=FileNotFoundError):
            with self.assertRaisesRegex(ValueError, "Java isn't installed"):
                production.run_epubcheck(self.con, self.cfg, self.f)
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM production_results").fetchone()[0], 0)

    def test_withdrawing_an_approval(self):
        self.epubcheck(PASS)
        production.record_inspection(self.con, self.cfg, self.f, FINE)
        rid = self.approve()
        with self.assertRaises(ValueError):
            production.withdraw(self.con, rid, "")
        production.withdraw(self.con, rid, "found a typo")
        self.assertIsNone(production.status(self.con, self.f)["release"])

    def test_withdrawing_the_inspection_an_approval_relied_on_lapses_it(self):
        self.epubcheck(PASS)
        production.record_inspection(self.con, self.cfg, self.f, FINE)
        self.approve()
        production.withdraw(self.con, production.status(self.con, self.f)["inspection"]["id"], "looked again")
        st = production.status(self.con, self.f)
        self.assertEqual((st["release_current"], "withdrawn" in st["release_lapsed"]), (False, True))

    def test_the_page_shows_the_four_results_and_changes_nothing(self):
        web._con, web._cfg = self.con, self.cfg
        self.addCleanup(setattr, web, "_con", None)
        self.epubcheck(PASS)
        self.con.commit()
        before = self.con.total_changes
        html = web.fidelity_page("EXB", self.f["id"])
        for text in ("Source fidelity:", "Format validation (EPUBCheck)", "passed", "Record your inspection", "Approve this file for release"):
            self.assertIn(text, html)
        self.assertEqual(self.con.total_changes, before)
        production.record_inspection(self.con, self.cfg, self.f, FINE)
        self.approve()
        self.assertIn("approved for release", web.book_page("EXB"))


if __name__ == "__main__":
    unittest.main()
