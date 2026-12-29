"""0.4.4: things that go wrong on a real PC. Backups keep weeks of history however often BCC starts; starting it twice
opens the running dashboard instead of scanning beside it; every launcher finds Python the same way."""
import datetime as dt
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.parse import quote

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))

from bookcc import logic                                     # noqa: E402
from tests.fixture import build                              # noqa: E402
from tests.test_bookcc import setup_env                      # noqa: E402
from tests.test_release_040 import Env                       # noqa: E402
from tests._private import needs_private, needs_release_files  # noqa: E402


@needs_private
class Backups(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.cfg, self.con = setup_env(self.tmp, build(self.tmp / "pc"))
        self.dir = Path(self.cfg["_data"]) / "backups"
        self.dir.mkdir(parents=True, exist_ok=True)

    def tearDown(self):
        self.con.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def make(self, name):
        (self.dir / name).write_bytes(b"backup")
        return name

    def test_weeks_of_history_survive_many_starts_and_jasons_backups_are_never_removed(self):
        now = dt.datetime.now()
        stamp = lambda d: d.strftime("%Y%m%d-%H%M%S")
        today = [self.make(f"bookcc {stamp(now - dt.timedelta(minutes=5 * i + 1))} before-scan.db") for i in range(60)]
        weekly = [self.make(f"bookcc {stamp(now - dt.timedelta(weeks=w, hours=1))} before-scan.db") for w in range(2, 40)]
        mine = [self.make(f"bookcc {stamp(now - dt.timedelta(days=400 + i))} manual.db") for i in range(5)]
        restores = [self.make(f"bookcc {stamp(now - dt.timedelta(days=i))} before-restore.db") for i in range(8)] + \
                   [self.make(f"bookcc before restore {stamp(now - dt.timedelta(days=20 + i))}.db") for i in range(8)]
        update = self.make("pre-update 0.4.2 to 0.4.3 20261031-120000.zip")
        logic.backup(self.con, self.cfg, "before-scan")                   # one more start
        left = {p.name for p in self.dir.iterdir() if p.is_file()}
        self.assertTrue(set(today[:19]) <= left)                           # the newest automatic ones (and the new one)
        self.assertFalse(set(today[25:]) & left)                           # not 60 from one busy day
        for w, name in enumerate(weekly, start=2):                         # one per week for 26 weeks, then none
            self.assertEqual(name in left, w < 26, (w, name))
        self.assertTrue(set(mine) <= left)                                 # never Jason's own
        self.assertEqual(len(set(restores) & left), 10)                    # the newest 10 restore copies
        self.assertTrue(set(restores[:8] + restores[8:10]) <= left)
        self.assertIn(update, left)

    def test_copies_renamed_backups_and_odd_names_are_left_alone(self):
        now = dt.datetime.now()
        stamp = lambda d: d.strftime("%Y%m%d-%H%M%S")
        for i in range(30):                                                # plenty of newer automatic ones
            self.make(f"bookcc {stamp(now - dt.timedelta(minutes=i + 1))} before-scan.db")
        old = stamp(now - dt.timedelta(days=500))
        kept = [self.make(f"bookcc {old} manual - Copy.db"), self.make(f"bookcc {old} manual (before cutting C4).db"),
                self.make(f"bookcc {old} before-scan - Copy.db"), self.make("bookcc 20261399-120000 before-scan.db"),
                self.make("my own notes.db")]
        logic.backup(self.con, self.cfg, "before-scan")                    # an impossible date doesn't stop a backup
        left = {p.name for p in self.dir.iterdir() if p.is_file()}
        self.assertTrue(set(kept) <= left, set(kept) - left)

    def test_the_plan_changes_nothing(self):
        for i in range(30):
            self.make(f"bookcc 2026010{i % 9 + 1}-1200{i:02d} before-scan.db")
        before = sorted(p.name for p in self.dir.iterdir())
        plan = logic.backup_plan(self.cfg)
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), before)
        self.assertEqual(plan["automatic"], 30)
        self.assertEqual(len(plan["remove"]), 30 - 20 - 0)                 # all older than 26 weeks: only the newest 20 stay


