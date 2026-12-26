"""0.4.23: thirty repairs from the code check of December 26. Synthetic only. Each test fails on 0.4.22."""
import hashlib
import json
import os
import shutil
import sqlite3
import sys
import unittest
import urllib.parse
import zipfile
from pathlib import Path
from unittest import mock

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))

from bookcc import (access, citations, clearance, db, handoff, logic, outputs, papers, resume, scan, sources,   # noqa: E402
                    web, zotero)
from bookcc.names import NameReader                           # noqa: E402
from tests.fixture import make_docx                           # noqa: E402
from tests.test_release_0416 import make_zotero               # noqa: E402
from tests.test_release_0422 import Dashboard                 # noqa: E402
from tests.test_release_048 import Library                    # noqa: E402


class Shelf(Library):
    def accept(self, name="EXB C1v1 - One.docx", text="first words "):
        make_docx(self.book / name, ["Chapter 1", text * 40])
        self.scan()
        logic.accept(self.con, self.cfg, self.row(name)["id"], "read")
        return self.con.execute("SELECT * FROM accepted WHERE superseded_at IS NULL ORDER BY id DESC").fetchone()


class Backups(Shelf):
    def test_a_cut_off_mirror_copy_is_repaired_but_a_damaged_vault_file_never_replaces_a_good_one(self):
        a = self.accept()
        vault = Path(a["vault_path"])
        good = vault.read_bytes()
        mirror = Path(self.cfg["_data"]) / "backups" / "vault-mirror" / vault.relative_to(Path(self.cfg["_data"]) / "vault")
        mirror.parent.mkdir(parents=True)
        mirror.write_bytes(good[:50])
        logic.backup(self.con, self.cfg)
        self.assertEqual(mirror.read_bytes(), good)
        vault.write_bytes(good[:60])
        logic.backup(self.con, self.cfg)
        self.assertEqual(mirror.read_bytes(), good)

    def test_another_accepted_file_in_a_vault_place_does_not_replace_the_mirror(self):
        one, two = Path(self.accept()["vault_path"]), Path(self.accept("EXB C2v1 - Two.docx", "other words ")["vault_path"])
        logic.backup(self.con, self.cfg)
        good = one.read_bytes()
        shutil.copyfile(two, one)
        logic.backup(self.con, self.cfg)
        self.assertIn(good, [p.read_bytes() for p in (Path(self.cfg["_data"]) / "backups" / "vault-mirror").rglob("*") if p.is_file()])
        found = logic.verify(self.con, self.cfg)
        self.assertEqual((found["problems"], found["restored_from_mirror"], one.read_bytes()), ([], [str(one)], good))
        self.assertEqual([p.read_bytes() for p in one.parent.glob("*.damaged-*")], [two.read_bytes()])

    def test_a_backup_restores_in_another_folder_from_the_vault_or_its_mirror(self):
        self.accept()
        saved = logic.backup(self.con, self.cfg)
        here = Path(self.cfg["_data"])
        for part in ("vault", "backups/vault-mirror"):
            new = here.parent / ("moved " + part.replace("/", " "))
            shutil.copytree(here / part, new / part)
            cfg = dict(self.cfg, _data=str(new))
            logic.restore(cfg, saved)
            con = db.connect(cfg)
            self.addCleanup(con.close)
            self.assertEqual(logic.verify(con, cfg)["problems"], [])
        empty = dict(self.cfg, _data=str(here.parent / "no vault here"))
        with self.assertRaises(ValueError):
            logic.restore(empty, saved)


class Reviews(Library):
    def test_a_finding_seen_again_in_a_later_round_is_linked_to_that_rounds_review(self):
        for n in "12":
            rid = clearance.create_round(self.con, "EXB", "review", "made up", [f"R{n}"], key=f"K{n}")
            clearance.record_review(self.con, rid, f"R{n}", key=f"R{n}", coverage="complete")
            clearance.add_issue(self.con, "EXB", {"key": "F1", "finding": "same", "observations": [
                {"key": f"O{n}", "observation": f"seen {n}", "review_key": f"R{n}"}]}, rid)
        self.assertEqual(clearance._unlinked(self.con, "EXB"), 0)
        self.assertEqual(self.con.execute("SELECT reviewer FROM observations WHERE obs_key='O2'").fetchone()[0], "R2")

    def test_a_corrected_part_list_is_a_conflict_to_decide(self):
        rid = clearance.create_round(self.con, "EXB", "review", "made up", ["A"], parts=["C1", "C2"])
        for parts in (["C1"], ["C1"], ["C1", "C2"]):
            clearance.record_review(self.con, rid, "A", key="R1", coverage="partial", parts_covered=parts)
        clearance.record_review(self.con, rid, "A", key="R1", coverage="partial", parts_covered=["C2", "C1"])
        found = clearance.open_conflicts(self.con, "EXB")
        self.assertEqual([c["field"] for c in found], ["parts_covered"])
        clearance.resolve_conflict(self.con, found[0]["id"], "correct", "the new list is right")
        rnd = self.con.execute("SELECT * FROM rounds WHERE id=?", (rid,)).fetchone()
        self.assertEqual(clearance.round_status(self.con, rnd)["complete"], ["A"])


