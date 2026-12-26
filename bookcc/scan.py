"""Read-only scan of the book folders.

Reads names, sizes, dates, fingerprints and (for documents) text for search.
It never writes, moves, renames or deletes anything in the scanned folders.
Files that are only in the cloud (iCloud/Dropbox "online-only") are listed
by name without being downloaded.
"""
from __future__ import annotations

import hashlib
import importlib.util
import io
import posixpath
from html.parser import HTMLParser
from urllib.parse import unquote
import json
import os
import re
import stat
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from .db import book_reader_rows, has_fts, log, meta_get, meta_set, now, revision
from .names import NameReader, ext_kind, split_ext
from .security import (bounded_read, zip_admit, zip_read, xml_parse, local_path, relative_path,
                       contained, MAX_FILE, MAX_TEXT, MAX_PARAGRAPHS, MAX_ZIP_TOTAL)

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
ZIP_LIMIT = 200 * 1024 * 1024
CLOUD_ONLY_BITS = 0x00400000 | 0x00040000 | 0x00001000   # RECALL_ON_DATA_ACCESS | RECALL_ON_OPEN | OFFLINE
SKIP_DIRS = {".dropbox.cache", ".trash", "$recycle.bin", "__macosx", ".git"}

ROLE_FOLDERS = [
    ("audio", r"\baudio\b|narration|audiobook|listening"),
    ("archive", r"older drafts|\barchive|\bold folders|\bold files|superseded|exact duplicates|archived"),
    ("production", r"\bpublishing\b|pdf and exports|\bkdp\b|\bepub\b|production|\bupload\b|a\+ content|launch campaign"),
    ("control", r"project control|folder map|start here"),
    ("intake", r"external intake|incoming documents|supporting files"),
    ("research", r"\bresearch\b|sources"),
    ("review", r"editorial review|\breviews?\b"),
    ("image", r"images|draft covers|cover options|images and media"),
]


def docx_text(src) -> list[str]:
    """src: a path or a file-like object. Each paragraph once, in document order. A text box (w:txbxContent, inside a
    paragraph's run) has paragraphs of its own: they follow the paragraph it is anchored in, as their own paragraphs,
    and Word's legacy copy of the same text box (mc:Fallback beside mc:Choice) is skipped. A passage moved with tracked
    changes on is read where it is now, not a second time where it was (w:moveFrom)."""
    with zipfile.ZipFile(src) as z:
        zip_admit(z)
        xml = zip_read(z, "word/document.xml")
    root = xml_parse(xml)
    paras = []

    def paragraph(p):
        parts, inner = [], []

        def walk(el):
            for ch in el:
                if ch.tag in (MC + "Fallback", W + "moveFrom"):
                    continue
                if ch.tag == W + "p":            # a text box's paragraph: its own paragraph, not part of this one
                    inner.append(ch)
                    continue
                if ch.tag == W + "t" and ch.text:
                    parts.append(ch.text)
                elif ch.tag in (W + "tab", W + "br", W + "cr"):
                    parts.append(" ")
                elif ch.tag == W + "noBreakHyphen":     # Ctrl+Shift+Hyphen: a real hyphen, kept as an element of its own
                    parts.append("-")
                walk(ch)
        walk(p)
        t = re.sub(r"\s+", " ", "".join(parts)).strip()
        if t:
            paras.append(t)
            if len(paras) > MAX_PARAGRAPHS:
                raise ValueError('Document has too many paragraphs.')
        for q in inner:
            paragraph(q)

    def body(el):
        for ch in el:
            if ch.tag in (MC + "Fallback", W + "moveFrom"):
                continue
            if ch.tag == W + "p":
                paragraph(ch)
            else:
                body(ch)
    body(root)
    return paras


def plain_text_bytes(raw: bytes) -> list[str]:
    if len(raw) > MAX_FILE:
        raise ValueError('Text file exceeds its size limit.')
    marked = raw.startswith((b"\xff\xfe", b"\xfe\xff"))         # Notepad's "Unicode": the file says it is UTF-16
    for enc in (*(("utf-16",) if marked else ()), "utf-8-sig", "cp1252", "latin-1"):
        try:
            txt = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if sum(txt.count(c) for c in ('\n', '\r', '\v', '\f', '\x85', '\u2028', '\u2029', '\x1c', '\x1d', '\x1e')) > MAX_PARAGRAPHS:
        raise ValueError('Text has too many lines.')
    return [re.sub(r"\s+", " ", ln).strip() for ln in txt.splitlines() if ln.strip()]


