"""0.4.16: the paper library (Jason's own papers, full-text, read-only) and Zotero (read-only), Plan v2 Phase 3.
Synthetic only: made-up papers and a miniature Zotero database with Zotero's table layout."""
import os
import sqlite3
import sys
import time
import unittest
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))

from bookcc import api, papers, web, zotero                 # noqa: E402
from tests.fixture import make_docx                         # noqa: E402
from tests.test_release_048 import Library                  # noqa: E402


def make_zotero(path):
    z = sqlite3.connect(path)
    z.executescript("""
        CREATE TABLE itemTypes (itemTypeID INTEGER PRIMARY KEY, typeName TEXT);
        CREATE TABLE items (itemID INTEGER PRIMARY KEY, itemTypeID INT, dateAdded TEXT, dateModified TEXT, key TEXT);
        CREATE TABLE fields (fieldID INTEGER PRIMARY KEY, fieldName TEXT);
        CREATE TABLE itemDataValues (valueID INTEGER PRIMARY KEY, value);
        CREATE TABLE itemData (itemID INT, fieldID INT, valueID INT);
        CREATE TABLE creators (creatorID INTEGER PRIMARY KEY, firstName TEXT, lastName TEXT, fieldMode INT);
        CREATE TABLE itemCreators (itemID INT, creatorID INT, creatorTypeID INT, orderIndex INT);
        CREATE TABLE deletedItems (itemID INTEGER PRIMARY KEY, dateDeleted TEXT);
        CREATE TABLE collections (collectionID INTEGER PRIMARY KEY, collectionName TEXT);
        CREATE TABLE collectionItems (collectionID INT, itemID INT, orderIndex INT);
        INSERT INTO itemTypes VALUES (1, 'journalArticle'), (2, 'attachment'), (3, 'book');
        INSERT INTO fields VALUES (1, 'title'), (2, 'date'), (3, 'DOI'), (4, 'publicationTitle'), (5, 'abstractNote');
        INSERT INTO items VALUES (10, 1, '2026-01-01', '2026-01-02', 'AAAA1111'), (11, 2, '2026-01-01', '2026-01-03', 'BBBB2222'),
                                 (12, 3, '2026-01-01', '2026-01-04', 'CCCC3333'), (13, 1, '2026-01-01', '2026-01-05', 'DDDD4444');
        INSERT INTO itemDataValues VALUES (1, 'Chondrules and the Early Solar System'), (2, '2006-00-00 2006'),
                                          (3, '10.1000/meteor.2006'), (4, 'Meteoritics'), (5, 'chondrules.pdf'),
                                          (6, 'Deleted Chondrules Paper'), (7, 'Shamans of the North');
        INSERT INTO itemData VALUES (10, 1, 1), (10, 2, 2), (10, 3, 3), (10, 4, 4), (11, 1, 5), (13, 1, 6), (12, 1, 7);
        INSERT INTO creators VALUES (1, 'Dante', 'Lauretta', 0), (2, 'Mircea', 'Eliade', 0);
        INSERT INTO itemCreators VALUES (10, 1, 1, 0), (12, 2, 1, 0);
        INSERT INTO deletedItems VALUES (13, '2026-02-01');
        INSERT INTO collections VALUES (1, 'Meteorites');
        INSERT INTO collectionItems VALUES (1, 10, 0);""")
    z.commit()
    z.close()


