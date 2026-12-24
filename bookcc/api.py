"""The read-only AI interface (0.3): JSON answers for AIs working on this PC (http://127.0.0.1:8765/api/...).

Read-only by design. Nothing here records findings, changes a manuscript, accepts a version or alters a
hold. A file can be read only by its ID from the program's own record, so no path outside the
registered book folders can be requested.
"""
from __future__ import annotations

import hashlib
import json
import os
import urllib.parse

from . import __version__, access, assign, clearance, handoff, logic, papers, reading, repair, research, resume, sources, zotero
from .db import install_id, meta_get
from .scan import read_text

ENDPOINTS = {
    "/api": "this index",
    "/api/books": "every registered book: code, title, aliases, stage, folders, access",
    "/api/repair/ID": "a surgical repair order: base file and fingerprint, the paragraphs that may change, the protected ones, Jason's acceptance checks, the rules, and the base paragraphs numbered",
    "/api/papers?q=PHRASE": "Jason's own papers containing the phrase (name, path, a snippet), and matching items in his Zotero library (title, authors, year, DOI); read-only",
    "/api/sources/CODE": "the book's source register: each source's details, the claims it supports, and its status (in use, excluded with the parts it is excluded for, or disproven) with Jason's reason; plus sources disproven in other books",
    "/api/research/CODE": "research dossiers: structure check (sections present, missing, empty) and Jason's readiness decision; no text",
    "/api/book/CODE": "one book: outline, parts (accepted vs newest), folders, holds, next authorized action, decisions, open work, packets",
    "/api/book/CODE/access?task=review|finishing|research|drafting": "what that task needs, each item with its real access status",
    "/api/book/CODE/accepted/UNIT": "the ACCEPTED version of a part (M = full manuscript): its record and text, from BCC's vault",
    "/api/book/CODE/accepted/UNIT/original": "the accepted file itself, exactly as accepted (fingerprint-checked)",
    "/api/search?q=WORDS[&book=CODE]": "find chapters, research and reviews by their text",
    "/api/file/ID": "a file's record, access status and extracted text",
    "/api/file/ID/original": "the original file's bytes (DOCX, PDF...), only if it is readable on this PC now",
    "/api/work[?book=CODE]": "open findings, review gaps, import conflicts, next actions, holds and open assignments",
    "/api/resume/CODE?task=review|finishing|research|drafting[&ai=NAME][&assignment=ID]":
        "one compact answer for picking up a task: exact inputs and fingerprints, authorization, holds, open decisions, "
        "work done, and the next eligible action (start here: it saves reading the rest)",
    "/api/read/REF?start=0&max_chars=20000[&end=N]": "a source's text in pages (REF: F<id> file, A<id> accepted version); "
        "each page gives its fingerprint and where the next one starts",
    "/api/changes?since=REVISION[&book=CODE]": "what was recorded and which files changed after a revision, and which results it affects",
    "/api/assignments[?book=CODE]": "assignments and the state of their receipts",
    "/api/assignment/ID": "an assignment card: the exact prompt, inputs, rules, and how to send the work receipt",
    "/api/receipt/ID": "a work receipt: received, validated (BCC's check) and Jason's decision, kept separate",
    "/api/receipt/ID/output[?start=0&max_chars=20000]": "retained result text in bounded pages, for reuse without repeating the work",
    "POST /api/receipts": "the one thing an AI may send: a work receipt for its own assignment, with the assignment's token",
}
RULES = assign.RULES


def _book(con, code):
    b = con.execute("SELECT * FROM books WHERE code=?", (code.upper(),)).fetchone()
    if not b:
        raise LookupError(f"No book with code {code}")
    return b


def _ts(t):
    return logic.fmt_time(t) if t else None


def index(con):
    return {"program": f"Book Command Center {__version__}", "endpoints": ENDPOINTS, "rules": RULES,
            "rules_version": assign.RULES_VERSION, "revision": resume.revision(con),
            "last_scan": meta_get(con, "last_scan"), "last_folder_check": (access.last_folder_check(con) or {}).get("at"),
            "install": _install_of(con)}


def books(con):
    out = []
    for b in con.execute("SELECT * FROM books ORDER BY COALESCE(catalog_no, 999), title"):
        ba = access.book_access(con, b["code"])
        na = access.next_action(con, b["code"])
        out.append({"code": b["code"], "title": b["title"], "subtitle": b["subtitle"],
                    "aliases": json.loads(b["aliases"] or "[]"), "stage": b["stage"],
                    "stage_confirmed": (b["stage_source"] or "").startswith("confirmed"),
                    "folders": ba["folders"], "files": ba["files"], "access": ba["review_task"],
                    "next_authorized_action": na["text"] if na else None})
    return {"count": len(out), "books": out}


