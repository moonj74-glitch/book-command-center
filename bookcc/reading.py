"""Bounded reading (0.4): a book's documents in pages of limited size, with nothing skipped.

A source is named by a short reference:
  F<id>  a file found by the scan (its text as extracted at the last scan, for its recorded fingerprint)
  A<id>  an accepted version (the exact file in BCC's vault)

Every page says where it starts and ends in the whole text, how much remains, and where the next page is. Each page
carries a fingerprint of its place and exactly the text it returned (chunk_sha256), and the whole text has one too
(text_sha256). A work receipt cites the page fingerprints, so BCC can check coverage of its extracted text. That is not
proof that an AI read or understood it, and text extraction leaves things out (notes, images, layout), which still
need the original document. Reading changes nothing in the record (the only cache is in memory).
"""
from __future__ import annotations

import hashlib
import os
import re
from collections import OrderedDict

from . import access
from .scan import EXTRACT_VERSION, long_path, read_text, sha256
from .security import vault_path, accepted_bytes, filesystem_path

DEFAULT_CHARS = 20000
MAX_CHARS = 100000
MIN_CHARS = 500
MIN_EQUIVALENT_CHARS = 200

EXTRACTION_NOTE = {
    ".docx": "Paragraph text of the Word file; the text of each text box follows, as its own paragraphs, the paragraph "
             "it is anchored in. Footnotes, endnotes, comments, images, text box placement and table layout are not in "
             "this text; the original file has them.",
    ".pdf": "Text drawn from the PDF's pages (needs the optional pypdf). Line breaks, columns and images may not "
            "survive; the original file is authoritative.",
    ".epub": "Text of the EPUB's chapters in reading order, without images or styling.",
    ".md": "The file's own text.",
    ".txt": "The file's own text.",
}

_texts: OrderedDict = OrderedDict()        # (key) -> text, in memory only, newest last
_norms: OrderedDict = OrderedDict()


def _remember(store, key, value, keep=24):
    store[key] = value
    store.move_to_end(key)
    while len(store) > keep:
        store.popitem(last=False)
    return value


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def page_digest(start: int, end: int, chunk: str) -> str:
    """A page's fingerprint: SHA-256 of "<start>-<end>" and a line break, then the page's text. Its place is part of
    it, so it can't be confused with text_sha256, which every page shows: a whole-text citation needs the whole text."""
    return hashlib.sha256(f"{start}-{end}\n{chunk}".encode("utf-8")).hexdigest()


# ---------------------------------------------------------------- sources
def resolve(con, ref: str) -> dict:
    m = re.fullmatch(r"([FA])(\d+)", (ref or "").strip().upper())
    if not m:
        raise ValueError(f"'{ref}' is not a source reference. Use F<number> for a file or A<number> for an accepted version.")
    kind, n = m.group(1), int(m.group(2))
    if kind == "F":
        f = con.execute("SELECT * FROM files WHERE id=?", (n,)).fetchone()
        if not f:
            raise LookupError(f"No file F{n}")
        return {"ref": f"F{n}", "kind": "file", "row": f, "name": f["name"], "book": f["book"], "unit": f["unit"],
                "version": f["version_label"], "sha256": f["sha256"], "ext": (f["ext"] or "").lower(),
                "access": access.file_access(f), "original": f"/api/file/{n}/original"}
    a = con.execute("SELECT * FROM accepted WHERE id=?", (n,)).fetchone()
    if not a:
        raise LookupError(f"No accepted version A{n}")
    return {"ref": f"A{n}", "kind": "accepted", "row": a, "name": a["src_name"], "book": a["code"], "unit": a["unit"],
            "version": None, "sha256": a["sha256"], "ext": os.path.splitext(a["src_name"])[1].lower(),
            "superseded": bool(a["superseded_at"]),
            "access": "readable" if a["vault_path"] and filesystem_path(vault_path(con, a)).is_file() else "missing",
            "original": f"/api/book/{a['code']}/accepted/{a['unit']}/original"}


def text_of(con, src: dict):
    """(text, note) for a source, or (None, why not)."""
    if src["kind"] == "file":
        f = src["row"]
        if not f["present"]:
            return None, "not found at the last scan (missing, moved, or its folder was removed from the register)"
        t = con.execute("SELECT body FROM file_text WHERE path=?", (f["path"],)).fetchone()
        if t and t[0] is not None and (f["text_ver"] or 0) != EXTRACT_VERSION:
            return None, ("the text on record was taken by an earlier text extractor; the next scan reads the file "
                          "again")
        if not t or t[0] is None:
            why = access.ACCESS_TEXT.get(src["access"], src["access"])
            if src["access"] == "readable":
                why = ("no text on record: not a document BCC reads" if src["ext"] not in EXTRACTION_NOTE
                       else "no text on record: the document could not be read as text")
            return None, why
        note = f"Text extracted at the last scan (extractor version {EXTRACT_VERSION}) from the file with the fingerprint shown."
        if src["access"] == "online-only":
            note += " The file is online-only now; its fingerprint is unchanged since this text was taken."
        return t[0], note
    a = src["row"]
    if src["access"] != "readable":
        return None, "the vault copy of this accepted version is missing: Jason can run Verify Record"
    data = accepted_bytes(con, a)
    key = (a["sha256"], hashlib.sha256(data).hexdigest(), EXTRACT_VERSION)
    if key in _texts:
        return _texts[key], "Text of the exact accepted file (BCC's vault copy)."
    from .scan import text_from_bytes
    paras = text_from_bytes(data, src["ext"])
    if paras is None:
        return None, "the accepted file could not be read as text"
    return _remember(_texts, key, "\n".join(paras)), "Text of the exact accepted file (BCC's vault copy)."


