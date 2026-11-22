"""Surgical repairs (0.4.11, Plan v2 §5.7).

Jason orders a repair of one accepted part: the exact base version, the paragraphs that may change, the paragraphs
that are protected, and his acceptance checks. While the order is open, accepting a new version of that part first
compares it with the base, paragraph by paragraph: a change outside the authorized paragraphs blocks acceptance.
The comparison is of extracted text only. A passing check proves the change stayed in scope, not that the repair is good:
accepting it is still Jason's decision, and an AI saying its repair is right approves nothing."""
from __future__ import annotations

import difflib
import json
import re

from . import reading
from .scan import EXTRACT_VERSION
from .db import log, now

EXCERPT = 160
STATE_TEXT = {"in_scope": "every text change is inside the authorized paragraphs (notes, pictures and formatting not compared)",
              "out_of_scope": "changes outside the authorized paragraphs",
              "unchanged": "no change from the base text",
              "cannot_check": "can't be checked"}


def parse_ranges(spec: str) -> list:
    """'12-14, 30' -> [[12, 14], [30, 30]]."""
    out = []
    for part in re.split(r"[,;\s]+", (spec or "").strip()):
        if not part:
            continue
        m = re.fullmatch(r"(\d+)(?:-(\d+))?", part)
        if not m:
            raise ValueError(f"'{part}' isn't a paragraph number or range. Write them like 12-14, 30.")
        a, b = int(m.group(1)), int(m.group(2) or m.group(1))
        if a < 1 or b < a:
            raise ValueError(f"'{part}' isn't a valid range.")
        out.append([a, b])
    return out


def _in(n: int, ranges) -> bool:
    return any(a <= n <= b for a, b in ranges)


def _spec(ranges) -> str:
    return ", ".join(str(a) if a == b else f"{a}-{b}" for a, b in ranges) or "none"


def _paras(con, ref):
    text, why = reading.text_of(con, reading.resolve(con, ref))
    return (text.split("\n") if text else None), why


def base_paragraphs(con, order):
    return _paras(con, f"A{order['base_accepted_id']}")


def open_order(con, code, unit):
    return con.execute("SELECT * FROM repairs WHERE code=? AND unit=? AND state='open'", (code, unit)).fetchone()


def get(con, rid):
    r = con.execute("SELECT * FROM repairs WHERE id=?", (rid,)).fetchone()
    if not r:
        raise LookupError(f"No repair order RP{rid}")
    return r


def create(con, code, unit, allowed, protected, checks, note=None, who="Jason") -> int:
    """Jason's repair order (dashboard only). The base is the version accepted now."""
    a = con.execute("SELECT * FROM accepted WHERE code=? AND unit=? AND superseded_at IS NULL", (code, unit)).fetchone()
    if not a:
        raise ValueError("Accept a version of this part first: a repair works from an exact accepted base.")
    if open_order(con, code, unit):
        raise ValueError("This part already has an open repair order. Finish or cancel it first.")
    paras, why = _paras(con, f"A{a['id']}")
    if not paras:
        raise ValueError(f"The accepted text can't be read ({why}), so there are no paragraphs to authorize.")
    allow, prot = parse_ranges(allowed), parse_ranges(protected)
    if not allow:
        raise ValueError("Name the paragraphs the repair may change.")
    for a_, b_ in allow + prot:
        if b_ > len(paras):
            raise ValueError(f"The accepted text has {len(paras)} paragraphs; {a_}-{b_} goes past the end.")
    both = [n for n in range(1, len(paras) + 1) if _in(n, allow) and _in(n, prot)]
    if both:
        raise ValueError(f"Paragraph(s) {_spec([[n, n] for n in both])} are both authorized and protected.")
    cur = con.execute("INSERT INTO repairs(code,unit,base_accepted_id,base_sha256,base_name,base_paragraphs,extract_version,allowed,"
                      "protected,checks,note,created,by,state) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,'open')",
                      (code, unit, a["id"], a["sha256"], a["src_name"], len(paras), EXTRACT_VERSION, json.dumps(allow), json.dumps(prot),
                       (checks or "").strip() or None, (note or "").strip() or None, now(), who))
    log(con, who, "ordered repair", f"{code} {unit}", after=f"RP{cur.lastrowid}: may change {_spec(allow)}; protected "
        f"{_spec(prot)}; base {a['src_name']} (sha256 {a['sha256'][:12]})", note=note)
    con.commit()
    return cur.lastrowid


def cancel(con, rid, note, who="Jason"):
    r = get(con, rid)
    if r["state"] != "open":
        raise ValueError(f"RP{rid} is {r['state']}, not open.")
    if not (note or "").strip():
        raise ValueError("Say why the repair order is cancelled.")
    con.execute("UPDATE repairs SET state='cancelled', closed_at=?, closed_note=? WHERE id=?", (now(), note.strip(), rid))
    log(con, who, "cancelled repair", f"{r['code']} {r['unit']}", before=f"RP{rid}", note=note)
    con.commit()


def _x(paras, i, j) -> str:
    t = " / ".join(paras[i:j])
    return t if len(t) <= EXCERPT else t[:EXCERPT - 1] + "…"


