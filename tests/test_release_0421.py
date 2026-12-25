"""0.4.21: EPUB chapters whose file name has a space or accent, non-breaking hyphens in Word files, and listening ZIP
names by Jason's rule. Synthetic only. Each test fails on 0.4.20."""
import io
import sys
import unittest
import zipfile
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))

from bookcc import outputs, scan    # noqa: E402

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def packed(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, text in files.items():
            z.writestr(name, text)
    return io.BytesIO(buf.getvalue())


class Reading(unittest.TestCase):
    def test_every_chapter_of_an_epub_is_read_whatever_its_file_is_called(self):
        page = "<html><head><title>x</title></head><body><p>%s</p></body></html>"
        src = packed({
            "META-INF/container.xml": '<container><rootfiles><rootfile full-path="OEBPS/c.opf"/></rootfiles></container>',
            "OEBPS/c.opf": '<package><manifest><item id="a" href="Chapter%201.xhtml"/><item id="b" href="two.xhtml"/>'
                           '<item id="c" href="caf%C3%A9.xhtml"/><item id="d" href="100%25.xhtml"/></manifest><spine>'
                           '<itemref idref="a"/><itemref idref="b"/><itemref idref="c"/><itemref idref="d"/></spine></package>',
            "OEBPS/Chapter 1.xhtml": page % "One", "OEBPS/two.xhtml": page % "Two", "OEBPS/caf\u00e9.xhtml": page % "Three",
            "OEBPS/100%.xhtml": page % "Four"})
        self.assertEqual(scan.epub_text(src), ["One", "Two", "Three", "Four"])

    def test_a_non_breaking_hyphen_is_a_hyphen(self):
        src = packed({"word/document.xml": f'<w:document xmlns:w="{W}"><w:body><w:p><w:r><w:t>twenty</w:t><w:noBreakHyphen/>'
                                           '<w:t>one co</w:t><w:softHyphen/><w:t>operate</w:t></w:r></w:p></w:body></w:document>'})
        self.assertEqual(scan.docx_text(src), ["twenty-one cooperate"])

    def test_a_moved_passage_is_read_once_where_it_is_now(self):
        run = "<w:r><w:t>%s</w:t></w:r>"
        moved = run % "Moved."
        src = packed({"word/document.xml": f'<w:document xmlns:w="{W}"><w:body><w:p><w:moveFrom>{moved}</w:moveFrom>{run % "First."}</w:p>'
                                           f'<w:p><w:moveTo>{moved}</w:moveTo><w:ins>{run % " Added."}</w:ins></w:p></w:body></w:document>'})
        self.assertEqual(scan.docx_text(src), ["First.", "Moved. Added."])

    def test_a_text_file_that_says_it_is_utf_16_is_read_as_that(self):
        self.assertEqual(scan.plain_text_bytes("Caf\u00e9 one\nTwo".encode("utf-16")), ["Caf\u00e9 one", "Two"])


class ListeningNames(unittest.TestCase):
    def name(self, unit, src, first="Chapter 1: Ice", total=12, ord_=1):
        return outputs._member_name({"ord": ord_, "unit": unit, "accepted": {"code": "TEM", "src_name": src, "first_line": first}}, total)

    def test_the_number_goes_before_the_standard_name(self):
        self.assertEqual(self.name("C1", "TEM C1v2 - Ice.docx"), "01 - TEM C1v2 - Ice.docx")
        self.assertEqual(self.name("FM", "TEM FMv1.docx", total=100), "001 - TEM FMv1.docx")
        self.assertEqual(self.name("C1", "TEM C1v2 - Ice (1).docx"), "01 - TEM C1v2 - Ice.docx")

    def test_an_older_file_name_gets_the_code_and_part(self):
        self.assertEqual(self.name("C1", "Chapter-1-Final.docx"), "01 - TEM C1 - Chapter 1 Ice.docx")
        self.assertEqual(self.name("C1", "TEM C10v1 - Other.docx"), "01 - TEM C1 - Chapter 1 Ice.docx")


if __name__ == "__main__":
    unittest.main()
