"""0.4.18: cross-book comparison (a passage used in two books, side by side) and citation checks set per book.
Read-only. Synthetic only."""
import sys
import unittest
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))

from bookcc import access, citations, compare, logic, sources, web    # noqa: E402
from tests.fixture import make_docx                                     # noqa: E402
from tests.test_release_048 import Library                              # noqa: E402
from tests.test_release_0414 import S2                                  # noqa: E402

CASE = ("In the winter of 1952 a farmer near the river noticed that the ice had stopped making its usual sounds, and he "
        "walked out each morning to listen for the cracks that his grandfather had taught him meant the river was still alive "
        "beneath the white crust that covered it from bank to bank.")
OTHER = " ".join(f"word{i} plain filler text that is not shared with anything else at all" for i in range(5))


class Compare(Library):
    def setUp(self):
        super().setUp()
        two = self.icloud / "Example Book Two"
        two.mkdir()
        access.add_folder(self.con, "EXC", "icloud", "Example Book Two", "test")
        self.cfg["scan_books"] = "all"
        make_docx(self.book / "EXB C1v1 - Ice.docx", ["Chapter 1: Ice", CASE, OTHER])
        make_docx(two / "EXC C3v1 - Rivers.docx", ["Chapter 3: Rivers", "As I wrote before: " + CASE.replace("1952", "1953"),
                                                   OTHER.replace("plain", "quite")])
        self.scan()
        for name in ("EXB C1v1 - Ice.docx", "EXC C3v1 - Rivers.docx"):
            logic.accept(self.con, self.cfg, self.row(name)["id"], "ok")

    def test_a_passage_in_two_books_is_found_and_nothing_else(self):
        r = compare.repeats(self.con)
        self.assertEqual(r["read"], 2)
        [p] = r["pairs"]
        self.assertEqual(({p["a"]["code"], p["b"]["code"]}, p["a"]["n"]), ({"EXB", "EXC"}, 2))
        self.assertGreaterEqual(p["share"], 0.8)
        self.assertIn("farmer near the river", p["a"]["text"])

    def test_the_page_shows_them_side_by_side(self):
        web._con, web._cfg = self.con, self.cfg
        self.addCleanup(setattr, web, "_con", None)
        self.assertNotIn("in common", web.compare_page())
        html = web.compare_page(run=True)
        self.assertIn("% in common", html)
        self.assertIn("EXC</a> Chapter 3", html)


class Citations(Library):
    def part(self, paras, name="EXB C1v1 - Notes.docx"):
        make_docx(self.book / name, paras)
        self.scan()
        logic.accept(self.con, self.cfg, self.row(name)["id"], "ok")

    def test_nothing_is_checked_until_jason_chooses(self):
        self.part(["Chapter 1", "A claim.1"])
        self.assertEqual(citations.check_book(self.con, "EXB"), {"style": None, "parts": []})
        with self.assertRaises(ValueError):
            citations.set_style(self.con, "EXB", "harvard-ish")

    def test_chapter_notes_in_order(self):
        citations.set_style(self.con, "EXB", "chapter-notes")
        self.part(["Chapter 1: Beginnings", "The river froze in 1952.1 It thawed late.2", "Notes",
                   "1. Smith, Rivers (2001), 4.", "2. Jones, Ice (1999), 12."])
        [p] = citations.check_book(self.con, "EXB")["parts"]
        self.assertEqual((p["markers"], p["notes"], p["problems"]), (2, 2, []))

    def test_what_is_out_of_order_or_missing(self):
        r = citations.check_text(["Chapter 1", "First claim.1 Second claim.3 Third.3", "Notes", "1. A.", "2. B.", "4"])
        self.assertEqual(r["problems"], ["note numbers in the text don't run in order: number 3 where 2 was expected",
                                         "the notes don't run in order: number 4 where 3 was expected",
                                         "no note for number(s) 3",
                                         "note(s) 2, 4 have no number in the text",
                                         "empty note(s): 4"])
        self.assertIn("no Notes section", citations.check_text(["Chapter 1", "A claim.1"])["problems"][0])
        self.assertEqual(citations.check_text(["Chapter 2", "In 1952 there were 40 farms and COVID-19 came later."])["problems"], [])

    def test_a_note_citing_a_disproven_source_is_named(self):
        (self.book / "EXB SOURCES.json").write_text('{"format": "bcc-sources", "version": 1, "book": "EXB", "sources": [%s]}'
                                                  % __import__("json").dumps(S2), encoding="utf-8")
        self.scan()
        sources.import_file(self.con, self.cfg, self.row("EXB SOURCES.json"))
        sources.set_status(self.con, self.con.execute("SELECT id FROM sources").fetchone()[0], "disproven", "retracted")
        citations.set_style(self.con, "EXB", "chapter-notes")
        self.part(["Chapter 1", "A claim.1", "Notes", "1. See https://www.example.org/retracted/ for details."])
        [p] = citations.check_book(self.con, "EXB")["parts"]
        self.assertEqual(len(p["problems"]), 1)
        self.assertIn("EXB-S002", p["problems"][0])

    def test_the_book_page_and_the_check_page(self):
        web._con, web._cfg = self.con, self.cfg
        self.addCleanup(setattr, web, "_con", None)
        self.part(["Chapter 1", "A claim.1"])
        self.assertIn("isn't set to chapter notes", web.citations_page("EXB"))
        citations.set_style(self.con, "EXB", "chapter-notes")
        self.assertIn("Check the accepted parts", web.book_page("EXB"))
        self.assertIn("no Notes section", web.citations_page("EXB"))


if __name__ == "__main__":
    unittest.main()
