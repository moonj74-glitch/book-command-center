"""Tests for the Book Command Center (run: py -3 -m unittest discover -s tests -t .)."""
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))

from bookcc import logic                      # noqa: E402
from bookcc.db import connect, load_config    # noqa: E402
from bookcc.names import NameReader           # noqa: E402
from bookcc.scan import scan                  # noqa: E402
from bookcc.seed import seed                  # noqa: E402
from tests.fixture import build, make_docx    # noqa: E402

BOOKS = json.loads((APP / "seed" / "books.json").read_text(encoding="utf-8"))["books"] if (APP / "seed" / "books.json").is_file() else []   # private; see tests/_private.py
CHECKER = os.environ.get("PUBLISHING_CHECKER_DIR", r"C:\Users\jason\Documents\Codex\Publishing Checker")


def setup_env(tmp: Path, roots: dict, scan_books=None, checker=None):
    app = tmp / "app"
    app.mkdir(parents=True, exist_ok=True)
    cfg = {"roots": roots, "data_dir": str(tmp / "data"), "export_dir": str(tmp / "data" / "export")}
    if scan_books:
        cfg["scan_books"] = scan_books
    if checker:
        cfg["publishing_checker_dir"] = checker
    (app / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
    cfg = load_config(app)
    con = connect(cfg)
    seed(con)
    return cfg, con


class NameTests(unittest.TestCase):
    R = NameReader(BOOKS)

    def ident(self, name, folder=None):
        return self.R.read(name, folder_book=folder).identifier

    def test_standard(self):
        self.assertEqual(self.ident("TEM C4v2 - The Narrowing.docx"), "TEM C4v2")
        self.assertEqual(self.ident("TEM Mv1 REV DeepSeek.docx"), "TEM Mv1 REV DeepSeek")
        self.assertEqual(self.ident("TEM C4 RES - Meteorites.md"), "TEM C4 RES")
        self.assertEqual(self.ident("TEM C4 RES2 - Meteorites.md"), "TEM C4 RES2")
        self.assertEqual(self.ident("TEM Mv1 REV2 Claude.docx"), "TEM Mv1 REV2 Claude")
        self.assertEqual(self.ident("TEM C4v2 PROMPT2.docx"), "TEM C4v2 PROMPT2")

    def test_legacy_patterns(self):
        cases = {
            "ETB_C9v2_Books_That_Ruined_My_Theory_CORRECTED.docx": "ETB C9v2",
            "WD-Ch02-The-Physics-of-Spirit.docx": "POS C2",
            "WD - Ch01 - Strange to Whom.docx": "STW C1",
            "The Third Presence - TP Mv1 Five AI Review - Claude.docx": "TP Mv1 REV Claude",
            "WFH_Ch19_Grieving_What_Was_Good_Too.docx": "WFH C19",
            "TEM-Ch10-Nothing-to-See-Here-rev1.docx": "TEM C10v1",
            "Wrong_Size_of_the_World_Ch06_Ghosts_in_the_Milky_Way_rev1.docx": "WSW C6v1",
            "Awakened_Woman_Conclusion_When_She_Rises.docx": "AW CON",
            "01-TEM-Ch01-The-False-Choice.docx": "TEM C1",
            "WHM_Ch04_Law_After_Slavery_LOCKED (8).docx": "WHM C4",
            "Held in Motion Chapter Seven - Networks.docx": "HIM C7",
            "Held in Motion Chapter Twenty-One - Test.docx": "HIM C21",
        }
        for name, want in cases.items():
            self.assertEqual(self.ident(name), want, name)

    def test_folder_fallback_and_no_false_code(self):
        p = self.R.read("Ch18_Panic_That_Ate_the_Broadcast_Draft1.docx", folder_book="ECM")
        self.assertEqual((p.book, p.unit, p.version), ("ECM", "C18", 1))   # 'Ate' is not the ATE code
        self.assertEqual(self.ident("Chapter-1-Final.docx", "TEM"), "TEM C1")

    def test_copy_suffix_and_tags(self):
        p = self.R.read("POS-Ch01-The-Light-Living-Things-Give-Off_3.docx")
        self.assertEqual(p.copy_no, 3)
        p = self.R.read("TEM-Ch15-The-Meaning-Error-repaired.docx")
        self.assertIn("repaired", p.tags)
        self.assertIsNone(p.version)          # status words never become versions

    def test_misfiled_reason(self):
        p = self.R.read("POS-Ch01-The-Light.docx", folder_book="NSH")
        self.assertEqual(p.book, "POS")
        self.assertTrue(any("NSH folder" in r for r in p.reasons))

    def test_codes_match_naming_standard(self):
        self.assertEqual(self.R.read("NSH C2v1 - The Role.docx").book, "NSH")      # Natural Shaman
        self.assertEqual(self.R.read("ODF C7v1 - A Man With a Stamp.docx").book, "ODF")
        self.assertEqual(self.R.read("OD_Ch07_A_Man_With_a_Stamp.docx").book, "ODF")  # legacy alias
        self.assertEqual(self.R.read("NSHAA C3v2 - Play.docx").book, "NSHAA")
        self.assertEqual(self.R.read("NSH C3v2 - Play.docx", folder_book="NSHAA").book, "NSHAA")  # folder decides
        loose = self.R.read("NSH C3v2 - Play.docx")
        self.assertEqual((loose.book, loose.confidence), ("NSH", "medium"))
        self.assertEqual(self.R.read("HCD_Mv1_Five_AI_Review_Claude.docx").book, "HCDD")


class PilotTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        roots = build(cls.tmp / "pc")
        cls.cfg, cls.con = setup_env(cls.tmp, roots, scan_books=["HIM", "NSHAA", "TEM", "WSW"])   # the pilot scope
        cls.stats = scan(cls.con, cls.cfg)

    @classmethod
    def tearDownClass(cls):
        cls.con.close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_all_pilot_folders_found(self):
        self.assertEqual(self.stats["folders_missing"], [])
        self.assertGreater(self.stats["seen"], 600)

    def test_chapters_recognized(self):
        tem = {u["unit"] for u in logic.book_units(self.con, "TEM")}
        self.assertTrue({f"C{i}" for i in range(1, 24)} | {"CON", "M"} <= tem)
        wsw = {u["unit"] for u in logic.book_units(self.con, "WSW")}
        self.assertTrue({f"C{i}" for i in range(1, 9)} <= wsw)

    def test_few_decisions_needed(self):
        nd = [f for f in logic.flags(self.con) if f["kind"] == "needs-decision"]
        self.assertLessEqual(len(nd), 3, [f["paths"] for f in nd])

    def test_scan_is_read_only_and_incremental(self):
        before = {p: p.stat().st_mtime for p in (self.tmp / "pc").rglob("*") if p.is_file()}
        s = scan(self.con, self.cfg)
        after = {p: p.stat().st_mtime for p in (self.tmp / "pc").rglob("*") if p.is_file()}
        self.assertEqual(before, after)
        self.assertEqual((s["new"], s["changed"], s["missing"]), (0, 0, 0))

    def test_book_moves_to_new_folder(self):
        # scan WSW in an old folder, then point the book at its new folder: old rows stop counting
        icloud = Path(self.cfg["roots"]["icloud"])
        old, new = icloud / "Old WSW Folder", icloud / "Wrong Size of The World"
        if not old.exists():
            shutil.copytree(new, old)
        self.con.execute("UPDATE books SET working='Old WSW Folder' WHERE code='WSW'")
        scan(self.con, self.cfg)
        self.con.execute("UPDATE books SET working='Wrong Size of The World' WHERE code='WSW'")
        scan(self.con, self.cfg)
        stale = self.con.execute("SELECT COUNT(*) FROM files WHERE present=1 AND path LIKE ?",
                                 (str(old) + "%",)).fetchone()[0]
        self.assertEqual(stale, 0)
        self.assertTrue({f"C{i}" for i in range(1, 9)} <= {u["unit"] for u in logic.book_units(self.con, "WSW")})

    def test_zip_pack_documents_indexed(self):
        rows = self.con.execute("SELECT * FROM files WHERE path LIKE ? AND present=1",
                                ("%TEM-Chapters-for-Audio-Review-Mv2.zip::%",)).fetchall()
        # the stand-in zip is not a real zip, so nothing inside; build a real one and rescan
        if not rows:
            z = Path(self.cfg["roots"]["icloud"]) / "The Excluded Middle" / "TEM Mv9 AUDIO.zip"
            import zipfile as _zf
            inner = Path(tempfile.mkdtemp()) / "07-TEM-Ch07-Who-Gets-to-Ask-the-Question.docx"
            make_docx(inner, ["Chapter 7: Who Gets to Ask the Question", "Body text for the zip test."])
            with _zf.ZipFile(z, "w") as zz:
                zz.write(inner, "TEM Mv9 AUDIO/" + inner.name)
            scan(self.con, self.cfg)
            rows = self.con.execute("SELECT * FROM files WHERE path LIKE ? AND present=1", (str(z) + "::%",)).fetchall()
        self.assertTrue(rows)
        r = rows[0]
        self.assertEqual((r["book"], r["unit"], r["role"]), ("TEM", "C7", "pack"))
        self.assertTrue(logic.search(self.con, "zip test"))

    def test_listing_conflict_flagged(self):
        self.assertTrue(any(f["kind"] == "listing-conflict" and f["book"] == "HIM" for f in logic.flags(self.con)))

    def test_accept_vault_newer_and_export(self):
        u = next(u for u in logic.book_units(self.con, "WSW") if u["unit"] == "C1")
        oldest = min(u["candidates"], key=lambda f: f["mtime"])
        r = logic.accept(self.con, self.cfg, oldest["id"], "test")
        self.assertTrue(os.path.exists(r["vault"]))
        u = next(u for u in logic.book_units(self.con, "WSW") if u["unit"] == "C1")
        self.assertEqual(u["status"], "newer file than accepted")
        e = logic.export(self.con, self.cfg)
        text = (Path(e["dir"]) / "books" / "WSW.md").read_text(encoding="utf-8")
        self.assertIn("revision", (Path(e["dir"]) / "CATALOG.md").read_text(encoding="utf-8"))
        self.assertIn("newer file than accepted", text)

    def test_acceptance_evidence_and_verify(self):
        u = next(u for u in logic.book_units(self.con, "TEM") if u["unit"] == "C3")
        logic.accept(self.con, self.cfg, u["candidates"][0]["id"], "round 1 consolidation",
                     decision_source=logic.DECISION_SOURCES[2], scope="Full text of this part")
        a = self.con.execute("SELECT * FROM accepted WHERE code='TEM' AND unit='C3' AND superseded_at IS NULL").fetchone()
        self.assertEqual(a["decision_source"], logic.DECISION_SOURCES[2])
        self.assertEqual(len(a["sha256"]), 64)
        logic.backup(self.con, self.cfg, "test")              # mirrors the vault
        os.remove(a["vault_path"])                            # lose the vault copy
        r = logic.verify(self.con, self.cfg)
        self.assertEqual(r["problems"], [])
        self.assertIn(a["vault_path"], r["restored_from_mirror"])
        self.assertTrue(os.path.exists(a["vault_path"]))

    def test_register_ids_mapped_only_in_register(self):
        codes = {r["code"] for r in self.con.execute("SELECT code FROM listings")}
        self.assertNotIn("NSH", codes)
        self.assertNotIn("OD", codes)

    def test_backup_and_restore(self):
        b = logic.backup(self.con, self.cfg, "test")
        self.con.execute("INSERT INTO events(at,who,action,target) VALUES('x','test','marker','restore-test')")
        self.con.commit()
        kept = logic.restore(self.cfg, b)
        fresh = sqlite3.connect(os.path.join(self.cfg["_data"], "bookcc.db"))
        self.assertIsNone(fresh.execute("SELECT 1 FROM events WHERE target='restore-test'").fetchone())
        fresh.close()
        self.assertTrue(os.path.exists(kept))
        self.con.close()
        self.__class__.con = connect(self.cfg)
        # the backup leaves out the search text (it is rebuilt from the files), and the next scan rebuilds it
        bk = sqlite3.connect(b)
        self.assertIsNone(bk.execute("SELECT 1 FROM sqlite_master WHERE name='file_text'").fetchone())
        bk.close()
        self.assertFalse(logic.search(self.con, "lorem"))
        scan(self.con, self.cfg)
        self.assertTrue(logic.search(self.con, "lorem"))


@unittest.skipUnless(os.path.isdir(os.path.join(CHECKER, "publishing_checker")), "Publishing Checker not found")
class CheckerTests(unittest.TestCase):
    def test_manifest_and_check(self):
        try:
            import docx  # python-docx makes Word files with full styles, like real ones
        except ImportError:
            self.skipTest("python-docx not installed")
        tmp = Path(tempfile.mkdtemp())
        try:
            book = tmp / "pc" / "iCloudDrive" / "Wrong Size of The World"
            book.mkdir(parents=True)
            texts = {}
            for i in (1, 2, 3):
                d = docx.Document()
                d.add_paragraph(f"Chapter {i}: Title {i}")
                body = [f"Paragraph {j} of chapter {i}, with real words in it." for j in range(1, 5)]
                for b in body:
                    d.add_paragraph(b)
                d.save(book / f"WSW C{i}v1 - Title {i}.docx")
                texts[i] = [f"Chapter {i}: Title {i}"] + body
            ms = docx.Document()
            for i in (1, 2, 3):
                for t in texts[i]:
                    ms.add_paragraph(t)
            ms.save(book / "WSW Mv1 - The Wrong Size of the World.docx")
            roots = {"icloud": str(tmp / "pc" / "iCloudDrive"), "moonbook": str(tmp / "pc" / "Moon Book"),
                     "downloads": str(tmp / "pc" / "Downloads")}
            cfg, con = setup_env(tmp, roots, scan_books=["WSW"], checker=CHECKER)
            scan(con, cfg)
            for u in logic.book_units(con, "WSW"):
                logic.accept(con, cfg, u["candidates"][0]["id"], "test")
            r = logic.run_check(con, cfg, "WSW")
            self.assertFalse(r["certified"])                     # no chapter list: never a PASS
            self.assertTrue(r["result"].startswith("NOT CERTIFIED"), r["result"])
            logic.set_expected_parts(con, "WSW", "C1-C4")       # list says 4 chapters, only 3 accepted
            r = logic.run_check(con, cfg, "WSW")
            self.assertFalse(r["certified"])
            logic.set_expected_parts(con, "WSW", "C1-C3")
            r = logic.run_check(con, cfg, "WSW")
            self.assertEqual(r["result"], "PASS", r)
            self.assertTrue(r["certified"])
            chk, st = logic.latest_check(con, "WSW")
            self.assertEqual(st["state"], "current")
            # change one word in the manuscript, re-accept it: the check must fail
            ms.paragraphs[2].text = "Paragraph 2 of chapter 1, with changed words in it."
            ms.save(book / "WSW Mv2 - The Wrong Size of the World.docx")
            scan(con, cfg)
            m = next(u for u in logic.book_units(con, "WSW") if u["unit"] == "M")
            newest = max(m["candidates"], key=lambda f: (f["version"] or 0))
            logic.accept(con, cfg, newest["id"], "test v2")
            chk, st = logic.latest_check(con, "WSW")
            self.assertEqual(st["state"], "stale")                 # the old PASS no longer counts
            r = logic.run_check(con, cfg, "WSW")
            self.assertEqual(r["result"], "DIFFERENCES", r)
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