def plain_text(path: str) -> list[str]:
    return plain_text_bytes(bounded_read(path))


class _HTMLText(HTMLParser):
    BLOCKS = {"p", "div", "h1", "h2", "h3", "h4", "h5", "h6", "li", "blockquote", "br", "tr", "section", "aside"}

    def __init__(self):
        super().__init__()
        self.parts, self.cur, self.skip = [], [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "head"):
            self.skip += 1
        if tag in self.BLOCKS:
            self.flush()

    def handle_endtag(self, tag):
        if tag in ("script", "style", "head"):
            self.skip = max(0, self.skip - 1)
        if tag in self.BLOCKS:
            self.flush()

    def handle_data(self, d):
        if not self.skip:
            self.cur.append(d)

    def flush(self):
        t = re.sub(r"\s+", " ", "".join(self.cur)).strip()
        if t:
            self.parts.append(t)
            if len(self.parts) > MAX_PARAGRAPHS:
                raise ValueError('HTML has too many paragraphs.')
        self.cur = []


def epub_text(src) -> list[str]:
    """Text of an EPUB in reading (spine) order."""
    with zipfile.ZipFile(src) as z:
        zip_admit(z)
        names = z.namelist()
        order = []
        try:
            cont = xml_parse(zip_read(z, "META-INF/container.xml"))
            opf_path = next(el.get("full-path") for el in cont.iter() if el.tag.endswith("rootfile"))
            opf = xml_parse(zip_read(z, opf_path))
            base = posixpath.dirname(opf_path)
            items = {el.get("id"): el.get("href") for el in opf.iter() if el.tag.endswith("item")}
            for el in opf.iter():
                if el.tag.endswith("itemref") and el.get("idref") in items:
                    # an address: "Chapter%201.xhtml" is the file "Chapter 1.xhtml"
                    href = posixpath.normpath(posixpath.join(base, (items[el.get("idref")] or "").split("#", 1)[0]))
                    order.append(href if href in names else unquote(href))
        except Exception:
            order = []
        if not order:
            order = sorted(n for n in names if n.lower().endswith((".xhtml", ".html", ".htm")))
        paras = []
        used = 0
        for n in order:
            if n in names:
                data = zip_read(z, n)
                used += len(data)
                if used > MAX_TEXT or len(paras) > MAX_PARAGRAPHS:
                    raise ValueError('EPUB exceeds its total text budget.')
                h = _HTMLText()
                h.feed(data.decode("utf-8", "replace"))
                h.flush()
                paras += h.parts
    return paras


def pdf_text(path) -> list[str] | None:
    """Needs the optional pypdf package (pip install pypdf); returns None without it."""
    try:
        import logging
        from pypdf import PdfReader
        logging.getLogger("pypdf").setLevel(logging.ERROR)
    except ImportError:
        return None
    reader = PdfReader(path)
    out = []
    for page in reader.pages:
        out += [re.sub(r"\s+", " ", ln).strip() for ln in (page.extract_text() or "").splitlines() if ln.strip()]
    return out


def text_from_bytes(data: bytes, ext: str) -> list[str] | None:
    try:
        if len(data) > MAX_FILE:
            raise ValueError('Document exceeds the supported read limit.')
        if ext == ".docx":
            return docx_text(io.BytesIO(data))
        if ext in (".md", ".txt"):
            return plain_text_bytes(data)
        if ext == ".epub":
            return epub_text(io.BytesIO(data))
        if ext == ".pdf":
            return pdf_text(io.BytesIO(data))
    except Exception:
        return None
    return None


def read_text(path: str, ext: str) -> list[str] | None:
    try:
        return text_from_bytes(bounded_read(path), ext)
    except Exception:
        return None