# ---------------------------------------------------------------- pages
def page_end(text: str, start: int, max_chars: int) -> int:
    """Where a page starting at `start` ends: at a paragraph break when one falls in the second half of the page,
    otherwise exactly at the limit. The next page starts there, so no character is ever skipped."""
    n = len(text)
    hard = min(n, start + max_chars)
    if hard >= n:
        return n
    cut = text.rfind("\n", start + max_chars // 2, hard)
    return cut + 1 if cut >= 0 else hard


class TextChanged(ValueError):
    """The text changed between pages: going on would join two versions."""


def read(con, ref, start=0, max_chars=DEFAULT_CHARS, end=None, text_sha=None) -> dict:
    src = resolve(con, ref)
    text, note = text_of(con, src)
    base = {k: src[k] for k in ("ref", "name", "book", "unit", "version", "sha256", "access", "original")}
    if src.get("superseded"):
        base["superseded"] = True
    if text is None:
        raise PermissionError(f"{src['ref']} {src['name']}: {note}")
    n = len(text)
    whole = digest(text)
    if text_sha and not whole.startswith(str(text_sha).lower()):
        raise TextChanged(f"{src['ref']} {src['name']} has changed since the page you came from (its text fingerprint "
                          f"is now {whole[:16]}). Start again at start=0; earlier pages belong to the old text.")
    start = int(start or 0)
    max_chars = max(MIN_CHARS, min(MAX_CHARS, int(max_chars or DEFAULT_CHARS)))
    if start < 0 or start > n:
        raise ValueError(f"start must be between 0 and {n}")
    e = page_end(text, start, max_chars)
    if end not in (None, ""):
        e = max(start, min(e, int(end)))
    chunk = text[start:e]
    out = dict(base, total_chars=n, text_sha256=whole, start=start, end=e, chunk_sha256=page_digest(start, e, chunk),
               complete=start == 0 and e == n, remaining_chars=n - e,
               next=(f"/api/read/{src['ref']}?start={e}&max_chars={max_chars}&text={whole[:16]}" if e < n else None),
               source=note, extraction=EXTRACTION_NOTE.get(src["ext"], "Extracted text; the original file is authoritative."),
               text=chunk)
    if e < n and e - start == max_chars and "\n" not in text[start + max_chars // 2:e]:
        out["cut"] = "This page ends inside a long paragraph; the next page continues it."
    return out


# ---------------------------------------------------------------- the same text in a manuscript and a chapter file
def _normalized(text: str, key):
    """Whitespace collapsed to single spaces, with a map back to positions in the original text."""
    if key in _norms:
        return _norms[key]
    out, where, space = [], [], True
    for i, ch in enumerate(text):
        if ch.isspace():
            if not space:
                out.append(" ")
                where.append(i)
                space = True
        else:
            out.append(ch)
            where.append(i)
            space = False
    if out and out[-1] == " ":
        out.pop()
        where.pop()
    return _remember(_norms, key, ("".join(out), where), keep=8)


def contained(outer: str, outer_key, inner: str, inner_key):
    """(start, end) of `inner` inside `outer` when its whole text appears there word for word (only spacing and
    line breaks may differ); otherwise None. Nothing looser counts as the same text."""
    ni, _ = _normalized(inner, inner_key)
    if len(ni) < MIN_EQUIVALENT_CHARS:
        return None
    no, where = _normalized(outer, outer_key)
    pos = no.find(ni)
    if pos < 0 or no.find(ni, pos + 1) >= 0:          # absent, or present twice (ambiguous): not treated as the same
        return None
    return where[pos], where[pos + len(ni) - 1] + 1


def source_ref(item) -> str | None:
    """The reference for a task item: the accepted version when there is one, otherwise the file found."""
    if item.get("accepted_id"):
        return f"A{item['accepted_id']}"
    if item.get("file_id"):
        return f"F{item['file_id']}"
    return None


def equivalence(con, items) -> dict:
    """For the manuscript and chapter items of a task: which chapters' whole text is inside the manuscript, and where.
    Reading that stretch of the manuscript is then reading the chapter; nothing is assumed without this check."""
    ms = next((i for i in items if i["need"] == "manuscript" and source_ref(i)), None)
    out = {}
    if not ms:
        return out
    try:
        msrc = resolve(con, source_ref(ms))
        mtext, _ = text_of(con, msrc)
    except (LookupError, ValueError, OSError):
        return out
    if mtext is None:
        return out
    for it in items:
        if it["need"] != "chapter" or not source_ref(it):
            continue
        try:
            csrc = resolve(con, source_ref(it))
            ctext, _ = text_of(con, csrc)
        except (LookupError, ValueError, OSError):
            continue
        if ctext is None:
            continue
        span = contained(mtext, ("m", msrc["ref"], msrc["sha256"]), ctext, ("c", csrc["ref"], csrc["sha256"]))
        if span:
            out[source_ref(it)] = {"manuscript": msrc["ref"], "start": span[0], "end": span[1]}
    return out
