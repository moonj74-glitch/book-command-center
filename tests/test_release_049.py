"""0.4.9: outputs built from accepted parts (Plan v2, build step 3: assembly and listening) and their lineage.
Milestone: a listening ZIP is built from accepted parts; changing one accepted chapter flags that ZIP as outdated.
Synthetic records and folders only, so they run on a clean checkout too."""
import hashlib
import json
import os
import sys
import unittest
import zipfile
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))

from bookcc import access, logic, outputs, web                # noqa: E402
from tests.fixture import make_docx                           # noqa: E402
from tests.test_release_048 import Library                    # noqa: E402


def sha(b):
    return hashlib.sha256(b).hexdigest()


class Outputs(Library):
    def setUp(self):
        super().setUp()
        make_docx(self.book / "EXB C1v1 - Beginnings.docx", ["Chapter 1: Beginnings", "The first chapter's text."])
        make_docx(self.book / "EXB C2v1 - Middles.docx", ["Chapter 2: Middles", "The second chapter's text & more."])
        self.scan()
        logic.set_expected_parts(self.con, "EXB", "C1-C2", cfg=self.cfg)
        for n in ("EXB C1v1 - Beginnings.docx", "EXB C2v1 - Middles.docx"):
            logic.accept(self.con, self.cfg, self.row(n)["id"], "test acceptance")

    def accept_new_c1(self, text="A rewritten first chapter."):
        make_docx(self.book / "EXB C1v2 - Beginnings.docx", ["Chapter 1: Beginnings", text])
        self.scan()
        logic.accept(self.con, self.cfg, self.row("EXB C1v2 - Beginnings.docx")["id"], "newer version")

    def count(self):
        return self.con.execute("SELECT COUNT(*) FROM outputs").fetchone()[0]


class TheMilestone(Outputs):
    def test_zip_built_then_a_changed_chapter_flags_it_outdated(self):
        r = outputs.build(self.con, self.cfg, "EXB", "listening_zip")
        self.assertEqual(r["state"], "built")
        o = r["output"]
        with zipfile.ZipFile(o["path"]) as z:
            names = z.namelist()
            self.assertEqual(names, ["01 C1 - Chapter 1 Beginnings.docx", "02 C2 - Chapter 2 Middles.docx", "manifest.json"])
            acc = {a["unit"]: a["sha256"] for a in self.con.execute("SELECT * FROM accepted WHERE superseded_at IS NULL")}
            self.assertEqual(sha(z.read(names[0])), acc["C1"])                     # the accepted bytes, unchanged
            self.assertEqual([p["sha256"] for p in json.loads(z.read("manifest.json"))["parts"]], [acc["C1"], acc["C2"]])
        self.assertTrue(outputs.state(self.con, o)["current"])

        again = outputs.build(self.con, self.cfg, "EXB", "listening_zip")         # unchanged parts: no new output
        self.assertEqual((again["state"], again["output"]["id"], self.count()), ("reused", o["id"], 1))

        self.accept_new_c1()
        old = self.con.execute("SELECT * FROM outputs WHERE id=?", (o["id"],)).fetchone()
        st = outputs.state(self.con, old)
        self.assertFalse(st["current"])
        self.assertIn("C1", st["why"].replace("Chapter 1", "C1"))
        self.assertIsNotNone(old["stale_at"])

        new = outputs.build(self.con, self.cfg, "EXB", "listening_zip")
        self.assertEqual(new["state"], "built")
        self.assertNotEqual(new["output"]["fingerprint"], o["fingerprint"])
        self.assertEqual(self.count(), 2)
        self.assertTrue(Path(o["path"]).exists())                                   # history is kept, never overwritten


