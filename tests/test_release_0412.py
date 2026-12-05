"""0.4.12: source fidelity (Pitch and Plan v2 §5.5). A whole-book file found in the folders must carry the accepted parts'
text, every paragraph, in chapter-list order; an EPUB with an older chapter fails. Synthetic chapters only."""
import sys
import unittest
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))

from bookcc import fidelity, logic, web                     # noqa: E402
from tests.fixture import make_docx                         # noqa: E402
from tests.test_release_048 import Library                  # noqa: E402

C1 = ["Chapter 1: Beginnings", "It's the first chapter's opening paragraph, about beginnings.",
      "The second paragraph of the first chapter goes on - and on."]
C2_OLD = ["Chapter 2: Middles", "An early draft of the middle chapter, since rewritten."]
C2 = ["Chapter 2: Middles", "The accepted middle chapter, as Jason accepted it.", "Its closing paragraph ends the book."]


def make_epub(path, chapters):
    """chapters: a list of lists of paragraphs, one XHTML file each, in spine order."""
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr("META-INF/container.xml", '<?xml version="1.0"?><container xmlns="urn:oasis:names:tc:opendocument:xmlns:container" '
                   'version="1.0"><rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>'
                   '</rootfiles></container>')
        items = "".join(f'<item id="c{i}" href="c{i}.xhtml" media-type="application/xhtml+xml"/>' for i in range(len(chapters)))
        spine = "".join(f'<itemref idref="c{i}"/>' for i in range(len(chapters)))
        z.writestr("OEBPS/content.opf", f'<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="3.0">'
                   f'<manifest>{items}</manifest><spine>{spine}</spine></package>')
        for i, paras in enumerate(chapters):
            body = "".join(f"<p>{escape(p)}</p>" for p in paras)
            z.writestr(f"OEBPS/c{i}.xhtml", f'<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml">'
                       f'<head><title>x</title></head><body>{body}</body></html>')


class FidelityBase(Library):
    """Two accepted chapters (C2 has an older version, v1); no tests of its own."""

    def setUp(self):
        super().setUp()
        make_docx(self.book / "EXB C1v1 - Beginnings.docx", C1)
        make_docx(self.book / "EXB C2v1 - Middles.docx", C2_OLD)
        make_docx(self.book / "EXB C2v2 - Middles.docx", C2)
        self.scan()
        logic.set_expected_parts(self.con, "EXB", "C1-C2", cfg=self.cfg)
        for n in ("EXB C1v1 - Beginnings.docx", "EXB C2v2 - Middles.docx"):
            logic.accept(self.con, self.cfg, self.row(n)["id"], "test acceptance")

    def epub(self, chapters, name="EXB - Example Book One.epub"):
        make_epub(self.book / name, chapters)
        self.scan()
        return self.row(name)

    def check(self, chapters):
        return fidelity.check(self.con, self.epub(chapters))