class Notes(Library):
    def test_names_that_end_in_digits_are_not_note_numbers(self):
        text = ["Chapter One", "It was true.1 She was low on vitamin B12 that winter, says the MP3. It ended.2", "Notes", "1. Smith", "2. Jones"]
        self.assertEqual(citations.check_text(text)["problems"], [])
        self.assertEqual(citations._markers(["First.1 Second.2 Listen to the MP3."]), [1, 2])

    def test_an_address_that_ends_like_an_excluded_one_is_another_source(self):
        for text, same in (("https://anotherexample.org/papers", False), ("https://example.org/papers/%C3%A9tude", False),
                           ("https://www.example.org/papers.", True), ("(example.org/papers/)", True)):
            self.assertEqual(sources._whole("example.org/papers", text), same, text)

    def test_the_full_manuscript_is_not_checked_as_one_chapter(self):
        self.con.execute("UPDATE books SET citation_style='chapter-notes' WHERE code='EXB'")
        self.con.execute("INSERT INTO accepted(code,unit,sha256,vault_path,src_name,accepted_at) VALUES('EXB','M','x','x','M','2026')")
        self.assertEqual(citations.check_book(self.con, "EXB")["parts"], [])

    def test_a_longer_doi_or_address_is_another_source(self):
        for needle, other in (("10.1002/1465.cd001", "10.1002/1465.cd001.pub2"), ("example.org/papers", "example.org/papers/other")):
            self.assertFalse(sources._whole(needle, f"see {other} there"))
            for end in (".", ",", "/ ", ") ", ""):
                self.assertTrue(sources._whole(needle, f"see {needle}{end}"))


