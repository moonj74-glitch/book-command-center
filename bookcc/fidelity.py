"""Source fidelity (0.4.12, Pitch and Plan v2 §5.5): does a production file (an EPUB, PDF or manuscript found in the book's
folders) carry the text of the accepted parts, every paragraph, in chapter-list order?

A technically valid EPUB with an older Chapter 6 fails this check. The comparison is of extracted text only: notes,
pictures, tables' layout and formatting are not compared, and a passing check is not a format validation (EPUBCheck),
a reading inspection or a release approval. Read-only: nothing is recorded."""
from __future__ import annotations

import difflib
import re
import unicodedata

from . import outputs, reading

CHECK_VERSION = 1
EXCERPT = 160
BIG_BLOCK = 6000      # tokens; shortcut: a larger mismatched block is reported as one difference without word detail
STATE_TEXT = {"matches": "every paragraph of the accepted parts is in this file, in order",
              "minor": "every word of the accepted parts is in this file, in order, but some punctuation differs",
              "differs": "the text differs from the accepted parts",
              "cannot_check": "can't be checked"}
LIMITS = ("Text only: notes, pictures, tables' layout and formatting are not compared. Typographic quotes, dashes, spacing, "
          "letter case and note numbers added in the file are ignored (a changed or missing number is a difference). This is not "
          "EPUBCheck, a reading inspection or a release approval.")

_TYPO = str.maketrans({"‘": "'", "’": "'", "‚": "'", "‛": "'", "“": '"', "”": '"', "„": '"',
                       "–": "-", "—": "-", "‒": "-", "―": "-", "−": "-",
                       "­": None, "​": None, "‌": None, "‍": None, "﻿": None})
_GLUED = re.compile(r"(?<=[^\W\d_])(\d{1,3})(?=\W|$)")       # "word12" -> "word 12", so a note number is a token of its own
_MARK = re.compile(r"\d{1,3}|[\[\]()]")


def norm(p: str) -> str:
    p = unicodedata.normalize("NFKC", p).translate(_TYPO)          # NFKC: no-break spaces, "…", superscript digits
    p = _GLUED.sub(r" \1", p)
    p = re.sub(r"\s*-\s*", "-", p)
    return re.sub(r"\s+", " ", p).strip().casefold()


def _tokens(paras) -> tuple[list[str], list[int]]:
    """Words and punctuation marks, and the paragraph (offset into paras) each one comes from."""
    pairs = [(t, k) for k, p in enumerate(paras) for t in re.findall(r"\w+|[^\w\s]", p)]
    return [t for t, _ in pairs], [k for _, k in pairs]


def _x(paras, i, j) -> str:
    t = " / ".join(paras[i:j])
    return t if len(t) <= EXCERPT else t[:EXCERPT - 1] + "…"


def candidates(con, code):
    """Whole-book files found for the book: manuscripts, and EPUBs and PDFs of no single part outside the source folders
    (research folders hold source PDFs)."""
    return con.execute("SELECT * FROM files WHERE book=? AND present=1 AND (unit='M' OR (kind IN ('epub','pdf') AND unit IS NULL "
                       "AND COALESCE(role,'') NOT IN ('research','intake','image','audio'))) ORDER BY mtime DESC", (code,)).fetchall()


def _paras(con, ref):
    text, why = reading.text_of(con, reading.resolve(con, ref))
    return ([p for p in text.split("\n") if p.strip()] if text else None), why


def _other_version(con, part, accepted_share, have):
    """The version of this part the file seems to carry instead, if one matches it better than the accepted one."""
    best = None
    for f in con.execute("SELECT * FROM files WHERE book=? AND unit=? AND present=1 AND doc_type IS NULL AND sha256 IS NOT ? "
                         "ORDER BY mtime DESC", (part["accepted"]["code"], part["unit"], part["accepted"]["sha256"])):
        paras, _ = _paras(con, f"F{f['id']}")
        long_ = [n for n in map(norm, paras or []) if len(n) > 20]          # headings and scene breaks prove nothing
        share = sum(n in have for n in long_) / len(long_) if long_ else 0
        if share >= 0.9 and share > accepted_share and (not best or share > best[1]):
            best = (f["name"], share)
    return best and best[0]