def check(con, order, f) -> dict:
    """Compares a candidate file with the order's base, paragraph by paragraph (extracted text only)."""
    res = {"order": order["id"], "file_id": f["id"], "name": f["name"], "sha256": f["sha256"], "changes": [],
           "changes_record": [r["name"] for r in con.execute(
               "SELECT name FROM files WHERE book=? AND unit=? AND doc_type='CHANGES' AND present=1 AND version IS ? ORDER BY name",
               (f["book"], f["unit"], f["version"]))]}

    def cannot(why):
        return dict(res, state="cannot_check", why=why)
    if (f["book"], f["unit"]) != (order["code"], order["unit"]):
        return cannot("it isn't a version of the part this order is for")
    cur = con.execute("SELECT id FROM accepted WHERE code=? AND unit=? AND superseded_at IS NULL", (order["code"], order["unit"])).fetchone()
    if not cur or cur["id"] != order["base_accepted_id"]:
        return cannot("the order's base is no longer the accepted version of this part; cancel the order and make a new one")
    if f["sha256"] and f["sha256"] == order["base_sha256"]:
        return dict(res, state="unchanged", why="this is the base file itself")
    if order["extract_version"] != EXTRACT_VERSION:
        return cannot("BCC now reads text differently from when the order was made, so its paragraph numbers may not match; "
                      "cancel the order and make a new one")
    base, why = base_paragraphs(con, order)
    if base is None:
        return cannot(f"the base text can't be read ({why})")
    if len(base) != order["base_paragraphs"]:
        return cannot("the base text now reads differently from when the order was made (paragraph numbers would shift)")
    cand, why = _paras(con, f"F{f['id']}")
    if cand is None:
        return cannot(f"the candidate's text isn't available ({why})")
    allow, prot = json.loads(order["allowed"]), json.loads(order["protected"])
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, base, cand, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        if tag == "insert":
            near = [n for n in (i1, i1 + 1) if 1 <= n <= len(base)]
            ok = any(_in(n, allow) for n in near) and not any(_in(n, prot) for n in near)   # never against protected text
            where = (f"new text after paragraph {i1}" if i1 else "new text before paragraph 1") + (
                " (next to protected text)" if any(_in(n, prot) for n in near) else "")
        else:
            touched = range(i1 + 1, i2 + 1)
            ok = all(_in(n, allow) and not _in(n, prot) for n in touched)
            where = f"paragraph {i1 + 1}" if i2 - i1 == 1 else f"paragraphs {i1 + 1}-{i2}"
            if any(_in(n, prot) for n in touched):
                where += " (protected)"
        res["changes"].append({"kind": {"replace": "changed", "delete": "removed", "insert": "added"}[tag], "where": where,
                               "before": _x(base, i1, i2), "after": _x(cand, j1, j2), "in_scope": ok})
    if not res["changes"]:
        return dict(res, state="unchanged", why="the text is the same as the base (formatting is not compared)")
    bad = [c for c in res["changes"] if not c["in_scope"]]
    return dict(res, state="out_of_scope" if bad else "in_scope",
                why=("; ".join(f"{c['kind']}: {c['where']}" for c in bad) if bad else STATE_TEXT["in_scope"]))


def gate(con, f):
    """Called by accept() before anything is copied: with an order open for the part, only an in-scope file passes."""
    order = open_order(con, f["book"], f["unit"])
    if not order:
        return None
    c = check(con, order, f)
    if c["state"] != "in_scope":
        raise ValueError(f"Repair order RP{order['id']} is open for this part, and {f['name']} "
                         + {"out_of_scope": "changes text outside the authorized paragraphs: ",
                            "unchanged": "makes no change to the base: ",
                            "cannot_check": "can't be checked: "}[c["state"]] + c["why"]
                         + ". Nothing was accepted. To accept a different version, cancel the repair order first.")
    return order, c


def close(con, order, c, who="Jason"):
    done = con.execute("UPDATE repairs SET state='done', closed_at=?, closed_note=?, result_sha256=? WHERE id=? AND state='open'",
                (now(), f"accepted {c['name']} ({len(c['changes'])} text change(s), all in scope; Jason's acceptance checks "
                       "are his own, not checked by BCC)", c["sha256"], order["id"]))
    if done.rowcount != 1:                                  # accept() rolls back: nothing is accepted
        raise ValueError(f"Repair order RP{order['id']} is no longer open. Nothing was accepted.")
    log(con, who, "repair done", f"{order['code']} {order['unit']}", after=f"RP{order['id']}: {c['name']} (sha256 {(c['sha256'] or '')[:12]})")


def card(con, rid) -> dict:
    """/api/repair/ID: the order as the repairing AI needs it, with the base paragraphs numbered."""
    r = get(con, rid)
    base, why = base_paragraphs(con, r)
    return {"repair": f"RP{r['id']}", "book": r["code"], "unit": r["unit"], "state": r["state"],
            "base": {"name": r["base_name"], "sha256": r["base_sha256"], "accepted": f"A{r['base_accepted_id']}",
                     "original": f"/api/book/{r['code']}/accepted/{r['unit']}/original"},
            "may_change": _spec(json.loads(r["allowed"])), "protected": _spec(json.loads(r["protected"])),
            "acceptance_checks": r["checks"], "acceptance_checks_note": "Jason's own checks; BCC does not check them.",
            "note": r["note"], "created": r["created"],
            "rules": ["Start from the base file named here, and change only the paragraphs in may_change. New text may be "
                      "added next to them, but not next to a protected one.",
                      "Leave every other paragraph exactly as it is, and never touch a protected one.",
                      "Return the whole repaired file and a short CHANGES record (for example 'CODE C6v5 CHANGES.md').",
                      "BCC compares your file with the base, paragraph by paragraph. A change outside the authorized "
                      "paragraphs blocks acceptance. Your own check of the repair approves nothing: Jason decides."],
            "paragraphs": [{"n": i + 1, "text": p} for i, p in enumerate(base)] if base else None,
            "paragraphs_note": ("Paragraphs as BCC extracts them from the base file: every non-empty paragraph in document "
                                "order, numbered from 1.") if base else f"The base text can't be read: {why}"}
