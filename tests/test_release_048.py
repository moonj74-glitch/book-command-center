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

from bookcc import clearance, db, reading, scan, seed      # noqa: E402
from tests.fixture import DOCX_CT, RELS, make_docx         # noqa: E402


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


class AMissingRootSpelledDifferently(Library):
    """Defect 2: the absent-root test compared the settings' root as typed with stored paths, so a root spelled another
    way (C:/Users/... for C:\\Users\\..., or /x/./y) made every file on a missing drive read as gone."""

    def test_its_files_are_not_marked_gone(self):
        make_docx(self.book / "EXB Ch1v1 - One.docx", ["Chapter 1", "hello world"])
        self.scan()
        cfg = dict(self.cfg, roots=dict(self.cfg["roots"]))
        parent, leaf = os.path.split(str(self.icloud))
        cfg["roots"]["icloud"] = parent + os.sep + "." + os.sep + leaf + os.sep
        if os.name == "nt":
            cfg["roots"]["icloud"] = cfg["roots"]["icloud"].replace("\\", "/")
        self.assertEqual(self.scan(cfg)["missing"], 0)
        shutil.move(str(self.icloud), str(self.icloud) + " away")
        s = self.scan(cfg)
        self.assertEqual(s["roots_missing"], ["icloud"])
        self.assertEqual(s["missing"], 0)
        r = self.row("EXB Ch1v1 - One.docx")
        self.assertEqual(r["present"], 1)
        self.assertNotEqual(r["change_kind"], "gone")


class ARefusedFindingsFileLeavesNothing(Library):
    """Defect 3: the importer's round and reviews were committed as they were made, so a file refused later (here a
    severity written as a number) left its round and its reviews in the record."""

    def counts(self):
        return [self.con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("rounds", "reviews", "issues", "events")]

    def payload(self, **issue):
        return {"schema_version": 3, "book": "EXB",
                "round": {"key": "r2", "kind": "other", "purpose": "q", "expected_reviewers": ["GPT"]},
                "reviews": [{"key": "rv1", "reviewer": "GPT", "coverage": "complete"}],
                "issues": [dict({"key": "i2", "finding": "Typo", "category": "mechanical"}, **issue)]}

    def test_a_wrong_type_is_refused_whole_with_a_plain_message(self):
        before = self.counts()
        for bad in ({"severity": 2}, {"unit": 4}, {"observations": "GPT said so"}, {"source": "a book"},
                    {"digital_routes": [1, 2]}):
            with self.assertRaises(ValueError) as cm:
                clearance.import_findings(self.con, "EXB", self.payload(**bad))
            self.assertIn("Nothing was imported", str(cm.exception))
            self.assertEqual(self.counts(), before, bad)
        p = self.payload()
        p["reviews"][0]["coverage"] = True
        with self.assertRaises(ValueError):
            clearance.import_findings(self.con, "EXB", p)
        self.assertEqual(self.counts(), before)
        self.assertEqual(len(clearance.import_findings(self.con, "EXB", self.payload(severity="low"))["created"]), 1)

    def test_any_error_while_writing_rolls_the_whole_file_back(self):
        before = self.counts()
        with mock.patch.object(clearance, "add_issue", side_effect=RuntimeError("disk trouble")):
            with self.assertRaises(RuntimeError):
                clearance.import_findings(self.con, "EXB", self.payload())
        self.assertEqual(self.counts(), before)

    def test_rounds_and_reviews_made_on_their_own_are_still_saved(self):
        rid = clearance.create_round(self.con, "EXB", "other", "p", ["GPT"])
        clearance.record_review(self.con, rid, "GPT", coverage="complete")
        self.con.rollback()
        self.assertEqual(self.counts()[:2], [1, 1])