class Scanning(Library):
    def zip(self, folder, name, member):
        make_docx(folder / "tmp.docx", ["Chapter 4", "zip words " * 30])
        with zipfile.ZipFile(folder / name, "w") as z:
            z.write(folder / "tmp.docx", member)
        (folder / "tmp.docx").unlink()

    def test_what_was_in_a_deleted_downloads_zip_is_gone(self):
        down = Path(self.cfg["roots"]["downloads"])
        cfg = dict(self.cfg, scan_downloads=True)
        self.zip(down, "EXB C4v2.zip", "EXB C4v2 - Title.docx")
        self.scan(cfg)
        self.assertEqual(self.row("EXB C4v2 - Title.docx")["present"], 1)
        self.con.execute("UPDATE files SET root_kind='icloud' WHERE path LIKE '%::%'")     # as 0.4.22 recorded it
        self.scan(cfg)
        (down / "EXB C4v2.zip").unlink()
        self.scan(cfg)
        self.assertEqual(self.row("EXB C4v2 - Title.docx")["present"], 0)

    def test_a_zip_that_comes_back_brings_its_documents_back(self):
        down = Path(self.cfg["roots"]["downloads"])
        cfg = dict(self.cfg, scan_downloads=True)
        self.zip(down, "EXB C4v2.zip", "EXB C4v2 - Title.docx")
        for there in (1, 0, 1):
            if not there:
                os.rename(down / "EXB C4v2.zip", down.parent / "away.zip")
            elif (down.parent / "away.zip").exists():
                os.rename(down.parent / "away.zip", down / "EXB C4v2.zip")
            self.scan(cfg)
            self.assertEqual(self.row("EXB C4v2 - Title.docx")["present"], there)

    def test_a_document_in_a_zip_that_could_not_be_read_is_tried_again(self):
        self.zip(self.book, "pack.zip", "EXB C4v2 - Title.docx")
        with mock.patch.object(scan, "zip_read", side_effect=PermissionError("in use")):
            self.scan()
        self.scan()
        self.assertIn("zip words", self.text("EXB C4v2 - Title.docx"))

    def test_a_zip_in_use_is_read_at_the_next_scan(self):
        self.zip(self.book, "pack.zip", "EXB C4v2 - Title.docx")
        with mock.patch.object(scan.zipfile, "ZipFile", side_effect=PermissionError("in use")):
            self.scan()
        self.assertIsNone(self.row("EXB C4v2 - Title.docx"))
        self.scan()
        self.assertIn("zip words", self.text("EXB C4v2 - Title.docx"))

    def test_a_decision_about_a_document_in_a_zip_is_kept(self):
        self.zip(self.book, "pack.zip", "scribbles.docx")
        self.scan()
        logic.set_override(self.con, self.row("scribbles.docx")["path"], "EXB", "C4", 3, "mine")
        self.assertEqual(self.row("scribbles.docx")["version_label"], "C4v3")
        db.meta_set(self.con, "reindex_text", "1")
        self.scan()
        r = self.row("scribbles.docx")
        self.assertEqual((r["book"], r["unit"], r["version"], r["role"], r["override"]), ("EXB", "C4", 3, "chapter", 1))
        self.assertEqual(r["version_label"], "C4v3")

    def test_one_refused_look_does_not_stick(self):
        name = "EXB C1v1 - One.docx"
        make_docx(self.book / name, ["Chapter 1", "words " * 30])
        self.scan()
        real = os.stat

        def refuse(path, *a, **k):
            if str(path).endswith(name):
                raise PermissionError("denied")
            return real(path, *a, **k)
        with mock.patch.object(scan.os, "stat", refuse):
            self.scan()
        self.assertEqual(self.row(name)["fp_method"], "access denied")
        self.scan()
        self.assertEqual(self.row(name)["fp_method"], "sha256")

    def test_pdfs_are_read_once_the_reader_is_installed(self):
        shelf = Path(self.tmp.name) / "papers"
        shelf.mkdir()
        for folder in (self.book, shelf):
            (folder / "EXB RES - Stars.pdf").write_bytes(b"%PDF-1.4 made up")
        cfg = dict(self.cfg, papers_folders=[str(shelf)])
        with mock.patch.object(scan, "pdf_ready", return_value=False), mock.patch.object(papers, "pdf_ready", return_value=False), \
                mock.patch.object(scan, "pdf_text", return_value=None):
            self.scan()
            papers.index(self.con, cfg)
            with mock.patch.object(scan, "sha256", wraps=scan.sha256) as hashed:
                self.scan()
            hashed.assert_not_called()
        with mock.patch.object(scan, "pdf_ready", return_value=True), mock.patch.object(papers, "pdf_ready", return_value=True), \
                mock.patch.object(scan, "pdf_text", return_value=["stars and dust"]):
            self.scan()
            papers.index(self.con, cfg)
        self.assertEqual(self.text("EXB RES - Stars.pdf"), "stars and dust")
        self.assertEqual(self.con.execute("SELECT words FROM papers").fetchone()[0], 3)

    def test_a_pdf_marked_read_by_an_older_version_is_read_after_the_update(self):
        (self.book / "EXB RES - Stars.pdf").write_bytes(b"%PDF-1.4 made up")
        with mock.patch.object(scan, "pdf_ready", return_value=False), mock.patch.object(scan, "pdf_text", return_value=None):
            self.scan()
        self.con.execute("UPDATE files SET text_ver=?", (scan.EXTRACT_VERSION,))      # as 0.4.22 left it
        self.con.execute("DELETE FROM meta WHERE key='pdf_text_checked'")
        db._migrate(self.con)
        with mock.patch.object(scan, "pdf_ready", return_value=True), \
                mock.patch.object(scan, "pdf_text", return_value=["stars and dust"]):
            self.scan()
        self.assertEqual(self.text("EXB RES - Stars.pdf"), "stars and dust")

    def test_a_pdf_in_a_zip_is_read_once_the_reader_is_installed(self):
        with zipfile.ZipFile(self.book / "pack.zip", "w") as z:
            z.writestr("EXB RES - Stars.pdf", b"%PDF-1.4 made up")
        with mock.patch.object(scan, "pdf_ready", return_value=False), mock.patch.object(scan, "text_from_bytes", return_value=None):
            self.scan()
            with mock.patch.object(scan.zipfile, "ZipFile", wraps=zipfile.ZipFile) as opened:
                self.scan()
            opened.assert_not_called()
        with mock.patch.object(scan, "pdf_ready", return_value=True), \
                mock.patch.object(scan, "text_from_bytes", return_value=["stars and dust"]):
            self.scan()
        self.assertEqual(self.text("EXB RES - Stars.pdf"), "stars and dust")

    def test_a_paper_that_cannot_be_read_is_not_tried_at_every_reading(self):
        shelf = Path(self.tmp.name) / "papers"
        shelf.mkdir()
        (shelf / "locked.pdf").write_bytes(b"%PDF-1.4 made up")
        cfg = dict(self.cfg, papers_folders=[str(shelf)])
        with mock.patch.object(papers, "pdf_ready", return_value=True), mock.patch.object(papers, "read_text", return_value=None):
            papers.index(self.con, cfg)
            self.assertEqual(papers.index(self.con, cfg)["unreadable"], 0)       # read once, and not again

    @unittest.skipUnless(os.name == "nt", "Windows path length")
    def test_a_paper_with_a_very_long_path_is_listed_by_its_ordinary_path(self):
        shelf = Path(self.tmp.name) / "papers"
        deep = shelf / ("a" * 120) / ("b" * 120)
        os.makedirs(scan.long_path(str(deep), force=True))
        self.addCleanup(shutil.rmtree, scan.long_path(str(shelf), force=True))
        with open(scan.long_path(str(deep / "far away.txt"), force=True), "w") as f:
            f.write("a long way down")
        papers.index(self.con, dict(self.cfg, papers_folders=[str(shelf)]))
        r = self.con.execute("SELECT path, words FROM papers").fetchone()
        self.assertEqual((r["path"], r["words"]), (str(deep / "far away.txt"), 4))


