"""Catalog-wide access (0.3): the folder register, the folder check, what each file's access really is,
whether a book has what a given task needs, and the holds and next actions only Jason sets.

Knowing where a file lives is not the same as being able to read it. Everything here reports what
was actually found, and never calls a book accessible just because it is listed.
"""
from __future__ import annotations

import difflib
import json
import os
import re

from .db import log, now, revision
from .scan import ROOT_KEYS, folder_path, is_cloud_only, long_path

# ---------------------------------------------------------------- file access
ACCESS_TEXT = {
    "readable": "readable",
    "online-only": "online-only (in iCloud/Dropbox, not downloaded to this PC)",
    "missing": "missing (not found at the last scan)",
    "access denied": "access denied",
    "unreadable": "could not be read",
    "unverified": "unverified (listed, never read)",
    "not on record": "not found in any scanned folder",
}


def file_access(f) -> str:
    """Access as of the last scan. 'readable' means the program read it and recorded its fingerprint."""
    if f is None:
        return "not on record"
    if not f["present"]:
        return "missing"
    fp = f["fp_method"] or ""
    if fp.startswith("cloud") or ("cloud_now" in f.keys() and f["cloud_now"]):
        return "online-only"          # never read, or read earlier and since evicted to the cloud
    if fp == "access denied":
        return "access denied"
    if fp == "unreadable":
        return "unreadable"
    if f["sha256"]:
        return "readable"
    return "unverified"


def file_access_now(f) -> str:
    """Check the file on disk at this moment, without downloading it. Used before handing out an original."""
    base = long_path(f["path"].split("::", 1)[0])
    try:
        st = os.stat(base)
    except PermissionError:
        return "access denied"
    except OSError:
        return "missing"
    if is_cloud_only(st):
        return "online-only"
    try:
        with open(base, "rb") as fh:
            fh.read(1)
    except PermissionError:
        return "access denied"
    except OSError:
        return "unreadable"
    return "readable"


# ---------------------------------------------------------------- the folder register
def folders(con, code=None, active_only=True):
    q, args = "SELECT * FROM folders WHERE 1=1", []
    if code:
        q += " AND code=?"
        args.append(code)
    if active_only:
        q += " AND active=1"
    return con.execute(q + " ORDER BY code, root_kind, id", args).fetchall()


def add_folder(con, code, root_kind, rel, note, who="Jason", origin="Jason", cfg=None):
    if root_kind not in ROOT_KEYS:
        raise ValueError("Root must be icloud or dropbox")
    from .security import relative_path
    rel = str(relative_path(rel.strip())).replace("/", "\\")
    if not rel:
        raise ValueError("Give the folder's path inside iCloud Drive or Dropbox Moon Book")
    if not con.execute("SELECT 1 FROM books WHERE code=?", (code,)).fetchone():
        raise ValueError("No such book")
    old = con.execute("SELECT * FROM folders WHERE code=? AND root_kind=? AND rel=?", (code, root_kind, rel)).fetchone()
    if old:
        con.execute("UPDATE folders SET active=1, origin=?, note=? WHERE id=?", (origin, note, old["id"]))
    else:
        con.execute("INSERT INTO folders(code,root_kind,rel,origin,added_at,note) VALUES(?,?,?,?,?,?)",
                    (code, root_kind, rel, origin, now(), note))
    if cfg:                                       # say at once whether it exists
        ok = os.path.isdir(folder_path(cfg, root_kind, rel))
        con.execute("UPDATE folders SET state=?, checked_at=? WHERE code=? AND root_kind=? AND rel=?",
                    ("found" if ok else "not found", now(), code, root_kind, rel))
    log(con, who, "registered folder", code, after=f"{root_kind}: {rel}", note=note)
    con.commit()


