"""0.4.22: every page shows the message it was opened with, a long message doesn't break the page, a page keeps its filter
after a save, and the Publishing Checker builds that are really in use are accepted. Synthetic only. Each test fails on 0.4.21."""
import hashlib
import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from unittest import mock

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))

from bookcc import checker_handoff, logic, web                # noqa: E402
from tests.test_release_048 import Library                    # noqa: E402


class Dashboard(Library):
    def setUp(self):
        super().setUp()
        self.srv = web.BoundedHTTPServer(("127.0.0.1", 0), web.Handler)
        self.port = self.srv.server_port
        web._con, web._cfg = self.con, dict(self.cfg, port=self.port)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        self.addCleanup(setattr, web, "_con", None)
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def ask(self, path, referer=None, **fields):
        """Opens a page, or sends a form and follows it to the page it comes back to: (address, page)."""
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", headers={"Cookie": f"bcc_session={web.SESSION}"})
        if fields:
            req.data = urllib.parse.urlencode(dict(fields, token=web.TOKEN)).encode()
            req.add_header("Referer", f"http://127.0.0.1:{self.port}{referer}")
        with self.opener.open(req, timeout=30) as r:
            return r.url.split(str(self.port), 1)[1], r.read().decode("utf-8")

    def test_every_page_shows_its_message(self):
        for path in ("/", "/flags", "/search", "/log", "/physical", "/compare", "/cleanup", "/help", "/folders", "/decide"):
            body = self.ask(path + "?err=It+was+refused+%3Cb%3E")[1]
            self.assertIn("It was refused &lt;b&gt;", body, path)
            self.assertNotIn("It was refused", self.ask(path)[1], path)

    def test_verify_from_the_history_page_says_what_it_found(self):
        address, body = self.ask("/act", referer="/log?book=EXB", action="verify")
        self.assertTrue(address.startswith("/log?book=EXB&"), address)
        self.assertIn("Verified 0 of", body)

    def test_a_page_keeps_its_filter_but_not_an_old_message_or_a_long_job(self):
        address, _ = self.ask("/act", referer="/physical?code=EXB&msg=old&run=1&check=1", action="physical_export", code="EXB")
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(address).query)
        self.assertEqual((q["code"], sorted(q)), (["EXB"], ["code", "msg"]))
        self.assertTrue(q["msg"][0].startswith("Saved: "))

    def test_a_very_long_message_still_shows_the_page(self):
        found = {"ok": 0, "accepted": 900, "database": "ok", "restored_from_mirror": [],
                 "problems": [f"missing: C:\\Vault\\Caf\u00e9 {n:04d}.docx" for n in range(3000)]}
        with mock.patch.object(logic, "verify", return_value=found):
            _, body = self.ask("/act", referer="/log", action="verify")
        self.assertIn("Caf\u00e9 0001.docx", body)
        self.assertIn("cut short", body)


class Checker(unittest.TestCase):
    def package(self, text):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name).resolve() / "publishing_checker"
        folder.mkdir()
        for name in ("__init__.py", "manifest.py"):
            (folder / name).write_bytes(text)
        return {"publishing_checker_dir": str(folder.parent)}

    def test_the_builds_that_were_checked_are_known_by_name(self):
        self.assertEqual(sorted(checker_handoff.VERIFIED_CHECKERS.values()),
                         ["1.8.0 (Dec 18)", "1.9.0 (Dec 23, commit 5ea160f)", "1.9.1 (Dec 24, commit 6116673)",
                          "1.9.2 (Dec 26, commit cece965)"])

    def test_windows_line_ends_are_the_same_build_and_any_other_change_is_not(self):
        sha = hashlib.sha256(b"x = 1\n").hexdigest()
        names = ("publishing_checker/__init__.py", "publishing_checker/manifest.py")
        build = hashlib.sha256(json.dumps({n: sha for n in names}, sort_keys=True).encode()).hexdigest()
        with mock.patch.object(checker_handoff, "VERIFIED_CHECKERS", {build: "made up"}):
            for text in (b"x = 1\n", b"x = 1\r\n"):
                self.assertEqual(checker_handoff.pinned_package(self.package(text))[1], build)
            with self.assertRaisesRegex(ValueError, "not the pinned"):
                checker_handoff.pinned_package(self.package(b"x = 2\n"))


if __name__ == "__main__":
    unittest.main()
