"""Independent author-workflow checks. Only the example catalog and temporary files."""
import datetime
import os
import sqlite3
import zipfile
from pathlib import Path
from unittest.mock import patch

from bookcc import clearance, logic, outputs
from tests.test_release_048 import Library


class AuthorRecord(Library):
    def draft(self, name, text, stamp=1700000000):
        path = self.book / name
        path.write_bytes(text.encode())
        os.utime(path, (stamp, stamp))
        self.scan()
        return self.row(name)

    def accept(self, row):
        return Path(logic.accept(self.con, self.cfg, row["id"], "checked draft")["vault"])

    def build(self, book="EXB"):
        logic.set_expected_parts(self.con, book, "C1", cfg=self.cfg)
        return outputs.build(self.con, self.cfg, book, "manuscript_txt")["output"]

    def test_same_second_keeps_both_acceptances(self):
        fixed = datetime.datetime(2027, 1, 1, 12)
        with patch("bookcc.logic._dt.datetime", wraps=datetime.datetime) as clock:
            clock.now.return_value = fixed
            first = self.accept(self.draft("EXB C1.txt", "The tide rose."))
            self.accept(self.draft("EXB C1.txt", "The tide fell again.", 1700000010))
        self.assertEqual(first.read_bytes(), b"The tide rose.")

    def test_backup_repairs_same_size_mirror(self):
        vault = self.accept(self.draft("EXB C1.txt", "East"))
        backup = Path(logic.backup(self.con, self.cfg))
        mirror = backup.parent / "vault-mirror" / "EXB" / "C1" / vault.name
        stamp = mirror.stat().st_mtime_ns
        mirror.write_bytes(b"West")
        os.utime(mirror, ns=(stamp, stamp))
        logic.backup(self.con, self.cfg)
        vault.unlink()
        self.assertEqual(logic.verify(self.con, self.cfg)["ok"], 1)

    def test_unreadable_pack_cannot_accept_replacement(self):
        pack = self.book / "Drafts.zip"
        name = "EXB C1.txt"
        with zipfile.ZipFile(pack, "w") as z:
            z.writestr(name, "The reviewed text")
        self.scan()
        pack.write_bytes(b"partly synced")
        self.scan()
        row = self.row(name)
        self.assertEqual(row["fp_method"], "unreadable")
        with zipfile.ZipFile(pack, "w") as z:
            z.writestr(name, "Different, never scanned")
        with self.assertRaises(ValueError):
            self.accept(row)

    def test_same_text_does_not_share_book_approval(self):
        self.accept(self.draft("EXB C1.txt", "Shared prelude"))
        first = self.build()
        outputs.approve(self.con, self.cfg, first["id"], "Only for EXB")
        self.accept(self.draft("EXC C1.txt", "Shared prelude"))
        second = self.build("EXC")
        self.assertEqual((second["code"], second["approved_at"]), ("EXC", None))

    def test_approved_manuscript_missing_new_chapter(self):
        self.accept(self.draft("EXB C1.txt", "Opening"))
        out = self.build()
        outputs.approve(self.con, self.cfg, out["id"], "Complete")
        self.accept(self.draft("EXB C2.txt", "Ending"))
        self.assertTrue(outputs.readiness(self.con, "EXB")["problems"])
        saved = self.con.execute("SELECT * FROM outputs WHERE id=?", (out["id"],)).fetchone()
        self.assertFalse(outputs.state(self.con, saved)["approved"])

    def test_manual_backup_keeps_prior_decision(self):
        self.accept(self.draft("EXB C1.txt", "Opening"))
        fixed = datetime.datetime(2027, 1, 1, 12)
        with patch("bookcc.logic._dt.datetime", wraps=datetime.datetime) as clock:
            clock.now.return_value = fixed
            first = logic.backup(self.con, self.cfg)
            logic.unaccept(self.con, "EXB", "C1", "Reconsider", cfg=self.cfg)
            logic.backup(self.con, self.cfg)
        saved = sqlite3.connect(first)
        self.addCleanup(saved.close)
        self.assertEqual(saved.execute("SELECT count(*) FROM accepted WHERE superseded_at IS NULL").fetchone()[0], 1)

    def test_copy_does_not_hide_revision(self):
        self.accept(self.draft("EXB C1v1.txt", "Opening"))
        newer = self.draft("EXB C1v2.txt", "Revised opening", 1700000010)
        self.draft("EXB C1v1 (1).txt", "Opening", 1700000020)
        warnings = [f for f in logic.flags(self.con, "EXB") if f["kind"] == "newer"]
        self.assertTrue(any(newer["path"] in f["paths"] for f in warnings), warnings)

    def test_fast_edit_updates_search(self):
        self.draft("EXB C1.txt", "North")
        self.draft("EXB C1.txt", "South", 1700000000.5)
        self.assertEqual(self.text("EXB C1.txt"), "South")

    def test_padded_chapter_gets_recheck(self):
        self.accept(self.draft("EXB C1v1.txt", "North"))
        issue, _ = clearance.add_issue(self.con, "EXB", {"unit": "C01", "finding": "Check direction"})
        clearance.update_issue(self.con, issue, {"status": "rejected-with-reason", "disposition": "Map agrees"})
        self.accept(self.draft("EXB C1v2.txt", "South"))
        row = self.con.execute("SELECT needs_recheck FROM issues WHERE issue_id=?", (issue,)).fetchone()
        self.assertTrue(row[0])

    def test_corrected_finding_does_not_clear_new_problem(self):
        item = {"key": "map", "unit": "C1", "finding": "Wrong river"}
        issue, _ = clearance.add_issue(self.con, "EXB", item)
        clearance.update_issue(self.con, issue, {"status": "rejected-with-reason", "disposition": "River correct"})
        clearance.add_issue(self.con, "EXB", dict(item, finding="Wrong town"))
        conflict = clearance.open_conflicts(self.con, "EXB")[0]
        clearance.resolve_conflict(self.con, conflict["id"], "correct", "Reviewer meant town")
        row = self.con.execute("SELECT * FROM issues WHERE issue_id=?", (issue,)).fetchone()
        self.assertEqual(row["finding"], "Wrong town")
        self.assertTrue(row["needs_recheck"] or row["status"] not in clearance.CLOSED)
