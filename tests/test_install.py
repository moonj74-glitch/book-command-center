"""The installer: backs up and proves the backup, replaces only program files, checks the installed copy, and puts
everything back if a check fails. Each test updates a stand-in earlier install with its own data and settings."""
import hashlib
import json
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))

from bookcc import install, logic                    # noqa: E402
from bookcc.db import connect, load_config            # noqa: E402
from bookcc.scan import scan                          # noqa: E402
from bookcc.seed import seed                          # noqa: E402
from tests.fixture import build                       # noqa: E402
from bookcc.security import is_within                 # noqa: E402


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Installer(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.roots = build(self.tmp / "pc")
        self.port = free_port()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def old_install(self, name="Book Command Center", version="0.3.2"):
        """An earlier version in use: its program files, Jason's settings, a database with records and a vault."""
        t = self.tmp / name
        for rel in install.app_files(APP):
            (t / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(APP / rel, t / rel)
        init = t / "bookcc" / "__init__.py"
        init.write_text(init.read_text(encoding="utf-8").replace(f'"{install.version_of(APP)}"', f'"{version}"'), encoding="utf-8")
        (t / "config.json").write_text(json.dumps({"_about": "Jason's own settings", "roots": self.roots, "port": self.port,
                                                   "scan_books": ["MOC"], "handoff_dir": str(self.tmp / "handoffs")}, indent=2),
                                       encoding="utf-8")
        cfg = load_config(t)
        con = connect(cfg)
        seed(con)
        scan(con, cfg)
        f = con.execute("SELECT * FROM files WHERE book='MOC' AND role='chapter' AND ext='.docx' ORDER BY id LIMIT 1").fetchone()
        logic.accept(con, cfg, f["id"], "accepted before the update")
        con.close()
        return t

    def run_installer(self, target, release=APP, *extra):
        p = subprocess.run([sys.executable, "-B", "-m", "bookcc.install", str(target), "--skip-tests", *extra],
                           cwd=str(release), stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8",
                           timeout=600)
        return p.returncode, p.stdout + p.stderr

    def record(self, t):
        con = sqlite3.connect(str(t / "data" / "bookcc.db"))
        try:
            return {"accepted": sorted(r[0] for r in con.execute("SELECT sha256 FROM accepted")),
                    "books": con.execute("SELECT COUNT(*) FROM books").fetchone()[0],
                    "files": con.execute("SELECT COUNT(*) FROM files").fetchone()[0],
                    "vault": sorted(sha(p) for p in (t / "data" / "vault").rglob("*") if p.is_file())}
        finally:
            con.close()

    def test_update_keeps_data_and_settings_and_proves_its_backup(self):
        t = self.old_install()
        # left behind when one version was copied over another: an old test that fails against the new code
        (t / "tests" / "test_from_022.py").write_text("import unittest\nclass Old(unittest.TestCase):\n"
                                                      "    def test_old(self):\n        self.fail('old')\n", encoding="utf-8")
        (t / "bookcc" / "old_module.py").write_text("x = 1\n", encoding="utf-8")
        cfg_before, rec_before = sha(t / "config.json"), self.record(t)
        code, out = self.run_installer(t)
        self.assertEqual(code, 0, out)
        self.assertEqual(install.version_of(t), install.version_of(APP))
        self.assertIn("Took out 2 old program file(s)", out)
        self.assertFalse((t / "tests" / "test_from_022.py").exists() or (t / "bookcc" / "old_module.py").exists())
        self.assertEqual(sha(t / "config.json"), cfg_before)                          # Jason's settings untouched
        rec = self.record(t)
        self.assertEqual((rec["accepted"], rec["books"], rec["files"], rec["vault"]),
                         (rec_before["accepted"], rec_before["books"], rec_before["files"], rec_before["vault"]))
        self.assertIn("/api/books: 200", out)
        z = next((t / "data" / "backups").glob("pre-update 0.3.2 to *.zip"))
        self.assertIn("database integrity ok", install.verify_backup(z))
        log = (t / "data" / "install-log.txt").read_text(encoding="utf-8")
        self.assertIn('"ok": true', log)
        # the backup really restores the earlier state
        copy = self.tmp / "restored"
        (copy / "data").mkdir(parents=True)
        install.restore(z, copy)
        self.assertEqual(install.version_of(copy), "0.3.2")
        self.assertEqual(sha(copy / "config.json"), cfg_before)
        self.assertEqual(self.record(copy)["accepted"], rec_before["accepted"])
        con = sqlite3.connect(copy / 'data' / 'bookcc.db')
        try:
            for path, fingerprint in con.execute('SELECT vault_path,sha256 FROM accepted'):
                self.assertTrue(is_within(Path(path), copy / 'data' / 'vault'))
                self.assertEqual(sha(path), fingerprint)
        finally:
            con.close()
        self.assertTrue((copy / "tests" / "test_from_022.py").is_file())             # the old code is in the backup

    def test_a_manual_restore_puts_back_exactly_the_earlier_program(self):
        t = self.old_install()
        (t / "tests" / "test_repairs_041.py").unlink()                          # the earlier version didn't have it
        (t / "tests" / "Jason's notes.txt").write_text("mine", encoding="utf-8")  # not program code
        code, out = self.run_installer(t)
        self.assertEqual(code, 0, out)
        self.assertTrue((t / "tests" / "test_repairs_041.py").is_file())
        self.assertTrue((t / "tests" / "Jason's notes.txt").is_file())          # an update takes out only old .py files
        (t / "docs").mkdir(exist_ok=True)                                      # a code checkout has no docs folder
        (t / "docs" / "added after the update.md").write_text("mine too", encoding="utf-8")
        z = next((t / "data" / "backups").glob("pre-update 0.3.2 to *.zip"))
        p = subprocess.run([sys.executable, "-B", "-m", "bookcc.install", "--restore", str(z), str(t)], cwd=str(APP),
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", timeout=600)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(install.version_of(t), "0.3.2")
        self.assertFalse((t / "tests" / "test_repairs_041.py").exists())          # nothing of the newer version left
        self.assertTrue((t / "docs" / "added after the update.md").is_file())    # and nothing the update didn't add
        self.assertTrue((t / "tests" / "Jason's notes.txt").is_file())

    def test_refuses_while_bcc_is_running(self):
        t = self.old_install()
        with socket.socket() as s:                                                    # the dashboard holds its port
            s.bind(("127.0.0.1", self.port))
            s.listen()
            code, out = self.run_installer(t)
        self.assertEqual(code, 1)
        self.assertIn("is running", out)
        self.assertEqual(install.version_of(t), "0.3.2")
        self.assertFalse((t / "data" / "backups").exists() and any((t / "data" / "backups").glob("pre-update*")))

    def test_a_failed_check_puts_the_previous_version_back(self):
        t = self.old_install()
        broken = self.tmp / "broken release"
        for rel in install.app_files(APP):
            (broken / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(APP / rel, broken / rel)
        with open(broken / "bookcc" / "web.py", "a", encoding="utf-8") as f:
            f.write("\nraise RuntimeError('a broken release')\n")
        (broken / "bookcc" / "only_in_the_new_release.py").write_text("x = 1\n", encoding="utf-8")
        (t / "bookcc" / "old_module.py").write_text("x = 1\n", encoding="utf-8")       # taken out, then put back
        web_before, rec_before = sha(t / "bookcc" / "web.py"), self.record(t)
        code, out = self.run_installer(t, broken)
        self.assertEqual(code, 1, out)
        self.assertIn("FAILED", out)
        self.assertIn("previous version (0.3.2) is in place", out)
        self.assertEqual(install.version_of(t), "0.3.2")
        self.assertEqual(sha(t / "bookcc" / "web.py"), web_before)
        self.assertFalse((t / "bookcc" / "only_in_the_new_release.py").exists())
        self.assertTrue((t / "bookcc" / "old_module.py").is_file())
        self.assertEqual(self.record(t)["accepted"], rec_before["accepted"])

    def test_no_proven_backup_means_no_change(self):
        t = self.old_install()
        (t / "data" / "backups").write_text("a file where the backups folder should be", encoding="utf-8")
        web_before = sha(t / "bookcc" / "web.py")
        code, out = self.run_installer(t)
        self.assertEqual(code, 1, out)
        self.assertIn("STOPPED: the backup could not be made or proven", out)
        self.assertNotIn("Traceback", out)
        self.assertEqual((install.version_of(t), sha(t / "bookcc" / "web.py")), ("0.3.2", web_before))

    def test_an_install_cut_off_mid_copy_is_updated_not_replaced(self):
        t = self.old_install()
        (t / "bookcc" / "__init__.py").unlink()                                   # no readable version, records there
        rec_before = self.record(t)
        code, out = self.run_installer(t)
        self.assertEqual(code, 0, out)
        self.assertNotIn("No Book Command Center was found", out)
        self.assertEqual(install.version_of(t), install.version_of(APP))
        self.assertEqual(self.record(t)["accepted"], rec_before["accepted"])
        self.assertTrue(any((t / "data" / "backups").glob("pre-update unknown to *.zip")))

    def test_a_first_install_gets_its_settings_from_the_example(self):
        t = self.tmp / "fresh"
        code, out = self.run_installer(t, APP, "--new")
        self.assertEqual(code, 0, out)
        self.assertEqual(sha(t / "config.json"), sha(APP / "config.example.json"))

    def test_a_failed_first_install_takes_its_program_files_out_again(self):
        t, broken = self.tmp / "fresh", self.tmp / "broken release"
        for rel in install.app_files(APP):
            (broken / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(APP / rel, broken / rel)
        with open(broken / "bookcc" / "web.py", "a", encoding="utf-8") as f:
            f.write("\nraise RuntimeError('a broken release')\n")
        code, out = self.run_installer(t, broken, "--new")
        self.assertEqual(code, 1, out)
        left = [p for p in t.rglob("*") if p.is_file() and "data" not in p.relative_to(t).parts]
        self.assertEqual([p.name for p in left], ["config.json"])                # settings made for it stay; no program

    def test_no_install_found_is_not_quietly_made_new(self):
        t = self.tmp / "Documents" / "Book Command Center"                       # e.g. the real one moved to OneDrive
        code, out = self.run_installer(t)                                         # nobody answers "yes"
        self.assertEqual(code, 1, out)
        self.assertIn("No Book Command Center was found", out)
        self.assertFalse(t.exists())


class OlderDatabase(unittest.TestCase):
    """The PC's database was made by 0.3.1. Opening it with this version must bring it to exactly the layout a new
    database has, keep every record, and answer the AI interface."""

    def shape(self, db):
        c = sqlite3.connect(str(db))
        try:
            tables = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")]
            return ({t: sorted((r[1], r[2].upper(), r[5]) for r in c.execute(f"PRAGMA table_info({t})")) for t in tables},
                    sorted(r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='index'")))
        finally:
            c.close()

    def test_a_031_database_is_brought_up_to_this_version(self):
        self.upgrade()

    def test_a_database_from_before_03_is_brought_up_to_this_version(self):
        """GPT found the PC's database without a holds table: made before 0.3 and never opened by 0.3.1's code. Its
        exact layout isn't available, so 0.3.1's layout without the tables 0.3 added stands in for it."""
        self.upgrade(drop=("holds", "next_actions", "handoffs", "folders", "folder_proposals", "access_tests",
                           "import_conflicts"))

    def upgrade(self, drop=()):
        from bookcc import api
        with tempfile.TemporaryDirectory() as tmp:
            old, new = Path(tmp) / "old", Path(tmp) / "new"
            old.mkdir()
            c = sqlite3.connect(str(old / "bookcc.db"))
            c.executescript((APP / "tests" / "old-schemas" / "0.3.1.sql").read_text(encoding="utf-8"))
            for t in drop:
                c.execute(f"DROP TABLE {t}")
            c.executescript("""
                INSERT INTO books (code, title, stage) VALUES ('MOC', 'The Mystery of Consciousness', 'drafting');
                INSERT INTO events (at, who, action, target) VALUES ('2026-10-16 10:00:00', 'Jason', 'accepted', 'MOC C1');
                INSERT INTO accepted (code, unit, sha256, src_name, accepted_at, by) VALUES
                    ('MOC', 'C1', 'ab12', 'MOC C1v3 - Opening.docx', '2026-10-16 10:00:00', 'Jason');
                INSERT INTO rounds (id, code, kind, round_key, reviewers) VALUES (1, 'MOC', 'content', 'MOC-R1', '["Claude"]');
                INSERT INTO reviews (round_id, reviewer, review_key, coverage) VALUES (1, 'Claude', 'r-claude', 'complete');""")
            if "handoffs" not in drop:
                c.execute("INSERT INTO handoffs (packet_id, code, task, created, path, manifest) VALUES "
                          "('MOC-H001', 'MOC', 'review', '2026-10-16 10:00:00', 'C:/gone/MOC-H001', '{}')")
            c.commit()
            c.close()
            con = connect({"_data": old})
            connect({"_data": new}).close()
            self.assertEqual(self.shape(old / "bookcc.db"), self.shape(new / "bookcc.db"))
            for table, n in (("books", 1), ("events", 1), ("accepted", 1), ("rounds", 1), ("reviews", 1),
                             ("handoffs", 0 if "handoffs" in drop else 1), ("holds", 0)):
                self.assertEqual(con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0], n, table)
            for request in ("/api/books", "/api/work", "/api/resume/MOC", "/api/assignments", "/api/changes?since=0&book=MOC"):
                self.assertEqual(api.handle(con, request)[0], 200, request)
            con.close()



def setUpModule():
    """Skipped, with a reason, on a clean checkout: these tests were written against the author's private catalog files."""
    from tests._private import HAVE_PILOT, HAVE_SEED, REASON
    if not (HAVE_SEED and HAVE_PILOT):
        raise unittest.SkipTest(REASON)

if __name__ == "__main__":
    unittest.main()
