"""Source records (0.4.14, Plan v2 §5.10): a register of each book's research sources, kept apart from Jason's own papers
and the AI dossiers. Sources that were excluded or disproven stay in the register with the reason, so they are not
brought back later: an AI can read the register before researching (/api/sources/CODE), and a dossier that cites one
is flagged on the book page.

Entries come from a file the researching AI writes in the book's folder, "CODE SOURCES.json" (docs/Sources-Import-Format.md),
which Jason imports from the dashboard. An import only adds new sources. It never overwrites one: a changed entry
waits for Jason as a proposed change, and an AI's "exclude this" or "this is disproven" is only a proposal. Setting a
source's status is Jason's decision, with a reason."""
from __future__ import annotations

import hashlib
import json
import re

from .db import log, now
from .security import bounded_read, registered_path

FORMAT = "bcc-sources"
VERSION = 1
ACCESS = {"full_text": "full text read", "abstract": "abstract only", "not_accessed": "not accessed"}
STATUS = {"in_use": "in use", "excluded": "excluded", "disproven": "disproven"}
RELATION = ("supports", "challenges", "background")          # how a source bears on a claim (GPT review, 0.4.14)
FIELDS = ("title", "authors", "year", "doi", "url", "edition", "access", "supports")   # what an import may bring
MAX_SOURCES = 5000