def check(con, f) -> dict:
    code = f["book"]
    res = {"file_id": f["id"], "name": f["name"], "sha256": f["sha256"], "check_version": CHECK_VERSION, "limits": LIMITS,
           "parts": [], "extra": []}

    def cannot(why):
        return dict(res, state="cannot_check", why=why)
    r = outputs.readiness(con, code)
    blocking = [p for p in r["problems"] if not p.startswith("Hold on")]
    if blocking:
        return cannot(" ".join(blocking))
    cand, why = _paras(con, f"F{f['id']}")
    if cand is None:
        return cannot(f"this file's text isn't available ({why})")
    base, owner = [], []
    for i, p in enumerate(r["parts"]):
        paras, why = _paras(con, f"A{p['accepted']['id']}")
        if not paras:
            return cannot(f"the accepted text of {p['accepted']['src_name']} can't be read ({why or 'it has no text'})")
        base += paras
        owner += [i] * len(paras)
    nb, nc = [norm(p) for p in base], [norm(p) for p in cand]
    have, base_set = set(nc), set(nb)
    heads = {nb[k] for k in range(len(nb)) if k == 0 or owner[k - 1] != owner[k]}   # a contents page repeats these
    diffs = {i: [] for i in range(len(r["parts"]))}
    minor = False

    def note(i, kind, i1, i2, j1, j2):
        diffs[i].append({"kind": kind, "accepted": _x(base, i1, i2), "file": _x(cand, j1, j2)})
    ops = difflib.SequenceMatcher(None, nb, nc, autojunk=False).get_opcodes()
    removed = {n for tag, i1, i2, _, _ in ops if tag == "delete" for n in nb[i1:i2]}
    for tag, i1, i2, j1, j2 in ops:
        if tag == "equal":
            continue
        if tag == "insert":
            repeated = any(n in base_set and n not in removed and n not in heads and len(n) > 20 for n in nc[j1:j2])
            if 0 < i1 < len(nb) and owner[i1 - 1] == owner[i1]:
                note(owner[i1], "accepted text repeated" if repeated else "text added inside the part", i1, i1, j1, j2)
            elif all(n in removed for n in nc[j1:j2]):          # a part's text moved here: reported there as out of order
                pass
            elif repeated:
                note(owner[i1 - 1] if i1 else 0, "accepted text repeated", i1, i1, j1, j2)
            else:
                res["extra"].append({"after": r["parts"][owner[i1 - 1]]["unit"] if i1 else None, "paragraphs": j2 - j1,
                                     "file": _x(cand, j1, j2)})
            continue
        if tag == "delete":
            moved = all(n in have for n in nb[i1:i2])
            note(owner[i1], "in the file, but out of order" if moved else "missing from the file", i1, i2, j1, j2)
            continue
        (tb, pb), (tc, pc) = _tokens(nb[i1:i2]), _tokens(nc[j1:j2])
        if len(tb) + len(tc) > BIG_BLOCK:
            note(owner[i1], "wording differs", i1, i2, j1, j2)
            continue
        starts = i1 == 0 or owner[i1 - 1] != owner[i1]                      # the block begins a part / ends one
        ends = i2 == len(nb) or owner[i2] != owner[i2 - 1]
        kinds = {}                                                          # part -> kinds of difference in this block
        for t2, a1, a2, b1, b2 in difflib.SequenceMatcher(None, tb, tc, autojunk=False).get_opcodes():
            if t2 == "equal":
                continue
            if t2 == "insert" and all(_MARK.fullmatch(t) for t in tc[b1:b2]) and any(t.isdigit() for t in tc[b1:b2]):
                continue                                                    # a note number the file adds (EPUB note links)
            whole = t2 == "insert" and (b1 == 0 or pc[b1 - 1] != pc[b1]) and (b2 == len(tc) or pc[b2] != pc[b2 - 1])
            if whole and ((a1 == 0 and starts) or (a1 == len(tb) and ends)):  # whole paragraphs, e.g. a title page
                after = (owner[i1 - 1] if i1 else None) if a1 == 0 else owner[i2 - 1]
                res["extra"].append({"after": None if after is None else r["parts"][after]["unit"],
                                     "paragraphs": pc[b2 - 1] - pc[b1] + 1, "file": _x(cand, j1 + pc[b1], j1 + pc[b2 - 1] + 1)})
                continue
            at = owner[i1 + (pb[a1] if a1 < len(pb) else pb[-1])] if pb else owner[i1]   # the part these tokens belong to
            kinds.setdefault(at, set()).add("punct" if all(not re.match(r"\w", t) for t in tb[a1:a2] + tc[b1:b2]) else "words")
        for at, k in kinds.items():                     # only punctuation is minor; paragraph breaks alone are no difference
            minor = minor or k == {"punct"}
            note(at, "wording differs" if "words" in k else "punctuation differs", i1, i2, j1, j2)
    for i, p in enumerate(r["parts"]):
        own = [n for n, o in zip(nb, owner) if o == i and len(n) > 20]
        bad = [d for d in diffs[i] if d["kind"] != "punctuation differs"]
        share = sum(n in have for n in own) / len(own) if own else 1
        res["parts"].append({"ord": p["ord"], "unit": p["unit"], "accepted_name": p["accepted"]["src_name"],
                             "state": "differs" if bad else "minor" if diffs[i] else "matches", "differences": diffs[i],
                             "other_version": _other_version(con, p, share, have) if bad else None})
    wrong = [p for p in res["parts"] if p["state"] == "differs"]
    state = "differs" if wrong else "minor" if minor else "matches"
    from .logic import unit_label
    why = ("; ".join(unit_label(p["unit"]) + (f" carries {p['other_version']} instead of the accepted version" if p["other_version"]
                                               else ": " + ", ".join(sorted({d['kind'] for d in p['differences']})))
                     for p in wrong) if wrong else STATE_TEXT[state])
    return dict(res, state=state, why=why)
