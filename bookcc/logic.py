"""What the program knows and the few decisions Jason can record."""
from __future__ import annotations

import datetime as _dt
import hashlib
import zipfile
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
from pathlib import Path, PureWindowsPath

from . import checker_handoff, clearance, handoff, outputs, repair
from .db import STAGES, has_fts, log, meta_get, meta_set, now
from .scan import long_path, read_text, sha256

CANDIDATE_ROLES = ("chapter", "manuscript")
UNIT_ORDER = ["FM", "PRO", "INT"] + [f"C{i}" for i in range(1, 200)] + ["CON", "EPI", "AFT", "NOTES", "BIB", "IDX", "BM", "M", "COVER", "OUTLINE"]


def unit_key(u: str):
    if u in UNIT_ORDER:
        return (UNIT_ORDER.index(u), "")
    m = re.match(r"IL(\d+)", u or "")
    if m:
        return (500 + int(m.group(1)), "")
    return (900, u or "")


def unit_label(u: str) -> str:
    names = {"M": "Full manuscript", "INT": "Introduction", "CON": "Conclusion", "PRO": "Prologue",
             "EPI": "Epilogue", "AFT": "Afterword", "FM": "Front matter", "BM": "Back matter", "NOTES": "Notes",
             "BIB": "Bibliography", "IDX": "Index", "COVER": "Cover", "OUTLINE": "Chapter map"}
    if u in names:
        return names[u]
    m = re.match(r"C(\d+)$", u or "")
    if m:
        return f"Chapter {m.group(1)}"
    m = re.match(r"IL(\d+)$", u or "")
    if m:
        return f"Interlude {m.group(1)}"
    return u or "?"


def fmt_time(ts) -> str:
    if ts is None:
        return ""
    return _dt.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")


# ---------------------------------------------------------------- units
def book_units(con, code: str, include_all: bool = False) -> list[dict]:
    files = con.execute(
        "SELECT * FROM files WHERE book=? AND present=1 AND unit IS NOT NULL", (code,)).fetchall()
    acc = {r["unit"]: r for r in con.execute(
        "SELECT * FROM accepted WHERE code=? AND superseded_at IS NULL", (code,))}
    units = {}
    for f in files:
        units.setdefault(f["unit"], []).append(f)
    for u in acc:
        units.setdefault(u, [])
    out = []
    for u in sorted(units, key=unit_key):
        fs = units[u]
        if not any(f["role"] in CANDIDATE_ROLES for f in fs) and u not in acc and not include_all:
            continue
        cands = [f for f in fs if f["role"] in CANDIDATE_ROLES and f["kind"] == "text"]
        pool = [f for f in cands if f["root_kind"] != "downloads"] or cands
        a = acc.get(u)
        # A fresh copy of the accepted bytes must not mask a later, distinct draft.
        if a:
            pool = [f for f in pool if f["sha256"] != a["sha256"]
                    and (f["mtime"] or 0) > (a["src_mtime"] or 0)] or pool
        newest = max(pool, key=lambda f: (f["mtime"] or 0, f["version"] or 0), default=None)
        status = "not accepted"
        if a:
            status = "accepted"
            if newest and newest["sha256"] != a["sha256"] and (newest["mtime"] or 0) > (a["src_mtime"] or 0):
                status = "newer file than accepted"
        out.append({"unit": u, "label": unit_label(u), "files": fs, "candidates": cands, "newest": newest,
                    "accepted": a, "status": status,
                    "title": next((f["title"] for f in sorted(fs, key=lambda f: -(f["mtime"] or 0)) if f["title"]), None)})
    return out


def _ts(s):
    try:
        return _dt.datetime.strptime(s, "%Y-%m-%d %H:%M:%S").timestamp()
    except Exception:
        return 0


# ---------------------------------------------------------------- flags
def flags(con, code: str | None = None) -> list[dict]:
    out = []
    where = "AND book=?" if code else ""
    args = (code,) if code else ()
    # 1. same file in several places / repeat downloads
    rows = con.execute(f"""SELECT sha256, COUNT(*) n, GROUP_CONCAT(path, '\n') paths, MIN(book) book
        FROM files WHERE present=1 AND fp_method='sha256' {where} GROUP BY sha256 HAVING n>1""", args).fetchall()
    for r in rows:
        paths = r["paths"].split("\n")
        out.append({"book": r["book"], "kind": "copies", "level": "info",
                    "text": f"The same file is in {r['n']} places", "paths": paths})
    # 2. filed in another book's folder
    for f in con.execute(f"""SELECT * FROM files WHERE present=1 AND folder_book IS NOT NULL AND book IS NOT NULL
            AND book<>folder_book AND override=0 {where.replace('book=?', '(book=? OR folder_book=?)')}""",
                         args * 2 if code else ()):
        out.append({"book": f["folder_book"], "kind": "misfiled", "level": "warn",
                    "text": f"Looks like {f['book']} but is in the {f['folder_book']} folder", "paths": [f["path"]]})
    # 3. needs a decision
    for f in con.execute(f"SELECT * FROM files WHERE present=1 AND role='needs-decision' {where.replace('book=?', '(book=? OR folder_book=?)')}",
                         args * 2 if code else ()):
        out.append({"book": f["book"] or f["folder_book"], "kind": "needs-decision", "level": "warn",
                    "text": "Program can't tell which part of the book this is", "paths": [f["path"]], "file_id": f["id"]})
    # 4. very short chapter files (possible receipt-only or stub)
    for f in con.execute(f"SELECT * FROM files WHERE present=1 AND role='chapter' AND words IS NOT NULL AND words<300 {where}", args):
        out.append({"book": f["book"], "kind": "short", "level": "warn",
                    "text": f"Only {f['words']} words: may be a stub or a 'received' reply, not the chapter", "paths": [f["path"]]})
    # 5. files without an extension
    for f in con.execute(f"SELECT * FROM files WHERE present=1 AND kind='no-extension' {where.replace('book=?', '(book=? OR folder_book=?)')}",
                         args * 2 if code else ()):
        out.append({"book": f["book"] or f["folder_book"], "kind": "no-extension", "level": "warn",
                    "text": "File has no extension (Word may not open it)", "paths": [f["path"]]})
    # 5b. files listed but not read (online-only) - different from missing
    for r in con.execute(f"""SELECT COALESCE(book, folder_book) b, COUNT(*) n FROM files WHERE present=1
            AND fp_method LIKE 'cloud-only%' {where.replace('book=?', '(book=? OR folder_book=?)')} GROUP BY b""",
                         args * 2 if code else ()):
        out.append({"book": r["b"], "kind": "online-only", "level": "info",
                    "text": f"{r['n']} file(s) are online-only: listed but not read (not missing). "
                            "Set the folder to 'Always keep on this device' to read them.", "paths": []})
    # 6. chapter gaps, accepted-file problems
    codes = [code] if code else [r["code"] for r in con.execute("SELECT DISTINCT book code FROM files WHERE book IS NOT NULL")]
    for c in codes:
        units = book_units(con, c)
        nums = sorted(int(u["unit"][1:]) for u in units if re.fullmatch(r"C\d+", u["unit"]) and u["candidates"])
        if nums:
            missing = [n for n in range(1, nums[-1] + 1) if n not in nums]
            if missing:
                out.append({"book": c, "kind": "gap", "level": "warn",
                            "text": "No file found for chapter " + ", ".join(map(str, missing)), "paths": []})
        for u in units:
            a = u["accepted"]
            if u["status"] == "newer file than accepted":
                out.append({"book": c, "kind": "newer", "level": "warn",
                            "text": f"{u['label']}: a newer file exists than the accepted one", "paths": [u["newest"]["path"]]})
            if a:
                src = con.execute("SELECT * FROM files WHERE path=?", (a["src_path"],)).fetchone()
                if src is None or not src["present"]:
                    out.append({"book": c, "kind": "accepted-source", "level": "info",
                                "text": f"{u['label']}: the accepted file is no longer at its original place (the vault copy is safe)",
                                "paths": [a["src_path"]]})
                elif src["sha256"] and src["sha256"] != a["sha256"]:
                    out.append({"book": c, "kind": "stale", "level": "warn",
                                "text": f"{u['label']}: the accepted file was edited after acceptance; checks built on it may be stale",
                                "paths": [a["src_path"]]})
    # 7. listings that disagree
    lc = "WHERE code=?" if code else ""
    seen = {}
    for l in con.execute(f"SELECT * FROM listings {lc}", args):
        key = (l["code"], (l["format"] or "").lower().replace("print", "paperback"))
        seen.setdefault(key, []).append(l)
    for (c, fmt), ls in seen.items():
        if len({(x["status"] or "").lower() for x in ls}) > 1 and len({x["source"] for x in ls}) > 1:
            out.append({"book": c, "kind": "listing-conflict", "level": "warn",
                        "text": f"{fmt.title()} listings disagree: " + "; ".join(f"{x['destination']}: {x['status']} ({x['source']})" for x in ls),
                        "paths": []})
    return out


