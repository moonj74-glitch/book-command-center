"""0.4.11: the surgical repair path (Plan v2 §5.7). A repair order names the exact base version, the paragraphs that may
change and the protected ones; while it is open, a change outside the authorized paragraphs blocks acceptance.
Synthetic chapters only, so these run on a clean checkout too."""
import sys
import unittest
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))

from bookcc import api, logic, repair, web                  # noqa: E402
from tests.fixture import make_docx                         # noqa: E402
from tests.test_release_048 import Library                  # noqa: E402

BASE = ["Chapter 1: Beginnings", "Protected opening.", "A sentence with an error.", "A fine sentence.",
        "Another fine sentence.", "The last sentence."]


class Repairs(Library):
    def setUp(self):
        super().setUp()
        make_docx(self.book / "EXB C1v1 - Beginnings.docx", BASE)
        self.scan()
        logic.accept(self.con, self.cfg, self.row("EXB C1v1 - Beginnings.docx")["id"], "base")
        self.rid = repair.create(self.con, "EXB", "C1", "3", "1-2", "the error is gone; nothing else moves")

    def version(self, n, paras):
        name = f"EXB C1v{n} - Beginnings.docx"
        make_docx(self.book / name, paras)
        self.scan()
        return self.row(name)

    def check(self, f):
        return repair.check(self.con, repair.get(self.con, self.rid), f)

    def state(self):
        return repair.get(self.con, self.rid)["state"]

    def test_an_in_scope_repair_is_accepted_and_closes_the_order(self):
        f = self.version(2, BASE[:2] + ["A sentence, corrected."] + BASE[3:])
        (self.book / "EXB C1v2 CHANGES.md").write_text("Paragraph 3: fixed the error.", encoding="utf-8")
        self.scan()
        c = self.check(f)
        self.assertEqual((c["state"], [x["where"] for x in c["changes"]]), ("in_scope", ["paragraph 3"]))
        self.assertEqual(c["changes_record"], ["EXB C1v2 CHANGES.md"])
        logic.accept(self.con, self.cfg, f["id"], "repair")
        self.assertEqual(self.state(), "done")
        self.assertEqual(repair.get(self.con, self.rid)["result_sha256"], f["sha256"])

    def test_a_change_outside_the_order_blocks_acceptance(self):
        f = self.version(2, BASE[:2] + ["A sentence, corrected."] + BASE[3:4] + ["Rewritten without leave."] + BASE[5:])
        c = self.check(f)
        self.assertEqual(c["state"], "out_of_scope")
        self.assertEqual([x["in_scope"] for x in c["changes"]], [True, False])
        with self.assertRaises(ValueError) as ex:
            logic.accept(self.con, self.cfg, f["id"], "repair")
        self.assertIn("paragraph 5", str(ex.exception))
        self.assertEqual(self.state(), "open")
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM accepted WHERE code='EXB' AND unit='C1'").fetchone()[0], 1)

    def test_a_protected_paragraph_is_named(self):
        c = self.check(self.version(2, BASE[:1] + ["Protected opening, changed."] + BASE[2:]))
        self.assertEqual((c["state"], c["changes"][0]["where"]), ("out_of_scope", "paragraph 2 (protected)"))

    def test_new_text_next_to_an_authorized_paragraph_is_in_scope(self):
        self.assertEqual(self.check(self.version(2, BASE[:3] + ["An added sentence."] + BASE[3:]))["state"], "in_scope")
        self.assertEqual(self.check(self.version(3, BASE[:5] + ["Added far away."] + BASE[5:]))["state"], "out_of_scope")

    def test_removing_an_unauthorized_paragraph_is_out_of_scope(self):
        self.assertEqual(self.check(self.version(2, BASE[:4] + BASE[5:]))["state"], "out_of_scope")

    def test_the_base_itself_or_identical_text_is_not_a_repair(self):
        base = self.row("EXB C1v1 - Beginnings.docx")
        self.assertEqual(self.check(base)["state"], "unchanged")
        with self.assertRaises(ValueError):
            logic.accept(self.con, self.cfg, base["id"], "again")

    def test_a_changed_base_cannot_be_checked(self):
        # Accepting another version in between needs the order cancelled first; then a new order starts from it.
        logic.unaccept(self.con, "EXB", "C1", "test", cfg=self.cfg)
        c = self.check(self.version(2, BASE[:2] + ["A sentence, corrected."] + BASE[3:]))
        self.assertEqual(c["state"], "cannot_check")

    def test_cancelling_needs_a_reason_and_frees_the_part(self):
        with self.assertRaises(ValueError):
            repair.cancel(self.con, self.rid, "")
        repair.cancel(self.con, self.rid, "a full rewrite instead")
        f = self.version(2, ["Chapter 1: Beginnings", "All new."])
        logic.accept(self.con, self.cfg, f["id"], "rewrite")
        self.assertEqual(self.state(), "cancelled")

    def test_order_rules(self):
        repair.cancel(self.con, self.rid, "test")
        for allowed, protected in (("", "1"), ("7", ""), ("2-3", "3"), ("x", "")):
            with self.assertRaises(ValueError, msg=(allowed, protected)):
                repair.create(self.con, "EXB", "C1", allowed, protected, "")
        repair.create(self.con, "EXB", "C1", "3-4", "", "")
        with self.assertRaises(ValueError):                                   # one open order per part
            repair.create(self.con, "EXB", "C1", "5", "", "")
        with self.assertRaises(ValueError):                                   # no accepted base
            repair.create(self.con, "EXB", "C2", "1", "", "")

    # GPT's plan review, 0.4.11
    def test_new_text_against_a_protected_paragraph_is_out_of_scope(self):
        c = self.check(self.version(2, BASE[:2] + ["Slipped in after the protected opening."] + BASE[2:]))
        self.assertEqual((c["state"], c["changes"][0]["where"]), ("out_of_scope", "new text after paragraph 2 (next to protected text)"))

    def test_splitting_an_authorized_paragraph_is_in_scope(self):
        self.assertEqual(self.check(self.version(2, BASE[:2] + ["A sentence.", "With the error fixed."] + BASE[3:]))["state"], "in_scope")

    def test_a_changed_text_reader_cannot_be_checked(self):
        self.con.execute("UPDATE repairs SET extract_version=0 WHERE id=?", (self.rid,))
        f = self.version(2, BASE[:2] + ["A sentence, corrected."] + BASE[3:])
        self.assertEqual(self.check(f)["state"], "cannot_check")
        with self.assertRaises(ValueError):
            logic.accept(self.con, self.cfg, f["id"], "repair")

    def test_repeated_paragraphs_cannot_hide_a_removal(self):
        repair.cancel(self.con, self.rid, "new base")
        dup = ["Title", "* * *", "Fix me.", "* * *", "Keep.", "* * *", "Keep too."]
        logic.accept(self.con, self.cfg, self.version(2, dup)["id"], "base with scene breaks")
        self.rid = repair.create(self.con, "EXB", "C1", "3", "", "")
        self.assertEqual(self.check(self.version(3, dup[:2] + ["Fixed."] + dup[3:]))["state"], "in_scope")
        for n, cand in enumerate((dup[:2] + ["Fixed."] + dup[4:],                       # a scene break removed
                                  dup[:2] + ["Fixed."] + dup[3:5] + dup[6:],            # another one removed
                                  dup[:2] + ["Fixed."] + dup[3:] + ["* * *"]), 4):      # one added at the end
            self.assertEqual(self.check(self.version(n, cand))["state"], "out_of_scope", cand)

    # Vibe's code review, 0.4.11
    def test_a_file_edited_after_the_scan_is_refused(self):
        f = self.version(2, BASE[:2] + ["A sentence, corrected."] + BASE[3:])
        self.assertEqual(self.check(f)["state"], "in_scope")
        make_docx(self.book / f["name"], ["Chapter 1: Beginnings", "Protected opening, quietly changed."] + BASE[2:])
        with self.assertRaises(ValueError) as ex:                              # no new scan: the check saw the old text
            logic.accept(self.con, self.cfg, f["id"], "repair")
        self.assertIn("changed since the last scan", str(ex.exception))
        self.assertEqual(self.state(), "open")

    def test_the_card_numbers_the_base_paragraphs(self):
        status, card = api.route(self.con, f"/api/repair/RP{self.rid}", {})
        self.assertEqual(status, 200)
        self.assertEqual((card["may_change"], card["protected"]), ("3", "1-2"))
        self.assertEqual(card["paragraphs"][2], {"n": 3, "text": "A sentence with an error."})
        self.assertEqual(len(card["paragraphs"]), len(BASE))
        self.assertEqual(api.route(self.con, "/api/repair/999", {})[0], 404)

    def test_the_part_page_shows_the_order_and_checks_and_changes_nothing(self):
        web._con, web._cfg = self.con, self.cfg
        self.addCleanup(setattr, web, "_con", None)
        self.version(2, BASE[:4] + ["Rewritten without leave."] + BASE[5:])
        self.con.commit()
        before = self.con.total_changes
        html = web.unit_page("EXB", "C1")
        self.assertEqual(self.con.total_changes, before)
        self.assertIn(f"Repair order RP{self.rid} is open", html)
        self.assertIn("changes outside the authorized paragraphs", html)
        repair.cancel(self.con, self.rid, "test")
        self.assertIn("Order the repair", web.unit_page("EXB", "C1"))


if __name__ == "__main__":
    unittest.main()
