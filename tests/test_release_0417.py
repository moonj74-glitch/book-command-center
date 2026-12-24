"""0.4.17: Word reports (Plan v2 Phase 5): a book's state as a Word file in the export folder, never in the book's folders,
under a new name each time. Synthetic only."""
import sys
import unittest
import zipfile
from pathlib import Path
from xml.dom.minidom import parseString

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))

from bookcc import access, logic, reports, sources, web     # noqa: E402
from tests.fixture import make_docx                         # noqa: E402
from tests.test_release_048 import Library                  # noqa: E402
from tests.test_release_0414 import S1                      # noqa: E402


class WordReport(Library):
    def setUp(self):
        super().setUp()
        make_docx(self.book / "EXB C1v1 - Beginnings.docx", ["Chapter 1: Beginnings", "The first chapter's text. " * 30])
        self.scan()
        logic.accept(self.con, self.cfg, self.row("EXB C1v1 - Beginnings.docx")["id"], "read it through & final <ok>")
        access.set_hold(self.con, "EXB", "C1", "Keep the opening exactly as it is")

    def text(self, path):
        with zipfile.ZipFile(path) as z:
            xml = z.read("word/document.xml").decode("utf-8")
            parseString(xml)                                          # well-formed, so Word opens it
            self.assertIn("word/styles.xml", z.namelist())
        return xml

    def test_the_report_holds_the_books_state(self):
        (self.book / "EXB SOURCES.json").write_text('{"format": "bcc-sources", "version": 1, "book": "EXB", "sources": [%s]}'
                                                  % __import__("json").dumps(S1), encoding="utf-8")
        self.scan()
        sources.import_file(self.con, self.cfg, self.row("EXB SOURCES.json"))
        sources.set_status(self.con, self.con.execute("SELECT id FROM sources").fetchone()[0], "excluded", "abstract only")
        p = reports.book_report(self.con, self.cfg, "EXB")
        self.assertEqual(p.parent, Path(self.cfg["_export"]) / "Reports")
        xml = self.text(p)
        for text in ("Example Book One (EXB)", "Keep the opening exactly as it is", "EXB C1v1 - Beginnings.docx",
                     "read it through &amp; final &lt;ok&gt;", "None: AIs are told to ask you first.", "EXB-S001",
                     "abstract only", "it approves, publishes and sends nothing"):
            self.assertIn(text, xml)

    def test_a_new_name_each_time_and_nothing_in_the_book_folder(self):
        before = sorted(p.name for p in self.book.iterdir())
        a, b = reports.book_report(self.con, self.cfg, "EXB"), reports.book_report(self.con, self.cfg, "EXB")
        self.assertNotEqual(a, b)
        self.assertTrue(a.exists() and b.exists())
        self.assertEqual(sorted(p.name for p in self.book.iterdir()), before)

    def test_the_resume_screen_offers_it(self):
        web._con, web._cfg = self.con, self.cfg
        self.addCleanup(setattr, web, "_con", None)
        self.assertIn("Make a Word report", web.resume_page("EXB"))


if __name__ == "__main__":
    unittest.main()
