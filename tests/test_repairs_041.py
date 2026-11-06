"""0.4.1: the defects an independent review of 0.4.0 found, each shown by a probe before it was repaired (every test in
Repairs and Restore fails on 0.4.0), and the faults a second review found in those repairs (SecondReview). Each runs on
its own stand-in PC built from the real folder listings."""
import json
import shutil
import sys
import tempfile
import unittest
import urllib.request
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))

from bookcc import access, assign, handoff, logic                         # noqa: E402
from bookcc.db import connect, log, revision                              # noqa: E402
from bookcc.scan import scan                                              # noqa: E402
from tests.fixture import build, make_docx                                # noqa: E402
from tests.test_bookcc import setup_env                                   # noqa: E402
from tests.test_release_040 import Env, assign_card, coverage, pages, receipt   # noqa: E402


class OnAStandInPC(unittest.TestCase):
    def setUp(self):
        self.env = Env()
        self.con = self.env.con

    def tearDown(self):
        self.env.close()

    def chapter(self):
        return self.con.execute("SELECT * FROM files WHERE book='MOC' AND role='chapter' AND ext='.docx' AND present=1 "
                                "ORDER BY id LIMIT 1").fetchone()


class Repairs(OnAStandInPC):
    def test_a_copied_whole_text_fingerprint_is_not_a_verified_read(self):
        card = assign_card(self.env, "Claude")
        ms = next(i for i in card["inputs"] if i["need"] == "manuscript")
        st, p1 = self.env.jget(f"/api/read/{ms['ref']}?start=0&max_chars=500")          # only page 1 is read
        self.assertLess(p1["end"], p1["total_chars"])
        forged = [{"ref": ms["ref"], "start": 0, "end": p1["total_chars"], "chunk_sha256": p1["text_sha256"]}]
        st, r = self.env.post_json("/api/receipts", receipt(card, forged))
        self.assertEqual((st, r["state"]), (201, "failed"))
        self.assertFalse(r["validation"]["coverage"]["complete"])
        honest = coverage(pages(self.env, ms["ref"], 2000))                             # every page: verified
        st, r = self.env.post_json("/api/receipts", receipt(card, honest))
        self.assertEqual(r["state"], "validated", r["validation"]["problems"])

    def test_a_changed_file_whose_new_text_cant_be_taken_never_serves_the_old_text(self):
        ch = self.chapter()
        self.assertEqual(self.env.get(f"/api/read/F{ch['id']}")[0], 200)
        make_docx(Path(ch["path"]), ["A completely new chapter", "new " * 400])
        self.env.cfg["max_text_mb"] = 0                                                 # the new version is too large
        scan(self.con, self.env.cfg)
        st, d = self.env.jget(f"/api/read/F{ch['id']}")
        self.assertEqual(st, 409, d)
        self.assertNotIn("hint", d)                                                     # not an online-only file
        self.env.cfg["max_text_mb"] = 20
        Path(ch["path"]).write_bytes(b"PK\x03\x04 half-synced")                          # damaged
        scan(self.con, self.env.cfg)
        self.assertEqual(self.env.get(f"/api/read/F{ch['id']}")[0], 409)
        make_docx(Path(ch["path"]), ["The repaired chapter", "good " * 100])
        scan(self.con, self.env.cfg)
        st, d = self.env.jget(f"/api/read/F{ch['id']}")
        self.assertEqual((st, d["text"][:20]), (200, "The repaired chapter"))

    def test_packets_for_different_ais_stay_current(self):
        cfg = self.env.cfg
        gpt = handoff.create(self.con, cfg, "MOC", "review", "ChatGPT")
        claude = handoff.create(self.con, cfg, "MOC", "review", "Claude")
        state = lambda p: self.con.execute("SELECT state FROM handoffs WHERE packet_id=?", (p["packet_id"],)).fetchone()[0]
        self.assertEqual((state(gpt), state(claude)), ("current", "current"))
        self.assertFalse(Path(gpt["path"], "OUTDATED - read this first.txt").exists())
        again = handoff.create(self.con, cfg, "MOC", "review", "ChatGPT")
        self.assertEqual((again["packet_id"], again["reused"]), (gpt["packet_id"], True))
        fresh = handoff.create(self.con, cfg, "MOC", "review", "ChatGPT", force=True)     # replaces ChatGPT's own only
        self.assertEqual((state(gpt), state(claude), state(fresh)), ("outdated", "current", "current"))

    def test_paging_changes_skips_nothing_when_a_file_changes_again(self):
        whole = self.env.jget("/api/changes?since=0&book=MOC")[1]
        st, p1 = self.env.jget("/api/changes?since=0&book=MOC&limit=5")
        got = [f["ref"] for f in p1["files"]]
        f0 = self.con.execute("SELECT * FROM files WHERE id=?", (int(got[0][1:]),)).fetchone()
        if f0["ext"] == ".docx":
            make_docx(Path(f0["path"]), ["edited while the AI was paging", "x " * 50])
        else:
            Path(f0["path"]).write_bytes(Path(f0["path"]).read_bytes() + b"\nedit")
        scan(self.con, self.env.cfg)
        path = p1["next"]
        while path:
            d = self.env.jget(path)[1]
            got += [f["ref"] for f in d["files"]]
            path = d.get("next")
        self.assertEqual(sorted(set(f["ref"] for f in whole["files"]) - set(got)), [])
        later = self.env.jget(f"/api/changes?since={p1['until']}&book=MOC")[1]
        self.assertIn(got[0], [f["ref"] for f in later["files"]])                       # the re-changed file, next time
        st, d = self.env.jget(f"/api/changes?since={revision(self.con) + 50}")
        self.assertEqual(st, 400)
        self.assertIn("newer than this record", d["error"])

    def test_a_review_with_nothing_on_record_is_blocked_and_cannot_validate(self):
        a = assign.create(self.con, "CLAIR", "review", "Claude", "Review the whole book.")
        card = assign.card(self.con, a['id'])  # operator-provided private card
        res = self.env.jget("/api/resume/CLAIR?task=review&ai=Claude")[1]
        self.assertEqual((res["inputs_state"], res["next_eligible_action"]["action"]), ("blocked", "ask_jason"))
        st, r = self.env.post_json("/api/receipts", receipt(card, [], complete=True))
        self.assertEqual(r["state"], "failed")

    def test_a_chapter_on_the_list_without_a_file_is_required_when_there_is_no_manuscript(self):
        logic.set_expected_parts(self.con, "CLAIR", "C1-C3", cfg=self.env.cfg)
        ins = assign.task_inputs(self.con, "CLAIR", "review")
        self.assertEqual(sorted(e["unit"] for e in ins if e["required"] and not e["ref"] and e["need"] == "chapter"),
                         ["C1", "C2", "C3"])

    def test_a_corrected_receipt_can_be_sent_again_and_a_declined_result_is_not_reused(self):
        card = assign_card(self.env, "Claude")
        cov = coverage(pages(self.env, next(i for i in card["inputs"] if i["need"] == "manuscript")["ref"], 2000))
        st, bad = self.env.post_json("/api/receipts", receipt(card, cov, rules_version="bcc-rules-1"))
        self.assertEqual(bad["state"], "failed")
        st, good = self.env.post_json("/api/receipts", receipt(card, cov))
        self.assertEqual((st, good["created"], good["state"]), (201, True, "validated"))
        st, same = self.env.post_json("/api/receipts", receipt(card, cov))
        self.assertEqual((same["receipt"], same["created"]), (good["receipt"], False))  # a true duplicate, once
        assign.decide(self.con, good["receipt"], False, "Not what I asked for")
        again = assign.create(self.con, "MOC", "review", "Claude", "Review MOC (Claude).")
        self.assertEqual(again["outcome"], "assigned")                                 # not the declined result

    def test_resume_does_not_hand_one_ais_assignment_to_another(self):
        card = assign_card(self.env, "Claude")
        d = self.env.jget(f"/api/resume/MOC?assignment={card['assignment']}&ai=ChatGPT")[1]
        self.assertEqual(d["next_eligible_action"]["action"], "ask_jason")
        self.assertIn("is for Claude", d["next_eligible_action"]["why"])
        d = self.env.jget(f"/api/resume/MOC?assignment={card['assignment']}&ai=Claude")[1]
        self.assertEqual(d["next_eligible_action"]["action"], "do_assignment")

    def test_holds_reach_assignments(self):
        access.set_hold(self.con, "MOC", "C3", "Do not change chapter 3: legal review pending")
        r = assign.create(self.con, "MOC", "drafting", "Claude", "Tighten chapters 3 and 4.", scope="C3,C4")
        self.assertIn("legal review pending", r["warning"])
        card = self.env.jget(f"/api/assignment/{r['id']}")[1]
        self.assertEqual([h["unit"] for h in card["holds"]], ["C3"])
        p = handoff.create(self.con, self.env.cfg, "MOC", "drafting", assignment_id=r["id"])
        self.assertIn("legal review pending", Path(p["path"], "ASSIGNMENT.md").read_text(encoding="utf-8"))
        other = assign.create(self.con, "MOC", "drafting", "Claude", "Tighten chapter 5.", scope="C5")
        self.assertNotIn("warning", other)

    def test_a_next_page_link_refuses_text_that_changed(self):
        ch = self.chapter()
        make_docx(Path(ch["path"]), ["Old paragraph %d " % i + "old " * 80 for i in range(10)])
        scan(self.con, self.env.cfg)
        p1 = self.env.jget(f"/api/read/F{ch['id']}?max_chars=1000")[1]
        make_docx(Path(ch["path"]), ["New paragraph %d " % i + "newer " * 80 for i in range(10)])
        scan(self.con, self.env.cfg)
        st, d = self.env.jget(p1["next"])
        self.assertEqual(st, 409)
        self.assertIn("start=0", d["error"])

    def test_receipt_fields_of_the_wrong_kind_get_a_clear_answer_and_a_bom_is_fine(self):
        card = assign_card(self.env, "Claude")
        st, r = self.env.post_json("/api/receipts", receipt(card, [{"ref": 394, "start": 0, "end": 5, "chunk_sha256": "x"}]))
        self.assertEqual(st, 400)
        self.assertIn("'ref' as text", r["error"])
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM receipts").fetchone()[0], 0)
        body = b"\xef\xbb\xbf" + json.dumps(receipt(card, [], complete=False)).encode("utf-8")   # saved by Notepad
        req = urllib.request.Request(f"http://127.0.0.1:{self.env.port}/api/receipts", data=body, method="POST",
                                     headers={"Host": f"127.0.0.1:{self.env.port}", "Content-Type": "application/json"})
        self.assertEqual(self.env.http.open(req).status, 201)