# ---------------------------------------------------------------- decisions
DECISION_SOURCES = ["My decision in this dashboard", "My instruction in a chat (note which one)",
                    "After a review round (note which)", "Imported from an earlier record"]


def _reserve(path, con=None):
    """Never reuse an existing file, or the name of a missing vault copy."""
    candidate = path
    n = 1
    while True:
        if con is None or not con.execute("SELECT 1 FROM accepted WHERE vault_path=? COLLATE NOCASE",
                                          (str(candidate),)).fetchone():
            try:
                candidate.touch(exist_ok=False)
                return candidate
            except FileExistsError:
                pass
        n += 1
        candidate = path.with_name(f"{path.stem} ({n}){path.suffix}")


def accept(con, cfg, file_id: int, evidence: str, who: str = "Jason",
           decision_source: str = DECISION_SOURCES[0], scope: str = "Full text of this part",
           despite_hold: bool = False) -> dict:
    f = con.execute("SELECT * FROM files WHERE id=?", (file_id,)).fetchone()
    if not f:
        raise ValueError("No such file")
    if not f["book"] or not f["unit"]:
        raise ValueError("Tell the program which book and part this file is first.")
    held = con.execute("SELECT * FROM holds WHERE code=? AND cleared_at IS NULL AND (unit IS NULL OR unit='' OR unit=? OR ?='M')",
                       (f["book"], f["unit"], f["unit"])).fetchall()
    if held and not despite_hold:
        raise ValueError(f"{unit_label(f['unit'])} is on hold: " + "; ".join(h["text"] for h in held)
                         + ". Nothing was accepted. Tick 'accept despite the hold' to go ahead anyway.")
    repaired = repair.gate(con, f)                  # an open repair order: only an in-scope version passes
    zip_path, member = (f["path"].split("::", 1) + [None])[:2]
    src = long_path(zip_path)                       # paths of 260+ characters open only in this form on Windows
    if not os.path.exists(src):
        raise ValueError("The file is no longer at that location. Scan again.")
    vault_dir = Path(cfg["_data"]) / "vault" / f["book"] / f["unit"]
    vault_dir.mkdir(parents=True, exist_ok=True)
    stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    # the vault copy's name is shortened if needed so its own path stays openable (the record keeps the full name)
    stem, ext = os.path.splitext(f["name"])
    room = max(20, 235 - len(str(vault_dir)) - len(stamp) - 2 - len(ext))
    dest = vault_dir / f"{stamp} {stem[:room].rstrip(' .')}{ext}"
    if member:                     # a document inside a zip pack
        with zipfile.ZipFile(src) as z:
            data = z.read(member)
        digest = hashlib.sha256(data).hexdigest()
    else:
        digest = sha256(src)
    # What you accept must be what the dashboard showed you (its name, date, words and first line come from the
    # last scan). A file edited since then has different text; scan again and check it before accepting.
    if not f["sha256"]:
        raise ValueError("This file was not read. Scan again and check the text before accepting.")
    if digest != f["sha256"]:
        raise ValueError(f"{f['name']} has changed since the last scan, so it isn't the version shown here. "
                         "Nothing was accepted. Click 'Scan folders now', check the new version, then accept it.")
    dest = _reserve(dest, con)
    if member:
        dest.write_bytes(data)
    else:
        shutil.copy2(src, dest)
    if sha256(str(dest)) != digest:
        dest.unlink(missing_ok=True)
        raise ValueError("The copy did not match the original; nothing was accepted.")
    paras = read_text(str(dest), f["ext"]) or []
    prev = con.execute("SELECT * FROM accepted WHERE code=? AND unit=? AND superseded_at IS NULL",
                       (f["book"], f["unit"])).fetchone()
    if prev:
        con.execute("UPDATE accepted SET superseded_at=? WHERE id=?", (now(), prev["id"]))
    con.execute("INSERT INTO accepted(code,unit,sha256,src_path,src_name,vault_path,first_line,words,accepted_at,by,evidence,"
                "src_mtime,decision_source,scope) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (f["book"], f["unit"], digest, f["path"], f["name"], str(dest), paras[0][:300] if paras else None,
                 len(" ".join(paras).split()) if paras else None, now(), who, evidence or "(no note)",
                 os.path.getmtime(src), decision_source, scope or "Full text of this part"))
    mark_checks_stale(con, f["book"], f"{unit_label(f['unit'])} acceptance changed")
    clearance.mark_recheck(con, f["book"], f["unit"], f"{unit_label(f['unit'])}: newly accepted file {f['name']} ({now()[:10]})")
    handoff.mark_outdated(con, cfg, f["book"], f"{unit_label(f['unit'])}: newly accepted file {f['name']} (sha256 {digest[:12]})")
    outputs.mark_outdated(con, f["book"], f["unit"], digest, f"{unit_label(f['unit'])}: newly accepted file {f['name']}")
    if repaired:
        repair.close(con, *repaired, who=who)
    log(con, who, "accepted version", f"{f['book']} {f['unit']}",
        before=prev["src_name"] if prev else None, after=f"{f['name']} (sha256 {digest[:12]})",
        note=f"{decision_source}; scope: {scope}; {evidence or ''}"
             + (f" · accepted DESPITE hold(s): {'; '.join(h['text'] for h in held)}" if held else ""))
    con.commit()
    return {"vault": str(dest)}