class Papers(Library):
    def setUp(self):
        super().setUp()
        self.pf = Path(self.tmp.name) / "Loose Papers"
        (self.pf / "Older").mkdir(parents=True)
        make_docx(self.pf / "On Liminal Spaces.docx", ["On Liminal Spaces", "The threshold is where the trickster lives and works."])
        (self.pf / "Older" / "notes on doubt.txt").write_text("Doubt is a form of attention.\nIt keeps the question open.", encoding="utf-8")
        (self.pf / "picture.jpg").write_bytes(b"not a paper")
        self.cfg["papers_folders"] = [str(self.pf)]
        web._con, web._cfg = self.con, self.cfg
        self.addCleanup(setattr, web, "_con", None)

    def test_a_remembered_phrase_finds_the_paper(self):
        r = papers.index(self.con, self.cfg)
        self.assertEqual((r["added"], r["unreadable"]), (2, 0))
        [hit] = papers.search(self.con, "where the trickster lives")
        self.assertEqual((hit["name"], hit["title"]), ("On Liminal Spaces.docx", "On Liminal Spaces"))
        self.assertIn("[[", hit["snip"])
        self.assertEqual([h["name"] for h in papers.search(self.con, "attention doubt")], ["notes on doubt.txt"])   # all the words
        self.assertEqual(papers.search(self.con, "trickster doubt"), [])

    def test_only_changed_papers_are_read_again_and_gone_ones_are_marked(self):
        papers.index(self.con, self.cfg)
        self.assertEqual(papers.index(self.con, self.cfg)["unchanged"], 2)
        p = self.pf / "Older" / "notes on doubt.txt"
        p.write_text("Doubt is a form of attention, and of care.", encoding="utf-8")
        os.utime(p, (time.time() + 5, time.time() + 5))
        (self.pf / "On Liminal Spaces.docx").unlink()
        r = papers.index(self.con, self.cfg)
        self.assertEqual((r["changed"], r["gone"]), (1, 1))
        self.assertEqual(papers.search(self.con, "trickster"), [])
        self.assertEqual(len(papers.search(self.con, "of care")), 1)

    def test_a_folder_that_cannot_be_reached_does_not_lose_its_papers(self):
        papers.index(self.con, self.cfg)
        os.rename(self.pf, str(self.pf) + " away")
        r = papers.index(self.con, self.cfg)
        self.assertEqual((r["missing"], r["gone"]), ([str(self.pf)], 0))
        self.assertEqual(papers.summary(self.con)["papers"], 2)

    def test_reading_changes_nothing_in_the_folders(self):
        before = {p: (p.stat().st_mtime, p.read_bytes()) for p in self.pf.rglob("*") if p.is_file()}
        papers.index(self.con, self.cfg)
        self.assertEqual(before, {p: (p.stat().st_mtime, p.read_bytes()) for p in self.pf.rglob("*") if p.is_file()})

    def test_no_folders_set(self):
        self.cfg["papers_folders"] = []
        with self.assertRaisesRegex(ValueError, "papers_folders"):
            papers.index(self.con, self.cfg)
        self.assertIn("None set", web.papers_page())

    def test_zotero_is_searched_read_only(self):
        zp = Path(self.tmp.name) / "Zotero"
        zp.mkdir()
        make_zotero(zp / "zotero.sqlite")
        before = (zp / "zotero.sqlite").read_bytes()
        self.cfg["zotero_dir"] = str(zp)
        [z] = zotero.search(self.cfg, "chondrules lauretta")            # every word, in a field or a creator
        self.assertEqual((z["title"], z["year"], z["doi"], z["collections"], z["authors"]),
                         ("Chondrules and the Early Solar System", "2006", "10.1000/meteor.2006", ["Meteorites"], ["Dante Lauretta"]))
        self.assertEqual([x["title"] for x in zotero.search(self.cfg, "Eliade")], ["Shamans of the North"])
        self.assertEqual((zp / "zotero.sqlite").read_bytes(), before)  # the attachment and the deleted item never show
        self.cfg["zotero_dir"] = None
        with self.assertRaisesRegex(ValueError, "zotero_dir"):
            zotero.search(self.cfg, "x")

    def test_the_page_and_the_api(self):
        papers.index(self.con, self.cfg)
        html = web.papers_page("threshold")
        self.assertIn("On Liminal Spaces", html)
        self.assertIn("<mark>", html)
        self.assertIn("Zotero isn", html)
        api.CFG = self.cfg
        self.addCleanup(setattr, api, "CFG", None)
        status, body = api.route(self.con, "/api/papers", {"q": ["threshold"]})
        self.assertEqual((status, body["papers"][0]["name"]), (200, "On Liminal Spaces.docx"))
        self.assertIn("isn't set up", body["zotero"])


if __name__ == "__main__":
    unittest.main()
