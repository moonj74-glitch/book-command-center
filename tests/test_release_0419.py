"""0.4.19: the MCP server (Plan v2 Phase 4), a bridge to the running dashboard's local AI interface with no access of
its own. End to end against the real dashboard server on a free port; synthetic only."""
import io
import json
import subprocess
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))

from bookcc import api, mcp_server, web                     # noqa: E402
from tests.test_release_048 import Library                  # noqa: E402


def talk(*msgs):
    out = io.StringIO()
    mcp_server.main(io.StringIO("".join(json.dumps(m) + "\n" for m in msgs) + "not json\n"), out)
    return [json.loads(x) for x in out.getvalue().splitlines()]


class Protocol(unittest.TestCase):
    def test_initialize_list_and_unknowns(self):
        r = talk({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}},
                 {"jsonrpc": "2.0", "method": "notifications/initialized"},
                 {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                 {"jsonrpc": "2.0", "id": 3, "method": "resources/list"})
        self.assertEqual([x.get("id") for x in r], [1, 2, 3, None])                 # the notification gets no reply
        self.assertEqual(r[0]["result"]["protocolVersion"], "2025-03-26")
        self.assertEqual([t["name"] for t in r[1]["result"]["tools"]], ["bcc_get", "bcc_submit_receipt"])
        self.assertEqual((r[2]["error"]["code"], r[3]["error"]["code"]), (-32601, -32700))

    def test_only_api_paths_and_never_original_bytes(self):
        for path in ("/book/EXB", "http://elsewhere/api", "/api/file/3/original"):
            self.assertTrue(mcp_server.call("bcc_get", {"path": path})[1], path)

    def test_when_the_program_is_not_running(self):
        with mock.patch.object(mcp_server, "port", return_value=1):
            text, err = mcp_server.call("bcc_get", {"path": "/api"})
        self.assertTrue(err)
        self.assertIn("isn't running", text)

    def test_its_version_is_the_programs(self):
        from bookcc import __version__
        self.assertEqual(mcp_server.VERSION, __version__)

    def test_it_runs_as_a_script_from_any_folder(self):
        p = subprocess.run([sys.executable, str(APP / "bookcc" / "mcp_server.py")], input='{"jsonrpc":"2.0","id":7,"method":"ping"}\n',
                           capture_output=True, text=True, encoding="utf-8", cwd=str(APP.parent), timeout=60)
        self.assertEqual(json.loads(p.stdout), {"jsonrpc": "2.0", "id": 7, "result": {}})


class EndToEnd(Library):
    def setUp(self):
        super().setUp()
        self.srv = web.BoundedHTTPServer(("127.0.0.1", 0), web.Handler)
        web._con, web._cfg = self.con, dict(self.cfg, port=self.srv.server_port)
        api.CFG = web._cfg
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        self.addCleanup(setattr, web, "_con", None)
        p = mock.patch.object(mcp_server, "port", return_value=self.srv.server_port)
        p.start()
        self.addCleanup(p.stop)

    def test_an_ai_reads_through_it_and_can_change_nothing(self):
        text, err = mcp_server.call("bcc_get", {"path": "/api/books"})
        self.assertFalse(err)
        self.assertIn("EXB", text)
        before = self.con.total_changes
        text, err = mcp_server.call("bcc_submit_receipt", {"receipt": {"assignment": 999, "token": "guess"}})
        self.assertTrue(err)
        self.assertEqual(self.con.total_changes, before)
        self.assertTrue(mcp_server.call("bcc_get", {"path": "/api/book/NOPE"})[1])


if __name__ == "__main__":
    unittest.main()