def unaccept(con, code, unit, note, who="Jason", cfg=None):
    prev = con.execute("SELECT * FROM accepted WHERE code=? AND unit=? AND superseded_at IS NULL", (code, unit)).fetchone()
    if prev:
        con.execute("UPDATE accepted SET superseded_at=? WHERE id=?", (now(), prev["id"]))
        mark_checks_stale(con, code, f"{unit_label(unit)} acceptance withdrawn")
        clearance.mark_recheck(con, code, unit, f"{unit_label(unit)}: acceptance withdrawn ({now()[:10]})")
        handoff.mark_outdated(con, cfg, code, f"{unit_label(unit)}: acceptance withdrawn")
        outputs.mark_outdated(con, code, unit, None, f"{unit_label(unit)}: acceptance withdrawn")
        log(con, who, "withdrew acceptance", f"{code} {unit}", before=prev["src_name"], note=note)
        con.commit()


def set_stage(con, code, stage, note, who="Jason"):
    if stage not in STAGES:
        raise ValueError("Unknown stage")
    b = con.execute("SELECT * FROM books WHERE code=?", (code,)).fetchone()
    con.execute("UPDATE books SET stage=?, stage_source=?, stage_date=? WHERE code=?",
                (stage, f"confirmed by {who}", now()[:10], code))
    log(con, who, "stage", code, before=f"{b['stage']} ({b['stage_source']})", after=stage, note=note)
    con.commit()


def set_override(con, path, book, unit, version, note, who="Jason"):
    f = con.execute("SELECT * FROM files WHERE path=?", (path,)).fetchone()
    con.execute("INSERT INTO overrides(path,book,unit,version,doc_type,role,note,at) VALUES(?,?,?,?,?,?,?,?) "
                "ON CONFLICT(path) DO UPDATE SET book=excluded.book, unit=excluded.unit, version=excluded.version, "
                "role=excluded.role, note=excluded.note, at=excluded.at",
                (path, book or None, unit or None, version, None,
                 None if unit else "other", note, now()))
    role = ("manuscript" if unit == "M" else "chapter") if unit else "other"
    con.execute("UPDATE files SET book=?, unit=?, version=?, version_label=CASE WHEN ? IS NULL THEN version_label ELSE ? END, "
                "role=?, override=1, confidence='decided by Jason' WHERE path=?",
                (book or (f["book"] if f else None), unit or None, version, version, f"{unit or ''}v{version}", role, path))
    log(con, who, "identified file", os.path.basename(path), after=f"{book} {unit or '(not a book part)'}", note=note)
    con.commit()


def cleanup_decide(con, item_id, status, note, who="Jason"):
    con.execute("UPDATE cleanup SET status=?, decided_at=?, note=? WHERE id=?", (status, now(), note, item_id))
    log(con, who, "cleanup decision", f"item {item_id}", after=status, note=note)
    con.commit()


# ---------------------------------------------------------------- search
def search(con, q: str, limit=60, book: str | None = None):
    q = q.strip()
    if not q:
        return []
    only, extra = ("AND f.book=? ", [book.upper()]) if book else ("", [])
    if has_fts(con):
        terms = " ".join('"' + t.replace('"', '') + '"' for t in q.split())
        try:
            return con.execute(
                "SELECT f.*, snippet(file_text, 2, '[[', ']]', ' … ', 18) snip FROM file_text "
                f"JOIN files f ON f.path=file_text.path WHERE file_text MATCH ? AND f.present=1 {only}"
                "ORDER BY rank LIMIT ?", [terms] + extra + [limit]).fetchall()
        except sqlite3.OperationalError:
            pass
    like = f"%{q}%"
    return con.execute("SELECT f.*, substr(t.body, max(instr(lower(t.body), lower(?))-80,1), 200) snip "
                       "FROM files f LEFT JOIN file_text t ON t.path=f.path WHERE f.present=1 AND "
                       f"(f.name LIKE ? OR t.body LIKE ?) {only}LIMIT ?", [q, like, like] + extra + [limit]).fetchall()


# ---------------------------------------------------------------- expected parts (chapter list)
def part_code(text) -> str:
    """A typed part code as file names are read: 'c01' -> 'C1'."""
    return re.sub(r"^(C|IL)0+(?=\d+$)", r"\1", (text or "").strip().upper())


def parse_parts(spec: str) -> list[str]:
    """'FM, INT, C1-C15, IL1, CON' -> ['FM','INT','C1',...,'C15','IL1','CON']"""
    out = []
    for tok in re.split(r"[,\s]+", (spec or "").upper()):
        if not tok:
            continue
        tok = part_code(tok)
        m = re.fullmatch(r"C(\d+)-C?(\d+)", tok)
        if m:
            if int(m.group(2)) < int(m.group(1)):
                raise ValueError(f"'{tok}' runs backwards: put the lower chapter first")
            out += [f"C{i}" for i in range(int(m.group(1)), int(m.group(2)) + 1)]
        elif re.fullmatch(r"C\d+|IL\d+|FM|PRO|INT|CON|EPI|AFT|BM|NOTES|BIB|IDX", tok):
            out.append(tok)
        else:
            raise ValueError(f"'{tok}' is not a part code (use FM, PRO, INT, C1-C15, IL1, CON, EPI, AFT, NOTES, BIB, IDX, BM)")
    if len(set(out)) != len(out):
        raise ValueError("A part is listed twice")
    return out


def expected_parts(con, code) -> list[str]:
    return [r["unit"] for r in con.execute("SELECT unit FROM expected_parts WHERE code=? ORDER BY ord", (code,))]