def book(con, code):
    b = _book(con, code)
    code = b["code"]
    units = []
    for u in logic.book_units(con, code):
        a, n = u["accepted"], u["newest"]
        units.append({"unit": u["unit"], "label": u["label"], "title": u["title"], "status": u["status"],
                      "accepted": {"name": a["src_name"], "sha256": a["sha256"], "accepted_at": a["accepted_at"], "by": a["by"],
                                   "decision_source": a["decision_source"], "scope": a["scope"],
                                   "file_id": next((f["id"] for f in u["files"] if f["sha256"] == a["sha256"]), None),
                                   "read": f"/api/book/{code}/accepted/{u['unit']}"} if a else None,
                      "newest_found": {"file_id": n["id"], "name": n["name"], "modified": _ts(n["mtime"]),
                                       "sha256": n["sha256"], "access": access.file_access(n)} if n else None})
    na = access.next_action(con, code)
    decisions = access.decisions(con, code, 40)
    return {"code": code, "title": b["title"], "subtitle": b["subtitle"], "aliases": json.loads(b["aliases"] or "[]"),
            "stage": b["stage"], "stage_source": b["stage_source"], "stage_date": b["stage_date"],
            "folders": [{"root": f["root_kind"], "path": f["rel"], "state": f["state"], "checked_at": f["checked_at"],
                         "origin": f["origin"]} for f in access.folders(con, code)],
            "folder_status": access.folder_state(con, code),
            "outline": logic.expected_parts(con, code), "parts": units,
            "holds": [{"unit": h["unit"], "text": h["text"], "set_by": h["set_by"], "set_at": h["set_at"]} for h in access.holds(con, code)],
            "next_authorized_action": ({"text": na["text"], "assigned_to": na["assigned_to"], "set_by": na["set_by"],
                                        "set_at": na["set_at"]} if na else {"text": access.NO_ACTION}),
            "decisions": [{"at": d["at"], "who": d["who"], "action": d["action"], "target": d["target"], "after": d["after"],
                           "note": d["note"]} for d in decisions],
            "open_work": work(con, code)["books"][0],
            "packets": [{"packet_id": h["packet_id"], "task": h["task"], "created": h["created"],
                         **dict(zip(("current", "outdated_because"), handoff.check(con, h).values()))} for h in handoff.handoffs(con, code)]}


def book_access(con, code, task="review"):
    b = _book(con, code)
    return access.task_materials(con, b["code"], task or "review")


def search(con, q, code=None):
    rows = logic.search(con, q or "", limit=80, book=code)
    out = []
    for r in rows:
        out.append({"file_id": r["id"], "book": r["book"], "unit": r["unit"], "role": r["role"], "name": r["name"],
                    "modified": _ts(r["mtime"]), "access": access.file_access(r),
                    "snippet": (r["snip"] or "").replace("[[", "«").replace("]]", "»")})
    return {"query": q, "results": out}


def file(con, file_id):
    f = con.execute("SELECT * FROM files WHERE id=?", (int(file_id),)).fetchone()
    if not f:
        raise LookupError("No file with that ID")
    t = con.execute("SELECT body FROM file_text WHERE path=?", (f["path"],)).fetchone()
    acc = con.execute("SELECT 1 FROM accepted WHERE code=? AND unit=? AND sha256=? AND superseded_at IS NULL",
                      (f["book"], f["unit"], f["sha256"])).fetchone() if f["unit"] else None
    return {"file_id": f["id"], "book": f["book"], "unit": f["unit"], "role": f["role"], "name": f["name"],
            "folder": f["rel"], "where": f["root_kind"], "version": f["version_label"], "modified": _ts(f["mtime"]),
            "sha256": f["sha256"], "is_accepted_version": bool(acc), "access": access.file_access(f),
            "access_text": access.ACCESS_TEXT[access.file_access(f)], "words": f["words"],
            "text": t[0] if t else None,
            "text_note": ("Text extracted at the last scan. The original file is authoritative: notes, tables and images "
                          "may be missing here. Fetch /original for the file itself.") if t else
                         "No text is on record for this file (not a document, not read, or online-only)."}