class Approval(Outputs):
    def test_approval_lapses_and_is_never_inherited(self):
        o = outputs.build(self.con, self.cfg, "EXB", "listening_zip")["output"]
        outputs.approve(self.con, self.cfg, o["id"], "listened through")
        self.assertTrue(outputs.state(self.con, self.con.execute("SELECT * FROM outputs WHERE id=?", (o["id"],)).fetchone())["approved"])
        self.accept_new_c1()
        old = self.con.execute("SELECT * FROM outputs WHERE id=?", (o["id"],)).fetchone()
        self.assertIsNone(old["approved_at"])
        self.assertIn("lapsed", old["lapsed"])
        with self.assertRaises(ValueError):
            outputs.approve(self.con, self.cfg, o["id"], "try again")              # out of date: can't be approved
        new = outputs.build(self.con, self.cfg, "EXB", "listening_zip")["output"]
        self.assertIsNone(new["approved_at"])

    def test_going_back_to_the_old_version_does_not_bring_back_the_approval(self):
        o = outputs.build(self.con, self.cfg, "EXB", "listening_zip")["output"]
        outputs.approve(self.con, self.cfg, o["id"], "ok")
        first_c1 = self.row("EXB C1v1 - Beginnings.docx")["id"]
        self.accept_new_c1()
        logic.accept(self.con, self.cfg, first_c1, "back to v1")
        again = outputs.build(self.con, self.cfg, "EXB", "listening_zip")
        self.assertEqual((again["state"], again["output"]["id"]), ("reused", o["id"]))
        st = outputs.state(self.con, again["output"])
        self.assertTrue(st["current"])
        self.assertFalse(st["approved"])

    def test_approval_needs_the_file_intact_and_can_be_withdrawn(self):
        o = outputs.build(self.con, self.cfg, "EXB", "listening_zip")["output"]
        Path(o["path"]).write_bytes(b"tampered")
        with self.assertRaises(ValueError):
            outputs.approve(self.con, self.cfg, o["id"], "")
        self.assertEqual(outputs.build(self.con, self.cfg, "EXB", "listening_zip")["state"], "restored")
        outputs.approve(self.con, self.cfg, o["id"], "")
        outputs.withdraw(self.con, o["id"], "changed my mind")
        row = self.con.execute("SELECT * FROM outputs WHERE id=?", (o["id"],)).fetchone()
        self.assertIsNone(row["approved_at"])
        self.assertIn("changed my mind", row["lapsed"])


class Lineage(Outputs):
    def test_withdrawn_acceptance_and_a_new_chapter_list_make_it_outdated(self):
        o = outputs.build(self.con, self.cfg, "EXB", "listening_zip")["output"]
        logic.set_expected_parts(self.con, "EXB", "C2, C1", cfg=self.cfg)
        self.assertIn("chapter list", outputs.state(self.con, o)["why"])
        logic.set_expected_parts(self.con, "EXB", "C1-C2", cfg=self.cfg)
        logic.unaccept(self.con, "EXB", "C2", "not final", cfg=self.cfg)
        self.assertIn("no longer accepted", outputs.state(self.con, o)["why"])

    def test_reaccepting_identical_bytes_leaves_it_current(self):
        o = outputs.build(self.con, self.cfg, "EXB", "listening_zip")["output"]
        logic.accept(self.con, self.cfg, self.row("EXB C1v1 - Beginnings.docx")["id"], "same file again")
        row = self.con.execute("SELECT * FROM outputs WHERE id=?", (o["id"],)).fetchone()
        self.assertIsNone(row["stale_at"])
        self.assertTrue(outputs.state(self.con, row)["current"])


class Manuscript(Outputs):
    def test_docx_and_txt_in_chapter_order(self):
        d = outputs.build(self.con, self.cfg, "EXB", "manuscript_docx")["output"]
        t = outputs.build(self.con, self.cfg, "EXB", "manuscript_txt")["output"]
        text = Path(t["path"]).read_text(encoding="utf-8")
        self.assertLess(text.index("Chapter 1: Beginnings"), text.index("Chapter 2: Middles"))
        self.assertIn("The second chapter's text & more.", text)
        with zipfile.ZipFile(d["path"]) as z:
            self.assertIsNone(z.testzip())
            doc = z.read("word/document.xml").decode("utf-8")
        self.assertIn("&amp; more", doc)
        self.assertEqual(doc.count("Heading1"), 2)
        self.assertEqual(doc.count("pageBreakBefore"), 1)
        from bookcc import scan
        self.assertEqual(scan.text_from_bytes(Path(d["path"]).read_bytes(), ".docx")[0], "Chapter 1: Beginnings")
        self.assertEqual(d["words"], sum(a["words"] for a in self.con.execute("SELECT words FROM accepted WHERE superseded_at IS NULL")))

    def test_same_parts_give_identical_bytes(self):
        d = outputs.build(self.con, self.cfg, "EXB", "manuscript_docx")["output"]
        first = Path(d["path"]).read_bytes()
        os.remove(d["path"])
        r = outputs.build(self.con, self.cfg, "EXB", "manuscript_docx")
        self.assertEqual(r["state"], "restored")
        self.assertEqual(Path(d["path"]).read_bytes(), first)