def set_expected_parts(con, code, spec, note=None, who="Jason", cfg=None):
    parts = parse_parts(spec)
    before = expected_parts(con, code)
    con.execute("DELETE FROM expected_parts WHERE code=?", (code,))
    for i, u in enumerate(parts):
        con.execute("INSERT INTO expected_parts(code,unit,ord) VALUES(?,?,?)", (code, u, i))
    mark_checks_stale(con, code, "the book's chapter list changed")
    log(con, who, "set chapter list", code, before=", ".join(before) or None, after=", ".join(parts), note=note)
    if parts != before:                           # packets carry the chapter list
        handoff.mark_outdated(con, cfg, code, "the book's chapter list changed")
        outputs.mark_outdated(con, code, reason="the book's chapter list changed", chapter_list=parts)
    con.commit()
    return parts


# ---------------------------------------------------------------- Publishing Checker
def mark_checks_stale(con, code, reason):
    con.execute("UPDATE checks SET stale_at=?, stale_reason=? WHERE code=? AND stale_at IS NULL", (now(), reason, code))


def set_checker_options(con, code, options):
    options = checker_handoff.validate_options(options)
    row = con.execute("SELECT checker_options FROM books WHERE code=?", (code,)).fetchone()
    if row is None:
        raise ValueError("No such book.")
    before = row["checker_options"]
    after = json.dumps(options, ensure_ascii=False, sort_keys=True) if options else None
    if before != after:
        con.execute("UPDATE books SET checker_options=? WHERE code=?", (after, code))
        mark_checks_stale(con, code, "Publishing Checker options changed")
        log(con, "Jason", "set Publishing Checker options", code, before=before, after=after)
        con.commit()
    return options


def check_state(con, chk) -> dict:
    """A check is current only if every accepted file it used is still the accepted one."""
    if chk is None:
        return {"state": "none"}
    if chk["stale_at"]:
        return {"state": "stale", "why": chk["stale_reason"]}
    try:
        inp = json.loads(chk["inputs"] or "{}")
    except ValueError:
        inp = {}
    try:
        options = checker_handoff.book_options(con, chk["code"])
        evidence = inp.get("checker_handoff", {})
        if evidence.get("options", {}) != options:
            return {"state": "stale", "why": "Publishing Checker options changed since this check ran"}
        if evidence:
            from .security import bounded_read, connection_config, contained
            manifest = contained(Path(connection_config(con)["_data"]) / "vault", inp["manifest"])
            if hashlib.sha256(bounded_read(manifest)).hexdigest() != evidence["manifest_sha256"]:
                return {"state": "stale", "why": "the recorded Checker manifest changed"}
    except (KeyError, OSError, TypeError, ValueError, AttributeError):
        return {"state": "stale", "why": "the Checker options or run manifest could not be verified"}
    now_acc = {r["unit"]: r["sha256"] for r in con.execute(
        "SELECT unit, sha256 FROM accepted WHERE code=? AND superseded_at IS NULL", (chk["code"],))}
    used = {p["unit"]: p["sha256"] for p in inp.get("parts", [])}
    if used != now_acc:
        return {"state": "stale", "why": "accepted files changed since this check ran"}
    return {"state": "current"}


def check_coverage(c) -> str:
    """"full", "limited" or "unknown" for a stored Publishing Checker run. New runs record it; for runs stored before it was
    recorded (when "certified" was decided from the exit status alone) the saved report's last RESULT line is read instead."""
    try:
        inputs = json.loads(c["inputs"] or "{}")
    except (TypeError, ValueError):
        inputs = {}
    if inputs.get("coverage") in ("full", "limited", "none"):
        return {"none": "unknown"}.get(inputs["coverage"], inputs["coverage"])
    try:
        from .security import bounded_read, local_path
        # (0.4.6) the path comes from the record (a restored backup could hold any path): a network or device path is
        # never opened (on Windows, opening \\host\share can send the account's credentials), and the read is bounded
        text = bounded_read(local_path(c["report_path"]), 5 * 1024 * 1024).decode("utf-8", errors="replace")
    except (OSError, TypeError, ValueError):
        return "unknown"
    _, cov = interpret_checker(c["exit_code"] if c["exit_code"] is not None else 99, text)
    return {"none": "unknown"}.get(cov, cov)


def report_present(c) -> bool:
    """Whether a stored check's report is still there (a local path only; a network path is never touched)."""
    try:
        from .security import filesystem_path, local_path
        return filesystem_path(local_path(c["report_path"])).is_file()
    except (OSError, TypeError, ValueError):
        return False


def check_summary(c) -> str:
    """A stored Publishing Checker result as it should be read today. A check saved before 0.4.5 could be marked
    certified (exit 0) although its report says PASS (LIMITED COVERAGE): it is shown as such, never as a plain PASS."""
    cov = check_coverage(c)
    if c["certified"] and cov == "limited":
        return ("PASS (LIMITED COVERAGE) - NOT CERTIFIED (saved as certified by an earlier version; its report shows "
                "that some content was not checked)")
    if c["certified"] and cov != "full":
        return (f"{c['result']} (saved by an earlier version; " + ("its report has no readable result line, so open it to confirm)"
                if report_present(c) else "its report is no longer there, so run the check again to know)"))
    if c["certified"]:
        return f"{c['result']} - certified complete (full pass)"
    return c["result"]


def latest_check(con, code):
    chk = con.execute("SELECT * FROM checks WHERE code=? ORDER BY id DESC LIMIT 1", (code,)).fetchone()
    return chk, check_state(con, chk)