class Fidelity(FidelityBase):
    def test_the_accepted_text_in_production_dress_matches(self):
        typeset = [["Example Book One", "Copyright 2026 Jason Moon. All rights reserved."],
                   ["Chapter 1", "Beginnings",                                             # the heading split, colon dropped
                    "It’s the first chapter’s opening paragraph, about beginnings.12",   # curly quotes, a note number
                    "The second paragraph of the first chapter goes on—and on."],           # an em dash, no spaces
                   ["CHAPTER 2: MIDDLES", "The accepted middle chapter, as Jason accepted it.",
                    "Its closing paragraph ends the book."], ["Notes", "12. A note."]]
        c = self.check(typeset)
        self.assertEqual(c["state"], "minor", c)                                           # only the heading's colon
        self.assertEqual([p["state"] for p in c["parts"]], ["minor", "matches"])
        self.assertEqual([x["after"] for x in c["extra"]], [None, "C2"])                   # title page, notes

    def test_identical_text_matches(self):
        c = self.check([C1, C2])
        self.assertEqual((c["state"], c["extra"]), ("matches", []))

    def test_an_older_chapter_fails_and_is_named(self):
        c = self.check([C1, C2_OLD])
        self.assertEqual(c["state"], "differs")
        self.assertEqual(c["parts"][1]["other_version"], "EXB C2v1 - Middles.docx")
        self.assertIn("carries EXB C2v1 - Middles.docx instead of the accepted version", c["why"])
        self.assertEqual(c["parts"][0]["state"], "matches")

    def test_a_changed_word_fails(self):
        c = self.check([C1, C2[:1] + ["The accepted middle chapter, as Jason approved it."] + C2[2:]])
        self.assertEqual((c["state"], c["parts"][1]["differences"][0]["kind"]), ("differs", "wording differs"))
        self.assertIsNone(c["parts"][1]["other_version"])

    def test_missing_text_and_added_text_inside_a_part_fail(self):
        self.assertEqual(self.check([C1, C2[:2]])["parts"][1]["differences"][0]["kind"], "missing from the file")
        c = fidelity.check(self.con, self.epub([C1[:2] + ["A paragraph slipped in."] + C1[2:], C2], "EXB - v2.epub"))
        self.assertEqual((c["state"], c["parts"][0]["differences"][0]["kind"]), ("differs", "text added inside the part"))

    def test_a_paragraph_repeated_between_chapters_fails(self):
        c = self.check([C1, C1[-1:] + C2])
        self.assertEqual((c["state"], c["parts"][0]["differences"][0]["kind"]), ("differs", "accepted text repeated"))
        self.assertEqual(c["extra"], [])

    def test_a_difference_in_a_block_spanning_two_chapters_is_charged_to_the_right_one(self):
        c = self.check([C1[:2] + ["The second paragraph of the first chapter goes on - and on"],          # full stop dropped
                        ["Chapter 2 Middles", "The accepted middle chapter, as Jason approved it."] + C2[2:]])
        self.assertEqual([p["state"] for p in c["parts"]], ["minor", "differs"], c)

    def test_chapters_out_of_order_fail(self):
        c = self.check([C2, C1])
        self.assertEqual(c["state"], "differs")
        self.assertIn("in the file, but out of order", [d["kind"] for p in c["parts"] for d in p["differences"]])
        self.assertEqual(c["extra"], [])                                                   # the moved text isn't "extra"

    def test_without_every_part_accepted_it_cannot_be_checked(self):
        logic.unaccept(self.con, "EXB", "C2", "test", cfg=self.cfg)
        c = self.check([C1, C2])
        self.assertEqual(c["state"], "cannot_check")
        self.assertIn("not accepted yet", c["why"])

    def test_only_whole_book_files_outside_source_folders_are_candidates(self):
        (self.book / "Research").mkdir()
        (self.book / "Research" / "EXB source paper.pdf").write_bytes(b"%PDF-1.4 not really")
        self.epub([C1, C2])
        names = [f["name"] for f in fidelity.candidates(self.con, "EXB")]
        self.assertEqual(names, ["EXB - Example Book One.epub"])

    def test_the_page_shows_the_result_and_changes_nothing(self):
        web._con, web._cfg = self.con, self.cfg
        self.addCleanup(setattr, web, "_con", None)
        f = self.epub([C1, C2_OLD])
        self.con.commit()
        before = self.con.total_changes
        html = web.fidelity_page("EXB", f["id"])
        self.assertIn("the text differs from the accepted parts", html)
        self.assertIn("Carries EXB C2v1 - Middles.docx", html)
        self.assertIn(f"/book/EXB/fidelity/{f['id']}", web.book_page("EXB"))
        self.assertEqual(self.con.total_changes, before)
        self.assertIn("No such file", web.fidelity_page("EXB", 99999))


    # GPT's plan review and Vibe's code review, 0.4.12
    def accept_c2(self, paras):
        make_docx(self.book / "EXB C2v3 - Middles.docx", paras)
        self.scan()
        logic.accept(self.con, self.cfg, self.row("EXB C2v3 - Middles.docx")["id"], "with a number")

    def test_an_added_note_number_is_ignored_but_a_changed_number_fails(self):
        self.accept_c2(["Chapter 2: Middles", "Apollo 11 landed in July 1969, and the crew came home."])
        self.assertEqual(self.check([C1, ["Chapter 2: Middles", "Apollo 11 landed in July 1969,4 and the crew came home.[5]"]])
                         ["state"], "matches")
        c = fidelity.check(self.con, self.epub([C1, ["Chapter 2: Middles", "Apollo 13 landed in July 1969, and the crew came home."]],
                                               "EXB - v2.epub"))
        self.assertEqual((c["state"], c["parts"][1]["differences"][0]["kind"]), ("differs", "wording differs"))
        c = fidelity.check(self.con, self.epub([C1, ["Chapter 2: Middles", "Apollo landed in July 1969, and the crew came home."]],
                                               "EXB - v3.epub"))
        self.assertEqual(c["state"], "differs")                                             # a missing number

    def test_words_glued_to_a_chapter_opening_are_not_extra_text(self):
        c = self.check([["Buy the sequel! Chapter 1: Beginnings"] + C1[1:], C2])
        self.assertEqual((c["state"], c["extra"]), ("differs", []))

    def test_a_contents_page_repeating_the_headings_is_extra_text(self):
        c = self.check([["Contents", "Chapter 1: Beginnings", "Chapter 2: Middles"], C1, C2])
        self.assertEqual(c["state"], "matches", c)
        self.assertEqual([x["after"] for x in c["extra"]], [None])

    def test_an_accepted_part_without_text_cannot_be_checked(self):
        self.accept_c2(["   "])
        self.assertEqual(self.check([C1, C2])["state"], "cannot_check")


class Normalising(unittest.TestCase):
    def test_typography_is_ignored_but_words_and_numbers_are_not(self):
        n = fidelity.norm
        self.assertEqual(n("“Yes,” she said—twice."), n('"Yes," she said - twice.'))
        self.assertNotEqual(n("She said yes."), n("She said no."))
        self.assertEqual(n("Apollo11 landed"), "apollo 11 landed")                        # a glued number is its own token


if __name__ == "__main__":
    unittest.main()