class SecondReview(OnAStandInPC):
    """Found by a second review, of the repairs above: each was a fault in them, not in 0.4.0."""

    def test_drafting_and_research_can_start_before_any_text_exists(self):
        logic.set_expected_parts(self.con, "CLAIR", "C1-C3", cfg=self.env.cfg)
        for task in ("drafting", "research"):
            assign.create(self.con, "CLAIR", task, "Claude", f"Begin the {task}.")
            d = self.env.jget(f"/api/resume/CLAIR?task={task}&ai=Claude")[1]
            self.assertEqual((d["inputs_state"], d["next_eligible_action"]["action"]), ("ready", "do_assignment"), task)
        self.assertEqual(self.env.jget("/api/resume/CLAIR?task=review")[1]["inputs_state"], "blocked")

    def test_a_part_filed_outside_the_chapters_is_not_reported_missing(self):
        con, cfg = self.con, self.env.cfg
        for (p,) in con.execute("SELECT path FROM files WHERE book='MOC' AND role='manuscript' AND present=1 "
                                "AND path NOT LIKE '%::%'").fetchall():
            Path(p).unlink()
        scan(con, cfg)
        pub = Path(self.chapter()["path"]).parent / "Publishing"
        pub.mkdir(exist_ok=True)
        make_docx(pub / "MOC FMv1 - Front matter.docx", ["Title page", "Copyright"])
        scan(con, cfg)
        chapters = [u["unit"] for u in logic.book_units(con, "MOC") if u["unit"].startswith("C")]
        logic.set_expected_parts(con, "MOC", "FM, " + ", ".join(chapters), cfg=cfg)
        missing = [e["unit"] for e in assign.task_inputs(con, "MOC", "review") if e["required"] and not e["ref"]]
        self.assertNotIn("FM", missing)

    def test_the_same_receipt_after_a_failure_and_a_success_is_recorded_once(self):
        card = assign_card(self.env, "Claude")
        ms = next(i for i in card["inputs"] if i["need"] == "manuscript")
        cov = coverage(pages(self.env, ms["ref"], 2000))
        st, r1 = self.env.post_json("/api/receipts", receipt(card, cov[:-1]))             # one page short: fails
        st, r1b = self.env.post_json("/api/receipts", receipt(card, cov[:-1]))            # again, same reasons
        self.assertEqual((r1["state"], r1b["receipt"], r1b["created"]), ("failed", r1["receipt"], False))
        st, r2 = self.env.post_json("/api/receipts", receipt(card, cov))
        st, r3 = self.env.post_json("/api/receipts", receipt(card, cov))
        self.assertEqual((r2["state"], r3["receipt"], r3["created"]), ("validated", r2["receipt"], False))
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM receipts").fetchone()[0], 2)

    def test_a_withdrawn_assignments_packet_is_out_of_date_and_an_open_ones_stays(self):
        cfg = self.env.cfg
        a1 = assign.create(self.con, "MOC", "drafting", "Claude", "Tighten chapter 3.", scope="C3")
        a2 = assign.create(self.con, "MOC", "drafting", "Claude", "Tighten chapter 5.", scope="C5")
        p1 = handoff.create(self.con, cfg, "MOC", "drafting", assignment_id=a1["id"])
        p2 = handoff.create(self.con, cfg, "MOC", "drafting", assignment_id=a2["id"])
        state = lambda p: self.con.execute("SELECT state FROM handoffs WHERE packet_id=?", (p["packet_id"],)).fetchone()[0]
        self.assertEqual((state(p1), state(p2)), ("current", "current"))                 # both assignments still open
        assign.withdraw(self.con, a1["id"], "changed my mind", cfg=cfg)
        self.assertEqual(state(p1), "outdated")
        self.assertTrue(Path(p1["path"], "OUTDATED - read this first.txt").is_file())
        plain = handoff.create(self.con, cfg, "MOC", "drafting", "Claude")
        self.assertEqual((state(p2), state(plain)), ("current", "current"))

    def test_documents_in_a_changed_zip_never_serve_old_text(self):
        import zipfile
        folder = Path(self.chapter()["path"]).parent
        zp = folder / "MOC listening pack.zip"

        def pack(text, damage=False):
            with zipfile.ZipFile(zp, "w") as z:
                z.writestr("MOC C1v1 - pack.txt", text)
            if damage:
                raw = bytearray(zp.read_bytes())
                i = raw.find(text[:5].encode())
                raw[i:i + 5] = b"XXXXX"                                                  # a bad checksum
                zp.write_bytes(bytes(raw))
        pack("Old chapter text " * 50)
        scan(self.con, self.env.cfg)
        m = self.con.execute("SELECT id FROM files WHERE substr(path, 1, ?)=?", (len(str(zp)) + 2, str(zp) + "::")).fetchone()
        self.assertEqual(self.env.get(f"/api/read/F{m['id']}")[0], 200)
        pack("Third version " * 80, damage=True)
        scan(self.con, self.env.cfg)
        self.assertEqual(self.env.get(f"/api/read/F{m['id']}")[0], 409)


class Restore(unittest.TestCase):
    def test_the_record_revision_never_goes_back_after_a_restore(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            cfg, con = setup_env(tmp, build(tmp / "pc"))
            log(con, "Jason", "test", "MOC")
            con.commit()
            saved = logic.backup(con, cfg, "test")
            for i in range(5):
                log(con, "Jason", f"after the backup {i}", "MOC")
            con.commit()
            before = revision(con)
            con.close()
            logic.restore(cfg, saved)
            con = connect(cfg)
            self.assertEqual(revision(con), before + 1)          # numbered after everything the replaced record had
            self.assertEqual(con.execute("SELECT action FROM events WHERE id=?", (before + 1,)).fetchone()[0],
                             "restored from a backup")
            con.close()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)



def setUpModule():
    """Skipped, with a reason, on a clean checkout: these tests were written against the author's private catalog files."""
    from tests._private import HAVE_PILOT, HAVE_SEED, REASON
    if not (HAVE_SEED and HAVE_PILOT):
        raise unittest.SkipTest(REASON)

if __name__ == "__main__":
    unittest.main()