READABLE = (".docx", ".md", ".txt", ".epub", ".pdf")
# The version of the text extraction above. A document read by the same version, unchanged since, is not read again;
# raising this number makes the next scan read every document again (0.3.x text counts as version 1).
EXTRACT_VERSION = 4          # 4 (0.4.21): EPUB chapters whose file name has a space or accent; non-breaking hyphens. 3 (0.4.8): Word text boxes once each, as their own paragraphs


def pdf_ready() -> bool:
    return importlib.util.find_spec("pypdf") is not None


def long_path(p: str, force: bool = False, nt: bool = os.name == "nt") -> str:
    """The form of a path to open it by. Windows refuses paths of 260 characters or more unless they are
    written in extended-length form (\\\\?\\C:\\...); Held in Motion's audio folder already has a 270-character
    one. Records always keep the ordinary path; only opening and listing use this form."""
    if not nt or not p or p.startswith("\\\\") or (len(p) < 240 and not force):
        return p
    import ntpath
    return "\\\\?\\" + ntpath.abspath(p)


def sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def is_cloud_only(st) -> bool:
    attrs = getattr(st, "st_file_attributes", 0) or 0
    return bool(attrs & CLOUD_ONLY_BITS)


def role_for(parsed, rel_dir: str, kind: str) -> str:
    d = rel_dir.lower()
    for role, rx in ROLE_FOLDERS:
        if re.search(rx, d):
            if role == "audio" and kind in ("text", "pdf", "no-extension"):
                return "pack"
            return role
    if kind == "audio":
        return "audio"
    if kind in ("image", "video"):
        return "image"
    if kind == "epub":
        return "production"
    if kind == "shortcut":
        return "shortcut"
    if kind == "data":
        return "data"
    if kind == "package":
        return "package"
    dt = parsed.doc_type
    if dt == "MATTER":
        return "front/back matter"
    if dt == "SECTION":
        return "section"
    if dt == "RES":
        return "research"
    if dt == "REV":
        return "review"
    if dt == "PROMPT":
        return "prompt"
    if dt == "CHANGES":
        return "changes"
    if kind in ("text", "pdf", "no-extension"):
        if parsed.unit == "M":
            return "manuscript"
        if parsed.unit:
            return "chapter" if kind == "text" else "pdf"
        if kind == "pdf":
            return "pdf"
        if re.search(r"start[\s_\-]here|folder map|project control|catalog|readme", parsed.filename, re.I):
            return "control"
        return "needs-decision"
    return "other"


ROOT_KEYS = {"icloud": "icloud", "dropbox": "moonbook"}


def folder_path(cfg, root_kind, rel) -> str:
    root = local_path(cfg['roots'][ROOT_KEYS[root_kind]])
    return str(contained(root, root / relative_path(rel)))


def scan_targets(con, cfg) -> list[tuple[str, str, str]]:
    """(root_kind, folder path, book code) for every registered, active folder of the books being scanned."""
    want = cfg.get("scan_books") or []
    rows = con.execute("SELECT f.code, f.root_kind, f.rel FROM folders f JOIN books b ON b.code=f.code "
                       "WHERE f.active=1 ORDER BY f.code, f.id").fetchall()
    return [(r["root_kind"], folder_path(cfg, r["root_kind"], r["rel"]), r["code"]) for r in rows
            if want == "all" or r["code"] in want]


def _comparable(path: str, folder: bool = False) -> str:
    """A path spelled the way stored paths are (local_path: absolute, normalized), in the case Windows compares by."""
    try:
        p = str(local_path(path))
    except (ValueError, OSError):
        p = os.path.abspath(path)
    p = os.path.normcase(p)
    return os.path.join(p, "") if folder else p