class ARoundWithNoReviewsIsNotAReview(Library):
    """Defect 4: a round with no expected reviewers and no reviews gave no review gap, so the verdict could say
    "Reviews complete: physical-book lookups are the only open items" when no review was ever received."""

    def imp(self, issues):
        return clearance.import_findings(self.con, "EXB", {
            "schema_version": 3, "book": "EXB",
            "round": {"key": "r1", "kind": "source-clearance review", "purpose": "p",
                      "manuscript": {"file": "EXB Mv3.docx", "sha256": "a" * 64}},
            "issues": issues})

    def test_physical_lookups_only(self):
        self.imp([{"key": "i1", "finding": "Quote needs checking in print", "category": "physical-source", "unit": "C1",
                   "source": {"title": "Some Book"}, "question": "Is the quote on p.12?", "digital_routes": ["Google Books"]}])
        s = clearance.summary(self.con, "EXB")
        self.assertNotEqual(s["state"], "only-physical")
        self.assertTrue(any("no reviews recorded in round" in g for g in s["review_gaps"]), s["review_gaps"])

    def test_nothing_open(self):
        rid = self.imp([{"key": "i1", "finding": "Typo", "category": "mechanical"}])["round_id"]
        clearance.update_issue(self.con, "EXB-0001", {"status": "rejected-with-reason", "disposition": "not a typo"})
        self.assertEqual(clearance.summary(self.con, "EXB")["state"], "review-incomplete")
        clearance.record_review(self.con, rid, "GPT", coverage="complete")
        self.assertEqual(clearance.summary(self.con, "EXB")["state"], "nothing-open")


class WordTextBoxesAreReadOnce(unittest.TestCase):
    """Defect 5: a Word text box (mc:AlternateContent with a Choice and its legacy Fallback, each holding the same
    w:txbxContent paragraphs) was extracted up to four times and glued into the paragraph around it."""

    NS = ('xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
          'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" xmlns:wps="x" '
          'xmlns:v="urn:schemas-microsoft-com:vml"')

    def docx(self, body):
        import io
        b = io.BytesIO()
        with zipfile.ZipFile(b, "w") as z:
            z.writestr("[Content_Types].xml", DOCX_CT)
            z.writestr("_rels/.rels", RELS)
            z.writestr("word/document.xml", f'<?xml version="1.0"?><w:document {self.NS}><w:body>{body}</w:body></w:document>')
        return b.getvalue()

    def test_a_text_box_is_its_own_paragraph_once(self):
        tb = ('<w:txbxContent><w:p><w:r><w:t>Sidebar text</w:t></w:r></w:p>'
              '<w:p><w:r><w:t>Second line</w:t></w:r></w:p></w:txbxContent>')
        body = ('<w:p><w:r><w:t>Before. </w:t></w:r><w:r><mc:AlternateContent><mc:Choice Requires="wps"><w:drawing>'
                f'<wps:txbx>{tb}</wps:txbx></w:drawing></mc:Choice><mc:Fallback><w:pict><v:textbox>{tb}</v:textbox>'
                '</w:pict></mc:Fallback></mc:AlternateContent></w:r><w:r><w:t>After.</w:t></w:r></w:p>'
                '<w:p><w:r><w:t>Next paragraph</w:t></w:r></w:p>'
                '<w:tbl><w:tr><w:tc><w:p><w:r><w:t>In a table</w:t></w:r></w:p></w:tc></w:tr></w:tbl>')
        self.assertEqual(scan.text_from_bytes(self.docx(body), ".docx"),
                         ["Before. After.", "Sidebar text", "Second line", "Next paragraph", "In a table"])

    def test_the_extractor_version_is_raised_and_the_note_is_true(self):
        self.assertGreaterEqual(scan.EXTRACT_VERSION, 3)
        self.assertNotIn("text boxes, images", reading.EXTRACTION_NOTE[".docx"])
        self.assertIn("text box", reading.EXTRACTION_NOTE[".docx"])


