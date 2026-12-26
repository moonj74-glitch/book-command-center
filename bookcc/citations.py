"""Citation checks set per book (0.4.18, Pitch and Plan v2 step 4). Jason chooses each book's citation style; nothing
is checked until he does. Read-only: the accepted text of each part is read and nothing is changed.

"chapter-notes": note numbers in the text (glued to the word or punctuation before them, as Word's superscript numbers
come out in plain text) and a "Notes" heading at the end of the chapter with one numbered note per paragraph. Checked:
the numbers run 1, 2, 3… in both places, every number has its note and every note its number, no note is empty, and no
note cites a source Jason excluded (for this part) or found disproven. Word's own footnotes aren't read as text, so a
chapter that uses them shows no note numbers."""
from __future__ import annotations

import re

from . import reading, sources
from .db import log

STYLES = {"chapter-notes": "Note numbers in the text and a Notes section at the end of each chapter",
          "none": "No citations (nothing to check)"}
_HEAD = {"notes", "endnotes", "end notes", "chapter notes"}
_MARK = re.compile(r"(?<=[^\W\d_]|[.,;:!?'\"”’)\]])(\d{1,3})(?=[\s.,;:!?)\]”’\"]|$)")
# A number after these may be something else: 3.5, 1,200, 10:30, John 3:16, p.12, the summer of '69, "12 men", B12, MP3.
_UNSURE = re.compile(r"(?:\d[.,:]|\b(?:pp?|vv?|no|nos|ch|chs|vol|fig|cf|ca|c)\.|(?:^|[\s(\[])['\"\u2018\u2019\u201d]|(?-i:\b[A-Z]{1,3}))$", re.I)
_NOTE = re.compile(r"\s*(\d{1,3})[.)]?(?:\s+(.*)|$)")


_NAMED = re.compile(r"\b(?:MP|B|CO)$")              # MP3, B12, CO2: never a note, even where its number is the next one


def set_style(con, code, style, who="Jason"):
    if style not in STYLES and style != "":
        raise ValueError("Choose a citation style from the list.")
    b = con.execute("SELECT citation_style FROM books WHERE code=?", (code,)).fetchone()
    if not b:
        raise ValueError("No such book.")
    con.execute("UPDATE books SET citation_style=? WHERE code=?", (style or None, code))
    log(con, who, "set citation style", code, before=b["citation_style"], after=style or "not checked")
    con.commit()


def _markers(paras) -> list:
    """The note numbers in the text, in order. A number that may be a decimal, a time, a Bible verse or a page counts
    as a note only where it is the next one due and that note isn't found elsewhere in the text."""
    found = [(int(m.group(1)), bool(_UNSURE.search(p[:m.start()]))) for p in paras for m in _MARK.finditer(p)
             if not _NAMED.search(p[:m.start()])]
    sure = {n for n, unsure in found if not unsure}
    out = []
    for n, unsure in found:
        if not unsure or (n not in sure and n == (out[-1] if out else 0) + 1):
            out.append(n)
    return out


def _seq(nums):
    """The first place a list of numbers stops running 1, 2, 3…, or None."""
    for i, n in enumerate(nums, 1):
        if n != i:
            return f"number {n} where {i} was expected"
    return None


def check_text(paras) -> dict:
    """The chapter-notes check on one part's paragraphs (its first paragraph, the heading, is left out)."""
    heads = [i for i, p in enumerate(paras) if p.strip().casefold().rstrip(":") in _HEAD]
    cut = heads[-1] if heads else len(paras)
    markers = _markers(paras[1:cut])
    notes = [(int(m.group(1)), (m.group(2) or "").strip()) for p in paras[cut + 1:] if p.strip() for m in [_NOTE.match(p)] if m]
    problems = []
    if markers and not heads:
        problems.append(f"{len(markers)} note number(s) in the text but no Notes section")
    if heads and not markers:
        problems.append("a Notes section but no note numbers in the text")
    if heads and not notes and markers:
        problems.append("the Notes section has no numbered notes")
    if markers and (s := _seq(markers)):
        problems.append(f"note numbers in the text don't run in order: {s}")
    if notes and (s := _seq([n for n, _ in notes])):
        problems.append(f"the notes don't run in order: {s}")
    if heads and markers and notes:
        mk, nt = set(markers), {n for n, _ in notes}
        if mk - nt:
            problems.append("no note for number(s) " + ", ".join(map(str, sorted(mk - nt))))
        if nt - mk:
            problems.append("note(s) " + ", ".join(map(str, sorted(nt - mk))) + " have no number in the text")
    empty = [n for n, t in notes if not t]
    if empty:
        problems.append("empty note(s): " + ", ".join(map(str, empty)))
    return {"markers": len(markers), "notes": len(notes), "problems": problems,
            "notes_text": "\n".join(t for _, t in notes)}


def check_book(con, code) -> dict:
    """{"style", "parts": [{unit, file, markers, notes, problems}]} for the book's accepted parts; style None = not set.
    The full manuscript isn't one of them: its note numbers start again in every chapter."""
    b = con.execute("SELECT citation_style FROM books WHERE code=?", (code,)).fetchone()
    style = b["citation_style"] if b else None
    out = {"style": style, "parts": []}
    if style != "chapter-notes":
        return out
    for a in con.execute("SELECT * FROM accepted WHERE code=? AND superseded_at IS NULL AND unit<>'M' ORDER BY unit", (code,)).fetchall():
        text, why = reading.text_of(con, reading.resolve(con, f"A{a['id']}"))
        row = {"unit": a["unit"], "file": a["src_name"]}
        if text is None:
            out["parts"].append(dict(row, markers=None, notes=None, problems=[f"couldn't be read: {why}"]))
            continue
        r = check_text(text.split("\n"))
        for h in sources.cited(con, code, a["unit"], r.pop("notes_text")):
            s = h["source"]
            r["problems"].append(f"a note cites {s['key']} ({s['title']}), {sources.STATUS[s['status']]}: {s['reason']}")
        out["parts"].append(dict(row, **r))
    return out
