"""0.4.0: the two repaired defects and the token-saving release (resume, bounded reads, assignments and work
receipts, reuse and changes). Each test runs on its own stand-in PC built from the real folder listings."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))

from bookcc import access, api, clearance, handoff, logic, web     # noqa: E402
from bookcc.scan import scan                                        # noqa: E402
from tests.fixture import build, make_docx                          # noqa: E402
from tests.test_bookcc import setup_env                             # noqa: E402

MOC_REL = ("AAA = Working Towards Publishing", "Consciousness", "The Mystery of Consciousness")


class Env:
    """A stand-in PC with the dashboard (and its read-only AI interface) running on a free port."""

    def __init__(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.roots = build(self.tmp / "pc")
        self.moc = Path(self.roots["moonbook"], *MOC_REL)
        make_docx(self.moc / "MOC Mv1 REV Claude.docx", ["Review of MOC Mv1 by Claude", "The argument in chapter 9 needs a source."])
        make_docx(self.moc / "MOC Mv1 REV ChatGPT.docx", ["Review of MOC Mv1 by ChatGPT", "Chapter 14 overstates."])
        (Path(self.roots["moonbook"]) / "00 Catalog and Project Control").mkdir(parents=True, exist_ok=True)
        self.cfg, self.con = setup_env(self.tmp, self.roots, scan_books="all")
        self.cfg["_handoffs"] = str(Path(self.roots["moonbook"]) / "00 Catalog and Project Control" / "BCC Handoffs")
        access.folder_check(self.con, self.cfg)
        scan(self.con, self.cfg)
        self.srv = web.ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
        self.port = self.srv.server_address[1]
        web._con, web._cfg = self.con, dict(self.cfg, port=self.port)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.http = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        self.http.addheaders = [('Cookie', 'bcc_session=' + web.SESSION)]

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.con.close()
        from bookcc.scan import long_path
        shutil.rmtree(long_path(str(self.tmp), force=True), ignore_errors=True)   # long paths too, on Windows

    def get(self, path):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}" + path, headers={"Host": f"127.0.0.1:{self.port}"})
        try:
            r = self.http.open(req)
            return r.status, r.read()
        except urllib.error.HTTPError as ex:
            return ex.code, ex.read()

    def jget(self, path):
        st, body = self.get(path)
        return st, json.loads(body)

    def post_json(self, path, payload):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}" + path, data=json.dumps(payload).encode("utf-8"),
                                     headers={"Host": f"127.0.0.1:{self.port}", "Content-Type": "application/json"}, method="POST")
        try:
            r = self.http.open(req)
            return r.status, json.loads(r.read())
        except urllib.error.HTTPError as ex:
            body = ex.read()
            return ex.code, (json.loads(body) if body.startswith(b"{") else body)

    def cli(self, *args):
        env = dict(os.environ, BCC_APP_DIR=str(self.tmp / "app"), PYTHONIOENCODING="utf-8")
        p = subprocess.run([sys.executable, "-B", "-m", "bookcc", *args], cwd=str(APP), env=env,
                           capture_output=True, text=True, encoding="utf-8", timeout=120)
        return p.returncode, p.stdout, p.stderr


class Defects(unittest.TestCase):
    """The two defects GPT reproduced against 0.3.1 (still present in 0.3.2)."""

    @classmethod
    def setUpClass(cls):
        cls.env = Env()

    @classmethod
    def tearDownClass(cls):
        cls.env.close()

    def test_cli_and_http_answer_a_query_the_same(self):
        self.env.con.commit()                                            # the CLI is a second process: it reads the file
        code, out, err = self.env.cli("api", "/api/search?q=overstates&book=MOC")
        self.assertEqual(code, 0, err)
        cli = json.loads(out)
        st, http = self.env.jget("/api/search?q=overstates&book=MOC")
        self.assertEqual(st, 200)
        self.assertEqual(cli["query"], "overstates")
        self.assertEqual([r["file_id"] for r in cli["results"]], [r["file_id"] for r in http["results"]])
        self.assertTrue(any("ChatGPT" in r["name"] for r in cli["results"]))
        code, out, _ = self.env.cli("api", "/api/book/MOC/access?task=research")
        self.assertEqual((code, json.loads(out)["task"]), (0, "research"))

    def test_work_list_includes_books_with_only_a_next_action_or_a_hold(self):
        con = self.env.con
        self.assertFalse(con.execute("SELECT 1 FROM issues WHERE code='HIM' UNION SELECT 1 FROM rounds WHERE code='HIM'").fetchone())
        access.set_next_action(con, "HIM", "Second technical review of the accepted manuscript", "Perplexity")
        access.set_hold(con, "HIM", "C7", "Keep the chapter 7 network diagrams as they are")
        try:
            st, d = self.env.jget("/api/work")
            him = next((b for b in d["books"] if b["code"] == "HIM"), None)
            self.assertIsNotNone(him, "HIM has a next action and a hold but was missing from the work list")
            self.assertEqual(him["next_authorized_action"]["text"], "Second technical review of the accepted manuscript")
            self.assertEqual(him["next_authorized_action"]["assigned_to"], "Perplexity")
            self.assertEqual(him["holds"][0]["unit"], "C7")
            self.assertIn("network diagrams", him["holds"][0]["text"])
            nb = next(b for b in self.env.jget("/api/work?book=NSH")[1]["books"])
            self.assertIsNone(nb["next_authorized_action"])                # nothing is invented for a book without one
        finally:
            access.clear_next_action(con, "HIM", "test done")
            for h in access.holds(con, "HIM"):
                access.clear_hold(con, h["id"], "test done")



def pages(env, ref, max_chars=1000):
    """Every page of a source, following 'next' until the end."""
    out, path = [], f"/api/read/{ref}?start=0&max_chars={max_chars}"
    while path:
        st, d = env.jget(path)
        if st != 200:
            raise AssertionError(f"{path}: {st} {d}")
        out.append(d)
        path = d["next"]
    return out


def coverage(pgs):
    return [{"ref": p["ref"], "start": p["start"], "end": p["end"], "chunk_sha256": p["chunk_sha256"]} for p in pgs]


def receipt(card, cov, complete=True, token=None, ai=None, text="My review.", **extra):
    return dict({"assignment": card["assignment"], "ai": ai or card["ai"], "token": token or card["receipt"]["token"],
                 "rules_version": card["rules_version"], "output": {"name": "review.md", "text": text},
                 "coverage": cov, "claims": {"complete": complete}}, **extra)


class ChangesAndReading(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.env = Env()

    @classmethod
    def tearDownClass(cls):
        cls.env.close()

    def test_changes_since_a_revision_name_exactly_what_changed(self):
        env = self.env
        r0 = env.jget("/api/resume/MOC")[1]["revision"]
        ch = env.con.execute("SELECT * FROM files WHERE book='MOC' AND role='chapter' AND ext='.docx' ORDER BY id LIMIT 1").fetchone()
        make_docx(Path(ch["path"]), ["Chapter: revised", "new text " * 300])
        make_docx(env.moc / "MOC C30v1 - A New Chapter.docx", ["Chapter 30: New", "words " * 300])
        s = scan(env.con, env.cfg)
        st, d = env.jget(f"/api/changes?since={r0}&book=MOC")
        self.assertEqual(st, 200)
        kinds = {f["name"]: f["change"] for f in d["files"]}
        self.assertEqual(kinds.get(ch["name"]), "changed")
        self.assertEqual(kinds.get("MOC C30v1 - A New Chapter.docx"), "new")
        self.assertEqual(d["revision"], s["revision"])
        (env.moc / "MOC C30v1 - A New Chapter.docx").unlink()
        scan(env.con, env.cfg)
        d2 = env.jget(f"/api/changes?since={d['revision']}&book=MOC")[1]
        self.assertEqual({f["name"]: f["change"] for f in d2["files"]}, {"MOC C30v1 - A New Chapter.docx": "gone"})
        quiet = scan(env.con, env.cfg)                                   # nothing changed: nothing reported
        self.assertEqual(env.jget(f"/api/changes?since={quiet['revision'] - 1}&book=MOC")[1]["files"], [])

    def test_files_freed_to_the_cloud_are_not_content_changes(self):
        import bookcc.scan as scanmod
        env, real = self.env, scanmod.is_cloud_only
        r0 = env.jget("/api/resume/MOC")[1]["revision"]
        scanmod.is_cloud_only = lambda st: True
        try:
            scan(env.con, env.cfg)
        finally:
            scanmod.is_cloud_only = real
        self.assertEqual(env.jget(f"/api/changes?since={r0}&book=MOC")[1]["files"], [])
        scan(env.con, env.cfg)

    def test_changes_in_pages_leave_nothing_out(self):
        env = self.env
        whole = env.jget("/api/changes?since=0&book=MOC")[1]
        self.assertTrue(whole["files_complete"])
        got, path = [], "/api/changes?since=0&book=MOC&limit=7"
        while path:
            d = env.jget(path)[1]
            got += d["files"]
            self.assertEqual(d["files_total"], whole["files_total"])
            path = d.get("next")
        self.assertEqual([f["ref"] for f in got], [f["ref"] for f in whole["files"]])
        self.assertEqual(len({f["ref"] for f in got}), len(got))

    def test_pages_cover_the_whole_text_with_nothing_skipped(self):
        env = self.env
        ms = next(i for i in env.jget("/api/resume/MOC")[1]["inputs"] if i["need"] == "manuscript")
        for size in (500, 1000, 1777, 100000):
            pgs = pages(env, ms["ref"], size)
            text = "".join(p["text"] for p in pgs)
            self.assertEqual(hashlib.sha256(text.encode("utf-8")).hexdigest(), pgs[0]["text_sha256"])
            self.assertEqual(pgs[0]["start"], 0)
            for a, b in zip(pgs, pgs[1:]):
                self.assertEqual(a["end"], b["start"])                    # each page starts where the last ended
            for p in pgs:
                self.assertEqual(hashlib.sha256(f"{p['start']}-{p['end']}\n{p['text']}".encode("utf-8")).hexdigest(),
                                 p["chunk_sha256"])
                self.assertLessEqual(p["end"] - p["start"], max(size, 500))
            self.assertEqual(pgs[-1]["end"], pgs[-1]["total_chars"])
            self.assertEqual(pgs[-1]["remaining_chars"], 0)
            self.assertEqual(len(pgs) == 1, pgs[0]["complete"])
            self.assertIn("Footnotes", pgs[0]["extraction"])               # the reader is told what text extraction loses

    def test_unreadable_sources_are_named_not_skipped(self):
        env = self.env
        audio = env.con.execute("SELECT id FROM files WHERE kind='audio' AND present=1 LIMIT 1").fetchone()
        st, d = env.jget(f"/api/read/F{audio['id']}")
        self.assertEqual(st, 409)
        self.assertIn("not a document", d["error"])
        st, d = env.jget("/api/read/X12")
        self.assertEqual(st, 400)
        st, d = env.jget("/api/read/F99999999")
        self.assertEqual(st, 404)


class Equivalence(unittest.TestCase):
    """A manuscript assembled from its chapters: reading the manuscript is reading the chapters, proven word for word."""

    @classmethod
    def setUpClass(cls):
        from bookcc.scan import docx_text
        cls.env = env = Env()
        con = env.con
        chs = [con.execute("SELECT * FROM files WHERE book='MOC' AND unit=? AND role='chapter' AND ext='.docx' ORDER BY id LIMIT 1",
                           (u,)).fetchone() for u in ("C1", "C2", "C3")]
        paras = []
        for c in chs:
            paras += docx_text(c["path"])
        make_docx(env.moc / "MOC Mv9 - Assembled.docx", ["The Mystery of Consciousness"] + paras + ["The End"])
        scan(con, env.cfg)
        for c in chs:
            logic.accept(con, env.cfg, c["id"], "test")
        m = con.execute("SELECT * FROM files WHERE name='MOC Mv9 - Assembled.docx'").fetchone()
        logic.accept(con, env.cfg, m["id"], "test")
        cls.chs = chs

    @classmethod
    def tearDownClass(cls):
        cls.env.close()

    def test_chapters_found_word_for_word_in_the_manuscript(self):
        r = self.env.jget("/api/resume/MOC")[1]
        ms = next(i for i in r["inputs"] if i["need"] == "manuscript")
        self.assertTrue(ms["ref"].startswith("A") and ms["accepted"])
        inside = {i["unit"]: i for i in r["inputs"] if i.get("in_manuscript")}
        self.assertEqual(set(inside), {"C1", "C2", "C3"})
        mtext = "".join(p["text"] for p in pages(self.env, ms["ref"], 100000))
        for u, i in inside.items():
            chap = "".join(p["text"] for p in pages(self.env, i["ref"], 100000))
            span = mtext[i["in_manuscript"]["start"]:i["in_manuscript"]["end"]]
            self.assertEqual(" ".join(span.split()), " ".join(chap.split()))

    def test_a_chapter_that_differs_by_one_word_is_not_treated_as_the_same(self):
        env, c = self.env, self.chs[2]
        from bookcc.scan import docx_text
        paras = docx_text(c["path"])
        paras[-1] = paras[-1].replace("lorem", "LOREM", 1)
        make_docx(env.moc / "MOC C3v7 - Edited.docx", paras)
        scan(env.con, env.cfg)
        f = env.con.execute("SELECT * FROM files WHERE name='MOC C3v7 - Edited.docx'").fetchone()
        logic.accept(env.con, env.cfg, f["id"], "test")
        try:
            r = env.jget("/api/resume/MOC")[1]
            c3 = next(i for i in r["inputs"] if i.get("unit") == "C3" and i["need"] == "chapter")
            self.assertNotIn("in_manuscript", c3)
        finally:
            logic.accept(env.con, env.cfg, c["id"], "test: back")

    def test_a_review_read_through_the_manuscript_needs_no_second_reading_of_chapters(self):
        env = self.env
        a = assign_card(env, "Kimi", "review", scope=["C1", "C2", "C3"])
        ms = next(i for i in a["inputs"] if i["need"] == "manuscript")
        st, r = env.post_json("/api/receipts", receipt(a, coverage(pages(env, ms["ref"], 100000))))
        self.assertEqual(st, 201, r)
        self.assertEqual(r["state"], "validated", r["validation"]["problems"])
        self.assertTrue(all("in the manuscript" in v for v in r["validation"]["coverage"]["per_input"].values()))


def assign_card(env, ai, task="review", **kw):
    r = __import__("bookcc.assign", fromlist=["assign"]).create(env.con, "MOC", task, ai, kw.pop("prompt", f"Review MOC ({ai})."), **kw)
    # Simulate the operator giving the assigned reviewer its private card. The general read API is redacted.
    from bookcc import assign
    return dict(assign.card(env.con, r['id']), _outcome=r)


class AssignmentsAndReceipts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.env = Env()

    @classmethod
    def tearDownClass(cls):
        cls.env.close()

    def ms(self, card):
        return next(i for i in card["inputs"] if i["need"] == "manuscript")

    def test_duplicates_are_caught_and_independent_reviews_kept(self):
        from bookcc import assign
        env = self.env
        con = env.con
        rid = clearance.create_round(con, "MOC", "first content review", "dup test", ["Claude", "ChatGPT"])
        a1 = assign.create(con, "MOC", "research", "Claude", "Research chapter 4.", scope="C4", round_id=rid)
        n = con.execute("SELECT COUNT(*) FROM assignments").fetchone()[0]
        a2 = assign.create(con, "MOC", "research", "claude ", "Research chapter 4.", scope="C4", round_id=rid)
        self.assertEqual((a2["created"], a2["outcome"], a2["id"]), (False, "already assigned", a1["id"]))
        self.assertEqual(con.execute("SELECT COUNT(*) FROM assignments").fetchone()[0], n)          # nothing added
        b = assign.create(con, "MOC", "research", "ChatGPT", "Research chapter 4.", scope="C4", round_id=rid)
        self.assertTrue(b["created"])                                                              # another AI: independent
        rid2 = clearance.create_round(con, "MOC", "technical / listening review", "second round", ["Claude"])
        c = assign.create(con, "MOC", "research", "Claude", "Research chapter 4.", scope="C4", round_id=rid2)
        self.assertTrue(c["created"])                                                              # a separate round
        d = assign.create(con, "MOC", "research", "Claude", "Research chapter 4.", scope="C4", round_id=rid, repeat=True)
        self.assertEqual((d["created"], d["outcome"]), (True, "repeat"))                           # deliberate rerun
        self.assertEqual(con.execute("SELECT repeat_of FROM assignments WHERE id=?", (d["id"],)).fetchone()[0], a1["id"])

    def test_receipt_route_is_narrow(self):
        env = self.env
        a = assign_card(env, "Perplexity", "research", scope=["C5"])
        cov = []
        st, r = env.post_json("/api/receipts", receipt(a, cov, complete=False, token="0" * 16))
        self.assertEqual(st, 403)
        st, r = env.post_json("/api/receipts", receipt(a, cov, complete=False, ai="DeepSeek"))
        self.assertEqual(st, 403)
        self.assertIn("assigned to Perplexity", r["error"])
        st, r = env.post_json("/api/book/MOC", {"anything": 1})
        self.assertEqual(st, 405)
        holds, acc = (env.con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("holds", "accepted"))
        st, r = env.post_json("/api/receipts", receipt(a, cov, complete=False, jason_state="accepted", state="validated"))
        self.assertEqual((st, r["state"]), (201, "validated"))                                    # BCC's check, not the AI's say
        row = env.con.execute("SELECT * FROM receipts WHERE id=?", (r["receipt"],)).fetchone()
        self.assertEqual(row["jason_state"], "pending")                                            # only Jason accepts
        self.assertEqual([env.con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("holds", "accepted")], [holds, acc])
        st, again = env.post_json("/api/receipts", receipt(a, cov, complete=False))
        self.assertEqual((st, again["receipt"], again["created"]), (200, r["receipt"], False))     # the same receipt twice: once

    def test_a_full_review_needs_every_page_and_stays_independent(self):
        from bookcc import assign
        env = self.env
        claude, chatgpt = assign_card(env, "Claude"), assign_card(env, "ChatGPT")
        pgs = pages(env, self.ms(claude)["ref"], 1000)
        self.assertGreater(len(pgs), 2)
        st, r = env.post_json("/api/receipts", receipt(claude, coverage(pgs[:1])))               # one page, claimed complete
        self.assertEqual(r["state"], "failed")
        self.assertIn("cover every assigned source completely", " ".join(r["validation"]["problems"]))
        self.assertIn("partial", " ".join(r["validation"]["problems"]))
        res = env.jget(f"/api/resume/MOC?task=review&ai=Claude")[1]
        self.assertEqual(res["next_eligible_action"]["action"], "fix_and_resubmit_receipt")
        st, r = env.post_json("/api/receipts", receipt(claude, [{"ref": self.ms(claude)["ref"], "start": 0, "end": 50}]))
        self.assertEqual(r["state"], "failed")                                                     # an excerpt without proof: nothing
        forged = coverage(pgs)
        forged[1]["chunk_sha256"] = hashlib.sha256(b"a summary of page two").hexdigest()
        st, r = env.post_json("/api/receipts", receipt(claude, forged))
        self.assertEqual(r["state"], "failed")                                                     # a page it didn't receive
        self.assertIn("chunk_sha256 doesn't match", " ".join(r["validation"]["problems"]))
        st, r = env.post_json("/api/receipts", receipt(claude, coverage(pgs)))
        self.assertEqual(r["state"], "validated", r["validation"]["problems"])
        self.assertTrue(r["validation"]["coverage"]["complete"])
        self.assertEqual(env.con.execute("SELECT state FROM assignments WHERE id=?", (claude["assignment"],)).fetchone()[0], "done")
        # ChatGPT's independent review is untouched: still open, and Claude's receipt can't be filed for it
        self.assertEqual(env.con.execute("SELECT state FROM assignments WHERE id=?", (chatgpt["assignment"],)).fetchone()[0], "open")
        st, x = env.post_json("/api/receipts", receipt(chatgpt, coverage(pgs), ai="Claude"))
        self.assertEqual(st, 403)
        with self.assertRaises(ValueError):
            assign.decide(env.con, env.con.execute("SELECT id FROM receipts WHERE state='failed' LIMIT 1").fetchone()[0], True, "no")
        assign.decide(env.con, r["receipt"], True, "Good review")
        self.assertEqual(env.jget(f"/api/receipt/{r['receipt']}")[1]["jason"]["state"], "accepted")

    def test_unchanged_request_reuses_work_and_a_change_invalidates_it(self):
        from bookcc import assign
        env = self.env
        a = assign_card(env, "Gemini", prompt="Whole-book consistency review.")
        pgs = pages(env, self.ms(a)["ref"], 5000)
        st, r = env.post_json("/api/receipts", receipt(a, coverage(pgs)))
        self.assertEqual(r["state"], "validated", r["validation"]["problems"])
        again = assign.create(env.con, "MOC", "review", "Gemini", "Whole-book consistency review.")
        self.assertEqual((again["outcome"], again["receipt"]), ("reused", r["receipt"]))         # nothing to redo
        ms_file = env.con.execute("SELECT * FROM files WHERE id=?", (int(self.ms(a)["ref"][1:]),)).fetchone()
        make_docx(Path(ms_file["path"]), ["The Mystery of Consciousness", "a substantively revised manuscript " * 200])
        scan(env.con, env.cfg)
        view = env.jget(f"/api/receipt/{r['receipt']}")[1]
        self.assertEqual(view["now"]["state"], "stale")
        ch = env.jget(f"/api/changes?since={view['validation']['revision']}&book=MOC")[1]
        self.assertTrue(any(w["receipt"] == r["receipt"] and w["state"] == "stale" for w in ch["affected"]["work"]))
        fresh = assign.create(env.con, "MOC", "review", "Gemini", "Whole-book consistency review.")
        self.assertTrue(fresh["created"])                                                          # changed inputs: new work

    def test_a_chapter_repair_names_other_changed_chapters_without_invalidating(self):
        from bookcc import assign
        env = self.env
        a = assign_card(env, "Claude", "drafting", scope=["C6"], prompt="Repair finding MOC-0001 in chapter 6.")
        c6 = next(i for i in a["inputs"] if i.get("unit") == "C6" and i["need"] == "chapter")
        st, r = env.post_json("/api/receipts", receipt(a, coverage(pages(env, c6["ref"], 100000)), text="Repaired paragraph."))
        self.assertEqual(r["state"], "validated", r["validation"]["problems"])
        c7 = env.con.execute("SELECT * FROM files WHERE book='MOC' AND unit='C7' AND role='chapter' AND ext='.docx' LIMIT 1").fetchone()
        make_docx(Path(c7["path"]), ["Chapter 7: changed", "other words " * 300])
        scan(env.con, env.cfg)
        now = env.jget(f"/api/receipt/{r['receipt']}")[1]["now"]
        self.assertEqual(now["state"], "current")                                                  # its own input is unchanged
        self.assertTrue(any(x.startswith("C7") for x in now["other_parts_changed"]))               # but C7's change is named
        f6 = env.con.execute("SELECT * FROM files WHERE id=?", (int(c6["ref"][1:]),)).fetchone()
        make_docx(Path(f6["path"]), ["Chapter 6: rewritten", "rewritten " * 300])
        scan(env.con, env.cfg)
        self.assertEqual(env.jget(f"/api/receipt/{r['receipt']}")[1]["now"]["state"], "stale")


class Resume(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.env = Env()

    @classmethod
    def tearDownClass(cls):
        cls.env.close()

    def test_resume_is_compact_exact_and_never_invents_authority(self):
        env = self.env
        st, r = env.jget("/api/resume/MOC?task=review&ai=Claude")
        self.assertEqual(st, 200)
        self.assertEqual(r["next_eligible_action"]["action"], "ask_jason")                        # nothing authorized
        self.assertIsNone(r["authorization"]["next_action"])
        for i in r["inputs"]:
            if i.get("ref"):
                self.assertRegex(i["sha256"] or "", r"^[0-9a-f]{64}$|^size:")
        self.assertNotIn("lorem ipsum", json.dumps(r))                                            # no manuscript text inside
        self.assertLess(len(json.dumps(r)), 20000)
        access.set_next_action(env.con, "MOC", "Content review of the manuscript", "Perplexity")
        access.set_hold(env.con, "MOC", "C14", "Keep the case studies")
        try:
            r = env.jget("/api/resume/MOC?task=review&ai=Claude")[1]
            self.assertEqual(r["next_eligible_action"]["action"], "ask_jason")                    # assigned to someone else
            self.assertIn("Perplexity", r["next_eligible_action"]["why"])
            r = env.jget("/api/resume/MOC?task=review&ai=Perplexity")[1]
            self.assertEqual(r["next_eligible_action"]["action"], "authorized_next_action")
            self.assertEqual(r["holds"][0]["unit"], "C14")
            a = assign_card(env, "Claude")
            r = env.jget("/api/resume/MOC?task=review&ai=Claude")[1]
            self.assertEqual((r["next_eligible_action"]["action"], r["authorization"]["assignment"]["id"]),
                             ("do_assignment", a["assignment"]))
            self.assertIn(f"/api/changes?since={r['revision']}", r["freshness"]["changes"])
        finally:
            access.clear_next_action(env.con, "MOC", "test")
            for h in access.holds(env.con, "MOC"):
                access.clear_hold(env.con, h["id"], "test")

    def test_reading_never_changes_the_record(self):
        env = self.env
        a = assign_card(env, "Mistral", "research", scope=["C2"])
        st, r = env.post_json("/api/receipts", receipt(a, [], complete=False))
        ref = next(i["ref"] for i in a["inputs"] if i.get("ref"))
        paths = ["/api", "/api/books", "/api/book/MOC", "/api/book/MOC/access?task=finishing", "/api/resume/MOC?task=drafting",
                 f"/api/read/{ref}?max_chars=600", "/api/changes?since=0&book=MOC", "/api/assignments?book=MOC",
                 f"/api/assignment/{a['assignment']}", f"/api/receipt/{r['receipt']}", "/api/work", "/api/search?q=chapter"]
        env.con.commit()
        before, rev = env.con.total_changes, env.jget("/api")[1]["revision"]
        for p in paths:
            self.assertEqual(env.get(p)[0], 200, p)
        self.assertEqual(env.con.total_changes, before)
        self.assertFalse(env.con.in_transaction)
        self.assertEqual(env.jget("/api")[1]["revision"], rev)



class PacketsAndCloudReceipts(unittest.TestCase):
    """AIs without access to the PC: packets (reused when nothing changed) and receipts left in the Dropbox folder."""

    @classmethod
    def setUpClass(cls):
        cls.env = Env()

    @classmethod
    def tearDownClass(cls):
        cls.env.close()

    def dash(self, **fields):
        """A dashboard form, posted as the browser does."""
        body = urllib.parse.urlencode(dict(fields, token=web.TOKEN)).encode()
        req = urllib.request.Request(f"http://127.0.0.1:{self.env.port}/act", data=body,
                                     headers={"Host": f"127.0.0.1:{self.env.port}", "Referer": "/book/MOC"})
        r = self.env.http.open(req)
        q = urllib.parse.parse_qs(urllib.parse.urlparse(r.geturl()).query)
        return (q.get("msg") or [""])[0], (q.get("err") or [""])[0]

    def test_identical_packet_request_is_reused_and_a_change_makes_a_new_one(self):
        env = self.env
        r1 = handoff.create(env.con, env.cfg, "WSW", "review", "Claude")
        r2 = handoff.create(env.con, env.cfg, "WSW", "review", "Claude")
        self.assertTrue(r2["reused"])
        self.assertEqual(r2["packet_id"], r1["packet_id"])
        self.assertEqual(env.con.execute("SELECT COUNT(*) FROM handoffs WHERE code='WSW' AND task='review'").fetchone()[0], 1)
        r3 = handoff.create(env.con, env.cfg, "WSW", "review", "ChatGPT")                     # for another AI: its own packet
        self.assertFalse(r3["reused"])
        msg, err = self.dash(action="handoff_make", code="WSW", task="review", assigned_to="ChatGPT")
        self.assertIn("reused", msg)
        f = env.con.execute("SELECT * FROM files WHERE book='WSW' AND role='chapter' AND ext='.docx' ORDER BY id LIMIT 1").fetchone()
        make_docx(Path(f["path"]), ["Chapter: changed", "changed " * 300])
        scan(env.con, env.cfg)
        r4 = handoff.create(env.con, env.cfg, "WSW", "review", "ChatGPT")
        self.assertFalse(r4["reused"])
        self.assertNotEqual(r4["packet_id"], r3["packet_id"])
        r5 = handoff.create(env.con, env.cfg, "WSW", "review", "ChatGPT", force=True)          # Jason asked for a new one
        self.assertFalse(r5["reused"])

    def test_cloud_ai_assignment_through_the_dropbox_folder(self):
        from bookcc import assign
        env = self.env
        a = assign.create(env.con, "MOC", "review", "Perplexity", "Content review of MOC for the multi-AI round.")
        msg, err = self.dash(action="handoff_make", code="MOC", task="review", assignment=a["id"])
        h = env.con.execute("SELECT * FROM handoffs WHERE code='MOC' ORDER BY id DESC LIMIT 1").fetchone()
        folder = Path(h["path"])
        card = json.loads((folder / "ASSIGNMENT.json").read_text(encoding="utf-8"))
        self.assertEqual((card["assignment"], card["ai"]), (a["id"], "Perplexity"))
        self.assertIn("multi-AI round", (folder / "ASSIGNMENT.md").read_text(encoding="utf-8"))
        files = json.loads((folder / "packet.json").read_text(encoding="utf-8"))["files"]
        ms = next(x for x in files if x["need"] == "manuscript")
        self.assertTrue(ms["ref"])
        # the AI reads the packet and leaves its receipt in Dropbox; one more file is junk
        rdir = Path(env.cfg["_handoffs"]) / "receipts"
        rdir.mkdir(parents=True, exist_ok=True)
        good = {"assignment": a["id"], "ai": "Perplexity", "token": card["receipt"]["token"], "rules_version": card["rules_version"],
                "output": {"name": "MOC REV Perplexity.md", "text": "Review text."},
                "coverage": [{"ref": ms["ref"], "sha256": ms["sha256"], "whole": True}], "claims": {"complete": True}}
        (rdir / "perplexity receipt.json").write_text(json.dumps(good), encoding="utf-8")
        (rdir / "junk.json").write_text("{not json", encoding="utf-8")
        msg, err = self.dash(action="receipts_import")
        self.assertIn("1 work receipt(s) recorded", msg)
        self.assertIn("junk.json", err)
        self.assertTrue((rdir / "imported" / "perplexity receipt.json").exists())
        self.assertTrue((rdir / "not recorded" / "junk.json").exists())
        r = env.con.execute("SELECT * FROM receipts WHERE assignment_id=?", (a["id"],)).fetchone()
        v = json.loads(r["validation"])
        self.assertEqual(r["state"], "validated", v["problems"])
        self.assertTrue(v["coverage"]["complete"] and v["coverage"]["declared_only"])          # declared, and labelled so
        self.assertEqual(r["jason_state"], "pending")
        msg, err = self.dash(action="receipt_decide", receipt=r["id"], choice="accept", note="Checked it myself")
        self.assertEqual(msg, "Result accepted.")
        st, body = env.get("/book/MOC")
        self.assertIn(b"Assignments and work receipts", body)

    def test_whole_text_fingerprint_seen_on_page_one_is_only_a_declared_read(self):
        from bookcc import assign
        env = self.env
        a = assign.create(env.con, "MOC", "review", "Meta", "Review MOC.")
        card = assign.card(env.con, a['id'])  # operator-provided private card
        ms = next(i for i in card["inputs"] if i["need"] == "manuscript")
        p1 = env.jget(f"/api/read/{ms['ref']}?max_chars=600")[1]
        st, r = env.post_json("/api/receipts", receipt(card, [{"ref": ms["ref"], "text_sha256": p1["text_sha256"]}]))
        self.assertEqual(r["state"], "validated")
        self.assertTrue(r["validation"]["coverage"]["declared_only"])
        self.assertIn("declared", r["validation"]["coverage"]["per_input"][ms["ref"]])

    def test_dashboard_and_command_line_assignments(self):
        env = self.env
        msg, err = self.dash(action="assign_make", code="MOC", ai="DeepSeek", task="research", scope="C9",
                             prompt="Check the sources in chapter 9.")
        self.assertTrue(msg.endswith("assigned."), (msg, err))
        msg, err = self.dash(action="assign_make", code="MOC", ai="DeepSeek", task="research", scope="C9",
                             prompt="Check the sources in chapter 9.")
        self.assertIn("already has this exact assignment open", err)
        aid = env.con.execute("SELECT MAX(id) FROM assignments").fetchone()[0]
        env.con.commit()
        code, out, errout = env.cli("card", str(aid))
        card = json.loads(out)
        c9 = next(i for i in card["inputs"] if i.get("unit") == "C9" and i["need"] == "chapter")
        pgs = pages(env, c9["ref"], 100000)
        f = env.tmp / "receipt.json"
        f.write_text(json.dumps(receipt(card, coverage(pgs), text="Sources checked.")), encoding="utf-8")
        code, out, errout = env.cli("receipt", str(f))
        self.assertEqual(code, 0, out + errout)
        self.assertIn("validated", out)
        code, out, errout = env.cli("receipt", str(f))
        self.assertIn("already recorded", out)
        p = env.tmp / "prompt.txt"
        p.write_text("Draft the chapter 10 revision.", encoding="utf-8")
        code, out, errout = env.cli("assign", "MOC", "drafting", "Claude", str(p), "--scope", "C10")
        self.assertEqual(code, 0, errout)
        self.assertRegex(out, r"^A\d+: assigned")



@unittest.skipUnless(os.name == "nt", "a genuine Windows long path can only be made on Windows; on Jason's PC this runs")
class GenuineLongPathOnWindows(unittest.TestCase):
    def test_file_beyond_260_characters_is_scanned_read_and_accepted(self):
        from bookcc.scan import long_path
        env = Env()
        try:
            deep = env.moc
            for i in range(12):
                deep = deep / f"Listening proof folder number {i:02d} with a long descriptive name"
            name = "MOC C21v1 - The chapter whose path is far beyond the old Windows limit.docx"
            full = str(deep / name)
            self.assertGreater(len(full), 270)
            os.makedirs(long_path(str(deep), force=True), exist_ok=True)
            tmp = env.tmp / "short.docx"
            make_docx(tmp, ["Chapter 21: Deep", "deep " * 400])
            shutil.copyfile(str(tmp), long_path(full, force=True))
            scan(env.con, env.cfg)
            f = env.con.execute("SELECT * FROM files WHERE path=?", (full,)).fetchone()
            self.assertIsNotNone(f, "the long-path file was not recorded")
            self.assertEqual((f["present"], f["fp_method"]), (1, "sha256"))
            st, d = env.jget(f"/api/read/F{f['id']}")
            self.assertEqual(st, 200)
            self.assertIn("Chapter 21", d["text"])
            self.assertEqual(env.get(f"/api/file/{f['id']}/original")[0], 200)
            logic.accept(env.con, env.cfg, f["id"], "long path test")
        finally:
            env.close()



def setUpModule():
    """Skipped, with a reason, on a clean checkout: these tests were written against the author's private catalog files."""
    from tests._private import HAVE_PILOT, HAVE_SEED, REASON
    if not (HAVE_SEED and HAVE_PILOT):
        raise unittest.SkipTest(REASON)

if __name__ == "__main__":
    unittest.main()