class NamesAndLists(unittest.TestCase):
    def test_names(self):
        read = NameReader([{"code": "TEM", "title": "The Excluded Middle", "aliases": "[]"}]).read
        self.assertEqual(read("TEM_Ch04_Draft_2.docx").version, 2)
        self.assertEqual(read("TEM_Ch04_Title_2.docx").copy_no, 2)
        for name, unit in (("TEM_Interlude_2.docx", "IL2"), ("TEM-Chapter-Twenty-The-River.docx", "C20"),
                           ("TEM-Chapter-Twenty-One_Title.docx", "C21"), ("TEM_Chapter_Twenty_Two.docx", "C22")):
            self.assertEqual(read(name).unit, unit, name)

    def test_a_draft_number_is_not_a_title(self):
        read = NameReader([{"code": "TEM", "title": "Example Book"}]).read
        self.assertEqual([read(n).title for n in ("TEM_Ch04_Draft_2.docx", "TEM_Ch04_Draft_2_Rain.docx")], [None, "Rain"])

    def test_chapter_lists(self):
        self.assertEqual(logic.parse_parts("INT, C01, C02, IL01, C10, CON"), ["INT", "C1", "C2", "IL1", "C10", "CON"])
        for bad in ("INT, C15-C1, CON", "C1, C01"):
            with self.assertRaises(ValueError):
                logic.parse_parts(bad)


class TypedParts(Shelf):
    def test_a_hold_typed_as_c01_holds_chapter_1(self):
        access.set_hold(self.con, "EXB", " c01 ", "wait")
        self.assertEqual(access.holds(self.con, "EXB")[0]["unit"], "C1")
        with self.assertRaises(ValueError):
            self.accept()

    def test_a_hold_with_a_stray_comma_and_an_exclusion_typed_as_c01_still_match(self):
        access.set_hold(self.con, "EXB", "C01,", "wait")
        self.assertEqual(access.holds(self.con, "EXB")[0]["unit"], "C1")
        self.con.execute("INSERT INTO sources(code,key,title,authors,status,units) VALUES('EXB','S1','t','[]','excluded','[\"C01\"]')")
        self.assertEqual([len(sources._barred(self.con, "EXB", u)) for u in ("C1", "C2")], [1, 0])
        self.assertEqual(NameReader([{"code": "EXB", "title": "Example Book"}]).read("EXB-Interlude-02.docx").unit, "IL2")

    def test_a_part_code_is_read_as_file_names_are(self):
        self.assertEqual([logic.part_code(t) for t in ("c04", " IL01", "M", "C10", "", None)], ["C4", "IL1", "M", "C10", "", ""])