def scan(con, cfg, who="program", progress=None) -> dict:
    reader = NameReader(book_reader_rows(con))
    overrides = {r["path"]: r for r in con.execute("SELECT * FROM overrides")}
    cur = con.execute("INSERT INTO scans(started) VALUES(?)", (now(),))
    scan_id = cur.lastrowid
    stats = {"seen": 0, "new": 0, "changed": 0, "missing": 0, "read_errors": 0, "cloud_only": 0, "unreadable": [],
             "folders_missing": [], "roots_missing": [k for k, v in cfg["roots"].items()
                                                     if k != "downloads" and not (v and os.path.isdir(v))]}
    fts = has_fts(con)
    reindex = bool(meta_get(con, "reindex_text"))      # after a restore: read every file's text again
    max_bytes = int(cfg.get("max_text_mb", 20)) * 1024 * 1024
    seen_paths = set()
    changes = {}                                        # path -> new / back / changed, for "changes since revision N"

    def handle(root_kind, base, full, folder_book, rel):
        contained(base, full)
        name = os.path.basename(full)
        io = long_path(full)
        try:
            st = os.stat(io)
        except PermissionError:
            stats["read_errors"] += 1
            stats.setdefault("access_denied", []).append(full)
            seen_paths.add(full)
            if not con.execute("SELECT 1 FROM files WHERE path=?", (full,)).fetchone():
                con.execute("INSERT INTO files(path,root_kind,folder_book,rel,name,ext,present,last_seen_scan,first_seen,"
                            "fp_method,role,book) VALUES(?,?,?,?,?,?,1,?,?,?,?,?)",
                            (full, root_kind, folder_book, rel, name, os.path.splitext(name)[1].lower(), scan_id, now(),
                             "access denied", "other", folder_book))
            else:
                con.execute("UPDATE files SET fp_method='access denied', present=1, last_seen_scan=? WHERE path=?",
                            (scan_id, full))
            return
        except OSError:
            stats["read_errors"] += 1
            return
        stem, ext = split_ext(name)
        kind = ext_kind(ext)
        rel_dir = os.path.dirname(rel)
        parsed = reader.read(name, folder_book=folder_book)
        if root_kind == "downloads" and not parsed.book:
            return  # Downloads: only files that clearly belong to a book are recorded
        seen_paths.add(full)
        stats["seen"] += 1
        old = con.execute("SELECT * FROM files WHERE path=?", (full,)).fetchone()
        cloud = is_cloud_only(st)
        unchanged = bool(old) and old["size"] == st.st_size and abs((old["mtime"] or 0) - st.st_mtime) < 1 and bool(old["sha256"])
        # a document too large to read for text (none on record) is the same file while its size and date are
        # (and a PDF, while the package that reads PDFs isn't installed); one that was refused once is read again
        same = unchanged and not reindex and old["fp_method"] not in ("access denied", "unreadable") and (
            ext.lower() not in READABLE or (old["text_ver"] or 0) == EXTRACT_VERSION
            or (old["text_ver"] is None and (st.st_size > max_bytes or (ext.lower() == ".pdf" and not pdf_ready()))))
        if same and ext.lower() == ".zip" and con.execute(
                "SELECT 1 FROM files WHERE substr(path, 1, ?)=? AND present=1 AND ext IN (%s) AND COALESCE(text_ver, 0)!=? "
                "AND (ext!='.pdf' OR ?)" % ",".join("?" * len(READABLE)),
                (len(full) + 2, full + "::", *READABLE, EXTRACT_VERSION, pdf_ready())).fetchone():
            same = False                                # documents inside were read by an older extractor (or a restore)
        if same and ext.lower() == ".zip" and not old["present"]:
            same = False                                # it is back: so are the documents inside
        text_ver = old["text_ver"] if same else None
        sha, fp, words, first, body = (old["sha256"], old["fp_method"], old["words"], old["first_line"], None) if same else (None, None, None, None, None)
        kept_cloud = False
        if not same:
            if cloud and unchanged:
                # unchanged, only evicted to online-only (or due to be re-read after a restore or a new extractor):
                # its fingerprint and the text already on record still belong to it; it is read again once local
                kept_cloud = True
                stats["cloud_only"] += 1
                sha, fp, words, first = old["sha256"], old["fp_method"], old["words"], old["first_line"]
                has_text = con.execute("SELECT 1 FROM file_text WHERE path=?", (full,)).fetchone()
                text_ver = old["text_ver"] if has_text and not reindex else None
                if reindex and ext.lower() == ".zip":
                    # the documents inside have no text since the restore: read them once the zip is local again
                    con.execute("UPDATE files SET text_ver=NULL WHERE substr(path, 1, ?)=?", (len(full) + 2, full + "::"))
            elif cloud:
                fp = "cloud-only (not downloaded)"
                stats["cloud_only"] += 1
            elif kind in ("audio", "video", "image", "package") and not cfg.get("hash_media"):
                sha, fp = f"size:{st.st_size}:{int(st.st_mtime)}", "size+date"
            else:
                try:
                    sha, fp = sha256(io), "sha256"
                except PermissionError:
                    stats["read_errors"] += 1
                    fp = "access denied"
                except OSError:
                    stats["read_errors"] += 1
                    fp = "unreadable"
                if fp == "sha256" and ext.lower() in READABLE and st.st_size <= max_bytes:
                    text_ver = EXTRACT_VERSION if ext.lower() != ".pdf" or pdf_ready() else None
                    paras = read_text(io, ext.lower())
                    if paras is not None:
                        body = "\n".join(paras)
                        words = len(body.split())
                        first = paras[0][:300] if paras else ""
        # text already on record stays only if it is still this file's: same bytes, read by this extractor
        keep_text = kept_cloud or (bool(old) and not same and body is None and bool(sha) and sha == old["sha256"]
                                   and (old["text_ver"] or 0) == EXTRACT_VERSION)
        if keep_text and not kept_cloud and not reindex:       # after a restore there is no text on record to keep
            text_ver = old["text_ver"]
        role = role_for(parsed, os.path.basename(base) + os.sep + rel_dir, kind)
        ov = overrides.get(full)
        book, unit, version = parsed.book, parsed.unit, parsed.version
        doc_type = parsed.doc_type
        if ov:
            book = ov["book"] or book
            unit = ov["unit"] or unit
            version = ov["version"] if ov["version"] is not None else version
            doc_type = ov["doc_type"] or doc_type
            if ov["version"] is not None:
                parsed.version_label = f"{unit or ''}v{version}"
            role = ov["role"] or ("manuscript" if unit == "M" else "chapter" if unit else role)
        vals = dict(path=full, root_kind=root_kind, folder_book=folder_book, rel=rel, name=name, ext=ext.lower(),
                    kind=kind, size=st.st_size, mtime=st.st_mtime, sha256=sha, fp_method=fp, present=1,
                    last_seen_scan=scan_id, words=words, first_line=first, book=book, unit=unit,
                    version=version, version_label=parsed.version_label, doc_type=doc_type,
                    reviewer=parsed.reviewer, type_no=parsed.type_no, tags=json.dumps(parsed.tags), copy_no=parsed.copy_no,
                    confidence="decided by Jason" if ov else parsed.confidence,
                    reasons=json.dumps(parsed.reasons), role=role, standard=1 if parsed.standard else 0,
                    title=parsed.title, override=1 if ov else 0, cloud_now=1 if cloud else 0, text_ver=text_ver)
        # what changed in the content itself (a re-read with the same fingerprint is not a change)
        if not old:
            changes[full] = "new"
        elif not old["present"]:
            changes[full] = "back"
        elif not same and ((sha and old["sha256"] and sha != old["sha256"])
                           or (not (sha and old["sha256"]) and (old["size"] != st.st_size or abs((old["mtime"] or 0) - st.st_mtime) >= 1))):
            changes[full] = "changed"
        if old:
            if changes.get(full) == "changed":         # counted as the content changed, not as it was re-read
                stats["changed"] += 1
            sets = ",".join(f"{k}=?" for k in vals)
            con.execute(f"UPDATE files SET {sets} WHERE id=?", list(vals.values()) + [old["id"]])
        else:
            stats["new"] += 1
            vals["first_seen"] = now()
            cols = ",".join(vals)
            con.execute(f"INSERT INTO files({cols}) VALUES({','.join('?' * len(vals))})", list(vals.values()))
        if body is not None:
            con.execute("DELETE FROM file_text WHERE path=?", (full,))
            con.execute("INSERT INTO file_text(path,name,body) VALUES(?,?,?)", (full, name, body))
        elif old and not same and not keep_text:
            # changed (or read by an older extractor), and its new text couldn't be taken (too large, damaged, locked,
            # online-only): the earlier text no longer belongs to this file, so none is kept rather than the wrong one
            con.execute("DELETE FROM file_text WHERE path=?", (full,))
        if ext.lower() == ".zip":
            if same or cloud:
                # unchanged (or evicted to online-only): its documents are still there, and share the zip's state
                for r in con.execute("SELECT path FROM files WHERE substr(path, 1, ?)=?", (len(full) + 2, full + "::")):
                    seen_paths.add(r[0])
                con.execute("UPDATE files SET cloud_now=? WHERE substr(path, 1, ?)=?", (1 if cloud else 0, len(full) + 2, full + "::"))
                if not same and old and not kept_cloud:
                    # changed while online-only: what is inside can't be read now, so no earlier text stands for it
                    con.execute("DELETE FROM file_text WHERE substr(path, 1, ?)=?", (len(full) + 2, full + "::"))
            elif st.st_size <= ZIP_LIMIT:
                index_zip(full, rel, base, folder_book, st)
        if progress and stats["seen"] % 50 == 0:
            progress(stats["seen"])

    def index_zip(full, rel, base, folder_book, st):
        """Read the documents inside a zip (for example a chapter-by-chapter listening pack) without unpacking it."""
        try:
            z = zipfile.ZipFile(long_path(full))
        except Exception as ex:                  # damaged or half-synced: named, and what was inside keeps its record
            stats["read_errors"] += 1
            stats["unreadable"].append(f"{full} ({ex.__class__.__name__})")
            for r in con.execute("SELECT path FROM files WHERE substr(path, 1, ?)=?", (len(full) + 2, full + "::")).fetchall():
                seen_paths.add(r[0])
            # as for one member that can't be read: still there, but not readable now, and no earlier text stands for it
            con.execute("UPDATE files SET fp_method='unreadable', last_seen_scan=? WHERE substr(path, 1, ?)=? AND present=1",
                        (scan_id, len(full) + 2, full + "::"))
            con.execute("DELETE FROM file_text WHERE substr(path, 1, ?)=?", (len(full) + 2, full + "::"))
            if isinstance(ex, OSError):          # only in use for now: no fingerprint, so the next scan opens it again
                con.execute("UPDATE files SET sha256=NULL WHERE path=?", (full,))
            return
        with z:
            # the archive's own limits (entries, total size, compression) admit it; a member too large to read for text
            # (an audio track beside the chapter files) is skipped on its own below, not a reason to skip the zip
            infos = zip_admit(z, member=MAX_ZIP_TOTAL)
            budget = 0
            for info in infos:
                if info.is_dir() or info.file_size > max_bytes:
                    continue
                mname = posixpath.basename(info.filename)
                mstem, mext = split_ext(mname)
                if mext.lower() not in READABLE or mname.startswith(("~$", "._")):
                    continue
                vpath = f"{full}::{info.filename}"
                try:
                    data = zip_read(z, info, max_bytes)
                    budget += len(data)
                    if budget > 100 * 1024 * 1024:
                        raise ValueError('Archive scan exhausted its read budget.')
                except Exception as ex:          # damaged (half-synced), encrypted, or an unsupported compression
                    stats["read_errors"] += 1
                    stats["unreadable"].append(f"{full} :: {info.filename} ({ex.__class__.__name__})")
                    if con.execute("SELECT 1 FROM files WHERE path=?", (vpath,)).fetchone():
                        con.execute("UPDATE files SET fp_method='unreadable', present=1, last_seen_scan=? WHERE path=?",
                                    (scan_id, vpath))
                        con.execute("DELETE FROM file_text WHERE path=?", (vpath,))   # the zip changed: not its text now
                        seen_paths.add(vpath)    # it is still there; it just can't be read now
                    if isinstance(ex, OSError):  # only for now: no fingerprint, so the next scan opens the zip again
                        con.execute("UPDATE files SET sha256=NULL WHERE path=?", (full,))
                    continue
                paras = text_from_bytes(data, mext.lower())
                parsed = reader.read(mname, folder_book=folder_book)
                vpath, vrel = f"{full}::{info.filename}", f"{rel}::{info.filename}"
                role = role_for(parsed, os.path.basename(base) + os.sep + os.path.dirname(rel) + os.sep
                                + os.path.basename(full) + os.sep + posixpath.dirname(info.filename), ext_kind(mext))
                body = "\n".join(paras) if paras else None
                ov = overrides.get(vpath)
                book, unit, version, doc_type = parsed.book, parsed.unit, parsed.version, parsed.doc_type
                if ov:
                    book, unit, doc_type = ov["book"] or book, ov["unit"] or unit, ov["doc_type"] or doc_type
                    if ov["version"] is not None:
                        version, parsed.version_label = ov["version"], f"{unit or ''}v{ov['version']}"
                    role = ov["role"] or ("manuscript" if unit == "M" else "chapter" if unit else role)
                vals = dict(path=vpath, root_kind=root_kind_of.get(full, "icloud"), folder_book=folder_book, rel=vrel,
                            name=mname, ext=mext.lower(), kind=ext_kind(mext), size=info.file_size, mtime=st.st_mtime,
                            sha256=hashlib.sha256(data).hexdigest(), fp_method="sha256 (inside zip)", present=1,
                            last_seen_scan=scan_id, words=len(body.split()) if body else None,
                            first_line=paras[0][:300] if paras else None, book=book, unit=unit,
                            version=version, version_label=parsed.version_label, doc_type=doc_type,
                            reviewer=parsed.reviewer, type_no=parsed.type_no, tags=json.dumps(parsed.tags),
                            copy_no=parsed.copy_no,
                            confidence="decided by Jason" if ov else parsed.confidence, reasons=json.dumps(parsed.reasons),
                            role=role, standard=1 if parsed.standard else 0, title=parsed.title, override=1 if ov else 0,
                            text_ver=EXTRACT_VERSION if mext.lower() != ".pdf" or pdf_ready() else None)
                old = con.execute("SELECT id, sha256, present FROM files WHERE path=?", (vpath,)).fetchone()
                if not old:
                    changes[vpath] = "new"
                elif not old["present"]:
                    changes[vpath] = "back"
                elif old["sha256"] != vals["sha256"]:
                    changes[vpath] = "changed"
                if old:
                    con.execute(f"UPDATE files SET {','.join(k + '=?' for k in vals)} WHERE id=?", list(vals.values()) + [old[0]])
                    if changes.get(vpath) == "changed":
                        stats["changed"] += 1
                else:
                    vals["first_seen"] = now()
                    con.execute(f"INSERT INTO files({','.join(vals)}) VALUES({','.join('?' * len(vals))})", list(vals.values()))
                    stats["new"] += 1
                if body:
                    con.execute("DELETE FROM file_text WHERE path=?", (vpath,))
                    con.execute("INSERT INTO file_text(path,name,body) VALUES(?,?,?)", (vpath, mname, body))
                elif old and old["sha256"] != vals["sha256"]:
                    con.execute("DELETE FROM file_text WHERE path=?", (vpath,))     # never an earlier version's text
                seen_paths.add(vpath)
                stats["seen"] += 1

    def handle_safely(root_kind, base, full, folder_book, rel):
        """One file that can't be read (a damaged zip, a document that trips a reader) must not stop the scan:
        it is counted, named in the result, and keeps its last known record."""
        try:
            handle(root_kind, base, full, folder_book, rel)
        except Exception as ex:
            stats["read_errors"] += 1
            stats["unreadable"].append(f"{full} ({ex.__class__.__name__})")
            if con.execute("SELECT 1 FROM files WHERE path=?", (full,)).fetchone():
                seen_paths.add(full)
                for r in con.execute("SELECT path FROM files WHERE substr(path, 1, ?)=?", (len(full) + 2, full + "::")):
                    seen_paths.add(r[0])

    root_kind_of = {}
    for root_kind, folder, code in scan_targets(con, cfg):
        if not os.path.isdir(folder):
            stats["folders_missing"].append(folder)
            continue
        # Walked in extended-length form so folders nested past 260 characters aren't silently skipped;
        # each file is recorded under its ordinary path, exactly as before.
        top = long_path(folder, force=True)
        for dirpath, dirnames, filenames in os.walk(top):
            dirnames[:] = [d for d in dirnames if d.lower() not in SKIP_DIRS and not d.startswith("~")]
            safe_dirs = []
            for d in dirnames:
                try:
                    contained(folder, os.path.join(dirpath, d))
                    safe_dirs.append(d)
                except (ValueError, OSError):
                    stats['unreadable'].append(os.path.join(dirpath, d))
            dirnames[:] = safe_dirs
            sub = dirpath[len(top):].lstrip("\\/")
            here = os.path.join(folder, sub) if sub else folder
            for fn in filenames:
                if fn.lower() in ("desktop.ini", "thumbs.db", ".ds_store") or fn.startswith("~$"):
                    continue
                full = os.path.join(here, fn)
                rel = os.path.relpath(full, folder)
                root_kind_of[full] = root_kind
                handle_safely(root_kind, folder, full, code, rel)

    if cfg.get("scan_downloads"):
        dl = cfg["roots"].get("downloads")
        if dl and os.path.isdir(dl):
            for fn in os.listdir(dl):
                full = os.path.join(dl, fn)
                if os.path.isfile(full):
                    root_kind_of[full] = "downloads"
                    handle_safely("downloads", dl, full, None, fn)

    # Files not seen this time are gone: deleted, moved, or in a folder that is no longer registered.
    # Every book in scope counts, including one whose folders were all removed from the register.
    want = cfg.get("scan_books") or []
    scanned_books = {r[0] for r in con.execute("SELECT code FROM books")} if want == "all" else set(want)
    # A document in a zip belongs where its zip does: before 0.4.23 those from Downloads were recorded as iCloud's.
    prev = con.execute("SELECT f.id, f.path, COALESCE(z.root_kind, f.root_kind) root_kind, f.folder_book FROM files f "
                       "LEFT JOIN files z ON z.path=substr(f.path, 1, instr(f.path, '::') - 1) WHERE f.present=1").fetchall()
    # If iCloud Drive or Dropbox itself isn't there (not running, not signed in), its files are not "gone": they keep
    # their last known state rather than every book on that drive suddenly reading as missing.
    # Compared as stored paths are spelled (C:/x and C:\x, /x/./y and /x/y are one folder), never as typed in the settings.
    absent_roots = tuple(_comparable(cfg["roots"][k], folder=True) for k in stats["roots_missing"] if cfg["roots"].get(k))
    for r in prev:
        if r["path"] in seen_paths or (absent_roots and _comparable(r["path"].split("::", 1)[0]).startswith(absent_roots)):
            continue
        if r["folder_book"] in scanned_books or (r["root_kind"] == "downloads" and cfg.get("scan_downloads")):
            con.execute("UPDATE files SET present=0 WHERE id=?", (r["id"],))
            changes[r["path"]] = "gone"
            stats["missing"] += 1
    con.execute("UPDATE scans SET finished=?, seen=?, new=?, changed=?, missing=?, read_errors=?, cloud_only=?, notes=? WHERE id=?",
                (now(), stats["seen"], stats["new"], stats["changed"], stats["missing"], stats["read_errors"],
                 stats["cloud_only"], json.dumps({"folders_missing": stats["folders_missing"],
                                                  "unreadable": stats["unreadable"][:200]}), scan_id))
    meta_set(con, "last_scan", now())
    if reindex:
        con.execute("DELETE FROM meta WHERE key='reindex_text'")
    log(con, who, "scan (read-only)", "book folders",
        note=f"{stats['seen']} files seen, {stats['new']} new, {stats['changed']} changed, {stats['missing']} gone"
             + (f"; {len(stats['folders_missing'])} folder(s) not found" if stats["folders_missing"] else "")
             + (f"; {len(stats['unreadable'])} file(s) could not be read: " + "; ".join(stats["unreadable"][:10])
                if stats["unreadable"] else ""))
    rev = revision(con)
    for path, kind in changes.items():
        con.execute("UPDATE files SET changed_rev=?, change_kind=? WHERE path=?", (rev, kind, path))
    stats["revision"] = rev
    con.commit()
    return stats