@needs_private
class StartingTwice(unittest.TestCase):
    def run_cli(self, env, *args, port):
        cfgp = env.tmp / "app" / "config.json"
        cfg = json.loads(cfgp.read_text(encoding="utf-8"))
        cfg["port"] = port
        cfgp.write_text(json.dumps(cfg), encoding="utf-8")
        e = dict(os.environ, BCC_APP_DIR=str(env.tmp / "app"), PYTHONIOENCODING="utf-8", BCC_NO_BROWSER="1")
        p = subprocess.run([sys.executable, "-B", "-m", "bookcc", *args], cwd=str(APP), env=e, capture_output=True,
                           text=True, encoding="utf-8", timeout=300)
        return p.returncode, p.stdout + p.stderr

    def test_a_second_start_opens_the_running_dashboard_and_scans_nothing(self):
        env = Env()
        try:
            env.con.commit()
            events = env.con.execute("SELECT COUNT(*) FROM events").fetchone()[0]
            backups = Path(env.cfg["_data"]) / "backups"
            n = len(list(backups.glob("*"))) if backups.is_dir() else 0
            code, out = self.run_cli(env, "start", port=env.port)
            self.assertEqual(code, 0, out)
            self.assertIn("is already running", out)
            self.assertNotIn("Scanning", out)
            self.assertEqual(env.con.execute("SELECT COUNT(*) FROM events").fetchone()[0], events)
            self.assertEqual(len(list(backups.glob("*"))) if backups.is_dir() else 0, n)
        finally:
            env.close()

    def test_another_program_on_the_port_is_named_plainly(self):
        env = Env()
        srv = socket.socket()
        srv.bind(("127.0.0.1", 0))
        srv.listen()
        port = srv.getsockname()[1]

        def answer():                                           # something that isn't BCC, answering every request
            while True:
                try:
                    c, _ = srv.accept()
                    c.settimeout(2)
                    try:
                        c.recv(1024)
                    except OSError:
                        pass
                    c.sendall(b"HTTP/1.0 200 OK\r\nContent-Type: text/plain\r\n\r\nhello")
                    c.close()
                except OSError:
                    return
        threading.Thread(target=answer, daemon=True).start()
        try:
            code, out = self.run_cli(env, "start", port=port)
            self.assertEqual(code, 1, out)
            self.assertIn(f"Another program is using port {port}", out)
            self.assertNotIn("Traceback", out)
        finally:
            srv.close()
            env.close()


@needs_private
class BusyDashboard(unittest.TestCase):
    def test_a_busy_dashboard_is_not_called_another_program(self):
        from bookcc import cli, web
        env = Env()
        try:
            os.environ["BCC_NO_BROWSER"] = "1"
            import io
            import contextlib
            out = io.StringIO()
            with web.LOCK, contextlib.redirect_stdout(out):          # what a scan or check in the dashboard holds
                rc = cli._already_running({"port": env.port})
            self.assertEqual(rc, 1)
            self.assertIn("did not answer in time", out.getvalue())
            self.assertNotIn("Another program is using", out.getvalue())
        finally:
            os.environ.pop("BCC_NO_BROWSER", None)
            env.close()


