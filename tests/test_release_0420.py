"""0.4.20: repairs in the citation checks, the paper library, the direct AI connection, sources and Word reports.
Synthetic only. Each test fails on 0.4.19."""
import io
import json
import re
import sys
import unittest
import zipfile
from pathlib import Path
from unittest import mock

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))

from bookcc import citations, mcp_server, papers, reports, sources, web    # noqa: E402
from tests.test_release_048 import Library                                   # noqa: E402


class Citations(unittest.TestCase):
    def test_numbers_that_are_not_notes(self):
        for text in ("It fell by 3.5 percent.", "Some 1,200 soldiers came.", "Read John 3:16 again.", "We met at 10:30 that day.",
                     "It was the summer of '69 then.", "See p.12 and pp.14 for this.", "It cost $4.50 then.", 'He said "12 men" came.',
                     "He said \u201912 men came."):
            r = citations.check_text(["Chapter 1", text])
            self.assertEqual((r["markers"], r["problems"]), (0, []), text)

    def test_notes_beside_such_numbers_are_still_found(self):
        r = citations.check_text(["Chapter 1", "In John 3:16 he says so.1 He died in 1865.2 Then, in Acts 2:3 more.3", "Notes",
                                  "1. A.", "2. B.", "3. C."])
        self.assertEqual((r["markers"], r["problems"]), (3, []))
        r = citations.check_text(["Chapter 1", "He died in 1865.2 Then more.3", "Notes", "1. A.", "2. B.", "3. C."])
        self.assertTrue(r["problems"])                     # a missing first note is still named


class Papers(Library):
    def setUp(self):
        super().setUp()
        self.pf = Path(self.tmp.name) / "Loose Papers"
        self.pf.mkdir()
        for n in ("a", "b", "c"):
            (self.pf / f"{n}.txt").write_text(f"The paper called {n} speaks.", encoding="utf-8")
        self.cfg["papers_folders"] = [str(self.pf)]
        web._con, web._cfg = self.con, self.cfg
        self.addCleanup(setattr, web, "_con", None)

    def test_a_paper_in_use_does_not_stop_the_rest(self):
        real = papers.sha256

        def locked(path):
            if path.endswith("b.txt"):
                raise PermissionError("in use")
            return real(path)
        with mock.patch.object(papers, "sha256", locked):
            r = papers.index(self.con, self.cfg)
        self.assertEqual((r["added"], r["not_opened"]), (2, 1))
        self.assertIn("1 not read yet", web.papers_page())
        r = papers.index(self.con, self.cfg)
        self.assertEqual((r["added"], r["unchanged"], r["not_opened"]), (1, 2, 0))
        self.assertEqual(len(papers.search(self.con, "called b speaks")), 1)

    def test_a_paper_only_in_the_cloud_is_listed_and_not_opened(self):
        with mock.patch.object(papers, "is_cloud_only", return_value=True, create=True), \
                mock.patch.object(papers, "read_text", side_effect=AssertionError("downloaded")), \
                mock.patch.object(papers, "sha256", side_effect=AssertionError("downloaded")):
            r = papers.index(self.con, self.cfg)
        self.assertEqual((r["added"], r["not_here"], papers.summary(self.con)["not_read_yet"]), (0, 3, 3))
        self.assertEqual(papers.index(self.con, self.cfg)["added"], 3)         # here now
        with mock.patch.object(papers, "is_cloud_only", return_value=True, create=True):
            self.assertEqual(papers.index(self.con, self.cfg)["unchanged"], 3)  # moved to the cloud: its text stays


class Connection(unittest.TestCase):
    def test_a_search_with_spaces_and_accents_reaches_the_program(self):
        sent = []

        def answer(req, timeout):
            sent.append(req.full_url.split("/api", 1)[1])
            return mock.MagicMock(__enter__=lambda s: mock.Mock(status=200, read=lambda: b"{}"))
        with mock.patch.object(mcp_server.urllib.request, "urlopen", answer):
            for path in ("/api/search?q=the river froze", "/api/search?q=caf\u00e9", "/api/search?q=the%20river&book=EXB"):
                self.assertFalse(mcp_server.call("bcc_get", {"path": path})[1])
        self.assertEqual(sent, ["/search?q=the%20river%20froze", "/search?q=caf%C3%A9", "/search?q=the%20river&book=EXB"])

    def test_one_odd_request_does_not_end_the_connection(self):
        lines = [{"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": ["odd"]}, {"jsonrpc": "2.0", "id": 2, "method": "ping"}]
        out = io.StringIO()
        mcp_server.main(io.StringIO("\n".join(map(json.dumps, lines))), out)
        a, b = map(json.loads, out.getvalue().splitlines())
        self.assertEqual((a["id"], a["error"]["code"], b["result"]), (1, -32603, {}))


class SourcesAndReports(unittest.TestCase):
    def test_a_longer_address_is_another_source(self):
        self.assertTrue(sources._whole("10.1000/12", "see doi 10.1000/12."))
        self.assertTrue(sources._whole("example.org/a", "at https://example.org/a/ now"))
        self.assertFalse(sources._whole("10.1000/12", "see doi 10.1000/123."))

    def test_report_tables_have_a_grid(self):
        d = reports._Doc()
        d.table(["A", "B", "C"], [[1, 2, 3]])
        xml = zipfile.ZipFile(io.BytesIO(d.bytes())).read("word/document.xml").decode()
        self.assertEqual(len(re.findall("<w:gridCol ", xml)), 3)


if __name__ == "__main__":
    unittest.main()
