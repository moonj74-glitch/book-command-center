"""0.4.2: where the two 0.4.1 builds meet. Each test checks a behavior that depends on code from both, or that
neither build covered alone. Each runs on its own stand-in PC built from the real folder listings."""
import os
import sys
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))

import bookcc.scan as scanmod                                              # noqa: E402
from bookcc import assign                                                  # noqa: E402
from bookcc.scan import scan                                               # noqa: E402
from tests.test_release_040 import assign_card, coverage, pages, receipt   # noqa: E402
from tests.test_repairs_041 import OnAStandInPC                            # noqa: E402


class Reconciled(OnAStandInPC):
    def test_text_from_an_earlier_extractor_is_refused_until_rescanned(self):
        ch = self.chapter()
        self.con.execute("UPDATE files SET text_ver=0 WHERE id=?", (ch["id"],))      # as if taken by an older extractor
        self.con.commit()
        st, d = self.env.jget(f"/api/read/F{ch['id']}")
        self.assertEqual(st, 409)
        self.assertIn("earlier text extractor", d["error"])
        scan(self.con, self.env.cfg)                                                # the next scan reads it again
        self.assertEqual(self.env.get(f"/api/read/F{ch['id']}")[0], 200)

    def test_a_failed_receipt_under_an_explicit_key(self):
        card = assign_card(self.env, "Claude")
        ms = next(i for i in card["inputs"] if i["need"] == "manuscript")
        cov = coverage(pages(self.env, ms["ref"], 2000))
        short = receipt(card, cov[:-1], receipt_key="claude-review-1")              # one page short: fails
        st, r1 = self.env.post_json("/api/receipts", short)
        st, again = self.env.post_json("/api/receipts", short)                     # the same, sent again
        self.assertEqual((r1["state"], again["receipt"], again["created"]), ("failed", r1["receipt"], False))
        st, hidden = self.env.post_json("/api/receipts", receipt(card, cov, receipt_key="claude-review-1"))
        self.assertEqual(st, 400)                                                  # the key can't hide a change
        self.assertIn("new receipt_key", hidden["error"])
        st, fixed = self.env.post_json("/api/receipts", receipt(card, cov, receipt_key="claude-review-2"))
        self.assertEqual((fixed["created"], fixed["state"]), (True, "validated"))
        states = [r[0] for r in self.con.execute("SELECT state FROM receipts ORDER BY id")]
        self.assertEqual(states, ["failed", "validated"])                          # history kept, nothing piled up

    def test_zip_member_names_are_matched_literally(self):
        folder = Path(self.chapter()["path"]).parent
        one, other = folder / "MOC_pack%.zip", folder / "MOCXpackY.zip"           # LIKE 'MOC_pack%' matches both
        for z, text in ((one, "First pack text " * 40), (other, "Second pack text " * 40)):
            with zipfile.ZipFile(z, "w") as f:
                f.writestr("MOC C1v1 - pack.txt", text)
        scan(self.con, self.env.cfg)
        member = lambda z: self.con.execute("SELECT id FROM files WHERE path=?", (f"{z}::MOC C1v1 - pack.txt",)).fetchone()["id"]
        with zipfile.ZipFile(one, "w") as f:                                       # the first changes while online-only
            f.writestr("MOC C1v1 - pack.txt", "A newer first pack " * 60)
        os.utime(one, (1e9, 1.9e9))
        ino = os.stat(one).st_ino
        with patch.object(scanmod, "is_cloud_only", lambda st: st.st_ino == ino):
            scan(self.con, self.env.cfg)
        self.assertEqual(self.env.get(f"/api/read/F{member(one)}")[0], 409)        # its old text is not served
        st, d = self.env.jget(f"/api/read/F{member(other)}")
        self.assertEqual((st, d["text"][:17]), (200, "Second pack text "))         # the other zip is untouched

    def test_drafting_receipt_on_an_empty_book_can_validate_but_a_review_cannot(self):
        draft = assign.create(self.con, "CLAIR", "drafting", "Claude", "Draft chapter 1.")
        review = assign.create(self.con, "CLAIR", "review", "Claude", "Review the book.")
        for a, want in ((draft, "validated"), (review, "failed")):
            card = assign.card(self.con, a['id'])  # operator-provided private card
            st, r = self.env.post_json("/api/receipts", receipt(card, [], complete=True))
            self.assertEqual(r["state"], want, r["validation"]["problems"])



def setUpModule():
    """Skipped, with a reason, on a clean checkout: these tests were written against the author's private catalog files."""
    from tests._private import HAVE_PILOT, HAVE_SEED, REASON
    if not (HAVE_SEED and HAVE_PILOT):
        raise unittest.SkipTest(REASON)

if __name__ == "__main__":
    unittest.main()