def original(con, file_id):
    """(bytes, filename) for a file seen in a registered folder at the last scan and readable now.
    Online-only files are not downloaded, and a file edited since the last scan is not handed out under
    its old fingerprint."""
    f = con.execute("SELECT * FROM files WHERE id=?", (int(file_id),)).fetchone()
    if not f:
        raise LookupError("No file with that ID")
    if not f["present"]:
        raise PermissionError(f"{f['name']}: not found in a registered folder at the last scan")
    from .security import registered_path, connection_config
    registered_path(con, connection_config(con), f)
    state = access.file_access_now(f)
    if state != "readable":
        raise PermissionError(f"{f['name']}: {access.ACCESS_TEXT.get(state, state)}")
    data = handoff._read_bytes(f, con=con)
    if (f["fp_method"] or "").startswith("sha256") and hashlib.sha256(data).hexdigest() != f["sha256"]:
        raise PermissionError(f"{f['name']} has changed since the last scan; ask Jason to scan again so its new "
                              "fingerprint is on record")
    return data, f["name"]


def _accepted_row(con, code, unit):
    b = _book(con, code)
    a = con.execute("SELECT * FROM accepted WHERE code=? AND unit=? AND superseded_at IS NULL",
                    (b["code"], unit.upper())).fetchone()
    if not a:
        raise LookupError(f"{b['code']} {unit.upper()}: no version has been accepted")
    return a


def accepted(con, code, unit):
    a = _accepted_row(con, code, unit)
    from .security import accepted_bytes
    from .scan import text_from_bytes
    try:
        data = accepted_bytes(con, a)
        ok = True
    except FileNotFoundError:
        data, ok = b'', False
    paras = text_from_bytes(data, os.path.splitext(a["src_name"])[1].lower()) if ok else None
    return {"book": a["code"], "unit": a["unit"], "label": logic.unit_label(a["unit"]), "name": a["src_name"],
            "sha256": a["sha256"], "accepted_at": a["accepted_at"], "by": a["by"], "decision_source": a["decision_source"],
            "scope": a["scope"], "access": "readable" if ok else "missing",
            "text": "\n".join(paras) if paras else None,
            "text_note": "Text of the exact accepted file (BCC's vault copy). Notes, tables and images may be missing "
                         "from extracted text; fetch /original for the file itself."}


def accepted_original(con, code, unit):
    a = _accepted_row(con, code, unit)
    from .security import accepted_bytes
    try:
        data = accepted_bytes(con, a)
    except OSError:
        raise PermissionError(f"The vault copy of {a['src_name']} is missing: run Verify Record")
    if hashlib.sha256(data).hexdigest() != a["sha256"]:
        raise PermissionError(f"The vault copy of {a['src_name']} doesn't match its accepted fingerprint: run Verify Record")
    return data, a["src_name"]


def work(con, code=None):
    """Open work per book. Without a book, every book with anything open: issues, review rounds, an authorized
    next action, a hold or an open assignment (a book with only a hold or a next action is still listed)."""
    if code:
        codes = [code.upper()]
    else:
        codes = sorted({r[0] for r in con.execute(
            "SELECT code FROM issues UNION SELECT code FROM rounds "
            "UNION SELECT code FROM next_actions WHERE cleared_at IS NULL "
            "UNION SELECT code FROM holds WHERE cleared_at IS NULL "
            "UNION SELECT code FROM assignments WHERE state='open'")})
    out = []
    for c in codes:
        sm = clearance.summary(con, c)
        issues = con.execute("SELECT * FROM issues WHERE code=? AND status NOT IN ('resolved-verified','rejected-with-reason') ORDER BY id",
                             (c,)).fetchall()
        na = access.next_action(con, c)
        out.append({"code": c, "verdict": clearance.STATE_TEXT[sm["state"]], "review_gaps": sm["review_gaps"],
                    "still_open": [x for x in sm["blockers"] if x not in sm["review_gaps"]],
                    "import_conflicts": len(sm["conflicts"]),
                    "next_authorized_action": ({"text": na["text"], "assigned_to": na["assigned_to"], "set_by": na["set_by"],
                                                "set_at": na["set_at"]} if na else None),
                    "holds": [{"unit": h["unit"] or "whole book", "text": h["text"], "set_at": h["set_at"]} for h in access.holds(con, c)],
                    "open_assignments": [{"id": a["id"], "ai": a["ai"], "task": a["task"], "scope": json.loads(a["scope"] or "null") or "whole book"}
                                         for a in con.execute("SELECT * FROM assignments WHERE code=? AND state='open' ORDER BY id", (c,))],
                    "issues": [{"id": i["issue_id"], "unit": i["unit"], "category": i["category"], "status": i["status"],
                                "severity": i["severity"], "finding": i["finding"], "recheck": bool(i["needs_recheck"])} for i in issues]})
    return {"books": out}


CFG = None          # the settings, when known (the dashboard and the command line set this)


