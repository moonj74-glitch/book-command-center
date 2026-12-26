"""Token-saving answers for AIs (0.4): what changed since a known revision, and (below) one compact answer per book
and task for resuming work. Read-only: nothing here changes the record."""
from __future__ import annotations

import json

from . import __version__, access, handoff
from .db import meta_get, now, revision

MAX_EVENTS = 500
MAX_FILES = 1000


def _book_events(con, since, until, code):
    q, args = "SELECT * FROM events WHERE id>? AND id<=?", [since, until]
    if code:
        # the book itself, its parts ("CODE C3"), and its review records: issues (CODE-0001), rounds ("round N") and
        # import conflicts ("finding CODE-0001 · field"). Compared exactly, never with LIKE (_ and % are wildcards there).
        q += (" AND (target=? OR substr(target, 1, ?)=?"
              " OR target IN (SELECT issue_id FROM issues WHERE code=?)"
              " OR target IN (SELECT 'round ' || id FROM rounds WHERE code=?)"
              " OR target IN (SELECT kind || ' ' || target || ' · ' || field FROM import_conflicts WHERE code=?))")
        args += [code, len(code) + 1, code + " ", code, code, code]
    return con.execute(q + " ORDER BY id LIMIT ?", args + [MAX_EVENTS + 1]).fetchall()


def changes(con, since, code=None, until=None, after=0, limit=MAX_FILES) -> dict:
    """Everything recorded after revision `since` (up to `until`, which pins the answer while it is read in pages):
    Jason's and the program's recorded actions, and every file whose content changed, appeared, came back, went or
    was dropped from the register. Long lists come in pages, continued after the last file listed (not by position,
    so a file that changes again while the pages are read can't push another out of the list); a file that changed
    again is in the next answer, since=until. Nothing is left out without saying so."""
    since = max(0, int(since or 0))
    rev = revision(con)
    if since > rev:
        raise ValueError(f"Revision {since} is newer than this record (revision {rev}): it may have been restored from a "
                         f"backup. Start again from /api/resume/CODE, or ask for changes since 0.")
    until = min(rev, int(until)) if until not in (None, "") else rev
    after, limit = max(0, int(after or 0)), max(1, min(MAX_FILES, int(limit or MAX_FILES)))
    code = code.upper() if code else None
    ev = _book_events(con, since, until, code)
    fq, fargs = "FROM files WHERE changed_rev>? AND changed_rev<=?", [since, until]
    if code:
        fq += " AND (book=? OR folder_book=?)"
        fargs += [code, code]
    total = con.execute("SELECT COUNT(*) " + fq, fargs).fetchone()[0]
    rows = con.execute("SELECT id, book, unit, role, name, version_label, sha256, change_kind, changed_rev, present " + fq
                       + " AND id>? ORDER BY id LIMIT ?", fargs + [after, limit + 1]).fetchall()
    more, rows = len(rows) > limit, rows[:limit]
    out = {"since": since, "until": until, "revision": rev, "book": code, "generated_at": now(),
           "events": [{"rev": e["id"], "at": e["at"], "who": e["who"], "action": e["action"], "target": e["target"],
                       **({"after": e["after"]} if e["after"] else {}), **({"note": e["note"][:300]} if e["note"] else {})}
                      for e in ev[:MAX_EVENTS]],
           "events_complete": len(ev) <= MAX_EVENTS,
           "files": [{"ref": f"F{r['id']}", "book": r["book"], "unit": r["unit"], "role": r["role"], "name": r["name"],
                      "version": r["version_label"], "sha256": r["sha256"], "change": r["change_kind"], "rev": r["changed_rev"]}
                     for r in rows],
           "files_total": total, "files_after": after}
    out["files_complete"] = not more
    if more:
        nxt = f"/api/changes?since={since}&until={until}&after={rows[-1]['id']}&limit={limit}"
        out["next"] = nxt + (f"&book={code}" if code else "")
    if not out["events_complete"]:
        out["events_note"] = (f"More than {MAX_EVENTS} recorded actions in this range; ask again with a smaller range "
                              f"(until=) or for one book (book=).")
    if code:
        out["affected"] = affected(con, code)
    return out


