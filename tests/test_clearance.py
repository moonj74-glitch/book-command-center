"""Tests for the finishing and source-clearance workflow (findings format schema 3)."""
import copy
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))

from bookcc import clearance, logic                # noqa: E402
from bookcc.scan import scan                       # noqa: E402
from tests.fixture import make_docx                # noqa: E402
from tests.test_bookcc import setup_env            # noqa: E402

MS = "WS Mv1 - When Science Gets It Wrong.docx"
FINDINGS = {
    "schema_version": 3,
    "book": "WS",
    "round": {"key": "WS-Mv1-R1", "kind": "first content review", "purpose": "Mv1 content",
              "manuscript": {"file": MS, "version": "Mv1"},
              "parts": ["C2", "C3", "C4"],
              "expected_reviewers": ["Claude", "ChatGPT", "DeepSeek"]},
    "reviews": [{"key": "r-claude", "reviewer": "Claude", "file": "WS Mv1 REV Claude.docx", "sha256": "a" * 64,
                 "coverage": "complete", "scope": "content + sources"},
                {"key": "r-gpt-1", "reviewer": "ChatGPT", "file": "WS Mv1 REV ChatGPT part 1.docx",
                 "coverage": "partial", "parts_covered": ["C2"], "scope": "Ch2"}],
    "issues": [
        {"key": "R1-001", "unit": "C2", "locator": "para 4", "finding": "Typo: 'Semmelwies'.", "severity": "low",
         "category": "mechanical", "observations": [{"key": "R1-001-a", "review_key": "r-claude", "reviewer": "Claude",
                                                     "observation": "Misspelled name", "review_locator": "item 3"}]},
        {"key": "R1-002", "unit": "C2", "locator": "para 9", "finding": "Mortality figure 18% needs its source.",
         "category": "digital-source", "passage": "the death rate fell from 18 percent",
         "observations": [{"key": "R1-002-a", "review_key": "r-claude", "reviewer": "Claude",
                           "observation": "Needs a citation", "review_locator": "item 8"},
                          {"key": "R1-002-b", "review_key": "r-gpt-1", "reviewer": "ChatGPT",
                           "observation": "The figure itself looks wrong (should be ~12%)",
                           "review_locator": "§2.4", "remedy": "Recheck the clinic records"}]},
        {"key": "R1-003", "unit": "C3", "locator": "chapter opening quote",
         "finding": "Quote attributed to Wegener; verify wording and page.", "category": "physical-source",
         "source": {"title": "The Origin of Continents and Oceans", "author": "Alfred Wegener",
                    "edition": "Dover 1966 (4th ed. trans.)", "locator": "p. 1-2"},
         "question": "Does the quoted sentence appear, and with what wording?",
         "digital_routes": ["Google Books: snippet view only", "Internet Archive: 1924 edition only"],
         "observations": [{"key": "R1-003-a", "review_key": "r-gpt-1", "reviewer": "ChatGPT",
                           "observation": "Can't confirm the quote", "review_locator": "§3.1"}]},
        {"key": "R1-004", "unit": "C4", "locator": "end", "finding": "Couldn't find the 1912 lecture online.",
         "category": "physical-source", "observations": [{"key": "R1-004-a", "review_key": "r-claude", "reviewer": "Claude",
                                                          "observation": "Not found online"}]},
    ],
}


class ClearanceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        book = self.tmp / "pc" / "iCloudDrive" / "When Science Gets it Wrong"
        book.mkdir(parents=True)
        for i in (2, 3, 4):
            make_docx(book / f"WS C{i}v1 - Chapter {i}.docx", [f"Chapter {i}", "Body " * 400])
        make_docx(book / MS, ["Whole book", "Body " * 400])
        roots = {"icloud": str(self.tmp / "pc" / "iCloudDrive"), "moonbook": str(self.tmp / "pc" / "Moon Book"),
                 "downloads": str(self.tmp / "pc" / "Downloads")}
        self.cfg, self.con = setup_env(self.tmp, roots, scan_books=["WS"])
        scan(self.con, self.cfg)
        for u in logic.book_units(self.con, "WS"):
            logic.accept(self.con, self.cfg, u["candidates"][0]["id"], "test")

    def tearDown(self):
        self.con.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def imp(self, payload=None, **kw):
        return clearance.import_findings(self.con, "WS", json.dumps(payload or FINDINGS), **kw)

    def test_import_once_and_decisions_survive_reimport(self):
        r1 = self.imp()
        self.assertEqual(r1["created"], ["WS-0001", "WS-0002", "WS-0003", "WS-0004"])
        clearance.update_issue(self.con, "WS-0001", {"status": "rejected-with-reason", "disposition": "Spelling matches source"})
        more = copy.deepcopy(FINDINGS)
        more["issues"][0]["finding"] = "Typo: 'Semmelwies' (reworded by a later conversion)."  # same key, new text
        more["issues"][0]["observations"].append({"key": "R1-001-b", "review_key": "r-gpt-1", "reviewer": "ChatGPT",
                                                  "observation": "Same typo", "review_locator": "p2"})
        r2 = self.imp(more)
        self.assertEqual(r2["created"], [])
        self.assertEqual(r2["conflicted"], ["WS-0001"])                         # flagged, not silently ignored
        self.assertEqual(r2["conflicts"], 1)
        self.assertEqual(r2["observations_added"], ["WS-0001"])
        self.assertEqual(r1["round_id"], r2["round_id"])
        row = self.con.execute("SELECT status, finding FROM issues WHERE issue_id='WS-0001'").fetchone()
        self.assertEqual(row["status"], "rejected-with-reason")                 # decision kept
        self.assertEqual(row["finding"], "Typo: 'Semmelwies'.")                 # recorded text kept
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM reviews").fetchone()[0], 2)
        r3 = self.imp(more)                                                      # same conflict again: not duplicated
        self.assertEqual((r3["conflicts"], r3["observations_added"]), (0, []))
        self.assertEqual(len(clearance.open_conflicts(self.con, "WS")), 1)

    def test_round_records_manuscript_fingerprint(self):
        rid = self.imp()["round_id"]
        r = self.con.execute("SELECT * FROM rounds WHERE id=?", (rid,)).fetchone()
        self.assertEqual(len(r["manuscript_sha"]), 64)
        self.assertEqual(r["manuscript_version"], "Mv1")
        self.assertIn("file name", r["manuscript_sha_source"])
        self.assertEqual(r["manuscript_link"], "matched-unverified")             # found by name only: unverified
        sm = clearance.summary(self.con, "WS")
        self.assertTrue(any("not yet confirmed" in g for g in sm["review_gaps"]))
        with self.assertRaises(ValueError):
            clearance.confirm_manuscript(self.con, rid, "")
        clearance.confirm_manuscript(self.con, rid, "Same file I uploaded to every reviewer on Oct 9")
        self.assertFalse(any("not yet confirmed" in g for g in clearance.summary(self.con, "WS")["review_gaps"]))

    def test_stated_fingerprint_is_linked(self):
        f = copy.deepcopy(FINDINGS)
        f["round"]["manuscript"]["sha256"] = "b" * 64
        rid = self.imp(f)["round_id"]
        self.assertEqual(self.con.execute("SELECT manuscript_link FROM rounds WHERE id=?", (rid,)).fetchone()[0], "stated")
        f["round"]["manuscript"]["sha256"] = "c" * 64                           # same round key, different manuscript
        self.assertEqual(self.imp(f)["conflicts"], 1)
        self.assertEqual(self.con.execute("SELECT manuscript_sha FROM rounds WHERE id=?", (rid,)).fetchone()[0], "b" * 64)

    def test_disagreement_is_kept(self):
        self.imp()
        obs = clearance.observations(self.con, "WS-0002")
        self.assertEqual([o["reviewer"] for o in obs], ["Claude", "ChatGPT"])
        self.assertIn("looks wrong", obs[1]["observation"])
        self.assertEqual(obs[1]["review_locator"], "§2.4")
        self.assertEqual([o["review_key"] for o in obs], ["r-claude", "r-gpt-1"])
        self.assertEqual(obs[1]["review_file"], "WS Mv1 REV ChatGPT part 1.docx")   # linked to the exact review

    def test_same_passage_different_problems_stay_separate(self):
        f = copy.deepcopy(FINDINGS)
        f["issues"].append({"key": "R1-005", "unit": "C2", "locator": "para 9", "passage": "the death rate fell from 18 percent",
                            "finding": "The sentence overstates what Semmelweis proved.", "category": "editorial",
                            "observations": [{"key": "R1-005-a", "review_key": "r-claude", "reviewer": "Claude",
                                              "observation": "Overclaims", "review_locator": "item 9"}]})
        r = self.imp(f)
        self.assertEqual(len(r["created"]), 5)

    def test_unlinked_observation_is_a_review_gap(self):
        f = copy.deepcopy(FINDINGS)
        del f["issues"][0]["observations"][0]["review_key"]
        f["issues"][1]["observations"][0]["review_key"] = "r-nobody"
        r = self.imp(f)
        self.assertEqual(r["unlinked"], 2)
        self.assertTrue(any("aren't linked" in g for g in clearance.summary(self.con, "WS")["review_gaps"]))

    def test_conflict_correction_keeps_history(self):
        self.imp()
        more = copy.deepcopy(FINDINGS)
        more["issues"][1]["observations"][1]["observation"] = "The figure looks wrong (should be ~11%)"
        more["reviews"][0]["file"] = "WS Mv1 REV Claude (renamed).docx"
        self.assertEqual(self.imp(more)["conflicts"], 2)
        cons = {c["kind"]: c for c in clearance.open_conflicts(self.con, "WS")}
        self.assertEqual(set(cons), {"observation", "review"})
        with self.assertRaises(ValueError):
            clearance.resolve_conflict(self.con, cons["observation"]["id"], "correct", "")     # a reason is required
        clearance.resolve_conflict(self.con, cons["observation"]["id"], "correct", "Transcription error in the first conversion")
        clearance.resolve_conflict(self.con, cons["review"]["id"], "keep", "Original file name is the one on disk")
        self.assertIn("~11%", clearance.observations(self.con, "WS-0002")[1]["observation"])
        self.assertEqual(self.con.execute("SELECT file_name FROM reviews WHERE review_key='r-claude'").fetchone()[0],
                         "WS Mv1 REV Claude.docx")
        self.assertEqual(clearance.open_conflicts(self.con, "WS"), [])
        self.assertEqual(self.imp(more)["conflicts"], 0)                      # a decided difference isn't raised again
        hist = {h["kind"]: h for h in self.con.execute("SELECT * FROM import_conflicts")}
        self.assertEqual((hist["observation"]["status"], hist["review"]["status"]), ("corrected", "kept"))
        self.assertIn("~12%", hist["observation"]["existing"])                             # the old wording stays on record
        logged = self.con.execute("SELECT COUNT(*) FROM events WHERE action LIKE 'import conflict%'").fetchone()[0]
        self.assertEqual(logged, 2)

    def test_incomplete_physical_is_downgraded_visibly(self):
        r = self.imp()
        self.assertEqual(r["downgraded"], ["WS-0004"])
        row = self.con.execute("SELECT category, downgraded, downgrade_reason FROM issues WHERE issue_id='WS-0004'").fetchone()
        self.assertEqual((row["category"], row["downgraded"]), ("digital-source", 1))
        self.assertIn("digital routes", row["downgrade_reason"])
        with self.assertRaises(ValueError):
            clearance.update_issue(self.con, "WS-0004", {"category": "physical-source"})
        self.assertIn("does not prove", clearance.physical_list_markdown(self.con, "WS"))

    def test_verified_needs_evidence(self):
        self.imp()
        with self.assertRaises(ValueError):
            clearance.update_issue(self.con, "WS-0001", {"status": "resolved-verified", "disposition": "Fixed"})
        clearance.update_issue(self.con, "WS-0001", {"status": "resolved-verified", "disposition": "Fixed",
                                                     "verified_file": "WS C2v2", "what_checked": "para 4 spelling",
                                                     "checked_by": "Claude"})
        row = self.con.execute("SELECT checked_at FROM issues WHERE issue_id='WS-0001'").fetchone()
        self.assertTrue(row["checked_at"])

    def test_resolved_issues_are_rechecked_after_edits(self):
        self.imp()
        clearance.update_issue(self.con, "WS-0001", {"status": "resolved-verified", "disposition": "Fixed",
                                                     "verified_file": "WS C2v1", "what_checked": "spelling", "checked_by": "Claude"})
        u = next(u for u in logic.book_units(self.con, "WS") if u["unit"] == "C2")
        logic.accept(self.con, self.cfg, u["candidates"][0]["id"], "re-accepted after repair")
        row = self.con.execute("SELECT needs_recheck, recheck_reason FROM issues WHERE issue_id='WS-0001'").fetchone()
        self.assertEqual(row["needs_recheck"], 1)
        self.assertIn("Chapter 2", row["recheck_reason"])
        self.assertTrue(any("already resolved" in b for b in clearance.summary(self.con, "WS")["blockers"]))
        with self.assertRaises(ValueError):
            clearance.update_issue(self.con, "WS-0001", {"rechecked": True})
        clearance.update_issue(self.con, "WS-0001", {"rechecked": True, "what_checked": "spelling in new C2"})
        self.assertEqual(self.con.execute("SELECT needs_recheck FROM issues WHERE issue_id='WS-0001'").fetchone()[0], 0)

    def test_partial_reviews_add_up(self):
        rid = self.imp()["round_id"]
        rnd = self.con.execute("SELECT * FROM rounds WHERE id=?", (rid,)).fetchone()
        st = clearance.round_status(self.con, rnd)
        self.assertEqual(st["partial"]["ChatGPT"], ["C3", "C4"])
        clearance.record_review(self.con, rid, "ChatGPT", "WS Mv1 REV ChatGPT part 2.docx", None, "Ch3-4", "partial",
                                parts_covered=["C3", "C4"])
        st = clearance.round_status(self.con, rnd)
        self.assertIn("ChatGPT", st["complete"])

    def test_csv_needs_a_round(self):
        csv_text = ("finding_key,observation_key,review_key,reviewer,observation,review_locator,remedy,unit,locator,finding,category,severity\n"
                    "C1,C1-a,r-claude,Claude,Date wrong,p4,,C3,para 2,Date of the Wegener lecture is wrong?,digital-source,medium\n"
                    "C1,C1-b,r-gpt-1,ChatGPT,Date is right but the place is wrong,§3.2,Check the lecture program,C3,para 2,,,\n")
        with self.assertRaises(ValueError):
            clearance.import_findings(self.con, "WS", csv_text)
        rid = self.imp()["round_id"]
        r = clearance.import_findings(self.con, "WS", csv_text, round_id=rid)
        self.assertEqual(len(r["created"]), 1)
        obs = clearance.observations(self.con, r["created"][0])
        self.assertEqual([(o["reviewer"], o["review_key"]) for o in obs], [("Claude", "r-claude"), ("ChatGPT", "r-gpt-1")])
        self.assertEqual(obs[1]["remedy"], "Check the lecture program")
        bad = csv_text + "C1,C1-c,r-claude,Claude,Also,p5,,C3,para 2,A different finding text,digital-source,medium\n"
        self.assertEqual(clearance.import_findings(self.con, "WS", bad, round_id=rid)["conflicts"], 1)   # rows disagree
        with self.assertRaises(ValueError):                                     # old one-row-per-finding layout refused
            clearance.import_findings(self.con, "WS", "key,unit,finding,reviewers\nX,C3,Text,Claude\n", round_id=rid)

    def test_verdict_states(self):
        sm = clearance.summary(self.con, "WS")
        self.assertEqual(sm["state"], "review-incomplete")                     # no round yet: not "complete"
        self.assertIn("No review round", sm["review_gaps"][0])
        rid = self.imp()["round_id"]
        self.assertEqual(clearance.summary(self.con, "WS")["state"], "more-remains")
        clearance.record_review(self.con, rid, "ChatGPT", "part 2", None, "Ch3-4", "partial", parts_covered=["C3", "C4"])
        for iid in ("WS-0001", "WS-0002", "WS-0003", "WS-0004"):
            clearance.update_issue(self.con, iid, {"status": "rejected-with-reason", "disposition": "test"})
        sm = clearance.summary(self.con, "WS")
        self.assertEqual(sm["state"], "review-incomplete")                     # nothing open, but reviews missing
        self.assertTrue(any("DeepSeek" in g for g in sm["review_gaps"]))
        self.assertTrue(any("not yet confirmed" in g for g in sm["review_gaps"]))
        self.assertEqual(clearance.STATE_TEXT[sm["state"]], "Review incomplete: no open issues recorded yet.")
        for iid in ("WS-0001", "WS-0002", "WS-0003", "WS-0004"):
            self.con.execute("UPDATE issues SET status='open', disposition=NULL WHERE issue_id=?", (iid,))
        clearance.record_review(self.con, rid, "DeepSeek", "WS Mv1 REV DeepSeek.docx", None, "all", "complete")
        clearance.confirm_manuscript(self.con, rid, "Checked: same file sent to reviewers")
        for iid in ("WS-0001", "WS-0002", "WS-0004"):
            clearance.update_issue(self.con, iid, {"status": "resolved-verified", "disposition": "Fixed",
                                                   "verified_file": "WS Mv2", "what_checked": "passage", "checked_by": "Claude"})
        sm = clearance.summary(self.con, "WS")
        self.assertEqual(sm["state"], "only-physical", sm["blockers"])
        clearance.update_issue(self.con, "WS-0003", {"status": "deferred"})
        self.assertEqual(clearance.summary(self.con, "WS")["state"], "more-remains")      # deferred is unfinished
        clearance.update_issue(self.con, "WS-0003", {"status": "resolved-verified", "disposition": "Checked at library",
                                                     "verified_file": "WS Mv2", "what_checked": "quote p.2", "checked_by": "Jason"})
        self.assertEqual(clearance.summary(self.con, "WS")["state"], "nothing-open")      # not "only physical"

    def test_import_authorizes_nothing(self):
        before = self.con.execute("SELECT COUNT(*) FROM accepted WHERE superseded_at IS NULL").fetchone()[0]
        stage = self.con.execute("SELECT stage FROM books WHERE code='WS'").fetchone()[0]
        self.imp()
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM accepted WHERE superseded_at IS NULL").fetchone()[0], before)
        self.assertEqual(self.con.execute("SELECT stage FROM books WHERE code='WS'").fetchone()[0], stage)

    def test_wrong_book_refused(self):
        with self.assertRaises(ValueError):
            clearance.import_findings(self.con, "TEM", json.dumps(FINDINGS))



def setUpModule():
    """Skipped, with a reason, on a clean checkout: these tests were written against the author's private catalog files."""
    from tests._private import HAVE_PILOT, HAVE_SEED, REASON
    if not (HAVE_SEED and HAVE_PILOT):
        raise unittest.SkipTest(REASON)

if __name__ == "__main__":
    unittest.main()