def _install_of(con):
    """Which install is answering: a fingerprint of the folder of the database this connection serves (not a setting,
    so it can't describe another install). None for a database in memory."""
    try:
        path = next((r[2] for r in con.execute("PRAGMA database_list") if r[1] == "main"), "")
    except Exception:                                            # noqa: BLE001
        path = ""
    return install_id(os.path.dirname(path)) if path else None


def handle(con, request):
    """One request as text ("/api/search?q=words&book=WS"): split into its path and query exactly as the dashboard
    does, so the command line and HTTP give the same answers."""
    u = urllib.parse.urlparse(request or "/api")
    return route(con, u.path, urllib.parse.parse_qs(u.query))


def route(con, path, query):
    """Returns (status, payload) where payload is a dict (JSON) or (bytes, filename)."""
    parts = [p for p in path.strip("/").split("/") if p][1:]
    q = lambda k: (query.get(k) or [None])[0]
    try:
        if not parts:
            return 200, index(con)
        if parts == ["books"]:
            return 200, books(con)
        if parts[0] == "book" and len(parts) == 2:
            return 200, book(con, parts[1])
        if parts[0] == "book" and len(parts) == 3 and parts[2] == "access":
            return 200, book_access(con, parts[1], q("task"))
        if parts[0] == "book" and len(parts) == 4 and parts[2] == "accepted":
            return 200, accepted(con, parts[1], parts[3])
        if parts[0] == "book" and len(parts) == 5 and parts[2] == "accepted" and parts[4] == "original":
            return 200, accepted_original(con, parts[1], parts[3])
        if parts[0] == "repair" and len(parts) == 2:
            return 200, repair.card(con, int(parts[1].upper().lstrip("RP")))
        if parts == ["papers"]:
            try:
                z = zotero.search(CFG or {}, q("q"))
            except ValueError as ex:
                z = str(ex)
            return 200, {"papers": [{"name": r["name"], "title": r["title"], "path": r["path"], "words": r["words"],
                                     "snippet": r["snip"]} for r in papers.search(con, q("q"))], "zotero": z}
        if parts[0] == "sources" and len(parts) == 2:
            return 200, sources.api(con, _book(con, parts[1])["code"])
        if parts[0] == "research" and len(parts) == 2:
            return 200, research.api(con, _book(con, parts[1])["code"])
        if parts == ["search"]:
            return 200, search(con, q("q"), q("book"))
        if parts[0] == "file" and len(parts) == 2:
            return 200, file(con, parts[1])
        if parts[0] == "file" and len(parts) == 3 and parts[2] == "original":
            return 200, original(con, parts[1])
        if parts == ["work"]:
            return 200, work(con, q("book"))
        if parts[0] == "resume" and len(parts) == 2:
            return 200, resume.resume(con, parts[1], q("task") or "review", ai=q("ai"), assignment=q("assignment"), cfg=CFG)
        if parts[0] == "read" and len(parts) == 2:
            return 200, reading.read(con, parts[1], q("start") or 0, q("max_chars") or reading.DEFAULT_CHARS, q("end"), q("text"))
        if parts == ["changes"]:
            if q("since") in (None, ""):
                raise ValueError("Say since which revision: /api/changes?since=N (the revision is in every resume answer)")
            return 200, resume.changes(con, q("since"), q("book"), q("until"), q("after") or 0, q("limit") or resume.MAX_FILES)
        if parts == ["assignments"]:
            return 200, {"assignments": assign.assignments(con, q("book"))}
        if parts[0] == "assignment" and len(parts) == 2:
            return 200, dict(assign.card(con, int(parts[1]), with_token=False), receipts=[
                assign.receipt_view(con, r[0]) for r in con.execute("SELECT id FROM receipts WHERE assignment_id=? ORDER BY id", (int(parts[1]),))])
        if parts[0] == "receipt" and len(parts) == 2:
            return 200, assign.receipt_view(con, int(parts[1]))
        if parts[0] == "receipt" and len(parts) == 3 and parts[2] == "output":
            return 200, assign.output_page(con, int(parts[1]), q("start") or 0, q("max_chars") or reading.DEFAULT_CHARS)
    except LookupError as ex:
        return 404, {"error": str(ex)}
    except reading.TextChanged as ex:
        return 409, {"error": str(ex)}
    except PermissionError as ex:
        return 409, {"error": str(ex), **({"hint": "Online-only files can be made available with 'Always keep on this device'."}
                                           if "online-only" in str(ex) else {})}
    except ValueError as ex:
        return 400, {"error": str(ex)}
    return 404, {"error": "Unknown request", "endpoints": ENDPOINTS}
