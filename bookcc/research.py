"""Research dossiers (0.4.10, Plan v2 §5.10): a structure check, kept separate from Jason's readiness decision.

The check only says whether the expected sections are present (a heading with something under it). It never says the
research is verified, sound or ready: that is Jason's decision, recorded per exact file (sha256) in the dashboard."""
from __future__ import annotations

import re

from .db import log, now

SECTIONS = [   # (key, label, what a heading for it says)
    ("scope", "Assignment and scope", r"\bassignment\b|\bscope\b"),
    ("findings", "Findings", r"\bfindings?\b"),
    ("ledger", "Claim-to-source ledger", r"\bledger\b|\bclaims?\b.*\bsources?\b"),
    ("custody", "Source custody (what was actually read)", r"\bcustody\b|\bwhat was (actually )?read\b|\bsources? (actually )?read\b"),
    ("quotations", "Quotations with locators", r"\bquotations?\b|\bquotes\b"),
    ("counter", "Counterevidence and limits", r"\bcounter[- ]?evidence\b|\blimits\b|\blimitations\b|\bcaveats\b"),
    ("verdict", "Readiness verdict", r"\breadiness\b|\bverdict\b"),
]
LABEL = {k: lbl for k, lbl, _ in SECTIONS}
CHECK_VERSION = 1      # recorded with each decision: a later change to the rules never reinterprets an old one
_PLACEHOLDER = re.compile(r"^\W*(tbd|tbc|todo|to do|to come|pending|n/?a|none|xx+|\.\.\.|…)\W*$", re.I)
DECISIONS = {"ready": "ready for drafting", "not_ready": "not ready"}
NOT_READ = {"no_file": "the scan couldn't open it (online-only or locked), so there is no fingerprint",
            "no_text": "no text could be taken from it (too large, damaged or not a text file)",
            "blank": "the file has no text"}

_LEAD = re.compile(r"^\s*(?:#{1,6}\s*)?(?:\*\*|__)?\s*(?:(?:section|part)\s+\w{1,4}\s*[.:)\-]\s*"
                   r"|(?:\d{1,2}(?:\.\d{1,2})*|[ivx]{1,4}|[a-g])[.)]\s+)?", re.I)


def heading_sections(par: str) -> list[str]:
    """The sections a paragraph is a heading for: [] for an ordinary paragraph.
    shortcut: heading styles aren't kept in the stored text, so a heading is a Markdown '#' line or a short line that
    doesn't end like a sentence; if real dossiers are misread, keep Word heading styles in the scan instead."""
    marked = par.lstrip().startswith("#")
    t = _title(par)
    if not t or len(t) > 90 or len(t.split()) > 12:
        return []
    if not marked and t[-1] in ".?!;," and not (t[-1] == "." and len(t.split()) <= 3):   # "Findings." is still a heading
        return []
    low = t.lower().replace("\u2011", "-").replace("\u2013", "-")
    return [k for k, _, rx in SECTIONS if re.search(rx, low)]


def _title(par: str) -> str:
    """The paragraph without heading marks and numbering; '' for a list item or a quotation, which are content."""
    if not par.lstrip().startswith("#") and re.match(r"^\s*(?:[-\u2022>\"'\u201c\u2018]|\*(?!\*))", par):
        return ""
    return _LEAD.sub("", par, count=1).strip().strip("*_ ").rstrip(":").strip()


def _not_content(par: str) -> bool:
    """A placeholder ("TBD") or a short unpunctuated Title Case line that may be a heading for something else ("Timeline"): it
    fills no section, so a heading with only that under it stays empty (Vibe's review: never overstate)."""
    t = _title(par)
    return bool(_PLACEHOLDER.match(par.strip()) or (t and len(t.split()) <= 3 and all(w[:1].isupper() or w[:1].isdigit() for w in t.split()) and t[-1] not in ".?!;,)\"'\u201d"))


def check_text(body) -> dict:
    """{'state', 'present', 'missing', 'empty'} for a dossier's stored text (paragraphs joined by newlines)."""
    if not body or not body.strip():
        return {"state": "not_read", "present": [], "missing": [k for k, _, _ in SECTIONS], "empty": [], "version": CHECK_VERSION}
    seen, filled, open_ = set(), set(), []
    for par in body.split("\n"):
        if not par.strip():
            continue
        hs = heading_sections(par)
        if hs:
            seen.update(hs)
            open_ = hs
        elif par.lstrip().startswith("#"):        # a Markdown heading for something else (an appendix): ends the section
            open_ = []
        elif not _not_content(par):
            filled.update(open_)
    present = [k for k, _, _ in SECTIONS if k in filled]
    empty = [k for k, _, _ in SECTIONS if k in seen and k not in filled]
    missing = [k for k, _, _ in SECTIONS if k not in seen]
    return {"state": "complete" if len(present) == len(SECTIONS) else "incomplete",
            "present": present, "missing": missing, "empty": empty, "version": CHECK_VERSION}