@needs_private
class RunningLock(unittest.TestCase):
    """The first copy holds data\\running.lock from the moment it starts, before its dashboard answers."""

    def test_a_start_during_the_first_ones_scan_waits_for_it_and_a_scan_is_refused(self):
        from bookcc.db import release_running_lock, running_lock
        env = Env()
        try:
            env.con.commit()
            first = running_lock(env.cfg["_data"])                         # the first copy, still scanning
            self.assertIsNotNone(first)
            free_port = socket.socket()
            free_port.bind(("127.0.0.1", 0))
            port = free_port.getsockname()[1]
            free_port.close()                                              # its dashboard isn't answering yet
            events = env.con.execute("SELECT COUNT(*) FROM events").fetchone()[0]
            code, out = StartingTwice.run_cli(self, env, "start", port=port)
            self.assertEqual(code, 0, out)
            self.assertIn("already starting in another window", out)
            code, out = StartingTwice.run_cli(self, env, "scan", port=port)
            self.assertEqual(code, 1, out)
            self.assertIn("Use Scan folders now in its dashboard", out)
            self.assertEqual(env.con.execute("SELECT COUNT(*) FROM events").fetchone()[0], events)   # nothing scanned
            from bookcc import install
            self.assertIn("is running", install.in_use(env.tmp / "app") or "")                    # the installer waits too
            release_running_lock(first)
            self.assertIsNone(install.in_use(env.tmp / "app"))
        finally:
            env.close()


@needs_release_files
class Launchers(unittest.TestCase):
    BATS = sorted(APP.glob("*.bat"))

    def test_every_launcher_finds_python_the_same_way(self):
        finder = APP / "bookcc" / "find_python.cmd"
        self.assertTrue(finder.is_file())
        self.assertGreaterEqual(len(self.BATS), 8)
        for f in self.BATS + [finder]:
            raw = f.read_bytes()
            self.assertNotIn(b"\n", raw.replace(b"\r\n", b""), f"{f.name}: Windows line endings")
            raw.decode("ascii")                                            # plain ASCII: no code page surprises
        for f in self.BATS:
            text = f.read_text(encoding="ascii")
            self.assertIn('call "%~dp0bookcc\\find_python.cmd"', text, f.name)
            self.assertIn('"%PYEXE%" %PYARGS%', text, f.name)
            self.assertNotIn("where py", text, f.name)
        text = finder.read_text(encoding="ascii")
        self.assertIn("pythoncore-%%V-64", text)                           # the Python install manager's folders first
        for cmd in ("py -3", "python"):                                     # each only if it runs Python 3.8 or later
            self.assertIn(f'{cmd} -c "import sys; sys.exit(sys.version_info < (3, 8))"', text)
        self.assertIn('set "BCC_PYTHON=%BCC_PYTHON:"=%"', text)            # quotes from "Copy as path" removed

    @unittest.skipUnless(os.name == "nt", "runs Windows' own cmd; on Jason's PC this runs")
    def test_the_finder_finds_this_pcs_python(self):
        # as the launchers use it: a batch file calls the finder, then reads %PYEXE% on its next line. (A one-line
        # cmd /c with !PYEXE! does not work: on a command line an unset !PYEXE! stays as written.)
        with tempfile.TemporaryDirectory() as tmp:
            probe = Path(tmp) / "probe.cmd"
            probe.write_bytes(('@echo off\r\ncall "' + str(APP / "bookcc" / "find_python.cmd") + '"\r\n'
                               'echo FOUND=[%PYEXE%] [%PYARGS%]\r\n').encode("ascii"))
            p = subprocess.run(["cmd", "/d", "/c", str(probe)], capture_output=True, text=True, timeout=120)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        m = re.search(r"FOUND=\[(.*?)\] \[(.*?)\]", p.stdout)
        self.assertTrue(m and m.group(1), p.stdout)
        q = subprocess.run(f'"{m.group(1)}" {m.group(2)} -c "import sys, sqlite3; print(sys.version_info >= (3, 8))"',
                           shell=True, capture_output=True, text=True, timeout=120)
        self.assertEqual(q.stdout.strip(), "True", q.stdout + q.stderr)