def build_manifest(con, cfg, code: str) -> dict:
    from .security import accepted_bytes, contained, vault_path
    book = con.execute("SELECT * FROM books WHERE code=?", (code,)).fetchone()
    acc = {r["unit"]: r for r in con.execute("SELECT * FROM accepted WHERE code=? AND superseded_at IS NULL", (code,))}
    expected = expected_parts(con, code)
    problems, chapters = [], []
    if expected:
        order = expected
        missing = [u for u in expected if u not in acc]
        if missing:
            problems.append("Parts on the chapter list but not accepted yet: " + ", ".join(unit_label(u) for u in missing))
        extra = [u for u in acc if u not in expected and u not in ("M", "COVER", "OUTLINE")]
        if extra:
            problems.append("Accepted parts that are not on the chapter list: " + ", ".join(unit_label(u) for u in extra))
    else:
        order = sorted([u for u in acc if u not in ("M", "COVER", "OUTLINE")], key=unit_key)
        problems.append("No chapter list is set for this book, so the program cannot know that every part is included. "
                        "Set the chapter list on the book page.")
    base = contained(Path(cfg["_data"]) / "vault", Path(cfg["_data"]) / "vault" / code)
    for u in order:
        a = acc.get(u)
        if not a:
            continue
        try:
            source_path = vault_path(con, a, cfg)
            accepted_bytes(con, a, cfg)
        except (ValueError, OSError) as exc:
            problems.append(f"{unit_label(u)}: accepted file could not be verified: {exc}")
            continue
        ext = source_path.suffix.lower()
        if ext not in (".docx", ".txt"):
            problems.append(f"{unit_label(u)}: accepted file is {ext}; the Publishing Checker reads only .docx and .txt")
            continue
        if re.match(r"IL\d+", u) and not expected:
            problems.append(f"{unit_label(u)}: interlude position is not known without a chapter list, so it was left out")
            continue
        heading = (a["first_line"] or "").strip()
        if not heading:
            problems.append(f"{unit_label(u)}: accepted file has no first line to use as the heading")
            continue
        chapters.append({"heading": heading, "source": os.path.relpath(source_path, base).replace("\\", "/"),
                         "protected": False})
    heads = [c["heading"] for c in chapters]
    dups = {h for h in heads if heads.count(h) > 1}
    if dups:
        problems.append("Two accepted parts start with the same heading: " + "; ".join(dups))
    found_ch = sorted(int(u["unit"][1:]) for u in book_units(con, code) if re.fullmatch(r"C\d+", u["unit"]))
    not_acc = [n for n in found_ch if f"C{n}" not in acc and (not expected or f"C{n}" in expected)]
    if not_acc and not expected:
        problems.append("Chapters found but not accepted yet: " + ", ".join(map(str, not_acc)))
    manifest = {"manifest_version": 1, "title": f"{book['title']} ({code}), accepted parts as of {now()}",
                "sources_include_heading": True, "chapters": chapters,
                **checker_handoff.book_options(con, code)}
    base.mkdir(parents=True, exist_ok=True)
    path = base / "publishing-checker-manifest.json"
    path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    log(con, "program", "built Publishing Checker manifest", code,
        note=f"{len(chapters)} parts; {len(problems)} problem(s)")
    con.commit()
    return {"path": str(path), "chapters": len(chapters), "problems": problems}


def interpret_checker(returncode: int, report_text: str, stdout: str = "", stderr: str = "") -> tuple[str, str]:
    """Read Publishing Checker's result. Its exit status is 0 for BOTH "PASS" and "PASS (LIMITED COVERAGE)", so the exit status alone
    can't say whether everything was checked. The documented contract is: exit 0 = a PASS of either kind, 1 = differences, 2 = error,
    and the report's last line is exactly one of RESULT: PASS / RESULT: PASS (LIMITED COVERAGE) / RESULT: DIFFERENCES / RESULT: ERROR.
    Returns (result text, coverage) where coverage is "full" (a plain PASS, nothing left unchecked), "limited", or "none".
    Anything this does not recognize is NOT a pass: it fails closed.
    (0.4.6) Only the saved report's own last line can make a pass. What the checker printed may name a result that is not a
    pass, but a PASS seen only there is not taken. And exit 1 is DIFFERENCES only when the checker says so: a Python program
    that crashes also exits 1, and a crash must not be reported as "the manuscript differs"."""
    def last_line(text):
        lines = [x.strip() for x in (text or "").splitlines() if x.strip()]
        return lines[-1][len("RESULT:"):].strip() if lines and lines[-1].startswith("RESULT:") else None
    def last_result(text):
        for line in reversed([x.strip() for x in (text or "").splitlines() if x.strip()]):
            if line.startswith("RESULT:"):
                return line[len("RESULT:"):].strip()
        return None
    reported, printed = last_line(report_text), last_result(stdout)
    said = reported or (printed if printed not in ("PASS",) else None)
    why = next((ln.strip() for ln in reversed((stderr or "").splitlines()) if ln.strip()), "")
    if returncode == 1:
        if said == "DIFFERENCES":
            return ("DIFFERENCES", "none")
        if said:
            return (f"ERROR - exit status 1 but the report says {said!r}", "none")
        return ("ERROR - CHECKER FAILED: Publishing Checker stopped without reporting differences (exit status 1"
                + (f": {why[:200]}" if why else "") + "). Nothing was compared; run the check again.", "none")
    if returncode == 2:
        return ("ERROR - CHECK INCOMPLETE", "none")
    if returncode != 0:
        return (f"ERROR (exit {returncode})", "none")
    if said == "PASS":
        return ("PASS", "full")
    if said == "PASS (LIMITED COVERAGE)":
        return ("PASS (LIMITED COVERAGE)", "limited")
    if printed == "PASS" and not reported:
        return ("ERROR - CHECK INCOMPLETE: the checker printed RESULT: PASS, but its saved report does not end with a result line, "
                "so this is not treated as a pass", "none")
    return (f"ERROR - CHECK INCOMPLETE: exit status 0 but the report's result line was {said!r}, so this is not treated as a pass"
            if said else "ERROR - CHECK INCOMPLETE: exit status 0 but no RESULT line was found in the report, so this is not treated as a pass", "none")


