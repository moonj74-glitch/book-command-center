"""Acceptance tests for catalog-wide access (0.3).

The stand-in PC is built from real folder listings: the four pilot books, plus The Mystery of Consciousness
(MOC), a book that was never part of the pilot, with its real file names. A few extra folders are added to
test the folder check: a misspelled folder name, and a folder for a book that has no folder registered.
"""
import copy
import hashlib
import json
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))

from bookcc import access, api, clearance, handoff, logic, web   # noqa: E402
from bookcc.scan import scan                                      # noqa: E402
from tests.fixture import build, make_docx                        # noqa: E402
from tests.test_bookcc import BOOKS, setup_env                    # noqa: E402

PILOTS = {"HIM", "NSHAA", "TEM", "WSW"}


class CatalogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        roots = build(cls.tmp / "pc")
        ic, mb = Path(roots["icloud"]), Path(roots["moonbook"])
        # ITE is registered as "Investigating Miricles"; on this PC the folder is spelled correctly
        ite = ic / "Investigating Miracles"
        ite.mkdir()
        make_docx(ite / "ITE Mv1 - Investigating the Extraordinary.docx", ["Investigating the Extraordinary", "case " * 300])
        # a book registered with its folder (checked on Jason's disk Oct 16) ...
        cemp = ic / "Christianity and Empire"
        cemp.mkdir()
        make_docx(cemp / "CEMP C1v1 - Constantine.docx", ["Chapter 1: Constantine", "empire " * 300])
        # ... and one with no folder registered yet
        clair = ic / "Knowing the Unknowable"
        clair.mkdir()
        make_docx(clair / "CLAIR C1v1 - The Oracle.docx", ["Chapter 1: The Oracle", "prophecy " * 300])
        # MOC reviews (the real MOC folder has no review files)
        moc = mb / "AAA = Working Towards Publishing" / "Consciousness" / "The Mystery of Consciousness"
        make_docx(moc / "MOC Mv1 REV Claude.docx", ["Review of MOC Mv1 by Claude", "The argument in chapter 9 needs a source."])
        make_docx(moc / "MOC Mv1 REV ChatGPT.docx", ["Review of MOC Mv1 by ChatGPT", "Chapter 14 overstates."])
        # a WS review that was saved into the MOC folder by mistake
        make_docx(moc / "WS Mv1 REV DeepSeek.docx", ["Review of WS Mv1", "not about MOC"])
        # the handoff folder lives inside Dropbox Moon Book, as on Jason's PC; a folder inside it that happens to
        # carry a book's name must never be proposed as that book's folder
        # a Dropbox folder three levels down for a book registered only in iCloud
        (mb / "AAA = Working Towards Publishing" / "Religion" / "Strange to Whom").mkdir(parents=True)
        control = mb / "00 Catalog and Project Control"
        (control / "BCC Handoffs" / "Christianity Reimagined").mkdir(parents=True)
        cls.roots = roots
        cls.cfg, cls.con = setup_env(cls.tmp, roots, scan_books="all")
        cls.cfg["_handoffs"] = str(control / "BCC Handoffs")
        cls.check1 = access.folder_check(cls.con, cls.cfg)
        cls.props1 = {(p["code"], p["rel"]) for p in access.open_proposals(cls.con)}
        cls.scan1 = scan(cls.con, cls.cfg)
        cls.srv = web.ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)      # any free port
        cls.port = cls.srv.server_address[1]
        web._con, web._cfg = cls.con, dict(cls.cfg, port=cls.port)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.http = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # never through a system proxy
        cls.http.addheaders = [('Cookie', 'bcc_session=' + web.SESSION)]

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        cls.con.close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    # helpers
    def get(self, path, host=None):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}" + path, headers={"Host": host or f"127.0.0.1:{self.port}"})
        try:
            r = self.http.open(req)
            return r.status, r.read()
        except urllib.error.HTTPError as ex:
            return ex.code, ex.read()

    def jget(self, path):
        st, body = self.get(path)
        return st, json.loads(body)

    def moc_unit(self, unit):
        return next(u for u in logic.book_units(self.con, "MOC") if u["unit"] == unit)

    # 1. every registered book appears, with inaccessible material identified
    def test_every_book_listed_with_access(self):
        st, d = self.jget("/api/books")
        self.assertEqual(st, 200)
        codes = {b["code"] for b in d["books"]}
        self.assertEqual(codes, {b["code"] for b in BOOKS})
        by = {b["code"]: b for b in d["books"]}
        self.assertEqual(by["MEM"]["folders"]["state"], "no folder registered")          # no folder at all
        self.assertEqual(by["DAR"]["folders"]["state"], "registered folder not found")   # listed, not on this PC
        self.assertEqual(by["HIM"]["folders"]["state"], "verified")
        self.assertEqual(by["MOC"]["folders"]["state"], "partly verified")               # Dropbox found, iCloud not
        self.assertIn("not found", by["MOC"]["folders"]["text"])
        for b in d["books"]:                                                              # never "accessible" by title alone
            if b["files"]["total"] == 0:
                self.assertIn("no manuscript on record", b["access"]["text"].lower())

    # 2. the folder check proposes, Jason decides
    def test_folder_check_proposals(self):
        props = self.props1
        self.assertIn(("ITE", "Investigating Miracles"), props)
        self.assertIn(("CLAIR", "Knowing the Unknowable"), props)
        if access.folders(self.con, "CEMP"):                                        # the catalog in use registers it: found
            self.assertNotIn(("CEMP", "Christianity and Empire"), props)
            self.assertEqual(access.folder_state(self.con, "CEMP")["state"], "verified")
        else:                                                                       # it does not: so it is proposed
            self.assertIn(("CEMP", "Christianity and Empire"), props)
        self.assertFalse(any(rel.endswith("Consciousness") and code != "MOC" for code, rel in props))
        self.assertFalse(any("BCC Handoffs" in rel for code, rel in props))          # our own output folder
        self.assertIn(("STW", "AAA = Working Towards Publishing\\Religion\\Strange to Whom"), props)  # three levels down
        # nothing was registered by the check itself
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM folders WHERE origin!='catalog' AND origin!='Jason'").fetchone()[0], 0)
        self.assertEqual(self.check1["proposals"], len(self.props1))

    def test_accepting_a_proposal_registers_and_scans(self):
        p = next(p for p in access.open_proposals(self.con, "CLAIR") if p["rel"] == "Knowing the Unknowable")
        access.decide_proposal(self.con, p["id"], True, "yes, that's the book", cfg=self.cfg)
        self.assertEqual(access.folder_state(self.con, "CLAIR")["state"], "verified")
        scan(self.con, self.cfg)
        units = {u["unit"] for u in logic.book_units(self.con, "CLAIR")}
        self.assertIn("C1", units)
        again = access.folder_check(self.con, self.cfg)                 # checking again proposes nothing new for it
        self.assertFalse(any(x["code"] == "CLAIR" and x["status"] == "open" for x in access.open_proposals(self.con, "CLAIR")))
        self.assertGreaterEqual(again["found"], 1)

    def test_rejected_proposal_is_not_raised_again(self):
        p = next(p for p in access.open_proposals(self.con, "ITE"))
        access.decide_proposal(self.con, p["id"], False, "not this one")
        access.folder_check(self.con, self.cfg)
        self.assertFalse(any(x["rel"] == p["rel"] for x in access.open_proposals(self.con, "ITE")))

    # 3. a non-pilot book can be retrieved and read through the AI interface
    def test_non_pilot_book_read_through_api(self):
        self.assertNotIn("MOC", PILOTS)
        st, b = self.jget("/api/book/MOC")
        self.assertEqual(st, 200)
        chapters = [u for u in b["parts"] if u["unit"].startswith("C")]
        self.assertGreaterEqual(len(chapters), 19)                       # "01-Chapter-..." names are now read
        ms = next(u for u in b["parts"] if u["unit"] == "M")
        fid = ms["newest_found"]["file_id"]
        st, f = self.jget(f"/api/file/{fid}")
        self.assertEqual((st, f["access"]), (200, "readable"))
        self.assertIn("Mystery", f["text"])
        st, raw = self.get(f"/api/file/{fid}/original")
        self.assertEqual(st, 200)
        self.assertEqual(hashlib.sha256(raw).hexdigest(), f["sha256"])   # the actual file, not a path
        na = access.next_action(self.con, "MOC")
        self.assertEqual(b["next_authorized_action"]["text"], na["text"] if na else access.NO_ACTION)
        st, nb = self.jget("/api/book/NSH")                               # a book with nothing authorized
        self.assertEqual(nb["next_authorized_action"]["text"], access.NO_ACTION)
        st, s = self.jget("/api/search?q=overstates&book=MOC")
        self.assertTrue(any("ChatGPT" in r["name"] for r in s["results"]))

    # 4. task accessibility names each missing item and doesn't fail on old drafts
    def test_access_by_task(self):
        rid = clearance.create_round(self.con, "MOC", "first content review", "MOC Mv1", ["Claude", "ChatGPT", "Meta"],
                                     manuscript={"file": "The Mystery of Consciousness - Completed Editorial Candidate.docx", "version": "Mv1"})
        clearance.record_review(self.con, rid, "Claude", "MOC Mv1 REV Claude.docx", None, "all", "complete")
        clearance.record_review(self.con, rid, "Meta", "MOC Mv1 REV Meta.docx", None, "all", "complete")   # file never saved
        tm = access.task_materials(self.con, "MOC", "review")
        sm = tm["summary"]
        self.assertTrue(sm["text"].lower().startswith("manuscript accessible"), sm["text"])
        self.assertIn("1 review file unavailable", sm["text"])
        self.assertTrue(any("MOC Mv1 REV Meta.docx" in u for u in sm["unavailable"]))
        self.assertEqual(sm["state"], "usable with gaps")                 # usable: only a review is missing
        reviews = [i for i in tm["items"] if i["need"] == "review"]
        self.assertFalse(any(i.get("name") == "WS Mv1 REV DeepSeek.docx" for i in reviews))   # stays with WS
        st, d = self.jget("/api/book/MOC/access?task=finishing")
        self.assertEqual(st, 200)
        st, d = self.jget("/api/book/MOC/access?task=nonsense")
        self.assertEqual(st, 400)

    def test_review_in_wrong_folder_stays_with_its_book(self):
        f = self.con.execute("SELECT * FROM files WHERE name='WS Mv1 REV DeepSeek.docx'").fetchone()
        self.assertEqual((f["book"], f["folder_book"], f["unit"], f["version"]), ("WS", "MOC", "M", 1))
        self.assertTrue(any("WS Mv1 REV DeepSeek" in (p or "") for fl in logic.flags(self.con) for p in fl["paths"]))

    # 5. repeated scans: no duplicates, no change to accepted sources
    def test_repeated_scans_change_nothing(self):
        u = self.moc_unit("C1")
        logic.accept(self.con, self.cfg, u["candidates"][0]["id"], "test acceptance")
        scan(self.con, self.cfg)                     # settle anything other tests added
        before_files = self.con.execute("SELECT COUNT(*) FROM files").fetchone()[0]
        before_acc = self.con.execute("SELECT id, sha256, vault_path FROM accepted WHERE superseded_at IS NULL ORDER BY id").fetchall()
        before_props = self.con.execute("SELECT COUNT(*) FROM folder_proposals").fetchone()[0]
        for _ in range(2):
            access.folder_check(self.con, self.cfg)
            s = scan(self.con, self.cfg)
            self.assertEqual((s["new"], s["changed"], s["missing"]), (0, 0, 0))
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM files").fetchone()[0], before_files)
        self.assertEqual([tuple(r) for r in self.con.execute(
            "SELECT id, sha256, vault_path FROM accepted WHERE superseded_at IS NULL ORDER BY id")], [tuple(r) for r in before_acc])
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM folder_proposals").fetchone()[0], before_props)

    # 6. handoffs are complete for the task, traceable, and go out of date
    def test_handoff_packet_traceable_and_outdated(self):
        u = self.moc_unit("M")
        cand = u["candidates"][0]
        logic.accept(self.con, self.cfg, cand["id"], "accepted for the test")
        access.set_next_action(self.con, "MOC", "Five-AI content review of the accepted manuscript", "ChatGPT")
        access.set_hold(self.con, "MOC", "C14", "Do not change the chapter 14 case studies")
        r = handoff.create(self.con, self.cfg, "MOC", "review", "ChatGPT")
        folder = Path(r["path"])
        m = json.loads((folder / "packet.json").read_text(encoding="utf-8"))
        self.assertEqual(m["packet_id"], r["packet_id"])
        ms = next(f for f in m["files"] if f["need"] == "manuscript")
        acc = self.con.execute("SELECT * FROM accepted WHERE code='MOC' AND unit='M' AND superseded_at IS NULL").fetchone()
        self.assertEqual(ms["sha256"], acc["sha256"])
        orig = folder / ms["original"]
        self.assertEqual(hashlib.sha256(orig.read_bytes()).hexdigest(), acc["sha256"])   # the original DOCX itself
        self.assertTrue((folder / ms["text"]).exists())
        self.assertTrue(any(f["need"] == "review" and f["original"] for f in m["files"]))  # reviews travel with it
        self.assertEqual(m["next_authorized_action"]["text"], "Five-AI content review of the accepted manuscript")
        self.assertEqual(m["holds"][0]["unit"], "C14")
        readme = (folder / "READ ME FIRST.md").read_text(encoding="utf-8")
        self.assertIn(r["packet_id"], readme)
        self.assertIn("Do not change the chapter 14", readme)
        self.assertTrue((Path(self.cfg["_handoffs"]) / "BCC CATALOG.md").exists())
        h = self.con.execute("SELECT * FROM handoffs WHERE packet_id=?", (r["packet_id"],)).fetchone()
        self.assertTrue(handoff.check(self.con, h)["current"])
        # the accepted manuscript changes: the packet is outdated, in the program and in its folder
        moc = Path(self.roots["moonbook"], "AAA = Working Towards Publishing", "Consciousness", "The Mystery of Consciousness")
        make_docx(moc / "MOC Mv2 - The Mystery of Consciousness.docx", ["The Mystery of Consciousness", "revised " * 300])
        scan(self.con, self.cfg)
        other = next(c for c in self.moc_unit("M")["candidates"] if c["name"].startswith("MOC Mv2"))
        with self.assertRaises(ValueError):                                # the C14 hold protects the manuscript too
            logic.accept(self.con, self.cfg, other["id"], "a different manuscript")
        self.assertEqual(self.con.execute("SELECT sha256 FROM accepted WHERE code='MOC' AND unit='M' AND superseded_at IS NULL")
                         .fetchone()[0], acc["sha256"])
        logic.accept(self.con, self.cfg, other["id"], "a different manuscript", despite_hold=True)
        ev = self.con.execute("SELECT note FROM events WHERE action='accepted version' AND target='MOC M' ORDER BY id DESC").fetchone()
        self.assertIn("DESPITE hold", ev[0])
        h = self.con.execute("SELECT * FROM handoffs WHERE packet_id=?", (r["packet_id"],)).fetchone()
        self.assertFalse(handoff.check(self.con, h)["current"])
        self.assertTrue((folder / "OUTDATED - read this first.txt").exists())
        self.assertIn("OUT OF DATE", (folder / "OUTDATED - read this first.txt").read_text(encoding="utf-8"))
        st, b = self.jget("/api/book/MOC")
        self.assertFalse(next(p for p in b["packets"] if p["packet_id"] == r["packet_id"])["current"])
        # a new packet is current; asking for a fresh one of the same task replaces it (0.4: an identical request
        # without force reuses the current packet; see test_release_040)
        r2 = handoff.create(self.con, self.cfg, "MOC", "review")
        r3 = handoff.create(self.con, self.cfg, "MOC", "review", force=True)
        states = {h["packet_id"]: h["state"] for h in handoff.handoffs(self.con, "MOC")}
        self.assertEqual((states[r2["packet_id"]], states[r3["packet_id"]]), ("outdated", "current"))

    def test_handoff_names_what_is_missing(self):
        r = handoff.create(self.con, self.cfg, "DAR", "review")
        self.assertIn("no manuscript on record", r["summary"]["text"].lower())
        self.assertEqual(r["summary"]["state"], "blocked")

    # 7. read-only, and only for this PC
    def test_api_is_read_only_and_local(self):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/api/book/MOC", data=b"x=1", method="POST")
        try:
            self.http.open(req)
            self.fail("POST accepted")
        except urllib.error.HTTPError as ex:
            self.assertEqual(ex.code, 405)
        st, _ = self.get("/api/books", host=f"evil.example:{self.port}")
        self.assertEqual(st, 403)
        st, _ = self.get("/", host="evil.example")
        self.assertEqual(st, 403)
        st, d = self.jget("/api/file/999999")
        self.assertEqual(st, 404)
        st, d = self.jget("/api/file/..%2F..%2Fsecret")
        self.assertEqual(st, 400)
        holds_before = self.con.execute("SELECT COUNT(*) FROM holds").fetchone()[0]
        for path in ("/api/books", "/api/book/MOC", "/api/work", "/api/search?q=chapter"):
            self.assertEqual(self.get(path)[0], 200)
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM holds").fetchone()[0], holds_before)

    def test_online_only_original_is_not_downloaded(self):
        f = self.con.execute("SELECT * FROM files WHERE book='MOC' AND name LIKE '%Chapter-The-Mystery%' LIMIT 1").fetchone()
        orig = access.file_access_now
        access.file_access_now = lambda row: "online-only"
        try:
            st, d = self.jget(f"/api/file/{f['id']}/original")
        finally:
            access.file_access_now = orig
        self.assertEqual(st, 409)
        self.assertIn("online-only", d["error"])

    # 8. retrieval tests prove an AI can open the folder
    def test_retrieval_test(self):
        r = handoff.create_retrieval_test(self.con, self.cfg, ["ChatGPT", "Perplexity"])
        text = Path(r["token_file"]).read_text(encoding="utf-8")
        token = next(w for w in text.split() if w.startswith("BCC-"))
        ts = {t["ai"]: t for t in handoff.retrieval_tests(self.con)[:2]}
        self.assertTrue(handoff.record_retrieval(self.con, ts["ChatGPT"]["id"], f"The code is {token}."))
        self.assertFalse(handoff.record_retrieval(self.con, ts["Perplexity"]["id"], "I can't access Dropbox."))

    def test_dashboard_pages_render(self):
        for path in ("/", "/folders", "/handoffs", "/book/MOC", "/book/MEM", "/book/CEMP"):
            st, body = self.get(path)
            self.assertEqual(st, 200, path)
        st, body = self.get("/book/MOC")
        self.assertIn(b"Access by task", body)
        self.assertIn(b"Finishing and source clearance", body)

    # ---------------------------------------------------------------- 0.3.1 repairs
    def test_removed_folder_stays_removed_and_its_files_drop_out(self):
        from bookcc import seed as seedmod
        f = next(f for f in access.folders(self.con, "NSHAA") if f["root_kind"] == "icloud")
        n_before = self.con.execute("SELECT COUNT(*) FROM files WHERE folder_book='NSHAA' AND present=1").fetchone()[0]
        access.retire_folder(self.con, f["id"], "test: not this book's folder any more", cfg=self.cfg)
        seedmod.seed(self.con)                                              # a restart must not bring it back
        self.assertFalse(any(x["id"] == f["id"] for x in access.folders(self.con, "NSHAA")))
        n_after = self.con.execute("SELECT COUNT(*) FROM files WHERE folder_book='NSHAA' AND present=1").fetchone()[0]
        self.assertLess(n_after, n_before)
        s = scan(self.con, self.cfg)                                       # and a scan agrees
        self.assertEqual(s["new"], 0)
        gone = self.con.execute("SELECT * FROM files WHERE folder_book='NSHAA' AND rel LIKE '01 - Title%'").fetchone()
        self.assertEqual(gone["present"], 0)
        st, d = self.jget(f"/api/file/{gone['id']}/original")             # no longer handed out
        self.assertEqual(st, 409)
        access.add_folder(self.con, "NSHAA", f["root_kind"], f["rel"], "test: put back")
        scan(self.con, self.cfg)

    def test_evicted_file_is_reported_online_only(self):
        import bookcc.scan as scanmod
        real = scanmod.is_cloud_only
        f = self.con.execute("SELECT * FROM files WHERE book='MOC' AND name='22-Bibliography-The-Mystery-of-Consciousness.docx'").fetchone()
        self.assertEqual(access.file_access(f), "readable")
        scanmod.is_cloud_only = lambda st: True                            # iCloud/Dropbox freed the space
        try:
            scan(self.con, self.cfg)
        finally:
            scanmod.is_cloud_only = real
        f2 = self.con.execute("SELECT * FROM files WHERE id=?", (f["id"],)).fetchone()
        self.assertEqual(access.file_access(f2), "online-only")
        self.assertEqual(f2["sha256"], f["sha256"])                         # the fingerprint is still known
        scan(self.con, self.cfg)
        self.assertEqual(access.file_access(self.con.execute("SELECT * FROM files WHERE id=?", (f["id"],)).fetchone()), "readable")

    def test_decisions_belong_to_exactly_one_book(self):
        from bookcc.db import log
        log(self.con, "Jason", "set stage", "WSW", after="test")
        log(self.con, "Jason", "set stage", "WS", after="test")
        log(self.con, "Jason", "accepted version", "WS C2", after="test")
        targets = {r["target"] for r in access.decisions(self.con, "WS")}
        self.assertIn("WS", targets)
        self.assertIn("WS C2", targets)
        self.assertNotIn("WSW", targets)

    def test_version_labels_name_their_part(self):
        f = self.con.execute("SELECT * FROM files WHERE name='MOC Mv1 REV Claude.docx'").fetchone()
        self.assertEqual(f["version_label"], "Mv1")

    def test_packet_file_names_unique_and_short(self):
        moc = Path(self.roots["moonbook"], "AAA = Working Towards Publishing", "Consciousness", "The Mystery of Consciousness")
        for sub in ("Round A", "Round B"):
            (moc / sub).mkdir(exist_ok=True)
            make_docx(moc / sub / "MOC Mv1 REV Meta.docx", [f"Review of MOC Mv1 by Meta ({sub})", "text " * 50])
        long = "MOC Mv1 REV Gemini - " + "a very long descriptive title " * 8
        make_docx(moc / "MOC Mv1 REV Gemini - a long title.docx", ["Review of MOC Mv1 by Gemini", "text " * 50])
        scan(self.con, self.cfg)
        r = handoff.create(self.con, self.cfg, "MOC", "review")
        reviews = [f for f in r["files"] if f["need"] == "review" and f["original"]]
        paths = [f["original"] for f in reviews]
        self.assertEqual(len(paths), len(set(p.lower() for p in paths)))    # two "MOC Mv1 REV Meta.docx" both kept
        metas = [f for f in reviews if f["name"] == "MOC Mv1 REV Meta.docx"]
        self.assertEqual(len(metas), 2)
        shas = {hashlib.sha256((Path(r["path"]) / f["original"]).read_bytes()).hexdigest() for f in metas}
        self.assertEqual(shas, {f["sha256"] for f in metas})                # each copy is the file it claims to be
        self.assertEqual(len(shas), 2)
        folder = Path("C:/Users/jason/Dropbox/Moon Book/00 Catalog and Project Control/BCC Handoffs/JESUSGLOBAL/"
                      "JESUSGLOBAL-H001 finishing 2026-10-16 1200/originals")
        name = handoff._fit_name(folder, "reviews", long + ".docx", set(), "F12")
        self.assertLessEqual(len(str(folder)) + len("/reviews/") + len(name), handoff.MAX_PATH)
        self.assertTrue(name.endswith(".docx"))

    def test_packet_fingerprints_are_of_the_copied_bytes(self):
        moc = Path(self.roots["moonbook"], "AAA = Working Towards Publishing", "Consciousness", "The Mystery of Consciousness")
        scan(self.con, self.cfg)
        p = moc / "MOC Mv1 REV Claude.docx"
        make_docx(p, ["Review of MOC Mv1 by Claude", "EDITED after the last scan"])   # no rescan
        r = handoff.create(self.con, self.cfg, "MOC", "finishing")
        e = next(f for f in r["files"] if f["name"] == "MOC Mv1 REV Claude.docx")
        data = (Path(r["path"]) / e["original"]).read_bytes()
        self.assertEqual(e["sha256"], hashlib.sha256(data).hexdigest())
        self.assertTrue(e.get("changed_since_scan"))
        self.assertIn("EDITED", (Path(r["path"]) / e["text"]).read_text(encoding="utf-8"))
        st, d = self.jget(f"/api/file/{e['file_id']}/original")             # the API won't hand it out under its old fingerprint
        self.assertEqual(st, 409)
        self.assertIn("changed since the last scan", d["error"])
        scan(self.con, self.cfg)
        self.assertEqual(self.get(f"/api/file/{e['file_id']}/original")[0], 200)

    def test_new_review_makes_packet_outdated_after_scan(self):
        scan(self.con, self.cfg)
        r = handoff.create(self.con, self.cfg, "TEM", "review")
        tem = Path(self.roots["icloud"], "The Excluded Middle")
        make_docx(tem / "TEM Mv1 REV Perplexity.docx", ["Review of TEM Mv1 by Perplexity", "new review"])
        scan(self.con, self.cfg)
        self.assertGreaterEqual(handoff.sweep(self.con, self.cfg), 1)
        h = self.con.execute("SELECT * FROM handoffs WHERE packet_id=?", (r["packet_id"],)).fetchone()
        self.assertEqual(h["state"], "outdated")
        self.assertIn("TEM Mv1 REV Perplexity.docx", h["outdated_reason"])
        self.assertTrue((Path(r["path"]) / "OUTDATED - read this first.txt").exists())
        r2 = handoff.create(self.con, self.cfg, "TEM", "review")            # a rescan with nothing new changes nothing
        scan(self.con, self.cfg)
        self.assertEqual(handoff.sweep(self.con, self.cfg), 0)
        self.assertEqual(self.con.execute("SELECT state FROM handoffs WHERE packet_id=?", (r2["packet_id"],)).fetchone()[0], "current")

    def test_failed_packet_leaves_nothing_behind(self):
        real = handoff._readme
        handoff._readme = lambda m: (_ for _ in ()).throw(RuntimeError("disk full"))
        before = self.con.execute("SELECT COUNT(*) FROM handoffs").fetchone()[0]
        try:
            with self.assertRaises(RuntimeError):
                handoff.create(self.con, self.cfg, "HIM", "review")
        finally:
            handoff._readme = real
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM handoffs").fetchone()[0], before)
        him = Path(self.cfg["_handoffs"]) / "HIM"
        self.assertFalse(any("being written" in d.name for d in him.iterdir()) if him.exists() else False)
        r = handoff.create(self.con, self.cfg, "HIM", "review")
        self.assertTrue(Path(r["path"]).is_dir())

    def test_accepted_version_through_api(self):
        u = self.moc_unit("C3")
        logic.accept(self.con, self.cfg, u["candidates"][0]["id"], "test", despite_hold=True)
        acc = self.con.execute("SELECT * FROM accepted WHERE code='MOC' AND unit='C3' AND superseded_at IS NULL").fetchone()
        st, d = self.jget("/api/book/MOC/accepted/C3")
        self.assertEqual((st, d["sha256"], d["access"]), (200, acc["sha256"], "readable"))
        self.assertTrue(d["text"])
        st, raw = self.get("/api/book/MOC/accepted/C3/original")
        self.assertEqual((st, hashlib.sha256(raw).hexdigest()), (200, acc["sha256"]))
        self.assertEqual(self.jget("/api/book/MOC/accepted/C99")[0], 404)
        st, b = self.jget("/api/book/MOC")
        self.assertEqual(next(p for p in b["parts"] if p["unit"] == "C3")["accepted"]["read"], "/api/book/MOC/accepted/C3")

    def test_retrieval_test_replaces_unanswered_ones(self):
        handoff.create_retrieval_test(self.con, self.cfg, ["Meta"])
        handoff.create_retrieval_test(self.con, self.cfg, ["DeepSeek"])
        rows = {r["ai"]: r for r in handoff.retrieval_tests(self.con)}
        self.assertEqual(rows["Meta"]["result"], "replaced")
        self.assertIsNone(rows["DeepSeek"]["result"])

    def test_clearing_outdated_packet_files_keeps_records(self):
        r1 = handoff.create(self.con, self.cfg, "WSW", "research")
        r2 = handoff.create(self.con, self.cfg, "WSW", "research", force=True)  # r1 is now out of date
        res = handoff.clear_outdated_files(self.con, self.cfg)
        self.assertGreaterEqual(res["packets"], 1)
        p1, p2 = Path(r1["path"]), Path(r2["path"])
        self.assertFalse((p1 / "originals").exists())
        self.assertTrue((p1 / "packet.json").exists() and (p1 / "FILES REMOVED.txt").exists())
        self.assertTrue((p2 / "originals").exists())                          # the current packet is untouched

    def test_missing_drive_does_not_mark_everything_gone(self):
        scan(self.con, self.cfg)
        r = handoff.create(self.con, self.cfg, "TEM", "drafting")
        before = self.con.execute("SELECT COUNT(*) FROM files WHERE present=1 AND root_kind='icloud'").fetchone()[0]
        ic = Path(self.roots["icloud"])
        ic.rename(ic.with_name("iCloudDrive (signed out)"))                   # iCloud for Windows not running
        try:
            s = scan(self.con, self.cfg)
        finally:
            ic.with_name("iCloudDrive (signed out)").rename(ic)
        self.assertIn("icloud", s["roots_missing"])
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM files WHERE present=1 AND root_kind='icloud'").fetchone()[0], before)
        self.assertEqual(self.con.execute("SELECT state FROM handoffs WHERE packet_id=?", (r["packet_id"],)).fetchone()[0], "current")
        self.assertEqual(scan(self.con, self.cfg)["roots_missing"], [])



def setUpModule():
    """Skipped, with a reason, on a clean checkout: these tests were written against the author's private catalog files."""
    from tests._private import HAVE_PILOT, HAVE_SEED, REASON
    if not (HAVE_SEED and HAVE_PILOT):
        raise unittest.SkipTest(REASON)

if __name__ == "__main__":
    unittest.main()
