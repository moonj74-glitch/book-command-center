"""Outputs built from accepted parts (0.4.9): the assembled manuscript (.txt and .docx) and the listening ZIP.

Each output records the exact accepted version of every part it was built from (output_parts). Its identity
(fingerprint) is the kind, the format version and the ordered (part, accepted fingerprint) pairs, so building again
from unchanged parts reuses the existing output instead of making a new one. When an accepted part changes, every
output built from the old version is marked out of date and its approval lapses; it is never carried forward.
Outputs are written only to data/outputs/<CODE>/, verified, and recorded only after the check passes.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import tempfile
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

from . import scan
from .db import log, now
from .security import accepted_bytes, contained, filesystem_path

FORMAT_VERSION = 2          # 2 (0.4.21): the listening ZIP's names follow the Book Guide, and it holds only the parts
KINDS = {"manuscript_txt": "Manuscript (.txt)", "manuscript_docx": "Manuscript (.docx)", "listening_zip": "Listening ZIP"}
NOT_TEXT_PARTS = ("M", "COVER", "OUTLINE")          # never parts of an assembly (as in the checker manifest)
_ZIP_DATE = (1980, 1, 1, 0, 0, 0)                   # fixed member dates make the same parts give the same bytes


def out_dir(cfg, code) -> Path:
    base = Path(cfg["_data"]) / "outputs"
    return contained(base, base / code)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _labels():
    from .logic import unit_label
    return unit_label


def _expected(con, code):
    return [r["unit"] for r in con.execute("SELECT unit FROM expected_parts WHERE code=? ORDER BY ord", (code,))]


def readiness(con, code) -> dict:
    """The accepted parts an output would be built from, in chapter-list order, and every reason it can't be built.
    Read-only: the dashboard shows it on GET."""
    label = _labels()
    expected = _expected(con, code)
    acc = {r["unit"]: r for r in con.execute("SELECT * FROM accepted WHERE code=? AND superseded_at IS NULL", (code,))}
    problems = []
    if not expected:
        problems.append("No chapter list is set for this book. Set it below, so the program knows every part and their order.")
    missing = [u for u in expected if u not in acc]
    if missing:
        problems.append("Parts on the chapter list but not accepted yet: " + ", ".join(label(u) for u in missing))
    extra = sorted(u for u in acc if u not in expected and u not in NOT_TEXT_PARTS)
    if expected and extra:
        problems.append("Accepted parts that are not on the chapter list: " + ", ".join(label(u) for u in extra)
                        + ". Add them to the chapter list or withdraw their acceptance, so nothing is left out silently.")
    held = con.execute("SELECT unit, text FROM holds WHERE code=? AND cleared_at IS NULL", (code,)).fetchall()
    for h in held:
        if not h["unit"] or h["unit"] == "M" or h["unit"] in expected:
            problems.append(f"Hold on {label(h['unit']) if h['unit'] else 'the whole book'}: {h['text']}")
    parts = [{"ord": i + 1, "unit": u, "accepted": acc[u]} for i, u in enumerate(expected) if u in acc]
    words = [p["accepted"]["words"] for p in parts]
    return {"expected": expected, "parts": parts, "problems": problems,
            "words": sum(w or 0 for w in words), "words_unknown": [p["unit"] for p in parts if p["accepted"]["words"] is None]}


def fingerprint(kind, parts) -> str:
    ident = {"kind": kind, "format": FORMAT_VERSION, "parts": [[p["unit"], p["accepted"]["sha256"]] for p in parts]}
    if kind == "listening_zip":                        # member names and the manifest come from these too
        ident["labels"] = [[p["accepted"]["src_name"], p["accepted"]["first_line"], p["accepted"]["words"]] for p in parts]
    else:
        ident["extract"] = scan.EXTRACT_VERSION        # text kinds depend on how the text is read
    return _sha(json.dumps(ident, sort_keys=True, separators=(",", ":")).encode("utf-8"))


def _safe(text, room=60) -> str:
    text = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", text or "")
    return re.sub(r"\s+", " ", text).strip(" .")[:room].rstrip(" .")


def _member_name(p, total) -> str:
    """Jason's listening ZIP rule (Book Guide v1.21): "01 - " before the file's own standard name, numbered in reading
    order over every part, front and back matter too, all to the same width ("001 - " from 100 parts)."""
    a = p["accepted"]
    stem, ext = os.path.splitext(a["src_name"] or "")
    stem = re.sub(r"\s*\(\d{1,2}\)$", "", stem)                       # "(1)" of a repeat download
    if not re.match(re.escape(f"{a['code']} {p['unit']}") + r"(?:v\d+)?(?= |$)", stem):
        title = _safe(a["first_line"]) or _safe(stem)
        stem = f"{a['code']} {p['unit']}" + (f" - {title}" if title else "")
    return f"{p['ord']:0{max(2, len(str(total)))}d} - {_safe(stem, 110)}{ext.lower()}"


def _zip_bytes(members, comment=b"") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.comment = comment
        for name, data in members:
            info = zipfile.ZipInfo(name, _ZIP_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            z.writestr(info, data)
    return buf.getvalue()


def _part_text(p, data) -> list[str]:
    ext = os.path.splitext(p["accepted"]["src_name"] or "")[1].lower()
    paras = scan.text_from_bytes(data, ext)
    if not paras:
        raise ValueError(f"{_labels()(p['unit'])}: no text could be read from the accepted file ({p['accepted']['src_name']}). "
                         "A manuscript is assembled only from text documents (.docx, .txt, .md, .epub, .pdf).")
    return paras


def _left_out(p, data) -> list[str]:
    """What an assembly of text does not carry from this part, so nothing is dropped silently."""
    label = _labels()(p["unit"])
    ext = os.path.splitext(p["accepted"]["src_name"] or "")[1].lower()
    if ext in (".txt", ".md"):
        return []
    if ext != ".docx":
        return [f"{label}: only the text of this {ext} file is included (no layout, images or notes)."]
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            names = z.namelist()
            doc = z.read("word/document.xml")
            notes = {n: z.read(n) for n in ("word/footnotes.xml", "word/endnotes.xml") if n in names}
    except (zipfile.BadZipFile, KeyError, OSError):
        return []
    out = []
    if any(n.startswith("word/media/") for n in names):
        out.append(f"{label}: has pictures, which are not included.")
    for n, xml in notes.items():
        # ids -1 and 0 are Word's separator entries; a real note has a positive id
        if re.search(rb'<w:(?:footnote|endnote)\b[^>]*w:id="[1-9]', xml):
            out.append(f"{label}: has {'footnotes' if 'foot' in n else 'endnotes'}, which are not included.")
    if b"<w:tbl>" in doc or b"<w:tbl " in doc:
        out.append(f"{label}: has a table; its cells are included as plain paragraphs.")
    return out


DOCX_TYPES = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
              '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
              '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
              '<Default Extension="xml" ContentType="application/xml"/>'
              '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
              '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
              '</Types>')
DOCX_RELS = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
             '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
             '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
             '</Relationships>')
DOC_RELS = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
            '</Relationships>')
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
STYLES = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
          f'<w:styles xmlns:w="{W}">'
          '<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Georgia" w:hAnsi="Georgia" w:cs="Georgia"/>'
          '<w:sz w:val="24"/></w:rPr></w:rPrDefault><w:pPrDefault><w:pPr><w:spacing w:after="160" w:line="300" w:lineRule="auto"/>'
          '</w:pPr></w:pPrDefault></w:docDefaults>'
          '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>'
          '<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/><w:basedOn w:val="Normal"/>'
          '<w:next w:val="Normal"/><w:qFormat/><w:pPr><w:keepNext/><w:spacing w:before="480" w:after="240"/>'
          '<w:outlineLvl w:val="0"/></w:pPr><w:rPr><w:b/><w:sz w:val="36"/></w:rPr></w:style>'
          '</w:styles>')


def _docx(texts) -> bytes:
    """A plain Word file: each part starts on a new page, its first paragraph (its heading) as Heading 1."""
    body = []
    for i, paras in enumerate(texts):
        for j, para in enumerate(paras):
            ppr = ""
            if j == 0:
                ppr = "<w:pPr><w:pStyle w:val=\"Heading1\"/>" + ("<w:pageBreakBefore/>" if i else "") + "</w:pPr>"
            body.append(f'<w:p>{ppr}<w:r><w:t xml:space="preserve">{escape(_xml_safe(para))}</w:t></w:r></w:p>')
    doc = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document xmlns:w="{W}"><w:body>'
           + "".join(body) + '<w:sectPr><w:pgSz w:w="12240" w:h="15840"/>'
           '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440" w:header="720" w:footer="720" w:gutter="0"/>'
           '</w:sectPr></w:body></w:document>')
    return _zip_bytes([("[Content_Types].xml", DOCX_TYPES.encode()), ("_rels/.rels", DOCX_RELS.encode()),
                       ("word/_rels/document.xml.rels", DOC_RELS.encode()), ("word/styles.xml", STYLES.encode()),
                       ("word/document.xml", doc.encode("utf-8"))])


def _xml_safe(text) -> str:
    # characters XML 1.0 forbids (a stray control character in a document would make Word refuse the whole file)
    return re.sub("[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]", "", text)


def _render(con, cfg, kind, parts):
    """The output's bytes, plus each part's member name in a listening ZIP. Every accepted file is checked against its
    accepted fingerprint as it is read (security.accepted_bytes)."""
    datas = []
    for p in parts:
        try:
            datas.append(accepted_bytes(con, p["accepted"], cfg))
        except (ValueError, OSError) as exc:
            raise ValueError(f"{_labels()(p['unit'])}: the accepted file could not be verified ({exc}). Run Verify Record.")
    if kind == "listening_zip":
        names = [_member_name(p, len(parts)) for p in parts]
        if len({n.lower() for n in names}) != len(names):
            raise ValueError("Two parts would get the same name in the ZIP: " + ", ".join(names))
        manifest = {"book": parts[0]["accepted"]["code"] if parts else None, "format": FORMAT_VERSION,
                    "note": "Accepted parts in chapter-list order, byte for byte as accepted.",
                    "parts": [{"ord": p["ord"], "unit": p["unit"], "file": n, "accepted_name": p["accepted"]["src_name"],
                               "sha256": p["accepted"]["sha256"], "words": p["accepted"]["words"]}
                              for p, n in zip(parts, names)]}
        # Only the parts are files in the ZIP, so a listening app reads nothing else. The list of fingerprints goes in the
        # ZIP's comment (at most 65,535 bytes; BCC's own record has it too).
        note = json.dumps(manifest, separators=(",", ":")).encode("ascii")
        return _zip_bytes(zip(names, datas), note if len(note) <= 65535 else b""), names, []
    texts = [_part_text(p, d) for p, d in zip(parts, datas)]
    notes = [n for p, d in zip(parts, datas) for n in _left_out(p, d)]
    if kind == "manuscript_txt":
        return ("\n\n\n".join("\n\n".join(t) for t in texts) + "\n").encode("utf-8"), [None] * len(parts), notes
    return _docx(texts), [None] * len(parts), notes


def _verify(kind, data, parts, names):
    """Re-open what was built and prove it carries exactly the accepted parts, in order."""
    if kind == "manuscript_txt":
        data.decode("utf-8")
        return
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        bad = z.testzip()
        if bad:
            raise ValueError(f"The built file is damaged ({bad}); nothing was recorded.")
        if kind == "manuscript_docx":
            from .security import xml_parse
            xml_parse(z.read("word/document.xml"))
            return
        if z.namelist() != names or sorted(names) != names:
            raise ValueError("The ZIP's contents are not the accepted parts in chapter-list order; nothing was recorded.")
        for p, n in zip(parts, names):
            if _sha(z.read(n)) != p["accepted"]["sha256"]:
                raise ValueError(f"{n} in the ZIP does not match its accepted fingerprint; nothing was recorded.")


def _ext(kind):
    return {"manuscript_txt": ".txt", "manuscript_docx": ".docx", "listening_zip": ".zip"}[kind]


def _write(cfg, code, name, data, sha) -> Path:
    """Written beside its final name, checked, then moved into place in one step."""
    from .logic import _reserve
    folder = out_dir(cfg, code)
    filesystem_path(folder).mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".building-", dir=str(filesystem_path(folder)))
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        if _sha(Path(tmp).read_bytes()) != sha:
            raise ValueError("The file written to disk does not match what was built; nothing was recorded.")
        # A changed output may contain the author's edits. Leave it where it is.
        final = _reserve(filesystem_path(folder / name))
        try:
            os.replace(tmp, str(final))
        except OSError:
            final.unlink(missing_ok=True)
            raise
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return folder / final.name


def file_ok(cfg, row) -> bool:
    try:
        path = contained(Path(cfg["_data"]) / "outputs", row["path"])
        return _sha(filesystem_path(path).read_bytes()) == row["file_sha256"]
    except (ValueError, OSError):
        return False


def build(con, cfg, code, kind, who="Jason") -> dict:
    """Build one output, or reuse the one already built from the same accepted parts. Refuses a partial output."""
    if kind not in KINDS:
        raise ValueError("Unknown kind of output.")
    r = readiness(con, code)
    if r["problems"]:
        raise ValueError(f"{KINDS[kind]} not built: " + " ".join(r["problems"]))
    parts = r["parts"]
    legacy = fingerprint(kind, parts)
    fp = _sha(f"{code}:{legacy}".encode())
    # Earlier fingerprints were global. Reuse those records only in their own book.
    old = con.execute("SELECT * FROM outputs WHERE code=? AND fingerprint IN (?,?)", (code, fp, legacy)).fetchone()
    if old:
        fp = old["fingerprint"]
    if old and file_ok(cfg, old):
        return {"state": "reused", "output": old}
    data, names, notes = _render(con, cfg, kind, parts)
    _verify(kind, data, parts, names)
    sha = _sha(data)
    if old and sha != old["file_sha256"]:
        raise ValueError(f"The recorded {KINDS[kind]} file {old['path']} is missing or damaged, and building it again gave "
                         "different bytes, so it was not replaced. Nothing was changed.")
    path = _write(cfg, code, f"{code} {kind.split('_')[0]} {fp[:12]}{_ext(kind)}", data, sha)
    if old:
        con.execute("UPDATE outputs SET path=? WHERE id=?", (str(path), old["id"]))
        log(con, who, "rebuilt missing output file", f"{code} O{old['id']}", note=f"{KINDS[kind]}, identical bytes (sha256 {sha[:12]})")
        con.commit()
        return {"state": "restored", "output": con.execute("SELECT * FROM outputs WHERE id=?", (old["id"],)).fetchone()}
    try:
        cur = con.execute("INSERT INTO outputs(code,kind,fingerprint,path,file_sha256,size,words,chapter_list,created_at,left_out) "
                          "VALUES(?,?,?,?,?,?,?,?,?,?)",
                          (code, kind, fp, str(path), sha, len(data), r["words"], json.dumps(r["expected"]), now(),
                           json.dumps(notes) if notes else None))
        oid = cur.lastrowid
        for p, n in zip(parts, names):
            a = p["accepted"]
            con.execute("INSERT INTO output_parts(output_id,ord,unit,accepted_id,accepted_sha256,src_name,member,words) "
                        "VALUES(?,?,?,?,?,?,?,?)", (oid, p["ord"], p["unit"], a["id"], a["sha256"], a["src_name"], n, a["words"]))
        log(con, who, "built output", f"{code} O{oid}",
            after=f"{KINDS[kind]}: {path.name} (sha256 {sha[:12]})", note=f"{len(parts)} accepted parts in chapter-list order")
        con.commit()
    except Exception:
        con.rollback()
        raise
    return {"state": "built", "output": con.execute("SELECT * FROM outputs WHERE id=?", (oid,)).fetchone()}


def state(con, row) -> dict:
    """Current only while every part it was built from is still the accepted one, in the same chapter list."""
    label = _labels()
    acc = {r["unit"]: r["sha256"] for r in con.execute("SELECT unit, sha256 FROM accepted WHERE code=? AND superseded_at IS NULL",
                                                       (row["code"],))}
    why = []
    for p in con.execute("SELECT * FROM output_parts WHERE output_id=? ORDER BY ord", (row["id"],)):
        if p["unit"] not in acc:
            why.append(f"{label(p['unit'])} is no longer accepted")
        elif acc[p["unit"]] != p["accepted_sha256"]:
            why.append(f"{label(p['unit'])} has a newer accepted version")
    chapters = json.loads(row["chapter_list"] or "[]")
    if chapters != _expected(con, row["code"]):
        why.append("the chapter list changed")
    for unit in sorted(set(acc).difference(chapters, NOT_TEXT_PARTS)):
        why.append(f"{label(unit)} is accepted but missing from this output")
    current = not why
    return {"current": current, "why": "; ".join(why) or None,
            "approved": bool(row["approved_at"]) and current}


def mark_outdated(con, code, unit=None, new_sha=None, reason="", chapter_list=None):
    """Called where acceptance or the chapter list changes. An approval lapses with it (kept in the history)."""
    if chapter_list is not None:
        rows = [r for r in con.execute("SELECT * FROM outputs WHERE code=? AND (stale_at IS NULL OR approved_at IS NOT NULL)", (code,))
                if json.loads(r["chapter_list"] or "[]") != chapter_list]
    elif new_sha and unit not in NOT_TEXT_PARTS:
        # An extra accepted chapter has no output_parts row yet.
        rows = con.execute("SELECT * FROM outputs WHERE code=? AND (stale_at IS NULL OR approved_at IS NOT NULL) "
                           "AND NOT EXISTS (SELECT 1 FROM output_parts WHERE output_id=outputs.id AND unit=? AND accepted_sha256=?)",
                           (code, unit, new_sha)).fetchall()
    else:
        rows = con.execute("SELECT * FROM outputs WHERE code=? AND (stale_at IS NULL OR approved_at IS NOT NULL) AND id IN "
                           "(SELECT output_id FROM output_parts WHERE unit=? AND (? IS NULL OR accepted_sha256<>?))",
                           (code, unit, new_sha, new_sha)).fetchall()
    for r in rows:
        lapsed = (f"Approval of {r['approved_at']} lapsed: {reason}" if r["approved_at"] else r["lapsed"])
        con.execute("UPDATE outputs SET stale_at=?, stale_reason=?, approved_at=NULL, approved_note=NULL, lapsed=? WHERE id=?",
                    (now(), reason, lapsed, r["id"]))
        log(con, "program", "output out of date", f"{code} O{r['id']}", note=reason
            + ("; its approval no longer applies" if r["approved_at"] else ""))


def approve(con, cfg, output_id, note, who="Jason"):
    """Jason's approval of one exact output file (dashboard only). Never inherited by any other output."""
    row = con.execute("SELECT * FROM outputs WHERE id=?", (output_id,)).fetchone()
    if not row:
        raise ValueError("No such output.")
    st = state(con, row)
    if not st["current"]:
        raise ValueError(f"O{row['id']} is out of date ({st['why']}), so it can't be approved. Build it again.")
    holds = [x for x in readiness(con, row["code"])["problems"] if x.startswith("Hold on")]
    if holds:
        raise ValueError(f"O{row['id']} can't be approved while a hold applies: " + " ".join(holds))
    if not file_ok(cfg, row):
        raise ValueError(f"O{row['id']}'s file is missing or no longer matches its fingerprint. Build it again first.")
    con.execute("UPDATE outputs SET approved_at=?, approved_note=? WHERE id=?", (now(), note or "(no note)", output_id))
    log(con, who, "approved output", f"{row['code']} O{output_id}",
        after=f"{KINDS.get(row['kind'], row['kind'])} sha256 {row['file_sha256'][:12]}", note=note)
    con.commit()


def withdraw(con, output_id, note, who="Jason"):
    row = con.execute("SELECT * FROM outputs WHERE id=?", (output_id,)).fetchone()
    if not row or not row["approved_at"]:
        raise ValueError("That output has no approval to withdraw.")
    con.execute("UPDATE outputs SET approved_at=NULL, approved_note=NULL, lapsed=? WHERE id=?",
                (f"Approval of {row['approved_at']} withdrawn by {who}: {note or '(no note)'}", output_id))
    log(con, who, "withdrew output approval", f"{row['code']} O{output_id}", before=row["approved_at"], note=note)
    con.commit()


def listing(con, code, limit=12):
    rows = con.execute("SELECT * FROM outputs WHERE code=? ORDER BY id DESC LIMIT ?", (code, limit)).fetchall()
    return [(r, state(con, r)) for r in rows]