def retire_folder(con, folder_id, note, who="Jason", cfg=None):
    """Removes a folder from the register (the folder itself is never touched). Its files stop counting as
    the book's at once, and a seed update can't bring a folder Jason removed back."""
    r = con.execute("SELECT * FROM folders WHERE id=?", (folder_id,)).fetchone()
    if not r:
        raise ValueError("No such folder")
    con.execute("UPDATE folders SET active=0, origin='removed by Jason', note=? WHERE id=?", (note, folder_id))
    dropped = []
    if cfg:
        base = folder_path(cfg, r["root_kind"], r["rel"])
        dropped = [x[0] for x in con.execute("SELECT id FROM files WHERE present=1 AND folder_book=? AND (path=? OR substr(path, 1, ?)=?)",
                                              (r["code"], base, len(base) + 1, base + os.sep))]
        con.execute("UPDATE files SET present=0 WHERE folder_book=? AND (path=? OR substr(path, 1, ?)=?)",
                    (r["code"], base, len(base) + 1, base + os.sep))
    log(con, who, "removed folder from the register", r["code"], before=f"{r['root_kind']}: {r['rel']}",
        note=(note or "") + " (the folder itself is not touched)")
    rev = revision(con)
    for fid in dropped:                            # a change for "changes since revision N"
        con.execute("UPDATE files SET changed_rev=?, change_kind='dropped' WHERE id=?", (rev, fid))
    con.commit()


