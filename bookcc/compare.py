"""Cross-book comparison (0.4.18, Pitch and Plan v2 step 4): passages that appear in more than one book, shown side by
side, so a case study or a paragraph reused in two books is seen before both are published. Read-only: it reads the
accepted text of every book and changes nothing. Only near-verbatim reuse is found (runs of eight words in common);
a passage rewritten in other words is not."""
from __future__ import annotations

import re
from collections import defaultdict

from . import reading
from .db import now

MIN_WORDS = 40          # shorter paragraphs (headings, epigraphs, stock phrases) are left out
RUN = 8                 # words in a row that must match
SHARE = 0.5             # the share of the shorter paragraph's runs found in the other


def _runs(words):
    return {hash(tuple(words[i:i + RUN])) for i in range(len(words) - RUN + 1)}


def repeats(con, books=None) -> dict:
    """{"pairs": [{a, b, share}], "read": parts read, "unreadable": [...], "at": when}, strongest first."""
    paras, unreadable, read = [], [], 0
    q = "SELECT * FROM accepted WHERE superseded_at IS NULL" + (" AND code IN (%s)" % ",".join("?" * len(books)) if books else "")
    for a in con.execute(q + " ORDER BY code, unit", list(books or [])).fetchall():
        text, why = reading.text_of(con, reading.resolve(con, f"A{a['id']}"))
        if text is None:
            unreadable.append(f"{a['code']} {a['unit']}: {why}")
            continue
        read += 1
        for i, p in enumerate(text.split("\n")):
            words = re.findall(r"\w+", p.casefold())
            if len(words) >= MIN_WORDS:
                paras.append({"code": a["code"], "unit": a["unit"], "file": a["src_name"], "n": i + 1, "text": p.strip(),
                              "runs": _runs(words)})
    index = defaultdict(list)
    for k, p in enumerate(paras):
        for h in p["runs"]:
            index[h].append(k)
    shared = defaultdict(int)
    for ks in index.values():
        if len(ks) > 60:                    # a phrase in very many paragraphs is boilerplate, not a reused passage
            continue
        for x in range(len(ks)):
            for y in range(x + 1, len(ks)):
                if paras[ks[x]]["code"] != paras[ks[y]]["code"]:
                    shared[ks[x], ks[y]] += 1
    pairs = []
    for (x, y), n in shared.items():
        share = n / min(len(paras[x]["runs"]), len(paras[y]["runs"]))
        if share >= SHARE:
            pairs.append({"a": {k: v for k, v in paras[x].items() if k != "runs"},
                          "b": {k: v for k, v in paras[y].items() if k != "runs"}, "share": round(min(share, 1.0), 2)})
    pairs.sort(key=lambda p: (-p["share"], p["a"]["code"], p["b"]["code"]))
    return {"pairs": pairs, "read": read, "unreadable": unreadable, "at": now()}