def affected(con, code) -> dict:
    """Results that no longer match the record: packets and work receipts whose inputs changed."""
    pk = []
    for h in handoff.handoffs(con, code):
        ck = handoff.check(con, h)
        if not ck["current"] and h["state"] == "current":
            pk.append({"packet_id": h["packet_id"], "why": ck["why"]})
    from . import assign
    return {"packets_now_out_of_date": pk, "work": assign.affected(con, code)}


# ---------------------------------------------------------------- one compact answer for resuming a task
def _edited_since_scan(con, inputs) -> list:
    """Inputs whose file on disk differs (size or date) from the last scan: looked up without reading or downloading."""
    import os
    from .scan import long_path
    out = []
    for e in inputs:
        if not (e.get("ref") or "").startswith("F"):
            continue
        f = con.execute("SELECT path, size, mtime FROM files WHERE id=?", (int(e["ref"][1:]),)).fetchone()
        if not f:
            continue
        try:
            st = os.stat(long_path(f["path"].split("::", 1)[0]))
        except OSError:
            continue
        if "::" not in f["path"] and (st.st_size != f["size"] or abs(st.st_mtime - (f["mtime"] or 0)) >= 1):
            out.append(e["ref"])
    return out


def resume(con, code, task="review", ai=None, assignment=None, cfg=None) -> dict:
    """Everything an AI needs to pick up a task on one book, and nothing it doesn't: the book's identity, the exact
    inputs (references and fingerprints, not their text), the rules and Jason's recorded authorization, holds and
    unresolved decisions, work done and awaiting validation, and the next eligible action. Read-only."""
    from . import assign, clearance
    b = con.execute("SELECT * FROM books WHERE code=?", ((code or "").upper(),)).fetchone()
    if not b:
        raise LookupError(f"No book with code {code}")
    code = b["code"]
    a = None
    if assignment not in (None, ""):
        a = con.execute("SELECT * FROM assignments WHERE id=? AND code=?", (int(assignment), code)).fetchone()
        if not a:
            raise LookupError(f"No assignment A{assignment} for {code}")
        task = a["task"]
    elif ai:
        a = con.execute("SELECT * FROM assignments WHERE code=? AND task=? AND lower(ai)=lower(?) AND state='open' "
                        "ORDER BY id DESC", (code, task, ai.strip())).fetchone()
    if task not in access.TASKS:
        raise ValueError(f"Unknown task '{task}'. Use one of: {', '.join(access.TASKS)}")
    rev = revision(con)
    inputs = json.loads(a["inputs"]) if a else assign.task_inputs(con, code, task)
    compact = []
    for e in inputs:
        c = {k: e[k] for k in ("ref", "need", "unit", "name", "version", "sha256", "access") if e.get(k) is not None}
        if e.get("required"):
            c["required"] = True
        if e.get("accepted"):
            c["accepted"] = True
        if e.get("in_manuscript"):
            c["in_manuscript"] = e["in_manuscript"]
        if e.get("ref"):
            c["read"] = f"/api/read/{e['ref']}"
            sha, st = assign.current_fingerprint(con, e["ref"])
            if st != "current" or sha != e.get("sha256"):
                c["now"] = "changed since assigned" if st == "current" else st
        else:
            c["unavailable"] = e.get("unavailable") or access.ACCESS_TEXT.get(e.get("access"), e.get("access"))
        compact.append(c)
    na = access.next_action(con, code)
    holds = [{"unit": h["unit"] or "whole book", "text": h["text"], "set_at": h["set_at"]} for h in access.holds(con, code)]
    sm = clearance.summary(con, code)
    decisions = [i["issue_id"] for i in con.execute(
        "SELECT issue_id FROM issues WHERE code=? AND category='decision' AND status NOT IN ('resolved-verified','rejected-with-reason')", (code,))]
    unresolved = {"decisions_for_jason": decisions, "import_conflicts": len(sm["conflicts"]), "review_gaps": sm["review_gaps"],
                  "open_issues": sm["open"], "open_issues_by_category": {k: v for k, v in sm["by_category"].items() if v},
                  "folder_suggestions": len(access.open_proposals(con, code)),
                  "files_needing_identification": con.execute(
                      "SELECT COUNT(*) FROM files WHERE present=1 AND role='needs-decision' AND (book=? OR folder_book=?)",
                      (code, code)).fetchone()[0]}
    done, waiting, failed = [], [], []
    for r in con.execute("SELECT * FROM receipts WHERE code=? ORDER BY id", (code,)).fetchall():
        ar = con.execute("SELECT task, scope, ai, state FROM assignments WHERE id=?", (r["assignment_id"],)).fetchone()
        item = {"receipt": r["id"], "assignment": r["assignment_id"], "ai": ar["ai"], "task": ar["task"],
                "scope": json.loads(ar["scope"]) if ar["scope"] else "whole book", "state": r["state"], "jason": r["jason_state"]}
        if r["state"] == "validated":
            st = assign.status(con, r)
            item["now"] = st["state"]
            if st["other_parts_changed"]:
                item["other_parts_changed"] = st["other_parts_changed"][:8]
            (done if r["jason_state"] == "accepted" else waiting if r["jason_state"] == "pending" else []).append(item)
        elif r["state"] == "failed" and ar["state"] == "open" and not con.execute(
                "SELECT 1 FROM receipts WHERE assignment_id=? AND id>?", (r["assignment_id"], r["id"])).fetchone():
            failed.append(item)
    tm_state = "blocked" if any(e.get("required") and not e.get("ref") for e in inputs) or \
        any(e.get("required") and e.get("access") not in ("readable", "online-only") for e in inputs) else "ready"
    out = {"bcc": f"Book Command Center {__version__}", "revision": rev, "generated_at": now(),
           "last_scan": meta_get(con, "last_scan"),
           "book": {"code": code, "title": b["title"], "stage": b["stage"], "conversation": b["conversation"],
                    "stage_confirmed": (b["stage_source"] or "").startswith("confirmed")},
           "task": task, "task_label": access.TASKS[task],
           "authorization": {"next_action": ({"text": na["text"], "assigned_to": na["assigned_to"], "set_by": na["set_by"],
                                              "set_at": na["set_at"]} if na else None),
                             "assignment": ({"id": a["id"], "ai": a["ai"], "state": a["state"], "scope": json.loads(a["scope"]) if a["scope"] else "whole book",
                                             "created_by": a["created_by"], "prompt_sha256": a["prompt_sha"],
                                             "card": f"/api/assignment/{a['id']}"} if a else None)},
           "rules": {"version": assign.RULES_VERSION, "workflow": (cfg or {}).get("workflow_rules") or (a["workflow_rules"] if a else None)
                     or "not recorded in BCC", "list": assign.RULES},
           "holds": holds, "inputs": compact, "inputs_state": tm_state,
           "unresolved": unresolved,
           "work": {"accepted_by_jason": done, "validated_waiting_for_jason": waiting, "failed_validation": failed},
           "freshness": {"inputs_edited_since_scan": _edited_since_scan(con, inputs),
                         "changes": f"/api/changes?since={rev}&book={code}"},
           "sources": {"book": f"/api/book/{code}", "work": f"/api/work?book={code}", "read": "/api/read/REF?start=0&max_chars=20000"}}
    out["next_eligible_action"] = _next(out, a, na, ai, waiting, failed)
    return out


