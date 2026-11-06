"""Repairs in 0.3.2, each tested on a stand-in PC built from the real folder listings (see fixture.py)."""
import io
import json
import shutil
import sqlite3
import sys
import tempfile
import threading
import unittest
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))

import bookcc.scan as scanmod                                     # noqa: E402
from bookcc import access, clearance, handoff, logic, web          # noqa: E402
from bookcc.scan import long_path, scan                            # noqa: E402
from tests.fixture import build, make_docx                         # noqa: E402
from tests.test_bookcc import setup_env                            # noqa: E402

MOC_REL = ("AAA = Working Towards Publishing", "Consciousness", "The Mystery of Consciousness")


class Repairs032(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        roots = build(cls.tmp / "pc")
        cls.moc = Path(roots["moonbook"], *MOC_REL)
        make_docx(cls.moc / "MOC Mv1 REV Claude.docx", ["Review of MOC Mv1 by Claude", "The argument in chapter 9 needs a source."])
        (Path(roots["moonbook"]) / "00 Catalog and Project Control").mkdir(parents=True, exist_ok=True)
        cls.roots = roots
        cls.cfg, cls.con = setup_env(cls.tmp, roots, scan_books="all")
        cls.cfg["_handoffs"] = str(Path(roots["moonbook"]) / "00 Catalog and Project Control" / "BCC Handoffs")
        access.folder_check(cls.con, cls.cfg)
        scan(cls.con, cls.cfg)
        cls.db = Path(cls.cfg["_data"]) / "bookcc.db"

    @classmethod
    def tearDownClass(cls):
        cls.con.close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def moc_folder(self):
        return next(f for f in access.folders(self.con, "MOC") if f["root_kind"] == "dropbox")

    def items(self, task="review"):
        return access.task_materials(self.con, "MOC", task)["items"]

    # ------------------------------------------------------------------ the database is saved and released
    def test_hold_and_next_action_are_saved_at_once(self):
        """Setting a hold marked packets out of date but left the change unsaved: closing the program lost it, and
        the open change kept the database locked against Scan Folders Only, Verify Record and the other launchers."""
        r = handoff.create(self.con, self.cfg, "MOC", "research")
        access.set_hold(self.con, "MOC", "C2", "test hold")
        handoff.mark_outdated(self.con, self.cfg, "MOC", "a hold was added")        # what the dashboard does
        self.assertFalse(self.con.in_transaction)
        other = sqlite3.connect(str(self.db), timeout=0.5)
        try:
            self.assertEqual(other.execute("SELECT state FROM handoffs WHERE packet_id=?", (r["packet_id"],)).fetchone()[0], "outdated")
            other.execute("INSERT INTO meta(key,value) VALUES('second-process','ok') ON CONFLICT(key) DO UPDATE SET value='ok'")
            other.commit()                                                          # not "database is locked"
        finally:
            other.close()
        for h in access.holds(self.con, "MOC"):
            access.clear_hold(self.con, h["id"], "test done")

    def test_failed_dashboard_action_leaves_nothing_behind(self):
        """An action that fails part-way must not leave its half-done change for the next action to save."""
        srv = web.ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
        port = srv.server_address[1]
        web._con, web._cfg = self.con, dict(self.cfg, port=port)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        real = logic.set_stage

        def half_done(con, code, stage, note, who="Jason"):
            con.execute("UPDATE books SET stage='Archived' WHERE code=?", (code,))
            raise ValueError("something went wrong part-way")
        logic.set_stage = half_done
        try:
            before = self.con.execute("SELECT stage FROM books WHERE code='MOC'").fetchone()[0]
            body = urllib.parse.urlencode({"token": web.TOKEN, "action": "stage", "code": "MOC", "stage": "Archived"}).encode()
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            opener.addheaders = [('Cookie', 'bcc_session=' + web.SESSION)]
            r = opener.open(urllib.request.Request(f"http://127.0.0.1:{port}/act", data=body,
                                                   headers={"Host": f"127.0.0.1:{port}", "Referer": "/book/MOC"}))
            self.assertIn("went+wrong", r.geturl())                                 # the error is shown
            self.assertFalse(self.con.in_transaction)
            self.assertEqual(self.con.execute("SELECT stage FROM books WHERE code='MOC'").fetchone()[0], before)
        finally:
            logic.set_stage = real
            srv.shutdown()
            srv.server_close()

    # ------------------------------------------------------------------ imports are all or nothing
    def test_refused_import_records_nothing(self):
        rounds = self.con.execute("SELECT COUNT(*) FROM rounds").fetchone()[0]
        bad = {"schema_version": 3, "book": "MOC", "round": {"kind": "other", "key": "r-all-or-nothing", "expected_reviewers": ["Claude"]},
               "reviews": [{"key": "rv-1", "reviewer": "Claude", "coverage": "complete"}],
               "issues": [{"key": "a1", "finding": "first", "category": "editorial"},
                          {"key": "a2", "finding": "second", "category": "mechanical"},
                          {"key": "a3", "finding": "third", "category": "typo"}]}
        with self.assertRaises(ValueError) as cm:
            clearance.import_findings(self.con, "MOC", json.dumps(bad))
        self.assertIn("finding 3", str(cm.exception))
        self.assertIn("Nothing was imported", str(cm.exception))
        self.con.commit()                                                           # as the next action would
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM issues WHERE import_key IN ('a1','a2','a3')").fetchone()[0], 0)
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM rounds").fetchone()[0], rounds)
        self.assertIsNone(self.con.execute("SELECT 1 FROM reviews WHERE review_key='rv-1'").fetchone())
        bad["issues"][2]["category"] = "mechanical"                                 # corrected file: imported whole
        r = clearance.import_findings(self.con, "MOC", json.dumps(bad))
        self.assertEqual(len(r["created"]), 3)

    # ------------------------------------------------------------------ removed folders
    def test_removed_folder_is_not_suggested_again_and_its_files_drop_out(self):
        f = self.moc_folder()
        before = {i.get("name") for i in self.items()}
        self.assertIn("MOC Mv1 REV Claude.docx", before)
        access.retire_folder(self.con, f["id"], "test: not this book's folder", cfg=self.cfg)
        access.folder_check(self.con, self.cfg)
        self.assertFalse(any(p["rel"] == f["rel"] for p in access.open_proposals(self.con, "MOC")))
        tm = access.task_materials(self.con, "MOC", "review")
        names = {i.get("name") for i in tm["items"]}
        self.assertNotIn("MOC Mv1 REV Claude.docx", names)                         # not "missing": no longer the book's
        self.assertFalse(any("REV Claude" in u for u in tm["summary"]["unavailable"]))
        access.add_folder(self.con, "MOC", f["root_kind"], f["rel"], "test: put back", cfg=self.cfg)
        scan(self.con, self.cfg)
        self.assertIn("MOC Mv1 REV Claude.docx", {i.get("name") for i in self.items()})

    def test_file_gone_from_a_registered_folder_is_still_missing(self):
        p = self.moc / "MOC Mv1 REV Gemini.docx"
        make_docx(p, ["Review of MOC Mv1 by Gemini", "short"])
        scan(self.con, self.cfg)
        p.unlink()
        scan(self.con, self.cfg)
        it = next(i for i in self.items() if i.get("name") == "MOC Mv1 REV Gemini.docx")
        self.assertEqual(it["access"], "missing")

    # ------------------------------------------------------------------ counts agree with each file's access
    def test_counts_for_files_freed_to_the_cloud(self):
        real = scanmod.is_cloud_only
        scanmod.is_cloud_only = lambda st: True
        try:
            scan(self.con, self.cfg)
            counts = access.book_access(self.con, "MOC")["files"]
            per_file = [access.file_access(r) for r in self.con.execute("SELECT * FROM files WHERE book='MOC' AND present=1")]
            self.assertEqual(counts["readable"], per_file.count("readable"))
            self.assertEqual(counts["online_only"], per_file.count("online-only"))
            self.assertGreater(counts["online_only"], 0)
        finally:
            scanmod.is_cloud_only = real
            scan(self.con, self.cfg)

    # ------------------------------------------------------------------ acceptance is of what was shown
    def test_file_edited_after_the_scan_is_not_accepted_until_scanned(self):
        u = next(u for u in logic.book_units(self.con, "MOC") if u["unit"] == "C5")
        f = next(c for c in u["candidates"] if c["ext"] == ".docx")
        make_docx(Path(f["path"]), ["Chapter 5: rewritten after the scan", "new " * 400])
        with self.assertRaises(ValueError) as cm:
            logic.accept(self.con, self.cfg, f["id"], "test")
        self.assertIn("changed since the last scan", str(cm.exception))
        self.assertIsNone(self.con.execute("SELECT 1 FROM accepted WHERE code='MOC' AND unit='C5'").fetchone())
        scan(self.con, self.cfg)                                                    # now the dashboard shows the new text
        logic.accept(self.con, self.cfg, f["id"], "test")
        a = self.con.execute("SELECT * FROM accepted WHERE code='MOC' AND unit='C5' AND superseded_at IS NULL").fetchone()
        self.assertEqual(a["first_line"], "Chapter 5: rewritten after the scan")
        logic.unaccept(self.con, "MOC", "C5", "test done", cfg=self.cfg)

    def test_vault_copy_of_a_long_name_stays_openable(self):
        name = "MOC C19v3 - " + "A very long working title for a chapter about the hard problem " * 3
        name = name[:200].rstrip() + ".docx"
        make_docx(self.moc / name, ["Chapter 19: Long", "words " * 400])
        scan(self.con, self.cfg)
        f = self.con.execute("SELECT * FROM files WHERE name=?", (name,)).fetchone()
        r = logic.accept(self.con, self.cfg, f["id"], "test")
        self.assertLessEqual(len(r["vault"]), 240)
        a = self.con.execute("SELECT * FROM accepted WHERE code='MOC' AND unit='C19' AND superseded_at IS NULL").fetchone()
        self.assertEqual(a["src_name"], name)                                       # the record keeps the real name
        logic.unaccept(self.con, "MOC", "C19", "test done", cfg=self.cfg)

    # ------------------------------------------------------------------ reviews are this book's
    def test_review_name_from_another_book_is_not_used(self):
        wsw = next(f for f in access.folders(self.con, "WSW"))
        other = Path(scanmod.folder_path(self.cfg, wsw["root_kind"], wsw["rel"])) / "ChatGPT review.docx"
        make_docx(other, ["Review of The Wrong Size of the World", "about WSW only"])
        scan(self.con, self.cfg)
        rid = clearance.create_round(self.con, "MOC", "other", "test: generic names", ["ChatGPT"])
        clearance.record_review(self.con, rid, "ChatGPT", "ChatGPT review.docx", None, "whole book", "complete")
        it = next(i for i in self.items() if i.get("name") == "ChatGPT review.docx")
        self.assertEqual(it["access"], "not on record")
        self.assertIn("filed under WSW", it["label"])
        r = handoff.create(self.con, self.cfg, "MOC", "review")
        self.assertFalse(any(e["original"] and e.get("name") == "ChatGPT review.docx" for e in r["files"]))
        # with the review's fingerprint on record, the same file is recognized wherever it was saved
        sha = self.con.execute("SELECT sha256 FROM files WHERE path=?", (str(other),)).fetchone()[0]
        clearance.record_review(self.con, rid, "ChatGPT", "ChatGPT review.docx", sha, "whole book", "complete", key="rv-sha")
        self.con.execute("DELETE FROM reviews WHERE review_key NOT IN ('rv-sha') AND round_id=?", (rid,))
        it = next(i for i in self.items() if i.get("name") == "ChatGPT review.docx")
        self.assertEqual((it["access"], it["sha256"]), ("readable", sha))
        self.assertIn("filed under WSW", it["label"])

    # ------------------------------------------------------------------ a damaged file doesn't stop the scan
    def test_damaged_zip_does_not_stop_the_scan(self):
        good = self.tmp / "good.docx"
        make_docx(good, ["Chapter 1: Fine", "ok " * 50])
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
            z.writestr("01 - MOC C1v1 - Fine.docx", good.read_bytes())
            z.writestr("02 - MOC C2v1 - Damaged.docx", good.read_bytes())
        raw = bytearray(buf.getvalue())
        i = raw.find(b"word/document.xml", raw.find(b"02 - MOC C2v1")) + 40
        raw[i] ^= 0xFF                                                              # a half-synced download
        pack = self.moc / "MOC listening pack.zip"
        pack.write_bytes(bytes(raw))
        try:
            s = scan(self.con, self.cfg)                                            # 0.3.1: Bad CRC-32, scan lost
            self.assertTrue(any("02 - MOC C2v1 - Damaged.docx" in u for u in s["unreadable"]))
            self.assertIsNotNone(self.con.execute("SELECT 1 FROM files WHERE path=? AND present=1",
                                                  (f"{pack}::01 - MOC C1v1 - Fine.docx",)).fetchone())
        finally:
            pack.unlink()
            scan(self.con, self.cfg)

    def test_one_unreadable_file_keeps_its_record_and_the_scan_finishes(self):
        f = self.con.execute("SELECT * FROM files WHERE book='MOC' AND present=1 AND ext='.docx' ORDER BY id LIMIT 1").fetchone()
        Path(f["path"]).write_bytes(Path(f["path"]).read_bytes() + b" ")           # changed, so it is read again
        real = scanmod.read_text
        tripped = []

        def trips(path, ext):
            if path == scanmod.long_path(f["path"]):
                tripped.append(path)
                raise RecursionError("a reader tripped on this document")
            return real(path, ext)
        scanmod.read_text = trips
        try:
            s = scan(self.con, self.cfg)
        finally:
            scanmod.read_text = real
        self.assertTrue(tripped, "The fixture must exercise the unreadable-file path on Windows too")
        self.assertTrue(any(f["name"] in u for u in s["unreadable"]))
        self.assertEqual(self.con.execute("SELECT present FROM files WHERE id=?", (f["id"],)).fetchone()[0], 1)
        Path(f["path"]).write_bytes(Path(f["path"]).read_bytes()[:-1])
        scan(self.con, self.cfg)

    # ------------------------------------------------------------------ packets carry the chapter list
    def test_chapter_list_change_makes_packets_out_of_date(self):
        r = handoff.create(self.con, self.cfg, "MOC", "drafting")
        logic.set_expected_parts(self.con, "MOC", ", ".join(logic.expected_parts(self.con, "MOC")) or "INT, C1-C21, CON", cfg=self.cfg)
        h = self.con.execute("SELECT * FROM handoffs WHERE packet_id=?", (r["packet_id"],)).fetchone()
        if h["state"] == "current":                                                 # the list did change from empty
            self.assertEqual(json.loads(h["manifest"])["outline"], logic.expected_parts(self.con, "MOC"))
        r = handoff.create(self.con, self.cfg, "MOC", "drafting")
        logic.set_expected_parts(self.con, "MOC", "INT, C1-C22, CON", cfg=self.cfg)
        h = self.con.execute("SELECT * FROM handoffs WHERE packet_id=?", (r["packet_id"],)).fetchone()
        self.assertEqual(h["state"], "outdated")
        self.assertIn("chapter list", h["outdated_reason"])
        self.assertTrue(Path(h["path"], "OUTDATED - read this first.txt").exists())
        logic.set_expected_parts(self.con, "MOC", "INT, C1-C21, CON", cfg=self.cfg)


class LongPaths(unittest.TestCase):
    """Windows opens paths of 260+ characters only in extended-length form; records keep the ordinary path."""

    def test_long_path_form(self):
        short = r"C:\Users\jason\Dropbox\Moon Book\HIM\Chapter 1.docx"
        long_ = r"C:\Users\jason\Dropbox\Moon Book\AAA - Published\Held in Motion\Audio" + "\\x" * 100 + r"\PUT THE FILES HERE.txt"
        self.assertEqual(long_path(short, nt=True), short)
        self.assertEqual(long_path(long_, nt=True), "\\\\?\\" + long_)
        self.assertEqual(long_path(short, force=True, nt=True), "\\\\?\\" + short)
        self.assertEqual(long_path(r"\\server\share" + "\\x" * 150, nt=True), r"\\server\share" + "\\x" * 150)
        self.assertEqual(long_path(long_, nt=False), long_)                         # nothing changes off Windows



def setUpModule():
    """Skipped, with a reason, on a clean checkout: these tests were written against the author's private catalog files."""
    from tests._private import HAVE_PILOT, HAVE_SEED, REASON
    if not (HAVE_SEED and HAVE_PILOT):
        raise unittest.SkipTest(REASON)

if __name__ == "__main__":
    unittest.main()
