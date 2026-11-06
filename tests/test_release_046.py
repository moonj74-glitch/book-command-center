"""0.4.6 repairs. These need no private files, so they run on a clean checkout too."""
import hashlib
import http.client
import io
import os
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))

from bookcc import api, cli, db, logic, seed, web   # noqa: E402


class SyntheticBook(unittest.TestCase):
    """A record with one made-up book, and checks stored as any version would have stored them."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.cfg = {"_data": str(root / "data"), "_export": str(root / "export"), "roots": {}}
        self.con = db.connect(self.cfg)
        self.addCleanup(self.con.close)
        self.con.execute("INSERT INTO books(code,title,stage) VALUES('TST','Synthetic book','Chapter work and development')")
        self.root = root

    def store(self, report_text, certified=1, result="PASS", inputs="{}"):
        rpt = self.root / f"report {self.con.execute('SELECT COUNT(*) FROM checks').fetchone()[0]}.txt"
        rpt.write_text(report_text, encoding="utf-8")
        self.con.execute("INSERT INTO checks(code,kind,at,result,exit_code,report_path,inputs,certified,problems) "
                         "VALUES('TST','Publishing Checker','2026-10-30 10:00',?,0,?,?,?,'[]')", (result, str(rpt), inputs, certified))
        self.con.commit()
        return self.con.execute("SELECT * FROM checks ORDER BY id DESC LIMIT 1").fetchone()



class CatalogTellsTheTruth(SyntheticBook):
    """The catalog the AIs read (CATALOG.md and a page per book) said "PASS" for a check that 0.4.4 or earlier saved as
    certified, even when its report shows PASS (LIMITED COVERAGE). The dashboard already flagged it; the catalog did not."""

    def page(self):
        logic.export(self.con, self.cfg)
        pages = [p for p in Path(self.cfg["_export"]).rglob("*.md") if "TST" in p.read_text(encoding="utf-8")]
        return "\n".join(p.read_text(encoding="utf-8") for p in pages)

    def test_an_old_limited_pass_is_not_called_a_pass(self):
        c = self.store("checked...\nRESULT: PASS (LIMITED COVERAGE)\n")
        self.assertTrue(logic.check_summary(c).startswith("PASS (LIMITED COVERAGE) - NOT CERTIFIED"))
        text = self.page()
        self.assertIn("**Last Publishing Checker run:** PASS (LIMITED COVERAGE) - NOT CERTIFIED", text)
        self.assertNotIn("**Last Publishing Checker run:** PASS on", text)

    def test_an_old_pass_with_an_unreadable_report_says_to_confirm(self):
        c = self.store("an old report without a result line\n")
        self.assertIn("open it to confirm", logic.check_summary(c))

    def test_a_full_pass_says_certified_and_a_new_limited_pass_reads_as_stored(self):
        c = self.store("x\nRESULT: PASS\n", inputs='{"coverage": "full"}')
        self.assertEqual(logic.check_summary(c), "PASS - certified complete (full pass)")
        stored = "PASS (LIMITED COVERAGE) - NOT CERTIFIED: the supported text matches"
        c = self.store("x\nRESULT: PASS (LIMITED COVERAGE)\n", certified=0, result=stored, inputs='{"coverage": "limited"}')
        self.assertEqual(logic.check_summary(c), stored)


class BookCardsShowTheCheck(SyntheticBook):
    """Each book card on Today shows its latest checker result; only a full pass on the whole chapter list is "certified"."""

    def chip(self):
        web._con = self.con
        return " ".join(web._check_chip("TST"))

    def test_no_check_no_badge(self):
        self.assertEqual(self.chip(), "")

    def test_each_outcome_reads_differently(self):
        self.store("x\nRESULT: PASS\n", inputs='{"coverage": "full"}')
        self.assertIn(">certified<", self.chip())
        self.store("x\nRESULT: PASS (LIMITED COVERAGE)\n")                # saved as certified by an earlier version
        self.assertIn(">limited check<", self.chip())
        self.store("x\nRESULT: DIFFERENCES\n", certified=0, result="DIFFERENCES")
        self.assertIn(">check not passed<", self.chip())

    def test_an_out_of_date_check_says_so(self):
        self.store("x\nRESULT: PASS\n", inputs='{"coverage": "full"}')
        logic.mark_checks_stale(self.con, "TST", "a part was accepted again")
        self.con.commit()
        self.assertIn(">check out of date<", self.chip())


class CheckerResultsAreReadStrictly(unittest.TestCase):
    """Exit status 1 is also what a crashed Python program gives: it is DIFFERENCES only when the checker says so.
    And only the saved report's last line can make a pass."""

    def test_a_crash_is_not_called_differences(self):
        r, cov = logic.interpret_checker(1, "", "", "Traceback ...\nUnicodeEncodeError: 'charmap' codec can't encode")
        self.assertTrue(r.startswith("ERROR - CHECKER FAILED"), r)
        self.assertIn("UnicodeEncodeError", r)
        self.assertEqual(cov, "none")

    def test_real_differences_are_still_differences(self):
        self.assertEqual(logic.interpret_checker(1, "...\nRESULT: DIFFERENCES"), ("DIFFERENCES", "none"))
        self.assertEqual(logic.interpret_checker(1, "", "RESULT: DIFFERENCES"), ("DIFFERENCES", "none"))

    def test_a_pass_only_printed_is_not_a_pass(self):
        r, cov = logic.interpret_checker(0, "partial report, cut off", "RESULT: PASS")
        self.assertEqual(cov, "none")
        self.assertIn("not treated as a pass", r)

    def test_the_report_decides_by_its_last_line(self):
        self.assertEqual(logic.interpret_checker(0, "RESULT: PASS\nsomething written after it")[1], "none")
        self.assertEqual(logic.interpret_checker(0, "x\nRESULT: PASS\n\n"), ("PASS", "full"))

    def test_end_to_end_a_crashing_checker_is_an_error_and_never_certified(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        cfg = {"_data": str(root / "data"), "publishing_checker_dir": str(root / "checker")}
        (root / "checker" / "publishing_checker").mkdir(parents=True)
        (root / "checker" / "publishing_checker" / "__init__.py").write_text("", encoding="utf-8")
        (root / "checker" / "publishing_checker" / "__main__.py").write_text("raise RuntimeError('the checker broke')\n", encoding="utf-8")
        con = db.connect(cfg); self.addCleanup(con.close)
        con.execute("INSERT INTO books(code,title) VALUES('TST','Synthetic book')")
        ms = root / "data" / "vault" / "TST" / "m.txt"; ms.parent.mkdir(parents=True); ms.write_bytes(b"synthetic manuscript")
        con.execute("INSERT INTO accepted(code,unit,sha256,vault_path,accepted_at) VALUES('TST','M',?,?,'2026-01-01')",
                    (hashlib.sha256(b"synthetic manuscript").hexdigest(), str(ms)))
        con.commit()
        man = {"path": str(root / "manifest.json"), "chapters": 1, "problems": []}
        with mock.patch.object(logic, "build_manifest", return_value=man):
            r = logic.run_check(con, cfg, "TST")
        self.assertFalse(r["certified"])
        self.assertTrue(r["result"].startswith("ERROR - CHECKER FAILED"), r["result"])
        self.assertIn("the checker broke", r["result"])


class SignInSurvivesOtherCookies(unittest.TestCase):
    """Browsers send every cookie set for 127.0.0.1, whatever the port. One Python's cookie parser can't read used to
    hide the session, so every page asked for a sign-in again."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.cfg = db.load_config(Path(self.tmp.name))
        self.con = db.connect(self.cfg); self.addCleanup(self.con.close)
        self.srv = web.BoundedHTTPServer(("127.0.0.1", 0), web.Handler)
        web._con, web._cfg = self.con, dict(self.cfg, port=self.srv.server_port)
        api.CFG = web._cfg
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close); self.addCleanup(self.srv.shutdown)

    def get(self, cookie):
        c = http.client.HTTPConnection("127.0.0.1", self.srv.server_port, timeout=5)
        try:
            c.request("GET", "/", headers={"Cookie": cookie}); return c.getresponse().status
        finally:
            c.close()

    def test_odd_cookies_from_other_programs_do_not_hide_the_session(self):
        mine = "bcc_session=" + web.SESSION
        for other in ("theme=dark mode", 'prefs={"a":1}', "x=caf\u00e9".encode("utf-8").decode("latin-1"), "flag", "a=1; b"):
            with self.subTest(other=other):
                self.assertEqual(self.get(other + "; " + mine), 200)
                self.assertEqual(self.get(mine + "; " + other), 200)
        self.assertEqual(self.get("theme=dark mode; bcc_session=wrong"), 401)
        self.assertEqual(self.get("bcc_sessionX=" + web.SESSION), 401)


class ADamagedCatalogFileDoesNotStopTheProgram(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.file = Path(self.tmp.name) / "books.json"
        env = mock.patch.dict(os.environ, {"BCC_SEED": str(self.file)}); env.start(); self.addCleanup(env.stop)
        self.con = db.connect({"_data": str(Path(self.tmp.name) / "data")}); self.addCleanup(self.con.close)

    def books(self):
        return self.con.execute("SELECT COUNT(*) FROM books").fetchone()[0]

    def test_a_byte_order_mark_is_fine(self):
        self.file.write_bytes(b"\xef\xbb\xbf" + (APP / "seed" / "books.example.json").read_bytes())
        self.assertEqual(seed.seed(self.con), 2)
        self.assertIsNone(db.meta_get(self.con, "seed_problem"))

    def test_damaged_files_import_nothing_say_why_and_are_picked_up_once_fixed(self):
        cases = {'{"books": [ {"code": "EXB", ': "not valid JSON",
                 "[]": '"books" list',
                 '{"books": [{"code": "EXB", "title": "Example"}]}': 'book EXB has no "stage"',
                 '{"books": ["EXB"]}': "book 1 in the list is not an object"}
        for text, why in cases.items():
            with self.subTest(text=text):
                self.file.write_text(text, encoding="utf-8")
                self.assertEqual(seed.seed(self.con), 0)
                self.assertEqual(self.books(), 0)
                self.assertIn(why, db.meta_get(self.con, "seed_problem"))
        self.file.write_bytes((APP / "seed" / "books.example.json").read_bytes())
        self.assertEqual(seed.seed(self.con), 2)
        self.assertIsNone(db.meta_get(self.con, "seed_problem"))

    def test_the_command_line_starts_and_says_what_is_wrong(self):
        self.file.write_text('{"books": [ broken', encoding="utf-8")
        app = Path(self.tmp.name) / "app"; app.mkdir()
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"BCC_APP_DIR": str(app)}), redirect_stdout(out):
            self.assertEqual(cli.main(["status"]), 0)
        self.assertIn("could not be used", out.getvalue())
        self.assertIn("record unchanged", out.getvalue())


class StartingWhenSomethingElseHoldsThePort(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)

    def test_another_copy_on_the_same_port_is_named_and_no_sign_in_loop_starts(self):
        other_cfg = db.load_config(Path(self.tmp.name) / "other")             # another program folder
        con = db.connect(other_cfg); self.addCleanup(con.close)
        srv = web.BoundedHTTPServer(("127.0.0.1", 0), web.Handler)
        web._con, web._cfg = con, dict(other_cfg, port=srv.server_port)
        api.CFG = web._cfg
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close); self.addCleanup(srv.shutdown)
        mine = dict(db.load_config(Path(self.tmp.name) / "mine"), port=srv.server_port)
        opened, out = [], io.StringIO()
        with mock.patch.dict(os.environ, {"BCC_NO_BROWSER": ""}), mock.patch("webbrowser.open", opened.append), redirect_stdout(out):
            self.assertEqual(cli._already_running(mine), 1)
        self.assertEqual(opened, [])
        self.assertIn("Another copy of Book Command Center", out.getvalue())
        self.assertFalse((Path(mine["_data"]) / web.LOGIN_KEY_FILE).exists())

    def test_a_scan_holding_the_lock_is_named(self):
        cfg = dict(db.load_config(Path(self.tmp.name) / "app"), port=1)        # nothing answers on port 1
        held = db.running_lock(cfg["_data"]); self.addCleanup(db.release_running_lock, held)
        (Path(cfg["_data"]) / "running.cmd").write_text("scan", encoding="ascii")
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(cli._hold_running_lock(cfg, "start"), 1)
        self.assertIn("A folder scan (Scan Folders Only) is running", out.getvalue())


class CopiesMadeBeforeARestoreArePruned(unittest.TestCase):
    def test_only_the_newest_ten_are_kept(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        d = Path(tmp.name) / "backups"; d.mkdir()
        names = [f"bookcc 202611{day:02d}-120000-{day:06d} before-restore.db" for day in range(1, 8)]
        names += [f"bookcc before restore 202611{day:02d}-120000-{day:06d}.db" for day in range(8, 15)]
        for n in names:
            (d / n).write_bytes(b"x")
        plan = logic.backup_plan({"_data": tmp.name})
        removed = sorted(Path(p).name for p in plan["remove"])
        self.assertEqual(len(removed), 4)
        self.assertTrue(all("202611" + f"{day:02d}" in " ".join(removed) for day in (1, 2, 3, 4)), removed)


class OldReportsAreReadOnlyFromThisPC(unittest.TestCase):
    def test_a_network_path_from_a_restored_record_is_never_opened(self):
        row = {"inputs": "{}", "report_path": "\\\\server\\share\\report.txt", "exit_code": 0, "certified": 1, "result": "PASS"}
        self.assertEqual(logic.check_coverage(row), "unknown")
        self.assertFalse(logic.report_present(row))
        self.assertIn("no longer there", logic.check_summary(row))


if __name__ == "__main__":
    unittest.main()