@needs_release_files
class DocsAndHelp(unittest.TestCase):
    def test_every_guide_names_the_version_that_is_installed(self):
        from bookcc import __version__ as v
        readme = (APP / "README.md").read_text(encoding="utf-8")
        self.assertIn(f"# Book Command Center (version {v})", readme)
        self.assertIn(f"**Book-Command-Center-{v}.zip**", readme)                 # the install steps
        self.assertIn(f"`Book Command Center {v}`", readme)
        self.assertIn(f'"Done. Book Command Center {v} is installed"', readme)
        self.assertIn(f"**New in {v} ", readme)                                    # what's new has notes for it
        self.assertIn(f"# Book Command Center: AI Access Guide (version {v})", (APP / "docs" / "BCC-AI-Access-Guide.md").read_text(encoding="utf-8"))
        # CLAUDE.md is not part of the program: an install never updates it, and an old one can sit in the program
        # folder (an earlier version unzipped from the source package). So it is checked only in the git repository.
        if (APP / ".git").exists():
            self.assertIn(f"**Current code version: {v}**", (APP / "CLAUDE.md").read_text(encoding="utf-8"))

    @needs_private
    def test_help_shows_the_guide_and_today_points_to_whats_new(self):
        from bookcc import __version__ as v
        env = Env()
        try:
            st, body = env.get("/help")
            body = body.decode("utf-8")
            self.assertEqual(st, 200)
            anchor = "new-" + v.replace(".", "-")
            self.assertIn(f"href='#{anchor}'>What&#x27;s new in {v}</a>", body)
            self.assertIn(f"id='{anchor}'", body)
            self.assertIn("<th>To…</th>", body)                                    # the "Using it" table
            self.assertNotRegex(body, r"<script>|javascript:")
            today = env.get("/")[1].decode("utf-8")
            self.assertIn(f"href='/help#{anchor}'", today)
            # a chapter's own name: the first 60 hits for a plain word can all be packs and archives
            name = env.con.execute("SELECT name FROM files WHERE book='MOC' AND role='chapter' AND words>0 ORDER BY name").fetchone()[0]
            st, body = env.get("/search?book=MOC&q=" + quote(name))
            self.assertIn("href='/book/MOC/", body.decode("utf-8"))                # results link to their part
        finally:
            env.close()

    def test_help_text_cannot_inject_markup(self):
        from bookcc import helpdoc
        toc, body = helpdoc.render("## A <script>x</script> heading\n\n| a | b |\n|---|---|\n| <img src=x onerror=alert(1)> | **ok** |\n"
                                   "\n- [link](javascript:alert(1)) and `<b>`\n")
        self.assertNotIn("<script>", body)
        self.assertNotIn("<img", body)
        self.assertNotIn("<a ", body)
        self.assertIn("&lt;script&gt;", body)
        self.assertIn("<b>ok</b>", body)


class HelpLists(unittest.TestCase):
    def test_code_numbered_steps_and_alike_headings(self):
        from bookcc import helpdoc
        _, body = helpdoc.render("Files `*.db` and `*.zip` stay; `**not bold**` too.\n\n1. One\n\n2. Two\n\n3. Three\n\n"
                                 "## Install (first time)\n\n## Install (update)\n")
        self.assertIn("<code>*.db</code> and <code>*.zip</code>", body)
        self.assertIn("<code>**not bold**</code>", body)
        self.assertEqual(body.count("<ol>"), 1)                                   # one list, counting 1, 2, 3
        self.assertEqual(body.count("<li>"), 3)
        self.assertIn("id='install'", body)
        self.assertIn("id='install-2'", body)

    def test_a_paragraph_after_a_sub_list_belongs_to_its_own_item(self):
        from bookcc import helpdoc
        _, body = helpdoc.render("- Top one:\n  - sub a;\n  - sub b.\n\n  After the sub-list.\n- Top two\n")
        self.assertEqual(body, "<ul><li>Top one:<ul><li>sub a;</li><li>sub b.</li></ul><div class='cont'>After the sub-list."
                               "</div></li><li>Top two</li></ul>")


if __name__ == "__main__":
    unittest.main()
