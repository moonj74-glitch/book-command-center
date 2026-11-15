"""0.4.8 repairs, one test class per defect found in the independent review of 0.4.7.
Synthetic records and folders only, so they run on a clean checkout too."""
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))

from bookcc import db, scan, seed                 # noqa: E402
from tests.fixture import make_docx               # noqa: E402


class Library(unittest.TestCase):
    """The synthetic catalog (seed/books.example.json) with Example Book One's folder on a made-up iCloud Drive."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        t = Path(self.tmp.name)
        self.icloud, mb, dl = t / "iCloudDrive", t / "Moon Book", t / "Downloads"
        self.book = self.icloud / "Example Book One"
        for p in (self.book, mb, dl):
            p.mkdir(parents=True)
        cfg = db.load_config(t / "app")
        cfg["_data"] = str(t / "data")
        cfg["_export"] = str(t / "export")
        cfg["_handoffs"] = str(t / "handoffs")
        cfg["roots"] = {"icloud": str(self.icloud), "moonbook": str(mb), "downloads": str(dl)}
        self.cfg = cfg
        self.con = db.connect(cfg)
        self.con.bcc_config = cfg
        self.addCleanup(self.con.close)
        with mock.patch.dict(os.environ, {"BCC_SEED": str(seed.EXAMPLE)}):
            seed.seed(self.con)

    def scan(self, cfg=None):
        return scan.scan(self.con, cfg or self.cfg)

    def row(self, name):
        return self.con.execute("SELECT * FROM files WHERE name=?", (name,)).fetchone()

    def text(self, name):
        r = self.con.execute("SELECT body FROM file_text WHERE path=?", (self.row(name)["path"],)).fetchone()
        return r[0] if r else None


class AnEvictedFileKeepsItsFingerprint(Library):
    """Defect 1: an unchanged file evicted to online-only lost its fingerprint and text when the scan was due to re-read
    it anyway (after a restore, or for a newer extractor). An eviction is not a change."""

    def setUp(self):
        super().setUp()
        make_docx(self.book / "EXB Mv1 - Example Book One.docx", ["Chapter 1", "manuscript text " * 50])
        self.scan()
        self.before = self.row("EXB Mv1 - Example Book One.docx")
        self.assertEqual(self.before["fp_method"], "sha256")

    def evicted_scan(self):
        with mock.patch.object(scan, "is_cloud_only", lambda st: True):
            return self.scan()

    def test_after_a_restore(self):
        self.con.execute("DELETE FROM file_text")          # a restore brings back no text
        db.meta_set(self.con, "reindex_text", "1")
        self.con.commit()
        self.evicted_scan()
        r = self.row("EXB Mv1 - Example Book One.docx")
        self.assertEqual((r["sha256"], r["fp_method"]), (self.before["sha256"], "sha256"))
        self.assertEqual(r["changed_rev"], self.before["changed_rev"])
        self.assertIsNone(r["text_ver"])                    # no text yet: read again once the file is local
        self.scan()
        r = self.row("EXB Mv1 - Example Book One.docx")
        self.assertEqual(r["text_ver"], scan.EXTRACT_VERSION)
        self.assertIn("manuscript text", self.text("EXB Mv1 - Example Book One.docx"))
        self.assertEqual(r["changed_rev"], self.before["changed_rev"])

    def test_for_a_newer_extractor(self):
        with mock.patch.object(scan, "EXTRACT_VERSION", scan.EXTRACT_VERSION + 1):
            self.evicted_scan()
        r = self.row("EXB Mv1 - Example Book One.docx")
        self.assertEqual((r["sha256"], r["fp_method"]), (self.before["sha256"], "sha256"))
        self.assertEqual(r["text_ver"], self.before["text_ver"])   # its text, from the extractor that took it
        self.assertIn("manuscript text", self.text("EXB Mv1 - Example Book One.docx"))
        self.assertEqual(r["changed_rev"], self.before["changed_rev"])

    def test_a_zip_after_a_restore_has_its_documents_read_once_local(self):
        z = self.book / "EXB Listening Pack.zip"
        with zipfile.ZipFile(z, "w") as zf:
            zf.writestr("EXB Ch1v1 - One.txt", "Chapter one text")
        self.scan()
        zrow = self.row("EXB Listening Pack.zip")
        self.con.execute("DELETE FROM file_text")
        db.meta_set(self.con, "reindex_text", "1")
        self.con.commit()
        self.evicted_scan()
        self.assertEqual(self.row("EXB Listening Pack.zip")["sha256"], zrow["sha256"])
        self.assertEqual(self.row("EXB Ch1v1 - One.txt")["present"], 1)
        self.scan()
        self.assertEqual(self.text("EXB Ch1v1 - One.txt"), "Chapter one text")


if __name__ == "__main__":
    unittest.main()