class Approvals(Shelf):
    def test_an_approval_that_lapsed_does_not_come_back(self):
        self.con.execute("INSERT INTO outputs(id,code,approved_at,stale_at,chapter_list) VALUES(1,'EXB','2026-01-02','2026-01-01','[]')")
        self.con.execute("INSERT INTO output_parts(output_id,unit,accepted_sha256,ord) VALUES(1,'C1','one',0)")
        outputs.mark_outdated(self.con, "EXB", "C1", "two", "newer version")
        r = self.con.execute("SELECT approved_at, lapsed FROM outputs").fetchone()
        self.assertIsNone(r["approved_at"])
        self.assertIn("2026-01-02", r["lapsed"])


class Packets(Library):
    def test_two_files_with_one_name_are_both_watched(self):
        h = {"state": "current", "code": "EXB", "task": "review", "manifest": json.dumps(
            {"accepted": handoff._accepted_state(self.con, "EXB"), "authority": handoff._authority_state(self.con, "EXB"),
             "signature": [["review", "", "ChatGPT review.docx", "aaa"], ["review", "", "ChatGPT review.docx", "fff"]]})}
        for now_there, current in ((["fff", "aaa"], True), (["fff"], False), (["bbb", "fff"], False)):
            sig = [["review", "", "ChatGPT review.docx", s] for s in now_there]
            with mock.patch.object(access, "task_materials"), mock.patch.object(access, "task_signature", return_value=sig):
                self.assertEqual(handoff.check(self.con, h)["current"], current, now_there)

    def test_a_packet_file_in_use_is_cleared_later(self):
        folder = handoff.handoff_root(self.cfg) / "EXB" / "P1"
        (folder / "originals").mkdir(parents=True)
        (folder / "originals" / "a.docx").write_bytes(b"x" * 3_000_000)
        self.con.execute("INSERT INTO handoffs(packet_id,code,task,state,path,manifest) VALUES('P1','EXB','review','outdated',?,'{}')", (str(folder),))
        with mock.patch.object(handoff.shutil, "rmtree"):
            self.assertEqual(handoff.clear_outdated_files(self.con, self.cfg), {"packets": 0, "freed_mb": 0.0, "in_use": 1})
        self.assertFalse((folder / "FILES REMOVED.txt").exists())
        self.assertEqual(handoff.clear_outdated_files(self.con, self.cfg)["packets"], 1)


class Zotero(Library):
    def test_group_items_open_in_their_group_and_a_library_that_cant_be_opened_says_so(self):
        z = Path(self.tmp.name) / "Zotero"
        z.mkdir()
        make_zotero(z / "zotero.sqlite")
        with sqlite3.connect(z / "zotero.sqlite") as con:
            con.execute("ALTER TABLE items ADD COLUMN libraryID INT DEFAULT 1")
            con.execute("CREATE TABLE groups (groupID INT, libraryID INT)")
            con.execute("INSERT INTO groups VALUES (77, 2)")
            con.execute("UPDATE items SET libraryID=2 WHERE itemID=12")
        con.close()
        cfg = dict(self.cfg, zotero_dir=str(z))
        self.assertEqual([zotero.search(cfg, w)[0]["zotero_link"] for w in ("Shamans", "Lauretta")],
                         ["zotero://select/groups/77/items/CCCC3333", "zotero://select/library/items/AAAA1111"])
        with mock.patch.object(zotero.sqlite3, "connect", side_effect=sqlite3.OperationalError("invalid uri authority")):
            with self.assertRaises(ValueError):
                zotero.search(cfg, "x")
        with mock.patch.object(Path, "resolve", return_value=Path("//NAS/share/Zo tero/zotero.sqlite")), \
                mock.patch.object(zotero.sqlite3, "connect") as opened:
            zotero._open(cfg)
        self.assertTrue(opened.call_args[0][0].startswith("file:////NAS/share/Zo%20tero/zotero.sqlite?"), opened.call_args)