# ---------------------------------------------------------------- the folder check
def _norm(s: str) -> str:
    s = (s or "").lower().replace("&", " and ")
    s = re.sub(r"[_\-–—.,:;!?'’\"()]+", " ", s)
    s = re.sub(r"\b(the|a|an)\b", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _names_for(b, regs):
    names = {b["title"], *(json.loads(b["aliases"] or "[]"))}
    for r in regs:
        names.add(r["rel"].split("\\")[-1])
    return {n for n in (_norm(x) for x in names) if len(n) >= 4}


def _match(names: set, folder_name: str, normalized=False):
    fn = folder_name if normalized else _norm(folder_name)
    if not fn:
        return None
    if fn in names:
        return "strong", "same name"
    for n in names:
        if len(n) >= 8 and len(fn) >= 8 and (n in fn or fn in n) and min(len(n), len(fn)) / max(len(n), len(fn)) >= 0.6:
            return "possible", f"name contains '{n}'" if n in fn else f"part of '{n}'"
        if len(n) >= 15 and n in fn:          # a long, specific name inside a longer folder name ("... - Book 1 - ...")
            return "possible", f"name contains '{n}'"
    best = 0.0
    for n in names:
        if min(len(n), len(fn)) / max(len(n), len(fn)) < 0.8:      # can't reach 0.86: skip the slow comparison
            continue
        sm = difflib.SequenceMatcher(None, n, fn)
        if sm.real_quick_ratio() < 0.86 or sm.quick_ratio() < 0.86:
            continue
        best = max(best, sm.ratio())
    if best >= 0.86:
        return "possible", f"spelled almost the same ({best:.0%})"
    return None


def _list_dirs(root, depth):
    """Folder names under a root, to a limited depth. Listing does not download online-only files."""
    out = []
    if not root or not os.path.isdir(root):
        return out
    stack = [("", 0)]
    while stack and len(out) < 20000:
        rel, d = stack.pop()
        try:
            with os.scandir(os.path.join(root, *rel.split("\\")) if rel else root) as it:
                for ent in it:
                    try:
                        if not ent.is_dir(follow_symlinks=False) or ent.name.startswith((".", "~", "$")):
                            continue
                    except OSError:
                        continue
                    sub = ent.name if not rel else rel + "\\" + ent.name
                    out.append(sub)
                    if d + 1 < depth:
                        stack.append((sub, d + 1))
        except OSError:
            continue
    return out


def folder_check(con, cfg, who="program") -> dict:
    """Read-only. Marks each registered folder found / not found, and proposes folders that look like they
    belong to a book (including books with no folder yet). Proposals wait for Jason; nothing is registered
    by the check itself."""
    depth = int(cfg.get("folder_check_depth", 3))
    listing = {"icloud": _list_dirs(cfg["roots"].get("icloud"), 1),
               "dropbox": _list_dirs(cfg["roots"].get("moonbook"), depth)}
    registered = {(r["root_kind"], r["rel"].lower()) for r in folders(con)}
    # our own handoff folder is never a book folder
    own = []
    mb, hd = cfg["roots"].get("moonbook"), cfg.get("_handoffs")
    if mb and hd and os.path.normcase(os.path.abspath(hd)).startswith(os.path.normcase(os.path.abspath(mb)) + os.sep):
        own.append(os.path.relpath(hd, mb).replace("/", "\\").lower())
    # candidates: folders not registered and not inside a registered folder (worked out once, not per book)
    candidates = {}
    for kind, dirs in listing.items():
        inside = tuple(rr + "\\" for k, rr in registered if k == kind) + (tuple(o + "\\" for o in own) if kind == "dropbox" else ())
        for rel in dirs:
            low = rel.lower()
            if (kind, low) in registered or (kind == "dropbox" and low in own) or low.startswith(inside):
                continue
            candidates.setdefault(_norm(rel.split("\\")[-1]), []).append((kind, rel))
    rejected = {(r["code"], r["root_kind"], r["rel"].lower()) for r in
                con.execute("SELECT * FROM folder_proposals WHERE status='not this book'")}
    # a folder Jason removed from a book's register is not suggested to that book again
    rejected |= {(r["code"], r["root_kind"], r["rel"].lower()) for r in
                 con.execute("SELECT * FROM folders WHERE active=0 AND origin='removed by Jason'")}
    out = {"found": 0, "not_found": [], "proposals": 0, "unmatched_icloud": [],
           "roots": {k: bool(cfg["roots"].get(ROOT_KEYS[k])) and os.path.isdir(cfg["roots"][ROOT_KEYS[k]]) for k in ROOT_KEYS}}
    matched_any = set()
    for b in con.execute("SELECT * FROM books ORDER BY code").fetchall():
        regs = folders(con, b["code"])
        for r in regs:
            ok = os.path.isdir(folder_path(cfg, r["root_kind"], r["rel"]))
            con.execute("UPDATE folders SET state=?, checked_at=? WHERE id=?", ("found" if ok else "not found", now(), r["id"]))
            if ok:
                out["found"] += 1
                matched_any.add((r["root_kind"], r["rel"].lower()))
            else:
                out["not_found"].append(f"{b['code']}: {r['root_kind']} {r['rel']}")
        names = _names_for(b, regs)
        for norm_name, rels in candidates.items():
            m = _match(names, norm_name, normalized=True)
            if not m:
                continue
            for kind, rel in rels:
                key = (kind, rel.lower())
                matched_any.add(key)
                if (b["code"], kind, rel.lower()) in rejected:
                    continue
                strength, why = m
                exists = con.execute("SELECT id FROM folder_proposals WHERE code=? AND root_kind=? AND rel=?",
                                     (b["code"], kind, rel)).fetchone()
                if exists:
                    continue
                reason = why + (" · this book has no folder found yet" if not any(
                    os.path.isdir(folder_path(cfg, r["root_kind"], r["rel"])) for r in regs) else "")
                con.execute("INSERT INTO folder_proposals(code,root_kind,rel,reason,strength,found_at) VALUES(?,?,?,?,?,?)",
                            (b["code"], kind, rel, reason, strength, now()))
                out["proposals"] += 1
    out["unmatched_icloud"] = [d for d in listing["icloud"] if ("icloud", d.lower()) not in matched_any]
    con.execute("INSERT INTO meta(key,value) VALUES('last_folder_check',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (json.dumps({"at": now(), "unmatched_icloud": out["unmatched_icloud"], "roots": out["roots"]}),))
    log(con, who, "folder check (read-only)", "folder register",
        note=f"{out['found']} registered folders found, {len(out['not_found'])} not found, {out['proposals']} new proposal(s)")
    con.commit()
    return out


def last_folder_check(con):
    r = con.execute("SELECT value FROM meta WHERE key='last_folder_check'").fetchone()
    return json.loads(r[0]) if r else None


def open_proposals(con, code=None):
    q, args = "SELECT * FROM folder_proposals WHERE status='open'", []
    if code:
        q += " AND code=?"
        args.append(code)
    return con.execute(q + " ORDER BY code, strength DESC, rel", args).fetchall()


def decide_proposal(con, pid, accept: bool, note=None, who="Jason", cfg=None):
    p = con.execute("SELECT * FROM folder_proposals WHERE id=?", (pid,)).fetchone()
    if not p or p["status"] != "open":
        raise ValueError("No open proposal with that number")
    if accept:
        add_folder(con, p["code"], p["root_kind"], p["rel"], note or "confirmed from the folder check", who=who, cfg=cfg)
        if cfg is None:                          # with the settings, add_folder has just looked on the disk
            con.execute("UPDATE folders SET state='found', checked_at=? WHERE code=? AND root_kind=? AND rel=?",
                        (now(), p["code"], p["root_kind"], p["rel"]))
    con.execute("UPDATE folder_proposals SET status=?, decided_at=?, note=? WHERE id=?",
                ("added" if accept else "not this book", now(), note, pid))
    log(con, who, "folder proposal " + ("added" if accept else "rejected"), p["code"], after=f"{p['root_kind']}: {p['rel']}", note=note)
    con.commit()


def folder_state(con, code) -> dict:
    regs = folders(con, code)
    if not regs:
        return {"state": "no folder registered", "ok": False,
                "text": "No folder is registered for this book. Run the folder check, or add its folder on the book page."}
    found = [r for r in regs if r["state"] == "found"]
    missing = [r for r in regs if r["state"] == "not found"]
    unchecked = [r for r in regs if r["state"] == "unchecked"]
    if found and not missing and not unchecked:
        return {"state": "verified", "ok": True, "text": f"{len(found)} registered folder(s) found on this PC"}
    if missing and not found:
        return {"state": "registered folder not found", "ok": False,
                "text": "Registered folder(s) not found on this PC: " + "; ".join(r["rel"] for r in missing)}
    parts = []
    if found:
        parts.append(f"{len(found)} found")
    if missing:
        parts.append(f"{len(missing)} not found ({'; '.join(r['rel'] for r in missing)})")
    if unchecked:
        parts.append(f"{len(unchecked)} not checked yet")
    return {"state": "partly verified" if found else "unchecked", "ok": bool(found), "text": ", ".join(parts)}


# ---------------------------------------------------------------- holds and next actions (Jason's)
def holds(con, code):
    return con.execute("SELECT * FROM holds WHERE code=? AND cleared_at IS NULL ORDER BY id", (code,)).fetchall()


def set_hold(con, code, unit, text, who="Jason"):
    from .logic import parse_parts, part_code
    if not (text or "").strip():
        raise ValueError("Say what is on hold")
    unit = part_code(unit)
    if unit and unit != "M":
        parts = parse_parts(unit)
        if len(parts) != 1:
            raise ValueError("A hold is on one part (C14, INT, CON...), M for the full manuscript, or blank for the whole book")
        unit = parts[0]
    con.execute("INSERT INTO holds(code,unit,text,set_by,set_at) VALUES(?,?,?,?,?)", (code, unit or None, text, who, now()))
    log(con, who, "set hold", f"{code} {unit}".strip(), after=text)
    con.commit()


def clear_hold(con, hold_id, note, who="Jason"):
    h = con.execute("SELECT * FROM holds WHERE id=?", (hold_id,)).fetchone()
    con.execute("UPDATE holds SET cleared_at=?, cleared_note=? WHERE id=?", (now(), note, hold_id))
    log(con, who, "cleared hold", h["code"], before=h["text"], note=note)
    con.commit()


def set_conversation(con, code, text, who="Jason"):
    """The book's working conversation (a link or a name), shown on the Resume screen. Empty clears it."""
    b = con.execute("SELECT conversation FROM books WHERE code=?", (code,)).fetchone()
    if not b:
        raise ValueError("No such book.")
    text = (text or "").strip() or None
    if text and len(text) > 500:
        raise ValueError("Keep the conversation to a link or a short name (500 characters at most).")
    con.execute("UPDATE books SET conversation=? WHERE code=?", (text, code))
    log(con, who, "set working conversation", code, before=b["conversation"], after=text)
    con.commit()


def next_action(con, code):
    return con.execute("SELECT * FROM next_actions WHERE code=? AND cleared_at IS NULL ORDER BY id DESC LIMIT 1", (code,)).fetchone()


def set_next_action(con, code, text, assigned_to=None, who="Jason"):
    if not (text or "").strip():
        raise ValueError("Say what the next authorized action is")
    old = next_action(con, code)
    if old:
        con.execute("UPDATE next_actions SET cleared_at=?, cleared_note='replaced' WHERE id=?", (now(), old["id"]))
    con.execute("INSERT INTO next_actions(code,text,assigned_to,set_by,set_at) VALUES(?,?,?,?,?)",
                (code, text, assigned_to or None, who, now()))
    log(con, who, "authorized next action", code, before=old["text"] if old else None,
        after=text + (f" (assigned to {assigned_to})" if assigned_to else ""))
    con.commit()


def clear_next_action(con, code, note, who="Jason"):
    old = next_action(con, code)
    if old:
        con.execute("UPDATE next_actions SET cleared_at=?, cleared_note=? WHERE id=?", (now(), note or "done", old["id"]))
        log(con, who, "cleared next action", code, before=old["text"], note=note)
        con.commit()


def decisions(con, code, limit=40):
    """Jason's and the AIs' recorded actions on this book (not WSW's when asking for WS)."""
    return con.execute("SELECT * FROM events WHERE (target=? OR target LIKE ?) AND who NOT LIKE 'program%' "
                       "ORDER BY id DESC LIMIT ?", (code, code + " %", limit)).fetchall()


NO_ACTION = "No next action is authorized in BCC for this book. Ask Jason before doing any work on it."


# ---------------------------------------------------------------- what a task needs
TASKS = {
    "review": "Review the manuscript",
    "finishing": "Finishing and source clearance",
    "research": "Research",
    "drafting": "Chapter drafting or revision",
}
TASK_ROLES = {   # which kinds of supporting material each task needs, besides the text itself
    "review": ("review", "control"),
    "finishing": ("review", "research", "control", "changes"),
    "research": ("research", "control"),
    "drafting": ("research", "prompt", "control", "changes"),
}


def _in_registered_folder(f, regs) -> bool:
    """Was this file found inside one of the book's registered folders? (Worked out from the file's own
    record: its path ends with its path inside the folder it was found in.)"""
    path, rel = f["path"] or "", f["rel"] or ""
    if not rel or not path.endswith(rel):
        return False
    base = path[: len(path) - len(rel)].rstrip("\\/").replace("/", "\\").lower()
    return any(r["root_kind"] == f["root_kind"] and (base == rr or base.endswith("\\" + rr))
               for r in regs for rr in [r["rel"].replace("/", "\\").strip("\\").lower()])


def _row_info(f, status=None):
    return {"file_id": f["id"], "name": f["name"], "role": f["role"], "unit": f["unit"], "version": f["version_label"],
            "sha256": f["sha256"], "modified": f["mtime"], "access": status or file_access(f), "folder": f["rel"]}


def task_materials(con, code, task="review") -> dict:
    """Everything a task needs for this book, each item with its real access status.
    Historical drafts are not needed and never make a book 'unreadable'."""
    from .logic import book_units, expected_parts, unit_label
    if task not in TASKS:
        raise ValueError(f"Unknown task '{task}'. Use one of: {', '.join(TASKS)}")
    items = []
    units = book_units(con, code)
    acc_m = next((u for u in units if u["unit"] == "M"), None)
    # the manuscript: the accepted one, or else the newest found (marked as not accepted)
    if acc_m and acc_m["accepted"]:
        a = acc_m["accepted"]
        from .security import vault_available
        vault_ok = bool(a["vault_path"]) and vault_available(con, a)
        newer = f" — a newer, unaccepted file also exists: {acc_m['newest']['name']}" if acc_m["status"] == "newer file than accepted" else ""
        items.append({"need": "manuscript", "required": task in ("review", "finishing"), "label": "Full manuscript (accepted)" + newer,
                      "name": a["src_name"], "sha256": a["sha256"], "accepted": True, "accepted_at": a["accepted_at"],
                      "accepted_id": a["id"], "access": "readable" if vault_ok else "missing", "source": "vault copy of the accepted file",
                      "file_id": next((f["id"] for f in acc_m["files"] if f["sha256"] == a["sha256"]), None)})
    elif acc_m and acc_m["newest"]:
        n = acc_m["newest"]
        items.append(dict(_row_info(n), need="manuscript", required=task in ("review", "finishing"),
                          label="Full manuscript (newest found, NOT accepted)", accepted=False))
    else:
        items.append({"need": "manuscript", "required": task in ("review", "finishing"), "label": "Full manuscript",
                      "name": None, "access": "not on record", "accepted": False})
    # chapters: accepted first, otherwise newest found
    for u in units:
        if u["unit"] in ("M", "COVER", "OUTLINE"):
            continue
        a = u["accepted"]
        if a:
            from .security import vault_available
            ok = bool(a["vault_path"]) and vault_available(con, a)
            newer = f" — a newer, unaccepted file also exists: {u['newest']['name']}" if u["status"] == "newer file than accepted" else ""
            items.append({"need": "chapter", "required": task == "drafting", "unit": u["unit"], "label": u["label"] + " (accepted)" + newer,
                          "name": a["src_name"], "sha256": a["sha256"], "accepted": True, "accepted_at": a["accepted_at"],
                          "accepted_id": a["id"], "access": "readable" if ok else "missing", "source": "vault copy of the accepted file",
                          "file_id": next((f["id"] for f in u["files"] if f["sha256"] == a["sha256"]), None)})
        elif u["newest"]:
            items.append(dict(_row_info(u["newest"]), need="chapter", required=False,
                              label=u["label"] + " (newest found, not accepted)", accepted=False))
    # supporting files, current versions only: a review is needed; an old draft is not
    roles = TASK_ROLES[task]
    sup = con.execute(f"SELECT * FROM files WHERE book=? AND role IN ({','.join('?' * len(roles))}) ORDER BY role, name",
                      (code, *roles)).fetchall()
    seen_names = set()
    regs = None
    for f in sup:
        if not f["present"]:
            if con.execute("SELECT 1 FROM files WHERE book=? AND name=? AND present=1", (code, f["name"])).fetchone():
                continue
            # A file that has gone from a folder still registered is missing. One whose folder was taken out of the
            # register (or no longer exists in it) is no longer this book's material, so it isn't reported missing.
            regs = folders(con, code) if regs is None else regs
            if not _in_registered_folder(f, regs):
                continue
        seen_names.add(f["name"].lower())
        items.append(dict(_row_info(f), need=f["role"], required=False, label=f["role"].capitalize()))
    # reviews the record says were received, whose files the scan never found
    if "review" in roles:
        for r in con.execute("SELECT v.*, r.manuscript_version FROM reviews v JOIN rounds r ON r.id=v.round_id WHERE r.code=?",
                             (code,)).fetchall():
            if r["file_name"] and r["file_name"].lower() not in seen_names:
                # The file must be this review: the same fingerprint when the record has one; otherwise the same name
                # among this book's own files. A file of the same name filed under another book is a different
                # document until shown otherwise ("ChatGPT review.docx" exists for many books), so it isn't used.
                f = con.execute("SELECT * FROM files WHERE sha256=? ORDER BY present DESC, (book=?) DESC LIMIT 1",
                                (r["file_sha"], code)).fetchone() if r["file_sha"] else None
                if f is None:
                    f = con.execute("SELECT * FROM files WHERE name=? AND (book=? OR folder_book=? OR book IS NULL) "
                                    "ORDER BY present DESC, (book=?) DESC LIMIT 1",
                                    (r["file_name"], code, code, code)).fetchone()
                seen_names.add(r["file_name"].lower())
                label = f"Review recorded in round {r['round_id']}"
                if f:                    # on disk, but not filed as this book's review (another book's folder, or unplaced)
                    where = f"filed under {f['book']}" if f["book"] and f["book"] != code else "not recognized as a review"
                    items.append(dict(_row_info(f), need="review", required=False, label=f"{label} ({where})",
                                      reviewer=r["reviewer"], manuscript_version=r["manuscript_version"]))
                else:
                    elsewhere = con.execute("SELECT DISTINCT book FROM files WHERE name=? AND present=1 AND book IS NOT NULL",
                                            (r["file_name"],)).fetchall()
                    note = (f" (a file of this name is filed under {', '.join(x[0] for x in elsewhere)}; not used, because "
                            "nothing shows it is this review)") if elsewhere else ""
                    items.append({"need": "review", "required": False, "label": label + note, "name": r["file_name"],
                                  "reviewer": r["reviewer"], "manuscript_version": r["manuscript_version"],
                                  "access": "not on record", "sha256": r["file_sha"]})
    outline = expected_parts(con, code)
    return {"book": code, "task": task, "task_label": TASKS[task], "items": items, "outline": outline,
            "summary": _summary(items, outline, unit_label)}


def _summary(items, outline, unit_label) -> dict:
    ms = next(i for i in items if i["need"] == "manuscript")
    bad = [i for i in items if i["access"] != "readable"]
    required_bad = [i for i in bad if i.get("required")]
    parts = []
    if ms["access"] == "readable":
        parts.append("manuscript accessible" + ("" if ms.get("accepted") else " (newest found; not accepted)"))
    elif ms["access"] == "not on record":
        parts.append("no manuscript on record")
    else:
        parts.append(f"manuscript {ACCESS_TEXT.get(ms['access'], ms['access'])}")
    chapters = [i for i in items if i["need"] == "chapter"]
    if chapters:
        ok = sum(1 for i in chapters if i["access"] == "readable")
        parts.append(f"{ok} of {len(chapters)} chapter files accessible")
    by_need = {}
    for i in bad:
        if i["need"] in ("manuscript", "chapter"):
            continue
        by_need.setdefault(i["need"], []).append(i)
    for need, lst in by_need.items():
        parts.append(f"{len(lst)} {need} file{'s' if len(lst) != 1 else ''} unavailable")
    if outline:
        parts.append(f"chapter list set ({len(outline)} parts)")
    state = "blocked" if required_bad else ("usable with gaps" if bad else "ready")
    unavailable = [f"{i.get('name') or i['label']}: {ACCESS_TEXT.get(i['access'], i['access'])}" for i in bad]
    text = "; ".join(parts) + "."
    return {"state": state, "text": text[0].upper() + text[1:], "unavailable": unavailable,
            "blocking": [f"{i['label']}: {ACCESS_TEXT.get(i['access'], i['access'])}" for i in required_bad]}


def task_signature(tm) -> list:
    """What a task's material IS (names and fingerprints), not whether it happens to be downloaded right now.
    Two signatures differ only when the content a packet would carry differs."""
    return sorted([i["need"], i.get("unit") or "", i.get("name") or i["label"], i.get("sha256") or ""] for i in tm["items"])


def book_access(con, code) -> dict:
    """The short status used in lists: folders + whether the manuscript can be read."""
    fs = folder_state(con, code)
    # the same rules as file_access(): a file read earlier and since freed to the cloud is online-only, not readable
    files = con.execute("SELECT COUNT(*) n, SUM(CASE WHEN present=1 AND sha256 IS NOT NULL AND (fp_method NOT LIKE 'cloud%' "
                        "AND fp_method NOT IN ('access denied','unreadable')) AND COALESCE(cloud_now,0)=0 THEN 1 ELSE 0 END) ok, "
                        "SUM(CASE WHEN (fp_method LIKE 'cloud%' OR COALESCE(cloud_now,0)=1) AND present=1 THEN 1 ELSE 0 END) cloud, "
                        "SUM(CASE WHEN present=0 THEN 1 ELSE 0 END) gone, "
                        "SUM(CASE WHEN fp_method='access denied' THEN 1 ELSE 0 END) denied FROM files WHERE book=?",
                        (code,)).fetchone()
    tm = task_materials(con, code, "review")
    return {"folders": fs, "files": {"total": files["n"], "readable": files["ok"] or 0, "online_only": files["cloud"] or 0,
                                     "missing": files["gone"] or 0, "access_denied": files["denied"] or 0},
            "review_task": tm["summary"]}