def recent(con, code, limit=8) -> list:
    """The last things done on a book by Jason or an AI (the program's own scan bookkeeping left out)."""
    return con.execute("SELECT * FROM events WHERE (target=? OR substr(target, 1, ?)=?) AND who<>'program' "
                       "ORDER BY id DESC LIMIT ?", (code, len(code) + 1, code + " ", limit)).fetchall()


def screen(con, cfg, code) -> dict:
    """Jason's Resume screen for one book (Pitch and Plan v2 §5.4): where it stands, what was done last, the next
    authorized action, what waits on an AI and what waits on him, the conversation and folders, and every restriction."""
    from . import logic, sources
    r = resume(con, code, "review", cfg=cfg)
    code = r["book"]["code"]
    b = con.execute("SELECT * FROM books WHERE code=?", (code,)).fetchone()
    units = logic.book_units(con, code)
    on_ai = [dict(a) for a in con.execute("SELECT id, ai, task, scope, created FROM assignments WHERE code=? AND state='open' "
                                         "ORDER BY id", (code,))]
    u = r["unresolved"]
    on_jason = [(n, text, link) for n, text, link in (
        (len(r["work"]["validated_waiting_for_jason"]), "AI results checked and waiting for you to accept", f"/work?book={code}#waiting"),
        (len(u["decisions_for_jason"]), "review decisions for you", f"/book/{code}/issues"),
        (u["import_conflicts"], "import conflicts to settle", f"/book/{code}/issues"),
        (len(sources.pending(con, code)), "source changes waiting for you", f"/book/{code}#sources"),
        (u["folder_suggestions"], "folder suggestions", f"/book/{code}#authority"),
        (u["files_needing_identification"], "files to identify", "/decide"),
        (len(r["work"]["failed_validation"]), "AI receipts that failed BCC's check (the AI must fix them)", f"/work?book={code}")) if n]
    if not r["authorization"]["next_action"]:
        on_jason.insert(0, (1, "no next action is authorized, so AIs will ask you first", f"/book/{code}#authority"))
    return {"book": b, "resume": r, "units": units, "accepted": [x for x in units if x["accepted"]],
            "recent": recent(con, code), "on_ai": on_ai, "on_jason": on_jason,
            "folders": access.folders(con, code), "folder_state": access.folder_state(con, code),
            "packets": handoff.handoffs(con, code)[:3]}