class Pages(Dashboard):
    def test_a_book_with_an_unknown_stage_is_still_on_today(self):
        self.con.execute("INSERT INTO books(code,title,stage) VALUES('ODD','Odd Stage','drafting ')")
        self.assertIn("Odd Stage", self.ask("/")[1])

    def test_a_version_may_be_typed_v2_and_nonsense_is_refused(self):
        make_docx(self.book / "scribbles.docx", ["words"])
        self.scan()
        path = self.row("scribbles.docx")["path"]
        def identify(version):
            with mock.patch.object(urllib.parse, "urlencode", lambda q, real=urllib.parse.urlencode: real(dict(q, path=path) if "action" in q else q)):
                return self.ask("/act", referer="/decide", action="identify", book="EXB", unit="C4", version=version)[1]
        identify("v2")
        self.assertEqual(self.con.execute("SELECT version FROM overrides").fetchone()[0], 2)
        self.assertIn("whole number", identify("two"))

    def test_the_history_filter_finds_accented_capitals(self):
        db.log(self.con, "Jason", "noted", "EXB", note="\u00c9mile")
        self.assertNotIn("Nothing matches", self.ask("/log?q=%C3%89mile")[1])

    def test_a_failed_action_is_undone_before_the_next_one_starts(self):
        real, con = web.LOCK, self.con

        class Raced:
            def __enter__(self):
                real.acquire()

            def __exit__(self, *_):
                con.commit()                  # the next request gets the lock first, and saves
                real.release()

        def half_done(con, *_a, **_k):
            con.execute("INSERT INTO holds(code,text) VALUES('EXB','half done')")
            raise ValueError("refused")
        with mock.patch.object(web, "LOCK", Raced()), mock.patch.object(logic, "set_stage", half_done):
            self.assertIn("refused", self.ask("/act", referer="/", action="stage", code="EXB", stage="x")[1])
        self.assertIsNone(self.con.execute("SELECT 1 FROM holds WHERE text='half done'").fetchone())

    def test_enter_in_a_reason_box_decides_nothing(self):
        rid = clearance.create_round(self.con, "EXB", "review", "made up", ["A"])
        for cov in ("partial", "complete"):
            clearance.record_review(self.con, rid, "A", key="R1", coverage=cov)
        self.con.execute("INSERT INTO folder_proposals(code,root_kind,rel,reason,strength,found_at,status) VALUES('EXB','icloud','Somewhere','r','s','2026','open')")
        self.con.commit()
        for page, field in (("/book/EXB/issues", "name='reason'"), ("/folders", "placeholder='Note'")):
            body = self.ask(page)[1]
            form = body[body.rindex("<form", 0, body.index(field)):body.index("</form>", body.index(field))]
            self.assertTrue(form[form.index("<button"):].startswith("<button type='submit' disabled hidden"), form)

    def test_enter_in_a_note_box_accepts_nothing(self):
        self.assertTrue(web._post("approve_output", "<button>x</button>").count(web.NO_ENTER) == 1)
        make_docx(self.book / "EXB C1v1 - One.docx", ["Chapter 1", "words " * 40])
        make_docx(self.book / "scribbles.docx", ["Something", "words " * 40])
        self.scan()
        for page, action in (("/book/EXB/C1", "accept"), ("/decide", "identify")):
            body = self.ask(page)[1]
            form = body[body.index(f"name='action' value='{action}'"):]
            self.assertTrue(form[form.index("<button"):].startswith("<button type='submit' disabled hidden"), form[:300])

    def test_a_section_link_keeps_its_name(self):
        script = (APP / "bookcc" / "static" / "login.js").read_text(encoding="utf-8")
        self.assertIn("{40,}", script)
        self.assertRegex(web.secrets.token_urlsafe(32), r"^[A-Za-z0-9_-]{40,}$")

    def test_a_suggested_folder_that_is_gone_is_not_called_found(self):
        self.con.execute("INSERT INTO folder_proposals(id,code,root_kind,rel,reason,strength,found_at,status) VALUES(9,'EXB','icloud','Gone','r','s','2026','open')")
        access.decide_proposal(self.con, 9, True, cfg=self.cfg)
        self.assertEqual(self.con.execute("SELECT state FROM folders WHERE rel='Gone'").fetchone()[0], "not found")


class Receipts(Library):
    def test_a_failed_receipt_that_was_fixed_is_not_waiting(self):
        self.con.execute("INSERT INTO assignments(id,code,task,ai,state) VALUES(1,'EXB','review','GPT','open')")
        self.con.execute("INSERT INTO receipts(code,assignment_id,state) VALUES('EXB',1,'failed')")
        self.assertEqual(len(resume.resume(self.con, "EXB", cfg=self.cfg)["work"]["failed_validation"]), 1)
        self.con.execute("INSERT INTO receipts(code,assignment_id,state) VALUES('EXB',1,'failed')")
        self.assertEqual(len(resume.resume(self.con, "EXB", cfg=self.cfg)["work"]["failed_validation"]), 1)
        self.con.execute("UPDATE assignments SET state='withdrawn'")
        self.assertEqual(resume.resume(self.con, "EXB", cfg=self.cfg)["work"]["failed_validation"], [])


if __name__ == "__main__":
    unittest.main()