class ReviewFindings(Outputs):
    """GPT's review of 0.4.9: identity covers everything in the bytes; nothing left out silently; no approval under a hold."""

    def test_same_bytes_accepted_under_a_new_name_give_a_new_zip(self):
        o = outputs.build(self.con, self.cfg, "EXB", "listening_zip")["output"]
        src = self.book / "EXB C2v1 - Middles.docx"
        (self.book / "EXB C2v1 - Middles renamed.docx").write_bytes(src.read_bytes())
        src.unlink()
        self.scan()
        logic.accept(self.con, self.cfg, self.row("EXB C2v1 - Middles renamed.docx")["id"], "same text, new name")
        r = outputs.build(self.con, self.cfg, "EXB", "listening_zip")
        self.assertEqual(r["state"], "built")
        with zipfile.ZipFile(r["output"]["path"]) as z:
            names = [p["accepted_name"] for p in json.loads(z.read("manifest.json"))["parts"]]
        self.assertIn("EXB C2v1 - Middles renamed.docx", names)
        self.assertTrue(outputs.state(self.con, o)["current"])                   # its files are still the accepted bytes

    def test_what_the_manuscript_leaves_out_is_named(self):
        p = self.book / "EXB C2v2 - Middles.docx"
        make_docx(p, ["Chapter 2: Middles", "Text with a note."])
        with zipfile.ZipFile(p, "a") as z:
            z.writestr("word/media/image1.png", b"\x89PNG")
            z.writestr("word/footnotes.xml", '<w:footnotes xmlns:w="w"><w:footnote w:id="-1"/><w:footnote w:id="0"/>'
                                             '<w:footnote w:id="1"><w:p/></w:footnote></w:footnotes>')
        self.scan()
        logic.accept(self.con, self.cfg, self.row("EXB C2v2 - Middles.docx")["id"], "with a note")
        o = outputs.build(self.con, self.cfg, "EXB", "manuscript_docx")["output"]
        left = " ".join(json.loads(o["left_out"]))
        self.assertIn("pictures", left)
        self.assertIn("footnotes", left)
        self.assertNotIn("Chapter 1", left)                                      # C1 has neither

    def test_no_approval_while_a_hold_applies(self):
        o = outputs.build(self.con, self.cfg, "EXB", "listening_zip")["output"]
        access.set_hold(self.con, "EXB", None, "Rights question")
        with self.assertRaises(ValueError) as cm:
            outputs.approve(self.con, self.cfg, o["id"], "")
        self.assertIn("Rights question", str(cm.exception))


class Refusals(Outputs):
    def assertRefused(self, kind="listening_zip"):
        with self.assertRaises(ValueError) as cm:
            outputs.build(self.con, self.cfg, "EXB", kind)
        self.assertEqual(self.count(), 0)
        self.assertFalse(list((Path(self.cfg["_data"]) / "outputs").glob("*/*")) if (Path(self.cfg["_data"]) / "outputs").exists() else [])
        return str(cm.exception)

    def test_no_chapter_list(self):
        self.con.execute("DELETE FROM expected_parts")
        self.assertIn("No chapter list", self.assertRefused())

    def test_a_part_not_accepted(self):
        logic.set_expected_parts(self.con, "EXB", "C1-C3", cfg=self.cfg)
        self.assertIn("not accepted yet", self.assertRefused())

    def test_an_accepted_part_not_on_the_list(self):
        logic.set_expected_parts(self.con, "EXB", "C1", cfg=self.cfg)
        self.assertIn("not on the chapter list", self.assertRefused())

    def test_a_hold(self):
        access.set_hold(self.con, "EXB", "C2", "Waiting on a source")
        self.assertIn("Waiting on a source", self.assertRefused())

    def test_a_vault_file_that_no_longer_matches(self):
        a = self.con.execute("SELECT * FROM accepted WHERE unit='C2' AND superseded_at IS NULL").fetchone()
        Path(a["vault_path"]).write_bytes(b"changed in the vault")
        self.assertIn("could not be verified", self.assertRefused("manuscript_txt"))


class Dashboard(Outputs):
    def test_book_page_shows_outputs_and_changes_nothing(self):
        web._con, web._cfg = self.con, self.cfg
        self.addCleanup(setattr, web, "_con", None)
        o = outputs.build(self.con, self.cfg, "EXB", "listening_zip")["output"]
        outputs.approve(self.con, self.cfg, o["id"], "")
        self.accept_new_c1()
        outputs.build(self.con, self.cfg, "EXB", "listening_zip")
        self.con.commit()
        before = self.con.total_changes
        html = web.book_page("EXB")
        self.assertEqual(self.con.total_changes, before)
        self.assertIn("Outputs from accepted parts", html)
        self.assertIn("out of date", html)
        self.assertIn("lapsed", html)
        self.assertIn("Approve this file", html)
        self.assertIn("Word count", html)


if __name__ == "__main__":
    unittest.main()