def _fp(entry) -> str:
    return hashlib.sha256(json.dumps({k: entry.get(k) for k in FIELDS}, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def norm_doi(doi) -> str:
    return re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", (doi or "").strip(), flags=re.I).casefold()


def norm_url(url) -> str:
    u = re.sub(r"^https?://(?:www\.)?", "", (url or "").strip(), flags=re.I).rstrip("/")
    return u.casefold()


def _words(text) -> str:
    return " ".join(re.findall(r"\w+", (text or "").casefold()))


def files(con, code):
    """The SOURCES files the scan found for the book."""
    return con.execute("SELECT * FROM files WHERE book=? AND present=1 AND lower(name) LIKE '% sources.json' ORDER BY mtime DESC",
                       (code,)).fetchall()


def _clean(e, where):
    """One entry, checked. Raises ValueError naming the entry."""
    if not isinstance(e, dict):
        raise ValueError(f"{where} isn't an object.")
    key, title = e.get("key"), e.get("title")
    if not isinstance(key, str) or not key.strip() or not isinstance(title, str) or not title.strip():
        raise ValueError(f"{where} needs a key and a title.")
    authors = e.get("authors") or []
    if not isinstance(authors, list) or not all(isinstance(a, str) for a in authors):
        raise ValueError(f"{where} ({key}): authors must be a list of names.")
    year = e.get("year")
    if year is not None and not (isinstance(year, int) and 0 < year < 3000):
        raise ValueError(f"{where} ({key}): year must be a number like 2004, or left out.")
    access = e.get("access") or "not_accessed"
    if access not in ACCESS:
        raise ValueError(f"{where} ({key}): access must be one of {', '.join(ACCESS)}.")
    supports = e.get("supports") or []
    if not isinstance(supports, list) or not all(isinstance(s, dict) and isinstance(s.get("claim"), str) for s in supports):
        raise ValueError(f"{where} ({key}): supports must be a list of {{\"unit\": \"C4\", \"claim\": \"...\"}}.")
    for s in supports:
        if s.get("relation", "supports") not in RELATION:
            raise ValueError(f"{where} ({key}): a claim's relation must be supports, challenges or background.")
        if any(s.get(k) is not None and not isinstance(s[k], str) for k in ("unit", "locator", "res")):
            raise ValueError(f"{where} ({key}): a claim's unit, locator and res must be text.")
    prop = e.get("proposed_status")
    if prop not in (None, "excluded", "disproven"):
        raise ValueError(f"{where} ({key}): proposed_status must be excluded, disproven, or left out.")
    if prop and not (e.get("proposed_reason") or "").strip():
        raise ValueError(f"{where} ({key}): a proposed {prop} needs a proposed_reason.")
    for k in ("doi", "url", "edition", "proposed_reason"):
        if e.get(k) is not None and not isinstance(e.get(k), str):
            raise ValueError(f"{where} ({key}): {k} must be text.")
    return {"key": key.strip(), "title": title.strip(), "authors": [a.strip() for a in authors], "year": year,
            "doi": (e.get("doi") or "").strip() or None, "url": (e.get("url") or "").strip() or None,
            "edition": (e.get("edition") or "").strip() or None, "access": access,
            "supports": [dict({"unit": (s.get("unit") or "").strip().upper() or None, "claim": s["claim"].strip()},
                              **{k: s[k].strip() for k in ("relation", "locator", "res") if (s.get(k) or "").strip()})
                         for s in supports],
            "proposed_status": prop, "proposed_reason": (e.get("proposed_reason") or "").strip() or None}


def parse(data: bytes, code) -> list:
    try:
        doc = json.loads(data.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError) as ex:
        raise ValueError(f"The file isn't valid JSON ({ex}).")
    if not isinstance(doc, dict) or doc.get("format") != FORMAT or doc.get("version") != VERSION:
        raise ValueError(f'The file isn\'t a sources file: it must start with "format": "{FORMAT}", "version": {VERSION}.')
    if (doc.get("book") or "").upper() != code:
        raise ValueError(f"The file is for book {doc.get('book')!r}, not {code}.")
    items = doc.get("sources")
    if not isinstance(items, list) or len(items) > MAX_SOURCES:
        raise ValueError(f"sources must be a list of at most {MAX_SOURCES} entries.")
    out = [_clean(e, f"Entry {i + 1}") for i, e in enumerate(items)]
    keys = [e["key"] for e in out]
    dup = sorted({k for k in keys if keys.count(k) > 1})
    if dup:
        raise ValueError("Each key may appear once; repeated: " + ", ".join(dup))
    return out


def import_file(con, cfg, f, who="Jason") -> dict:
    """Imports one scanned SOURCES file (dashboard only). Adds new sources; never changes a recorded one."""
    code = f["book"]
    data = bounded_read(registered_path(con, cfg, f), 20 * 1024 * 1024)
    if not f["sha256"] or hashlib.sha256(data).hexdigest() != f["sha256"]:
        raise ValueError(f"{f['name']} has changed since the last scan. Scan again, then import it. Nothing was imported.")
    entries = parse(data, code)
    added = changed = proposed = same = 0
    try:
        for e in entries:
            row = con.execute("SELECT * FROM sources WHERE code=? AND key=?", (code, e["key"])).fetchone()
            fp = _fp(e)
            if not row:
                con.execute("INSERT INTO sources(code,key,title,authors,year,doi,url,edition,access,supports,fingerprint,status,"
                            "from_file,from_sha256,created) VALUES(?,?,?,?,?,?,?,?,?,?,?,'in_use',?,?,?)",
                            (code, e["key"], e["title"], json.dumps(e["authors"]), e["year"], e["doi"], e["url"], e["edition"],
                             e["access"], json.dumps(e["supports"]), fp, f["name"], f["sha256"], now()))
                row = con.execute("SELECT * FROM sources WHERE code=? AND key=?", (code, e["key"])).fetchone()
                added += 1
            elif row["fingerprint"] != fp:
                if not con.execute("SELECT 1 FROM source_changes WHERE source_id=? AND fingerprint=? AND state='pending'",
                                   (row["id"], fp)).fetchone():
                    con.execute("INSERT INTO source_changes(source_id,kind,fingerprint,proposed,from_file,from_sha256,at,state) "
                                "VALUES(?,'details',?,?,?,?,?,'pending')", (row["id"], fp, json.dumps(e), f["name"], f["sha256"], now()))
                    changed += 1
            else:
                same += 1
            if e["proposed_status"] and e["proposed_status"] != row["status"] and not con.execute(
                    "SELECT 1 FROM source_changes WHERE source_id=? AND kind='status' AND proposed=? AND state='pending'",
                    (row["id"], json.dumps([e["proposed_status"], e["proposed_reason"]]))).fetchone():
                con.execute("INSERT INTO source_changes(source_id,kind,proposed,from_file,from_sha256,at,state) "
                            "VALUES(?,'status',?,?,?,?,'pending')",
                            (row["id"], json.dumps([e["proposed_status"], e["proposed_reason"]]), f["name"], f["sha256"], now()))
                proposed += 1
        log(con, who, "imported sources", code, after=f"{f['name']} (sha256 {f['sha256'][:12]}): {added} new, {changed} changed "
            f"(waiting for you), {proposed} status proposal(s), {same} unchanged")
        con.commit()
    except Exception:
        con.rollback()
        raise
    return {"added": added, "changed": changed, "proposed": proposed, "unchanged": same}


def set_status(con, source_id, status, reason, units=None, who="Jason"):
    """Jason's decision on a source: in use, excluded (for the whole book, or only some parts), or disproven."""
    s = con.execute("SELECT * FROM sources WHERE id=?", (source_id,)).fetchone()
    if not s:
        raise ValueError("No such source.")
    if status not in STATUS:
        raise ValueError("Choose in use, excluded or disproven.")
    if not (reason or "").strip():
        raise ValueError("Give the reason, so the decision isn't reopened later without it.")
    from .logic import part_code
    only = sorted({part_code(u) for u in re.split(r"[,;\s]+", units or "") if u.strip()}) if status == "excluded" else []
    con.execute("UPDATE sources SET status=?, reason=?, units=?, decided_at=?, decided_by=? WHERE id=?",
                (status, reason.strip(), json.dumps(only) if only else None, now(), who, source_id))
    con.execute("UPDATE source_changes SET state='superseded', decided_at=? WHERE source_id=? AND kind='status' AND state='pending'",
                (now(), source_id))
    log(con, who, "source status", f"{s['code']} {s['key']}", before=f"{s['status']}: {s['reason'] or ''}",
        after=f"{status}{' for ' + ', '.join(only) if only else ''}: {reason.strip()}")
    con.commit()


def decide_change(con, change_id, accept, note=None, who="Jason"):
    """Jason applies or rejects a change an import proposed."""
    c = con.execute("SELECT * FROM source_changes WHERE id=? AND state='pending'", (change_id,)).fetchone()
    if not c:
        raise ValueError("That proposed change isn't waiting any more.")
    s = con.execute("SELECT * FROM sources WHERE id=?", (c["source_id"],)).fetchone()
    if not accept:
        con.execute("UPDATE source_changes SET state='rejected', decided_at=?, note=? WHERE id=?", (now(), note, change_id))
        log(con, who, "rejected source change", f"{s['code']} {s['key']}", note=note)
        con.commit()
        return
    if c["kind"] == "status":
        status, reason = json.loads(c["proposed"])
        con.execute("UPDATE source_changes SET state='applied', decided_at=?, note=? WHERE id=?", (now(), note, change_id))
        return set_status(con, s["id"], status, reason + (f" (confirmed: {note})" if note else " (confirmed)"), who=who)
    e = json.loads(c["proposed"])
    con.execute("UPDATE sources SET title=?, authors=?, year=?, doi=?, url=?, edition=?, access=?, supports=?, fingerprint=?, "
                "from_file=?, from_sha256=? WHERE id=?",
                (e["title"], json.dumps(e["authors"]), e["year"], e["doi"], e["url"], e["edition"], e["access"],
                 json.dumps(e["supports"]), c["fingerprint"], c["from_file"], c["from_sha256"], s["id"]))
    con.execute("UPDATE source_changes SET state='applied', decided_at=?, note=? WHERE id=?", (now(), note, change_id))
    con.execute("UPDATE source_changes SET state='superseded', decided_at=? WHERE source_id=? AND kind='details' AND state='pending'",
                (now(), s["id"]))
    log(con, who, "applied source change", f"{s['code']} {s['key']}", before=s["title"], after=e["title"], note=note)
    con.commit()


def register(con, code):
    return con.execute("SELECT * FROM sources WHERE code=? ORDER BY status<>'in_use' DESC, key", (code,)).fetchall()


def pending(con, code):
    return con.execute("SELECT c.*, s.key, s.title, s.status, s.authors, s.year, s.doi, s.url, s.edition, s.access, s.supports "
                       "FROM source_changes c JOIN sources s ON s.id=c.source_id WHERE s.code=? AND c.state='pending' ORDER BY c.id",
                       (code,)).fetchall()


def _barred(con, code, unit):
    """Sources a dossier for this book (and part) shouldn't cite: excluded here (for every part, or this one), or disproven
    in any book."""
    from .logic import part_code
    out = []
    for s in con.execute("SELECT * FROM sources WHERE (code=? AND status='excluded') OR status='disproven'", (code,)):
        only = json.loads(s["units"] or "[]")
        if s["status"] == "excluded" and only and unit not in map(part_code, only):
            continue
        out.append(s)
    return out


def _whole(needle, low) -> bool:
    """The DOI or address is in the text and doesn't run on into a longer one (…/12 isn't …/123)."""
    return bool(re.search(r"(?<![\w\-])" + re.escape(needle) + r"(?!\w|[./\-][\w%])", low))


def cited(con, code, unit, text) -> list:
    """Excluded or disproven sources a text cites: matched by DOI, else web address, else a title of four words or more."""
    if not text:
        return []
    low, words = text.casefold(), f" {_words(text)} "
    hits = []
    for s in _barred(con, code, unit):
        how = None
        if s["doi"] and _whole(norm_doi(s["doi"]), low):
            how = "DOI"
        elif s["url"] and _whole(norm_url(s["url"]), low):
            how = "web address"
        elif len(_words(s["title"]).split()) >= 4 and f" {_words(s['title'])} " in words:
            how = "title only (a possible match: check it's the same edition)"
        if how:
            hits.append({"source": s, "how": how})
    return hits


def api(con, code) -> dict:
    """/api/sources/CODE: the register, for an AI to read before researching. No dossier or manuscript text."""
    def row(s):
        return {"key": s["key"], "title": s["title"], "authors": json.loads(s["authors"] or "[]"), "year": s["year"], "doi": s["doi"],
                "url": s["url"], "edition": s["edition"], "access": ACCESS.get(s["access"], s["access"]),
                "supports": json.loads(s["supports"] or "[]"), "status": STATUS[s["status"]], "reason": s["reason"],
                "excluded_for": json.loads(s["units"] or "[]") or ("the whole book" if s["status"] == "excluded" else None)}
    return {"book": code, "sources": [row(s) for s in register(con, code)],
            "disproven_in_other_books": [dict(row(s), book=s["code"]) for s in
                                         con.execute("SELECT * FROM sources WHERE status='disproven' AND code<>? ORDER BY code, key", (code,))],
            "rules": ["Don't cite a source that is excluded for the part you are researching, or disproven in any book, unless "
                      "Jason asks for it; say so if you find it again.",
                      "Only Jason sets a source's status. To suggest one, put proposed_status and proposed_reason in the sources file.",
                      "The format of the sources file: docs/Sources-Import-Format.md."]}