def _next(out, a, na, ai, waiting, failed) -> dict:
    """The next thing the reader may do, derived only from what Jason recorded. Nothing here grants authority."""
    stale = [w for w in out["work"]["accepted_by_jason"] + waiting if w.get("now") == "stale"]
    if a and ai and (a["ai"] or "").casefold() != ai.strip().casefold():
        return {"action": "ask_jason", "why": f"Assignment A{a['id']} is for {a['ai']}, not {ai.strip()}."}
    if a and a["state"] == "open":
        if out["inputs_state"] == "blocked":
            return {"action": "ask_jason", "why": "Assignment A%d can't be done: a required input is unavailable." % a["id"]}
        changed = [c for c in out["inputs"] if c.get("now")]
        if changed:
            # validation refuses every receipt for it now (assign.validate, step 1): doing or resubmitting can't succeed
            return {"action": "ask_jason", "assignment": a["id"],
                    "why": "an input changed after the assignment; Jason decides whether to reassign: "
                    + ", ".join(f"{c['ref']} {c.get('name') or ''} ({c['now']})".replace("  ", " ") for c in changed[:8])}
        mine = [f for f in failed if f["assignment"] == a["id"]]
        if mine:
            return {"action": "fix_and_resubmit_receipt", "assignment": a["id"], "receipt": mine[-1]["receipt"],
                    "why": "the last receipt failed validation; see /api/receipt/%d" % mine[-1]["receipt"]}
        return {"action": "do_assignment", "assignment": a["id"], "authorized_by": a["created_by"],
                "then": "submit a work receipt (see the assignment card)", "check": "holds above"}
    if a and a["state"] == "done":
        return {"action": "wait_for_jason", "why": f"A{a['id']} is done and validated; Jason decides whether to accept the result."}
    if stale:
        return {"action": "ask_jason", "why": "results are stale because their inputs changed: "
                + ", ".join(f"R{w['receipt']}" for w in stale)}
    if not na:
        return {"action": "ask_jason", "why": access.NO_ACTION}
    if na["assigned_to"] and ai and na["assigned_to"].strip().casefold() != ai.strip().casefold():
        return {"action": "ask_jason", "why": f"The authorized next action is assigned to {na['assigned_to']}, not {ai}."}
    return {"action": "authorized_next_action", "text": na["text"], "assigned_to": na["assigned_to"],
            "authorized_by": na["set_by"], "check": "holds above"}
