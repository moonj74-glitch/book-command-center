"""Direct AI connection (0.4.19, Plan v2 Phase 4): a local MCP server for the Claude Desktop app, Claude Code and Codex.

It is a thin bridge to the running Book Command Center at 127.0.0.1 and has no access of its own: an AI connected
through it can do exactly what the local AI interface (/api) allows and nothing more. That is: read the catalog, the
books, search and the record; and send a work receipt for its own assignment (with the assignment's token). Accepting,
approving, unlocking, moving, renaming, deleting, uploading and publishing stay Jason's, in the dashboard.

Run by the AI app (not by hand):  py -3 "<install folder>\\bookcc\\mcp_server.py"
Standard library only and no imports from the program, so it runs from any folder. Speaks MCP over stdio
(newline-delimited JSON-RPC 2.0)."""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

VERSION = "0.4.22"
PROTOCOL = "2025-06-18"
APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

TOOLS = [
    {"name": "bcc_get",
     "description": ("Read from Jason Moon's Book Command Center (read-only). path is an /api path, for example "
                     "/api (the index of every endpoint, with the rules), /api/books, /api/resume/CODE?task=review&ai=NAME "
                     "(start here to pick up work on a book), /api/book/CODE, /api/search?q=WORDS, /api/read/REF, "
                     "/api/sources/CODE, /api/papers?q=PHRASE, /api/assignment/ID. Nothing here changes the record."),
     "inputSchema": {"type": "object", "properties": {"path": {"type": "string", "description": "An /api path with its query"}},
                     "required": ["path"]}},
    {"name": "bcc_submit_receipt",
     "description": ("Send a work receipt for your own assignment: the one thing an AI may send. The assignment card "
                     "(/api/assignment/ID) says what it must hold, including the assignment's token. BCC records and "
                     "checks it; only Jason accepts the result."),
     "inputSchema": {"type": "object", "properties": {"receipt": {"type": "object", "description": "The receipt, as the card describes"}},
                     "required": ["receipt"]}},
]


def port() -> int:
    try:
        with open(os.path.join(APP, "config.json"), encoding="utf-8-sig") as fh:
            return int(json.load(fh).get("port") or 8765)
    except (OSError, ValueError, TypeError, AttributeError):
        return 8765


def _http(method, path, body=None):
    # An AI writes searches as words ("/api/search?q=the river froze"): spaces and accents have to be coded for the web.
    path = urllib.parse.quote(path.strip(), safe="/?&=%:,;+@!$'()*~[]")
    req = urllib.request.Request(f"http://127.0.0.1:{port()}{path}", method=method,
                                 data=None if body is None else json.dumps(body).encode("utf-8"),
                                 headers={"Content-Type": "application/json"} if body is not None else {})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as ex:
        with ex:
            return ex.code, ex.read().decode("utf-8", "replace")
    except (urllib.error.URLError, OSError):
        return None, ("The Book Command Center isn't running on this PC, so it can't be read. Ask Jason to start it "
                      "(the Book Command Center shortcut), then try again.")


def call(name, args) -> tuple:
    """(text, is_error) for one tool call."""
    if name == "bcc_get":
        path = str((args or {}).get("path") or "")
        if not (path == "/api" or path.startswith("/api/") or path.startswith("/api?")):
            return "path must be an /api path, for example /api/books.", True
        if "/original" in path.split("?", 1)[0]:
            return ("Original files are bytes, not text; read the text with /api/read/REF or /api/book/CODE/accepted/UNIT. "
                    "For the file itself, ask Jason for a handoff packet."), True
        status, text = _http("GET", path)
    elif name == "bcc_submit_receipt":
        rec = (args or {}).get("receipt")
        if not isinstance(rec, dict):
            return "receipt must be an object, as the assignment card describes.", True
        status, text = _http("POST", "/api/receipts", rec)
    else:
        return f"No tool named {name}.", True
    return text, status is None or status >= 400


def handle(msg):
    """The reply to one JSON-RPC message, or None for a notification."""
    mid, method, params = msg.get("id"), msg.get("method"), msg.get("params") or {}
    if mid is None:
        return None
    if method == "initialize":
        result = {"protocolVersion": params.get("protocolVersion") or PROTOCOL, "capabilities": {"tools": {}},
                  "serverInfo": {"name": "book-command-center", "version": VERSION},
                  "instructions": "Start with bcc_get /api/resume/CODE for the book you are working on. Holds and Jason's "
                                  "decisions there are binding; only Jason accepts, approves or publishes."}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "tools/call":
        text, err = call(params.get("name"), params.get("arguments"))
        result = {"content": [{"type": "text", "text": text}], "isError": err}
    else:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"Unknown method {method}"}}
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def main(inp=sys.stdin, out=sys.stdout):
    for line in inp:
        if not line.strip():
            continue
        try:
            msg = json.loads(line)
            reply = handle(msg) if isinstance(msg, dict) else {"jsonrpc": "2.0", "id": None,
                                                              "error": {"code": -32600, "message": "Invalid request"}}
        except ValueError:
            reply = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
        except Exception as ex:      # one odd request must not end the connection for the rest of the AI's session
            reply = {"jsonrpc": "2.0", "id": msg.get("id"),
                     "error": {"code": -32603, "message": f"That request couldn't be handled ({ex.__class__.__name__})."}}
        if reply is not None:
            out.write(json.dumps(reply) + "\n")
            out.flush()


if __name__ == "__main__":
    sys.stdin.reconfigure(encoding="utf-8")      # Windows would otherwise read the AI's text in its own code page
    sys.stdout.reconfigure(encoding="utf-8")
    main()