def dossiers(con, code) -> list:
    """Every dossier of the book that the scan found (named RES), with its structure check and Jason's decision."""
    rows = con.execute("SELECT * FROM files WHERE book=? AND doc_type='RES' AND present=1 "
                       "ORDER BY COALESCE(unit, ''), COALESCE(type_no, 1), name", (code,)).fetchall()
    def key(f):
        return f["unit"], (f["title"] or "").casefold()
    newest = {}
    for f in rows:
        newest[key(f)] = max(newest.get(key(f), 0), f["type_no"] or 1)
    out = []
    for f in rows:
        t = con.execute("SELECT body FROM file_text WHERE path=?", (f["path"],)).fetchone()
        chk = check_text(t[0] if t else None)
        if chk["state"] == "not_read":
            chk["why"] = NOT_READ["no_file" if not f["sha256"] else "blank" if t else "no_text"]
        out.append({"file": f, "check": chk, "decision": decision(con, f), "newer_revision": newest[key(f)] > (f["type_no"] or 1)})
    return out


def decision(con, f) -> dict | None:
    """Jason's newest standing decision on this file, and whether it is for the file as it is now."""
    d = con.execute("SELECT * FROM research_decisions WHERE file_id=? AND withdrawn_at IS NULL ORDER BY id DESC LIMIT 1",
                    (f["id"],)).fetchone()
    if not d:
        return None
    return {"row": d, "current": bool(f["sha256"]) and d["sha256"] == f["sha256"]}


def decide(con, file_id, choice, note, who="Jason"):
    """Jason's readiness decision on one exact dossier file (dashboard only). The structure check is recorded beside it,
    never in place of it."""
    if choice not in DECISIONS:
        raise ValueError("Choose ready for drafting or not ready.")
    f = con.execute("SELECT * FROM files WHERE id=? AND doc_type='RES' AND present=1", (file_id,)).fetchone()
    if not f:
        raise ValueError("No such dossier.")
    if not f["sha256"]:
        raise ValueError(f"{f['name']} hasn't been read (it may be online-only), so there is no exact version to decide on.")
    t = con.execute("SELECT body FROM file_text WHERE path=?", (f["path"],)).fetchone()
    chk = check_text(t[0] if t else None)
    note = (note or "").strip()
    if choice == "ready" and chk["state"] != "complete" and not note:
        raise ValueError("The structure check found sections missing or empty. To mark it ready anyway, say why in the note.")
    con.execute("INSERT INTO research_decisions(code,file_id,name,sha256,decision,structure,check_version,note,at,by) "
                "VALUES(?,?,?,?,?,?,?,?,?,?)",
                (f["book"], f["id"], f["name"], f["sha256"], choice, chk["state"], CHECK_VERSION, note or None, now(), who))
    log(con, who, "research decision", f"{f['book']} {f['name']}", after=f"{DECISIONS[choice]} (structure: {chk['state']}, "
        f"sha256 {f['sha256'][:12]})", note=note or None)
    con.commit()


def withdraw(con, file_id, note, who="Jason"):
    d = con.execute("SELECT * FROM research_decisions WHERE file_id=? AND withdrawn_at IS NULL ORDER BY id DESC LIMIT 1",
                    (file_id,)).fetchone()
    if not d:
        raise ValueError("That dossier has no decision to withdraw.")
    con.execute("UPDATE research_decisions SET withdrawn_at=? WHERE file_id=? AND withdrawn_at IS NULL", (now(), file_id))
    log(con, who, "withdrew research decision", f"{d['code']} {d['name']}", before=DECISIONS[d["decision"]], note=note or None)
    con.commit()


def api(con, code) -> dict:
    """Read-only summary for /api/research/CODE: results and decisions only, never the dossiers' text."""
    items = []
    for x in dossiers(con, code):
        f, c, d = x["file"], x["check"], x["decision"]
        items.append({"file_id": f["id"], "name": f["name"], "unit": f["unit"], "revision": f["type_no"] or 1, "sha256": f["sha256"],
                      "structure": c["state"], "not_read_because": c.get("why"), "present": c["present"], "missing": c["missing"],
                      "empty_or_placeholder": c["empty"], "check_version": c["version"], "newer_revision_exists": x["newer_revision"],
                      "decision": ({"decision": d["row"]["decision"], "at": d["row"]["at"], "by": d["row"]["by"],
                                    "note": d["row"]["note"], "structure_then": d["row"]["structure"],
                                    "check_version_then": d["row"]["check_version"],
                                    "for_this_version": d["current"]} if d else None)})
    return {"code": code, "sections": [{"key": k, "label": lbl} for k, lbl, _ in SECTIONS],
            "note": "The structure check says only whether the sections are there. It is not a verification of the research; "
                    "readiness for drafting is Jason's decision. A decision counts only while for_this_version is true. "
                    "One dossier's decision says nothing about the rest of the chapter.", "dossiers": items}
