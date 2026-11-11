"""The installer, end to end, on a made-up book only (the example catalog's EXB), so it runs on a clean checkout and on
Windows in the GitHub test run: Windows locks open files, and an update that cannot replace or roll back a file there
would fail only on Jason's PC. An earlier install with a real record is updated (with and without the installer's own
test run), a broken release is rolled back with nothing lost, and the update's backup restores the earlier version."""
import hashlib
import json
import os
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

from bookcc import install                           # noqa: E402
from tests.fixture import make_docx                  # noqa: E402

CHAPTERS = {"EXB C1v1 - Opening.docx": "Chapter 1: Opening", "EXB C2v1 - Middle.docx": "Chapter 2: Middle",
            "EXB C3v1 - Ending.docx": "Chapter 3: Ending"}


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@unittest.skipIf(os.environ.get("BCC_INSTALLER_TEST_RUN"), "tests of the installer itself are not run by the installer's own test run")
class SyntheticInstall(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        book = self.tmp / "pc" / "iCloudDrive" / "Example Book One"
        book.mkdir(parents=True)
        for name, heading in CHAPTERS.items():
            make_docx(book / name, [heading, f"The text of {heading.lower()}, with real words in it."])
        self.roots = {"icloud": str(self.tmp / "pc" / "iCloudDrive"), "moonbook": str(self.tmp / "pc" / "Moon Book"),
                      "downloads": str(self.tmp / "pc" / "Downloads")}
        for r in self.roots.values():
            Path(r).mkdir(parents=True, exist_ok=True)
        self.port = free_port()

    def earlier_install(self, version="0.4.4"):
        """An earlier version in use: program files, a catalog of its own, settings, and a record with an accepted
        chapter in the vault."""
        t = self.tmp / "Documents" / "Book Command Center"
        shutil.copytree(self.release(), t)
        shutil.copy2(APP / "seed" / "books.example.json", t / "seed" / "books.json")      # the installed copy's catalog
        init = t / "bookcc" / "__init__.py"
        init.write_text(init.read_text(encoding="utf-8").replace(f'"{install.version_of(APP)}"', f'"{version}"'), encoding="utf-8")
        (t / "config.json").write_text(json.dumps({"_about": "Jason's own settings", "roots": self.roots, "port": self.port,
                                                   "scan_books": ["EXB"], "handoff_dir": str(self.tmp / "handoffs")}, indent=2),
                                       encoding="utf-8")
        code = ("import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1])\n"
                "from bookcc import logic; from bookcc.db import connect, load_config; from bookcc.scan import scan; from bookcc.seed import seed\n"
                "cfg = load_config(Path(sys.argv[1])); con = connect(cfg); seed(con); scan(con, cfg)\n"
                "f = con.execute(\"SELECT * FROM files WHERE book='EXB' AND ext='.docx' ORDER BY name LIMIT 1\").fetchone()\n"
                "logic.accept(con, cfg, f['id'], 'accepted before the update'); con.close()\n")
        p = subprocess.run([sys.executable, "-B", "-c", code, str(t)], capture_output=True, text=True, timeout=300)  # its own process,
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)                                                    # like the PC: nothing stays open here
        return t

    def release(self):
        """This program as a release, without the private catalog or file listings a full program folder may hold: a
        release with a catalog installs it (that is how new books arrive), and this test is about the made-up book only."""
        r = self.tmp / "release"
        if not r.exists():
            for rel in install.app_files(APP):
                if rel.as_posix() in ("seed/books.json", "seed/listings.json") or rel.as_posix().startswith("tests/pilot-listings/"):
                    continue
                (r / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(APP / rel, r / rel)
        return r

    def run_installer(self, target, release=APP, *extra):
        p = subprocess.run([sys.executable, "-B", "-m", "bookcc.install", str(target), *extra], cwd=str(release),
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=1500)
        return p.returncode, p.stdout + p.stderr

    def record(self, t):
        con = sqlite3.connect(str(t / "data" / "bookcc.db"))
        try:
            return {"accepted": sorted((r[0], r[1]) for r in con.execute("SELECT sha256, vault_path FROM accepted")),
                    "books": con.execute("SELECT COUNT(*) FROM books").fetchone()[0],
                    "files": con.execute("SELECT COUNT(*) FROM files").fetchone()[0]}
        finally:
            con.close()

    def vault_ok(self, t):
        rec = self.record(t)
        return bool(rec["accepted"]) and all(Path(p).is_file() and sha(p) == s for s, p in rec["accepted"])

    def test_an_update_keeps_the_record_settings_and_catalog_and_its_backup_restores_the_earlier_version(self):
        t = self.earlier_install()
        before, settings, catalog = self.record(t), sha(t / "config.json"), sha(t / "seed" / "books.json")
        self.assertEqual(before["books"], 2)
        code, out = self.run_installer(t, self.release())                  # with the installer's own test run, as on the PC
        self.assertEqual(code, 0, out)
        self.assertIn(f"Done. Book Command Center {install.version_of(APP)} is installed", out)
        self.assertEqual(install.version_of(t), install.version_of(APP))
        self.assertEqual(self.record(t), before)
        self.assertTrue(self.vault_ok(t))
        self.assertEqual(sha(t / "config.json"), settings)
        self.assertEqual(sha(t / "seed" / "books.json"), catalog)            # an update never takes the catalog away
        z = next((t / "data" / "backups").glob("pre-update 0.4.4 to *.zip"))
        p = subprocess.run([sys.executable, "-B", "-m", "bookcc.install", "--restore", str(z), str(t)], cwd=str(self.release()),
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(install.version_of(t), "0.4.4")
        self.assertEqual(self.record(t)["accepted"], before["accepted"])
        self.assertTrue(self.vault_ok(t))

    def test_a_broken_release_is_rolled_back_with_nothing_lost(self):
        t = self.earlier_install()
        before = self.record(t)
        program = {rel: sha(t / rel) for rel in install.app_files(t)}
        broken = self.tmp / "broken release"
        shutil.copytree(self.release(), broken)
        web = broken / "bookcc" / "web.py"
        web.write_text(web.read_text(encoding="utf-8") + "\nraise RuntimeError('a broken release')\n", encoding="utf-8")
        code, out = self.run_installer(t, broken, "--skip-tests")
        self.assertNotEqual(code, 0, out)
        if "Restored. The previous version (0.4.4) is in place." not in out:
            print("\n--- installer output ---\n" + out + "\n--- end ---", flush=True)
            import os
            from bookcc.db import load_config
            data = load_config(t)["_data"]
            print("--- paths ---\ntarget as given:", t, "\ntarget resolved:", t.resolve(),
                  "\ndata (load_config):", data, "\ndata realpath:", os.path.realpath(data), flush=True)
            for s, p in self.record(t)["accepted"]:
                print("stored vault_path:", p, "\n  realpath:", os.path.realpath(p), flush=True)
            print("--- end paths ---", flush=True)
        self.assertIn("Restored. The previous version (0.4.4) is in place.", out)
        self.assertEqual(install.version_of(t), "0.4.4", out)
        self.assertEqual({rel: sha(t / rel) for rel in install.app_files(t)}, program, out)   # every program file as it was
        self.assertEqual(self.record(t), before)
        self.assertTrue(self.vault_ok(t))

    def test_an_update_refuses_while_the_program_is_running(self):
        t = self.earlier_install()
        program = {rel: sha(t / rel) for rel in install.app_files(t)}
        sys.path.insert(0, str(APP))
        from bookcc.db import load_config, release_running_lock, running_lock
        held = running_lock(load_config(t)["_data"])                      # as a running Book Command Center holds it
        try:
            code, out = self.run_installer(t, self.release(), "--skip-tests")
        finally:
            release_running_lock(held)
            held.close()
        self.assertNotEqual(code, 0, out)
        self.assertIn("running", out.lower())
        self.assertEqual({rel: sha(t / rel) for rel in install.app_files(t)}, program)


class VaultPathSpelling(unittest.TestCase):
    """(0.4.7) Windows can spell one folder two ways: C:\\Users\\RUNNER~1\\... (its short 8.3 name) and its long name. A
    record made in one spelling was judged "outside the vault" when the installer named the folder the other way, so a
    failed update on Windows stopped its own rollback ("Restore the complete vault to relocate this database"). Here the
    short name is simulated: os.path.realpath maps it to the real folder, as Windows does."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.data = self.tmp / "longname" / "data"
        (self.data / "vault" / "TEST").mkdir(parents=True)
        (self.data / "vault" / "TEST" / "c1.txt").write_bytes(b"accepted chapter")
        self.short = self.tmp / "SHORT~1" / "data"                     # the same folder, in its other spelling
        self.con = sqlite3.connect(":memory:")
        self.addCleanup(self.con.close)
        self.con.execute("CREATE TABLE accepted(vault_path TEXT, sha256 TEXT)")

    def relocate(self, stored, parts=("app", "database")):
        self.con.execute("DELETE FROM accepted")
        self.con.execute("INSERT INTO accepted VALUES(?, 'x')", (str(stored),))
        real = os.path.realpath
        def windows_realpath(p, *a, **k):                                  # what Windows' GetFinalPathName does
            return real(str(p).replace(str(self.tmp / "SHORT~1"), str(self.tmp / "longname")), *a, **k)
        from unittest import mock
        with mock.patch("os.path.realpath", windows_realpath):
            install._relocate_vault_records(self.con, {"_data": str(self.data)}, {"members": {}}, None, parts)
        return self.con.execute("SELECT vault_path FROM accepted").fetchone()[0]

    def test_the_same_vault_in_its_other_spelling_is_accepted_and_left_as_recorded(self):
        stored = self.short / "vault" / "TEST" / "c1.txt"
        self.assertEqual(self.relocate(stored), str(stored))

    def test_a_path_really_outside_the_vault_is_still_refused(self):
        for stored in (self.tmp / "longname" / "elsewhere" / "c1.txt", self.tmp / "SHORT~1" / "c1.txt",
                       self.data / "vault" / ".." / ".." / "c1.txt"):
            with self.subTest(stored=str(stored)):
                with self.assertRaises(ValueError):
                    self.relocate(stored)


if __name__ == "__main__":
    unittest.main()