def run_check(con, cfg, code: str) -> dict:
    man = build_manifest(con, cfg, code)
    m = con.execute("SELECT * FROM accepted WHERE code=? AND unit='M' AND superseded_at IS NULL", (code,)).fetchone()
    if not m:
        return {"result": "NOT RUN", "message": "Accept the full manuscript (unit M) first; the check compares it with the accepted chapters.", **man}
    from .security import accepted_bytes, vault_path
    try:
        manuscript_path = vault_path(con, m, cfg)
        accepted_bytes(con, m, cfg)
    except (ValueError, OSError) as exc:
        return {"result": "NOT RUN", "message": f"The accepted manuscript could not be verified: {exc}", **man}
    checker = cfg.get("publishing_checker_dir")
    options = checker_handoff.book_options(con, code)
    package = None
    manifest_sha256 = None
    handoff_evidence = None
    if options:
        try:
            package = checker_handoff.pinned_package(cfg)
            frozen, manifest_sha256 = checker_handoff.freeze_manifest(cfg, man["path"], options)
            man["path"] = str(frozen)
        except (OSError, TypeError, ValueError) as exc:
            return {"result": "NOT RUN", "message": str(exc), **man}
    elif not checker or not os.path.isdir(os.path.join(checker, "publishing_checker")):
        return {"result": "NOT RUN", "message": f"Publishing Checker not found at {checker}", **man}
    reports = Path(cfg["_data"]) / "reports"
    reports.mkdir(parents=True, exist_ok=True)
    if os.name == "posix":
        # Publishing Checker saves a report only into a folder no other account can change (its reports quote the
        # manuscript). A folder created under a group-writable umask would make every check fail to save.
        os.chmod(reports, 0o700)
    base_name = f"{code} checker {_dt.datetime.now().strftime('%Y%m%d-%H%M%S')}"
    rpt, k = reports / f"{base_name}.txt", 2
    while rpt.exists():
        rpt, k = reports / f"{base_name} ({k}).txt", k + 1
    if package is not None:
        try:
            proc, handoff_evidence = checker_handoff.run_pinned(
                package, Path(man["path"]), manifest_sha256, options, manuscript_path, rpt)
            if checker_handoff.book_options(con, code) != options:
                raise ValueError("Checker options changed while the check was running.")
        except (OSError, TypeError, ValueError, subprocess.TimeoutExpired) as exc:
            return {"result": "NOT CERTIFIED", "certified": False, "message": str(exc), **man}
    else:
        proc = subprocess.run([sys.executable, "-m", "publishing_checker", man["path"], str(manuscript_path), "--save-report", str(rpt)],
                              cwd=checker, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600,
                              env=dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1"))   # Windows pipes are not UTF-8
    report_text = ""
    try:
        report_text = rpt.read_text(encoding="utf-8", errors="replace")
    except OSError:
        pass
    raw, coverage = interpret_checker(proc.returncode, report_text, proc.stdout, proc.stderr)
    saved = rpt.exists()
    if proc.returncode == 2 and not saved and "REPORT NOT SAVED" in (proc.stderr or ""):
        # The comparison ran but its report could not be written (exit 2, so never a pass). Say that, with the checker's
        # own reason, instead of "check incomplete" and a link to a report that does not exist.
        why = next((ln.split("REPORT NOT SAVED:", 1)[1].strip() for ln in proc.stderr.splitlines() if "REPORT NOT SAVED:" in ln), "")
        raw = ("ERROR - REPORT NOT SAVED: Publishing Checker ran the comparison but could not save its report"
               + (f" ({why})" if why else "") + f". Nothing is certified without a saved report. Check the reports folder "
               f"{reports} (it must be a folder only your account can change), then run the check again.")
    # Certified means: a FULL pass (not limited coverage), and every part on the chapter list was included.
    certified = coverage == "full" and not man["problems"]
    if coverage == "full" and man["problems"]:
        result = "NOT CERTIFIED: text matches the parts checked, but the inputs are incomplete"
    elif coverage == "limited":
        result = ("PASS (LIMITED COVERAGE) - NOT CERTIFIED: the supported text matches, but some content in the files was not checked"
                  + ("; the inputs are also incomplete" if man["problems"] else "") + ". See the report.")
    else:
        result = raw
    inputs = {"manifest": man["path"], "manuscript": m["vault_path"], "manuscript_sha256": m["sha256"],
              "checker_result": raw, "coverage": coverage, "expected_parts": expected_parts(con, code),
              "parts": [dict(unit=a["unit"], sha256=a["sha256"]) for a in con.execute(
                  "SELECT unit, sha256 FROM accepted WHERE code=? AND superseded_at IS NULL", (code,))]}
    if handoff_evidence is not None:
        inputs["checker_handoff"] = handoff_evidence
    mark_checks_stale(con, code, "a newer check was run")
    con.execute("INSERT INTO checks(code,kind,at,result,exit_code,report_path,inputs,certified,problems) VALUES(?,?,?,?,?,?,?,?,?)",
                (code, "Publishing Checker", now(), result, proc.returncode, str(rpt), json.dumps(inputs),
                 1 if certified else 0, json.dumps(man["problems"])))
    log(con, "program", "ran Publishing Checker", code, after=result,
        note="Text comparison only. A PASS is not publication approval.")
    con.commit()
    return {"result": result, "certified": certified, "coverage": coverage, "report": str(rpt) if saved else None,
            "stdout": proc.stdout[-4000:],
            "stderr": proc.stderr[-2000:], **man}


# ---------------------------------------------------------------- export
def export(con, cfg) -> dict:
    out = Path(cfg["_export"])
    (out / "books").mkdir(parents=True, exist_ok=True)
    rev = int(meta_get(con, "export_revision", 0)) + 1
    stamp = _dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    head = (f"_Exported {stamp} (Arizona time) · revision {rev} · Book Command Center._  \n"
            f"_Last folder scan: {meta_get(con, 'last_scan', 'never')}. A listing here is not proof that a file is "
            f"accessible. Stages marked 'imported, unconfirmed' come from the Oct 5 Book Catalog and have not been "
            f"confirmed by Jason in this program._\n")
    lines = ["# Jason Moon Book Catalog (live)", "", head, "", "| Code | Book | Stage | Accepted parts | Open flags | Where |",
             "|---|---|---|---|---|---|"]
    allflags = flags(con)
    for b in con.execute("SELECT * FROM books ORDER BY COALESCE(catalog_no,999), title"):
        units = book_units(con, b["code"])
        acc = sum(1 for u in units if u["accepted"])
        fl = sum(1 for f in allflags if f["book"] == b["code"] and f["level"] == "warn")
        from .access import folders as _folders
        where = " / ".join(f"{'iCloud' if f['root_kind'] == 'icloud' else 'Dropbox'}: {f['rel']} ({f['state']})"
                           for f in _folders(con, b["code"])) or "no folder registered"
        stage = b["stage"] + ("" if (b["stage_source"] or "").startswith("confirmed") else " (imported, unconfirmed)")
        scanned = "" if units else " (folders not scanned yet)"
        lines.append(f"| {b['code']} | {b['title']} | {stage} | {acc} of {len(units)}{scanned} | {fl} | {where} |")
        _book_page(con, b, units, [f for f in allflags if f["book"] == b["code"]], out / "books" / f"{b['code']}.md", head)
    (out / "CATALOG.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    meta_set(con, "export_revision", rev)
    log(con, "program", "exported catalog", str(out), after=f"revision {rev}")
    con.commit()
    return {"dir": str(out), "revision": rev}


def _book_page(con, b, units, fl, path: Path, head: str):
    from .access import folders as _folders
    L = [f"# {b['code']} — {b['title']}", ""]
    if b["subtitle"]:
        L += [f"_{b['subtitle']}_", ""]
    L += [head, "", f"**Stage:** {b['stage']} ({b['stage_source']}, {b['stage_date']})  ",
          "**Folders:** " + ("; ".join(f"{'iCloud' if f['root_kind'] == 'icloud' else 'Dropbox'}: {f['rel']} ({f['state']})"
                                         for f in _folders(con, b['code'])) or "none registered"), ""]
    if units:
        L += ["## Parts", "", "| Part | Title | Accepted file | Newest file found | Status |", "|---|---|---|---|---|"]
        for u in units:
            a = u["accepted"]
            n = u["newest"]
            L.append(f"| {u['label']} | {u['title'] or ''} | {a['src_name'] + ' (' + a['accepted_at'][:10] + ')' if a else '—'} | "
                     f"{n['name'] + ' (' + fmt_time(n['mtime'])[:10] + ')' if n else '—'} | {u['status']} |")
        L.append("")
    ls = con.execute("SELECT * FROM listings WHERE code=?", (b["code"],)).fetchall()
    if ls:
        L += ["## Editions and stores", "", "| Format | Store | Status | ID / link | Evidence date | Source |", "|---|---|---|---|---|---|"]
        for l in ls:
            L.append(f"| {l['format']} | {l['destination']} | {l['status']} | {l['platform_id'] or ''} | {l['evidence_date'] or ''} | {l['source']} |")
        L.append("")
    chk, st = latest_check(con, b["code"])
    if chk:
        stale = f" **OUT OF DATE: {st['why']}**" if st["state"] == "stale" else ""
        L += [f"**Last Publishing Checker run:** {check_summary(chk)} on {chk['at']} (text comparison only; not publication approval).{stale}", ""]
    warn = [f for f in fl if f["level"] == "warn"]
    if warn:
        L += ["## Open flags", ""] + [f"- {f['text']}" + (f" — {os.path.basename(f['paths'][0])}" if f["paths"] else "") for f in warn] + [""]
    path.write_text("\n".join(L), encoding="utf-8")


# ---------------------------------------------------------------- backup
def backup(con, cfg, reason="manual") -> str:
    d = Path(cfg["_data"]) / "backups"
    d.mkdir(parents=True, exist_ok=True)
    # Vault files never change once written, so the mirror only copies new ones, and one an interrupted backup cut short.
    vault, mirror = Path(cfg["_data"]) / "vault", d / "vault-mirror"
    if vault.exists():
        accepted = {(PureWindowsPath(*PureWindowsPath(r[0]).parts[-3:]), r[1])      # CODE, UNIT, file name
                    for r in con.execute("SELECT vault_path, sha256 FROM accepted")}
        for src in vault.rglob("*"):
            if src.is_file():
                dst = mirror / src.relative_to(vault)
                # a vault file that is itself damaged, or holds another accepted file, never replaces a good mirror copy
                key = PureWindowsPath(*src.parts[-3:])
                if not dst.exists() or ((key, sha256(str(dst))) not in accepted
                                        and (key, sha256(str(src))) in accepted):
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    part = dst.with_name(".part")
                    shutil.copy2(src, part)
                    os.replace(part, dst)
    dest = _reserve(d / f"bookcc {_dt.datetime.now().strftime('%Y%m%d-%H%M%S')} {reason}.db")
    con.commit()
    b = sqlite3.connect(str(dest))
    con.backup(b)
    # The search text is derived data (it is read again from the files), and across the whole catalog it is most
    # of the database. Leaving it out keeps each backup small; a restore rebuilds it at the next scan.
    try:
        b.execute("DROP TABLE IF EXISTS file_text")
        b.execute("INSERT INTO meta(key,value) VALUES('text_index','left out of this backup') "
                  "ON CONFLICT(key) DO UPDATE SET value=excluded.value")
        b.commit()
        b.execute("VACUUM")
    except sqlite3.Error:
        pass                                    # a full copy is still a good backup
    b.close()
    for old in backup_plan(cfg)["remove"]:
        old.unlink(missing_ok=True)
    return str(dest)


AUTO_BACKUP = re.compile(r"bookcc (\d{8}-\d{6}) before-scan\.db")      # exactly the name backup() gives them
# (0.4.6) both restore paths add microseconds (-%f) to the time, so the copies were never matched and never pruned
RESTORE_COPY = re.compile(r"bookcc (?:(\d{8}-\d{6}(?:-\d{6})?) before-restore|before restore (\d{8}-\d{6}(?:-\d{6})?))\.db")


def backup_plan(cfg, keep_recent=20, keep_weeks=26, keep_restores=10) -> dict:
    """Which database backups to keep. Automatic ones (made before each scan, named exactly as the program names
    them): the newest `keep_recent`, and the
    newest of each of the last `keep_weeks` weeks, so a mistake noticed weeks later can still be undone even when the
    program is started many times a day. Copies kept before a restore: the newest `keep_restores`. Backups Jason made
    (Back up now), copies or renamed backups, update backups (.zip) and the vault mirror are never removed, and a name
    the program did not make (or with an impossible date) is left alone. Changes nothing."""
    d = Path(cfg["_data"]) / "backups"
    files = [p for p in d.iterdir() if p.is_file()] if d.is_dir() else []
    auto, restores = [], []
    for p in files:
        r = RESTORE_COPY.fullmatch(p.name)
        if r:
            restores.append((r.group(1) or r.group(2), p))
            continue
        m = AUTO_BACKUP.fullmatch(p.name)
        if m:
            try:
                _dt.datetime.strptime(m.group(1), "%Y%m%d-%H%M%S")
            except ValueError:
                continue                                 # not a date: not one of ours
            auto.append((m.group(1), p))
    auto.sort(reverse=True)
    restores.sort(reverse=True)
    keep = {p for _, p in auto[:keep_recent]}
    weeks, cutoff = set(), _dt.datetime.now() - _dt.timedelta(weeks=keep_weeks)
    for stamp, p in auto:                                # newest first: the first seen in a week is that week's newest
        when = _dt.datetime.strptime(stamp, "%Y%m%d-%H%M%S")
        week = tuple(when.isocalendar()[:2])
        if when >= cutoff and week not in weeks:
            weeks.add(week)
            keep.add(p)
    remove = [p for _, p in auto if p not in keep] + [p for _, p in restores[keep_restores:]]
    return {"files": len(files), "bytes": sum(p.stat().st_size for p in files), "automatic": len(auto),
            "remove": remove}


def verify(con, cfg) -> dict:
    """Prove the record is whole: database integrity, and every accepted file present in the vault
    with the fingerprint recorded when it was accepted (restoring it from the backup mirror if needed)."""
    out = {"database": con.execute("PRAGMA integrity_check").fetchone()[0], "accepted": 0, "ok": 0,
           "restored_from_mirror": [], "problems": []}
    vault, mirror = Path(cfg["_data"]) / "vault", Path(cfg["_data"]) / "backups" / "vault-mirror"
    for a in con.execute("SELECT * FROM accepted"):
        out["accepted"] += 1
        from .security import vault_path, contained
        try:
            p = vault_path(con, a, cfg)
        except (ValueError, OSError):
            out['problems'].append(f"{a['code']} {a['unit']}: vault location is outside this library")
            continue
        if not p.exists() or sha256(str(p)) != a["sha256"]:
            try:
                m = contained(mirror, mirror / p.relative_to(vault))
            except ValueError:
                m = None
            if m and m.exists() and sha256(str(m)) == a["sha256"]:
                p.parent.mkdir(parents=True, exist_ok=True)
                if p.exists():                  # damaged: kept beside the good copy
                    os.replace(p, p.with_name(f"{p.name}.damaged-{_dt.datetime.now().strftime('%Y%m%d-%H%M%S-%f')}"))
                shutil.copy2(m, p)
                out["restored_from_mirror"].append(str(p))
            elif not p.exists():
                out["problems"].append(f"{a['code']} {a['unit']}: vault copy missing ({p})")
                continue
        if sha256(str(p)) != a["sha256"]:
            out["problems"].append(f"{a['code']} {a['unit']}: vault copy does not match its recorded fingerprint")
            continue
        out["ok"] += 1
    log(con, "program", "verified record", "vault and database",
        after=f"{out['ok']} of {out['accepted']} accepted files verified; database {out['database']}",
        note="; ".join(out["problems"]) or None)
    con.commit()
    return out


def _revision_of(db) -> int:
    c = sqlite3.connect(str(db))
    try:
        return c.execute("SELECT COALESCE(MAX(id), 0) FROM events").fetchone()[0]
    except sqlite3.Error:
        return 0
    finally:
        c.close()


def keep_revision_rising(db, rev_before: int, note: str):
    """After a restore, the history entry for it is numbered after everything the replaced record had, so the record
    revision never goes backwards and an AI holding "changes since N" can't miss what comes after the restore."""
    c = sqlite3.connect(str(db))
    try:
        rid = max(rev_before, c.execute("SELECT COALESCE(MAX(id), 0) FROM events").fetchone()[0]) + 1
        c.execute("INSERT INTO events(id,at,who,action,target,note) VALUES(?,?,?,?,?,?)",
                  (rid, now(), "Jason", "restored from a backup", "record", note))
        c.commit()
    except sqlite3.Error:
        pass                                    # a backup without a history table: nothing to keep in order
    finally:
        c.close()


def _validate_backup_db(con, cfg=None):
    """Accept a BCC database, including older versions, before replacing any record."""
    ok = con.execute("PRAGMA integrity_check").fetchone()[0]
    if ok != "ok":
        raise ValueError(f"Backup failed its integrity check: {ok}")
    required = {
        "meta": {"key", "value"}, "books": {"code", "title"},
        "files": {"path", "sha256"}, "accepted": {"code", "unit", "sha256", "vault_path"},
        "events": {"id", "at", "who", "action", "target", "note"},
    }
    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    for table, columns in required.items():
        if table not in tables or not columns.issubset({r[1] for r in con.execute(f'PRAGMA table_info("{table}")')}):
            raise ValueError("This file is not a Book Command Center backup.")
    if con.execute("SELECT 1 FROM sqlite_master WHERE type IN ('trigger','view') LIMIT 1").fetchone():
        raise ValueError('Backup contains unexpected database triggers or views.')
    if cfg:
        from .security import contained
        vault = Path(cfg['_data']) / 'vault'
        for row in con.execute('SELECT vault_path FROM accepted'):
            contained(vault, row[0])


def _relocate_vault(con, cfg):
    """A backup from another data folder (the program was moved, or this is a new PC): point each accepted file at its own
    copy in this vault or its mirror. Only a file with the recorded fingerprint counts; anything else is left to be refused."""
    from .security import contained
    vault = Path(cfg["_data"]) / "vault"
    for path, digest in con.execute("SELECT vault_path, sha256 FROM accepted").fetchall():
        try:
            contained(vault, path)
            continue
        except (ValueError, OSError):
            tail = PureWindowsPath(path).parts[-3:]             # CODE, UNIT, file name
        if len(tail) < 3 or ".." in tail or PureWindowsPath(*tail).anchor:
            continue
        copies = (vault.joinpath(*tail), Path(cfg["_data"]) / "backups" / "vault-mirror" / Path(*tail))
        if any(p.is_file() and sha256(str(p)) == digest for p in copies):
            con.execute("UPDATE accepted SET vault_path=? WHERE vault_path=?", (str(copies[0]), path))
    con.commit()


def restore(cfg, backup_file: str) -> str:
    data = Path(cfg["_data"])
    src = Path(backup_file)
    if not src.is_file():
        raise ValueError("Backup file not found")
    live = data / "bookcc.db"
    if src.resolve() == live.resolve():
        raise ValueError("Choose a separate backup file, not the current database.")
    safety = data / "backups" / f"bookcc {_dt.datetime.now().strftime('%Y%m%d-%H%M%S-%f')} before-restore.db"
    stage = None
    try:
        with closing(sqlite3.connect(src.resolve().as_uri() + "?mode=ro", uri=True)) as incoming:
            _validate_backup_db(incoming)
            data.mkdir(parents=True, exist_ok=True)
            fd, name = tempfile.mkstemp(prefix='.restore-', suffix='.db', dir=data)
            os.close(fd)
            stage = Path(name)
            with closing(sqlite3.connect(stage)) as staged:
                incoming.backup(staged)
                _relocate_vault(staged, cfg)
                _validate_backup_db(staged, cfg)
        rev = _revision_of(live) if live.is_file() else 0
        keep_revision_rising(stage, rev, f"restored the record from the backup {src.name}")
        with closing(sqlite3.connect(stage)) as staged:
            if not staged.execute("SELECT 1 FROM sqlite_master WHERE name='file_text'").fetchone():
                staged.execute("INSERT INTO meta(key,value) VALUES('reindex_text','1') ON CONFLICT(key) DO UPDATE SET value=excluded.value")
                staged.commit()
            _validate_backup_db(staged)
        if live.exists():
            safety.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(live.resolve().as_uri() + "?mode=ro", uri=True)) as current:
                with closing(sqlite3.connect(safety)) as saved:
                    current.backup(saved)
                    _validate_backup_db(saved)
        # SQLite's backup transaction publishes atomically and cooperates with the application's
        # open connection. Replacing the filename is not safe for a live SQLite connection/WAL.
        with closing(sqlite3.connect(stage.resolve().as_uri() + "?mode=ro", uri=True)) as checked:
            with closing(sqlite3.connect(live)) as current:
                checked.backup(current)
    finally:
        if stage is not None:
            stage.unlink(missing_ok=True)
    return str(safety)