class ChangesForOneBookIncludeItsReviewRecords(Library):
    """Defect 6: /api/changes?book=CODE kept only events whose target was CODE or "CODE ...", leaving out the book's
    clearance events (issues "EXB-0001", rounds "round N", import conflicts "finding EXB-0001 · ...")."""

    def test_clearance_events_are_listed_for_their_book_only(self):
        from bookcc import resume
        self.con.execute("INSERT INTO books(code,title,stage) VALUES('E_B','Underscore book','Chapter work and development')")
        p = {"schema_version": 3, "book": "EXB", "round": {"key": "r1", "kind": "other", "purpose": "p",
                                                         "expected_reviewers": ["GPT"]},
             "issues": [{"key": "i1", "finding": "Typo on p1", "category": "mechanical"}]}
        clearance.import_findings(self.con, "EXB", p)
        rev = db.revision(self.con)
        clearance.record_review(self.con, 1, "GPT", coverage="complete", key="rv1")
        clearance.update_issue(self.con, "EXB-0001", {"status": "rejected-with-reason", "disposition": "not a typo"})
        clearance.close_round(self.con, 1)
        from bookcc import access
        access.set_hold(self.con, "EXB", "C1", "waiting for the new chapter")
        p["issues"][0]["finding"] = "Typo on page 1"
        clearance.import_findings(self.con, "EXB", p)
        cid = clearance.open_conflicts(self.con, "EXB")[0]["id"]
        clearance.resolve_conflict(self.con, cid, "keep", "the first wording stands")
        got = [(e["action"], e["target"]) for e in resume.changes(self.con, rev, code="EXB")["events"]]
        everything = [(e["action"], e["target"]) for e in resume.changes(self.con, rev)["events"]]
        self.assertEqual(got, everything)
        for t in ("round 1", "EXB-0001", "finding EXB-0001 · finding", "EXB", "EXB C1"):
            self.assertIn(t, [x[1] for x in got])
        self.assertEqual(resume.changes(self.con, rev, code="EXC")["events"], [])
        self.assertEqual(resume.changes(self.con, rev, code="E_B")["events"], [])     # no wildcard


class AChangedInputSendsTheAIToJason(Library):
    """Defect 7: when a supporting (not required) input changed after the assignment, every receipt failed validation
    for good, while resume kept saying do_assignment and then fix_and_resubmit_receipt."""

    def test_the_next_step_is_ask_jason(self):
        from bookcc import assign, resume
        make_docx(self.book / "EXB Mv1 - Example Book One.docx", ["Chapter 1", "manuscript text " * 50])
        (self.book / "Reviews").mkdir()
        review = self.book / "Reviews" / "GPT review.docx"
        make_docx(review, ["DOCX REVIEW TEXT"])
        self.scan()
        aid = assign.create(self.con, "EXB", "review", "Claude", "Review the book")["id"]
        card = assign.card(self.con, aid)
        self.assertEqual(resume.resume(self.con, "EXB", ai="Claude")["next_eligible_action"]["action"], "do_assignment")
        self.assertIn(False, [i["required"] for i in card["inputs"]])
        make_docx(review, ["DOCX REVIEW TEXT, edited"])
        os.utime(review, (time.time() + 10,) * 2)
        self.scan()
        nxt = resume.resume(self.con, "EXB", ai="Claude")["next_eligible_action"]
        self.assertEqual(nxt["action"], "ask_jason")
        self.assertIn("an input changed after the assignment", nxt["why"])
        ms = [i for i in card["inputs"] if i["need"] == "manuscript"][0]
        out = assign.submit(self.con, {"assignment": aid, "ai": "Claude", "token": card["receipt"]["token"],
                                       "rules_version": assign.RULES_VERSION,
                                       "output": {"name": "review.md", "text": "My review"},
                                       "coverage": [{"ref": ms["ref"], "sha256": ms["sha256"], "whole": True}],
                                       "claims": {"complete": True}})
        self.assertEqual(out["state"], "failed")                  # validation is not loosened
        self.assertEqual(resume.resume(self.con, "EXB", ai="Claude")["next_eligible_action"]["action"], "ask_jason")


