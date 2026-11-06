"""0.4.5: the 0.4.3 dashboard and 0.4.4 robustness work on top of the security repairs and the checker coverage fix.
These need no private files, so they run on a clean checkout too."""
import http.client
import os
import stat
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))

from bookcc import cli, db, web                     # noqa: E402


class Dashboard(unittest.TestCase):
    """A real dashboard on a free port, with an empty catalog."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        seed_env = mock.patch.dict(os.environ, {"BCC_SEED": str(Path(self.tmp.name) / "no catalog here.json")})
        seed_env.start()                                   # an empty catalog, whether or not a private one is installed
        self.addCleanup(seed_env.stop)
        self.cfg = db.load_config(Path(self.tmp.name))
        self.con = db.connect(self.cfg)
        self.addCleanup(self.con.close)
        self.srv = web.BoundedHTTPServer(("127.0.0.1", 0), web.Handler)
        web._con, web._cfg = self.con, dict(self.cfg, port=self.srv.server_port)
        from bookcc import api
        api.CFG = web._cfg                                  # as web.serve does: the API describes this install
        web.BOOTSTRAP = "synthetic-launcher-key"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        self.origin = {"Origin": f"http://127.0.0.1:{self.srv.server_port}",
                       "Content-Type": "application/x-www-form-urlencoded"}

    def request(self, method, path="/", body=None, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.srv.server_port, timeout=5)
        try:
            c.request(method, path, body=body, headers=headers or {})
            r = c.getresponse()
            return r.status, dict(r.getheaders()), r.read().decode("utf-8", "replace")
        finally:
            c.close()

    def sign_in(self, key):
        return self.request("POST", "/session", "key=" + key, self.origin)

    # --- the sign-in page under the dashboard's security policy -------------------------------------------------
    def test_the_sign_in_page_works_under_the_security_policy(self):
        status, headers, body = self.request("GET")
        self.assertEqual(status, 401)
        self.assertIn("script-src 'self'", headers["Content-Security-Policy"])   # no script written into a page runs
        self.assertNotRegex(body, r"<script>(?!</script>)", "the sign-in page has no inline script")
        self.assertIn('<script src="/static/login.js" defer></script>', body)
        self.assertIn('id="login"', body)
        self.assertIn("Start Book Command Center", body)                          # how to get back in
        s, h, js = self.request("GET", "/static/login.js")
        self.assertEqual(s, 200)
        self.assertTrue(h["Content-Type"].startswith("text/javascript"))
        self.assertIn("getElementById('login')", js)
        self.assertIn("history.replaceState", js)                                  # the key leaves the address bar
        self.assertIn("hashchange", js)                                            # a tab already on this page

    def test_every_answer_is_not_kept_except_the_static_files(self):
        self.assertEqual(self.request("GET")[1]["Cache-Control"], "no-store")
        self.assertEqual(self.request("GET", "/api")[1]["Cache-Control"], "no-store")
        self.assertEqual(self.request("GET", "/static/app.css")[1]["Cache-Control"], "no-cache")

    def test_the_launcher_link_signs_in_once_and_the_dashboard_then_opens(self):
        status, headers, _ = self.sign_in("synthetic-launcher-key")
        self.assertEqual(status, 303)
        cookie = headers["Set-Cookie"].split(";")[0]
        status, headers, body = self.request("GET", headers={"Cookie": cookie})
        self.assertEqual(status, 200)
        self.assertIn("<h1>Today</h1>", body)                                       # the 0.4.3 dashboard
        self.assertIn("No books yet.", body)                                        # empty catalog explained
        self.assertIn("Content-Security-Policy", headers)
        status, _, body = self.sign_in("synthetic-launcher-key")
        self.assertEqual(status, 403)
        self.assertIn("double-click Start Book Command Center again", body.replace("Double", "double"))

    # --- started again while running ------------------------------------------------------------------------
    def test_a_second_launch_key_signs_this_browser_in_once(self):
        self.sign_in("synthetic-launcher-key")                       # the first browser used the launcher's link
        key = web.issue_login_key(self.cfg)
        path = Path(self.cfg["_data"]) / web.LOGIN_KEY_FILE
        self.assertTrue(path.is_file())
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)              # only this account can read it
        status, headers, _ = self.sign_in(key)
        self.assertEqual(status, 303)
        self.assertEqual(self.request("GET", headers={"Cookie": headers["Set-Cookie"].split(";")[0]})[0], 200)
        self.assertFalse(path.exists(), "used up")
        self.assertEqual(self.sign_in(key)[0], 403)

    def test_an_old_second_launch_key_is_refused(self):
        key = web.issue_login_key(self.cfg)
        path = Path(self.cfg["_data"]) / web.LOGIN_KEY_FILE
        old = time.time() - web.LOGIN_KEY_SECONDS - 5
        os.utime(path, (old, old))
        self.assertEqual(self.sign_in(key)[0], 403)
        self.assertFalse(path.exists())

    def test_wrong_or_odd_keys_are_refused_without_breaking_the_dashboard(self):
        web.issue_login_key(self.cfg)
        for key in ("", "wrong", "%C3%A9t%C3%A9", "x" * 300):
            with self.subTest(key=key[:12]):
                self.assertEqual(self.sign_in(key)[0], 403)
        self.assertEqual(self.sign_in("synthetic-launcher-key")[0], 303)            # still works afterwards

    def test_a_second_start_opens_the_browser_with_a_fresh_key_for_the_running_dashboard(self):
        cfg = dict(self.cfg, port=self.srv.server_port)
        opened = []
        with mock.patch.dict(os.environ, {"BCC_NO_BROWSER": ""}), mock.patch("webbrowser.open", opened.append):
            self.assertEqual(cli._already_running(cfg), 0)
        self.assertEqual(len(opened), 1)
        url, key = opened[0].split("#", 1)
        self.assertEqual(url, f"http://127.0.0.1:{self.srv.server_port}/")
        self.assertEqual(self.sign_in(key)[0], 303)


class CheckerAndSeedSurvived(unittest.TestCase):
    """The checker coverage fix and the clean start are still there after the 0.4.3/0.4.4 merge."""

    def test_limited_coverage_is_never_certified(self):
        from bookcc import logic
        self.assertEqual(logic.interpret_checker(0, "x\nRESULT: PASS (LIMITED COVERAGE)\n"), ("PASS (LIMITED COVERAGE)", "limited"))
        self.assertEqual(logic.interpret_checker(0, "x\nRESULT: PASS\n"), ("PASS", "full"))
        self.assertEqual(logic.interpret_checker(0, "")[1], "none")

    def test_the_folder_check_works_on_python_3_8_and_matches_newer_pythons(self):
        from pathlib import PurePosixPath, PureWindowsPath
        from bookcc.security import is_within
        cases = [(PurePosixPath("/a/b/c"), PurePosixPath("/a/b"), True), (PurePosixPath("/a/bc"), PurePosixPath("/a/b"), False),
                 (PurePosixPath("/a/b"), PurePosixPath("/a/b"), True), (PurePosixPath("/a"), PurePosixPath("/a/b"), False),
                 (PureWindowsPath(r"C:\\Books\\TEM\\x.docx"), PureWindowsPath(r"c:\\books"), True),
                 (PureWindowsPath(r"D:\\Books"), PureWindowsPath(r"C:\\Books"), False)]
        for path, root, want in cases:
            with self.subTest(path=str(path), root=str(root)):
                self.assertIs(is_within(path, root), want)
                if hasattr(path, "is_relative_to"):                                  # Python 3.9 and later
                    self.assertIs(path.is_relative_to(root), want)

    def test_version(self):
        from bookcc import __version__
        self.assertEqual(__version__.split(".")[:2], ["0", "4"])


if __name__ == "__main__":
    unittest.main()