class AZipWithALargeMemberIsStillIndexed(Library):
    """Defect 8: a zip was refused whole when any member was over max_text_mb (an mp3 beside the chapter files), so
    its documents were never indexed, and after the first scan never named."""

    def test_the_large_member_is_skipped_on_its_own(self):
        self.cfg["max_text_mb"] = 1
        with zipfile.ZipFile(self.book / "EXB Listening Pack.zip", "w", zipfile.ZIP_STORED) as zf:
            zf.writestr("EXB Ch1v1 - One.txt", "Chapter one text")
            zf.writestr("EXB Ch1v1 - One notes.txt", "x" * (2 * 1024 * 1024))
            zf.writestr("EXB Ch1 audio.mp3", os.urandom(2 * 1024 * 1024))
        s = self.scan()
        self.assertEqual(s["unreadable"], [])
        self.assertEqual(self.text("EXB Ch1v1 - One.txt"), "Chapter one text")
        self.assertIsNone(self.row("EXB Ch1v1 - One notes.txt"))      # too large to read: skipped, as before
        self.assertIsNone(self.row("EXB Ch1 audio.mp3"))

    def test_archive_limits_still_hold(self):
        with zipfile.ZipFile(self.book / "EXB Bomb.zip", "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("EXB Ch2v1 - Two.txt", "Chapter two text")
            zf.writestr("EXB Ch2v1 - Zeros.txt", b"\0" * (30 * 1024 * 1024))
        s = self.scan()
        self.assertTrue(any("EXB Bomb.zip" in u for u in s["unreadable"]), s["unreadable"])
        self.assertIsNone(self.row("EXB Ch2v1 - Two.txt"))


class LargeOriginalsGoIntoPackets(Library):
    """Defect 9: packet originals were read with the 25 MB document limit although handoff_max_mb is 300, so a
    manuscript with large images could not be copied, and the summary still said "Manuscript accessible"."""

    def manuscript(self, extra_mb):
        p = self.book / "EXB Mv1 - Example Book One.docx"
        make_docx(p, ["Chapter 1", "manuscript text"])
        with zipfile.ZipFile(p, "a", zipfile.ZIP_STORED) as z:
            z.writestr("word/media/image1.png", os.urandom(extra_mb * 1024 * 1024))
        self.scan()
        return p

    def test_a_26_mb_manuscript_is_copied(self):
        from bookcc import handoff
        p = self.manuscript(26)
        r = handoff.create(self.con, self.cfg, "EXB", "review")
        ms = [e for e in r["files"] if e["need"] == "manuscript"][0]
        self.assertEqual(ms.get("not_included"), None)
        self.assertEqual((Path(r["path"]) / ms["original"]).read_bytes(), p.read_bytes())
        self.assertNotEqual(r["summary"]["state"], "blocked")

    def test_a_manuscript_left_out_is_not_called_accessible(self):
        from bookcc import handoff
        self.manuscript(2)
        self.cfg["handoff_max_mb"] = 1
        r = handoff.create(self.con, self.cfg, "EXB", "review")
        self.assertEqual(r["summary"]["state"], "blocked")
        self.assertNotIn("Manuscript accessible", r["summary"]["text"])
        self.assertIn("Manuscript not copied into the packet", r["summary"]["text"])


class TextNamesInAPacketAreUnique(Library):
    """Defect 10: "GPT review.docx" and "GPT review.txt" in one subfolder both wrote text/reviews/GPT review.md, so
    packet.json pointed one entry at the other's text."""

    def test_each_entry_points_at_its_own_text(self):
        from bookcc import handoff
        make_docx(self.book / "EXB Mv1 - Example Book One.docx", ["Chapter 1", "manuscript text"])
        (self.book / "Reviews").mkdir()
        make_docx(self.book / "Reviews" / "GPT review.docx", ["DOCX REVIEW TEXT"])
        (self.book / "Reviews" / "GPT review.txt").write_text("TXT REVIEW TEXT", encoding="utf-8")
        self.scan()
        r = handoff.create(self.con, self.cfg, "EXB", "review")
        folder = Path(r["path"])
        manifest = json.loads((folder / "packet.json").read_text(encoding="utf-8"))
        for entries in (r["files"], manifest["files"]):
            got = {e["name"]: (folder / e["text"]).read_text(encoding="utf-8") for e in entries
                   if e["name"] and e["name"].startswith("GPT review")}
            self.assertEqual(got, {"GPT review.docx": "DOCX REVIEW TEXT", "GPT review.txt": "TXT REVIEW TEXT"})
        texts = [e["text"] for e in manifest["files"] if e.get("text")]
        self.assertEqual(len(texts), len(set(texts)))


class ADamagedZipKeepsItsDocuments(Library):
    """Defect 11: a zip that could not be opened (damaged, half-synced) had its indexed documents marked gone and was
    not named among the files that could not be read."""

    def test_named_and_its_documents_are_not_gone(self):
        z = self.book / "EXB Pack2.zip"
        with zipfile.ZipFile(z, "w") as zf:
            zf.writestr("EXB Ch2v1 - Two.txt", "Chapter two text")
        self.scan()
        rev = self.row("EXB Ch2v1 - Two.txt")["changed_rev"]
        data = z.read_bytes()
        z.write_bytes(data[:len(data) // 2])
        os.utime(z, (time.time() + 5,) * 2)
        s = self.scan()
        self.assertTrue(any(str(z) in u for u in s["unreadable"]), s["unreadable"])
        self.assertEqual(s["missing"], 0)
        r = self.row("EXB Ch2v1 - Two.txt")
        self.assertEqual(r["present"], 1)
        self.assertEqual(r["changed_rev"], rev)
        self.assertIsNone(self.text("EXB Ch2v1 - Two.txt"))      # not the damaged zip's text


class TheChangedCountCountsChanges(Library):
    """Defect 12: every scan counted as "changed" the online-only files never hashed, every document over max_text_mb
    (re-hashed each time) and every document of a zip read again, though none had changed."""

    def test_an_unchanged_library_has_no_changes(self):
        self.cfg["max_text_mb"] = 1
        (self.book / "EXB Mv1 - Big.txt").write_text("word " * 300000, encoding="utf-8")
        z = self.book / "EXB Listening Pack.zip"

        def pack(three):
            with zipfile.ZipFile(z, "w") as zf:
                zf.writestr("EXB Ch1v1 - One.txt", "Chapter one text")
                zf.writestr("EXB Ch3v1 - Three.txt", three)
        pack("Chapter three text")
        make_docx(self.book / "EXB Ch2v1 - Two.docx", ["Chapter 2", "text"])
        cloud_size = os.stat(self.book / "EXB Ch2v1 - Two.docx").st_size     # online-only from the start: never hashed
        hashed, orig_sha = [], scan.sha256
        with mock.patch.object(scan, "is_cloud_only", lambda st: st.st_size == cloud_size), \
                mock.patch.object(scan, "sha256", lambda p: hashed.append(os.path.basename(p)) or orig_sha(p)):
            self.assertEqual(self.scan()["new"], 5)
            self.assertIsNone(self.row("EXB Ch2v1 - Two.docx")["sha256"])
            hashed.clear()
            for _ in range(2):
                s = self.scan()
                self.assertEqual((s["new"], s["changed"], s["missing"]), (0, 0, 0), s)
            pack("Chapter three, revised")                   # the zip and one document in it changed; the other did not
            os.utime(z, (time.time() + 5,) * 2)
            self.assertEqual(self.scan()["changed"], 2)
            self.assertNotIn("EXB Mv1 - Big.txt", hashed)    # too large for text, unchanged: not hashed again
            self.assertIsNone(self.row("EXB Mv1 - Big.txt")["text_ver"])
            (self.book / "EXB Mv1 - Big.txt").write_text("other " * 300000, encoding="utf-8")
            os.utime(self.book / "EXB Mv1 - Big.txt", (time.time() + 10,) * 2)
            self.assertEqual(self.scan()["changed"], 1)       # a real change still counts, once
            self.assertEqual(self.scan()["changed"], 0)

class AStandardUnitWithALeadingZero(Library):
    """names.py: a standard name with a leading zero in its unit ("EXB C04v2 - Title") is C4, as legacy names read it."""

    def test_c04_is_c4(self):
        from bookcc.names import NameReader
        reader = NameReader(db.book_reader_rows(self.con))
        p = reader.read("EXB C04v2 - Four.docx")
        self.assertEqual((p.unit, p.version_label, p.standard), ("C4", "C4v2", True))
        self.assertEqual(reader.read("EXB C10v1 - Ten.docx").unit, "C10")
        self.assertEqual(reader.read("EXB IL02 - Plate.docx").unit, "IL2")


if __name__ == "__main__":
    unittest.main()
