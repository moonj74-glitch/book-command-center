"""Word reports (0.4.17, Plan v2 Phase 5): a book's state as a Word file Jason can read, print or pass on. Written to
BCC's export folder (never into a book's folders) under a new name each time, so an earlier report is never replaced.
A report is a snapshot of the record, not a decision: it approves, publishes and sends nothing."""
from __future__ import annotations

import datetime as _dt
import json
from pathlib import Path
from xml.sax.saxutils import escape

from . import __version__, clearance, fidelity, production, resume, sources
from .db import log
from .outputs import DOC_RELS, DOCX_RELS, DOCX_TYPES, W, _xml_safe, _zip_bytes

STYLES = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
          f'<w:styles xmlns:w="{W}">'
          '<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Georgia" w:hAnsi="Georgia" w:cs="Georgia"/>'
          '<w:sz w:val="22"/></w:rPr></w:rPrDefault><w:pPrDefault><w:pPr><w:spacing w:after="120" w:line="276" w:lineRule="auto"/>'
          '</w:pPr></w:pPrDefault></w:docDefaults>'
          '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>'
          '<w:style w:type="paragraph" w:styleId="Title"><w:name w:val="Title"/><w:basedOn w:val="Normal"/><w:qFormat/>'
          '<w:rPr><w:b/><w:sz w:val="40"/></w:rPr></w:style>'
          '<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/><w:basedOn w:val="Normal"/>'
          '<w:next w:val="Normal"/><w:qFormat/><w:pPr><w:keepNext/><w:spacing w:before="360" w:after="120"/>'
          '<w:outlineLvl w:val="0"/></w:pPr><w:rPr><w:b/><w:sz w:val="28"/></w:rPr></w:style>'
          '</w:styles>')


class _Doc:
    def __init__(self):
        self.body = []

    def p(self, text, style=None, bold=False, small=False):
        ppr = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ""
        rpr = "<w:rPr>" + ("<w:b/>" if bold else "") + ('<w:sz w:val="18"/>' if small else "") + "</w:rPr>"
        self.body.append(f'<w:p>{ppr}<w:r>{rpr}<w:t xml:space="preserve">{escape(_xml_safe(str(text)))}</w:t></w:r></w:p>')

    def h(self, text):
        self.p(text, "Heading1")

    def bullets(self, items, empty):
        for it in items or [empty]:
            self.p(("• " if items else "") + it)

    def table(self, head, rows):
        border = "".join(f'<w:{s} w:val="single" w:sz="4" w:space="0" w:color="999999"/>'
                         for s in ("top", "left", "bottom", "right", "insideH", "insideV"))

        def cell(t, bold=False):
            b = "<w:rPr><w:b/></w:rPr>" if bold else ""
            return (f'<w:tc><w:p><w:pPr><w:spacing w:after="0"/></w:pPr><w:r>{b}<w:t xml:space="preserve">'
                    f'{escape(_xml_safe(str(t if t is not None else "")))}</w:t></w:r></w:p></w:tc>')
        self.body.append(f'<w:tbl><w:tblPr><w:tblW w:w="5000" w:type="pct"/><w:tblBorders>{border}</w:tblBorders></w:tblPr>'
                         + "<w:tblGrid>" + f'<w:gridCol w:w="{10080 // len(head)}"/>' * len(head) + "</w:tblGrid>"
                         + "<w:tr><w:trPr><w:tblHeader/></w:trPr>" + "".join(cell(x, True) for x in head) + "</w:tr>"
                         + "".join("<w:tr>" + "".join(cell(x) for x in r) + "</w:tr>" for r in rows) + "</w:tbl>")
        self.p("")

    def bytes(self) -> bytes:
        doc = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document xmlns:w="{W}"><w:body>'
               + "".join(self.body) + '<w:sectPr><w:pgSz w:w="12240" w:h="15840"/>'
               '<w:pgMar w:top="1080" w:right="1080" w:bottom="1080" w:left="1080" w:header="720" w:footer="720" w:gutter="0"/>'
               '</w:sectPr></w:body></w:document>')
        return _zip_bytes([("[Content_Types].xml", DOCX_TYPES.encode()), ("_rels/.rels", DOCX_RELS.encode()),
                           ("word/_rels/document.xml.rels", DOC_RELS.encode()), ("word/styles.xml", STYLES.encode()),
                           ("word/document.xml", doc.encode("utf-8"))])


def book_report(con, cfg, code, who="Jason") -> Path:
    """Writes CODE Report <date time>.docx in the export folder's Reports folder and returns its path."""
    s = resume.screen(con, cfg, code)
    b, r = s["book"], s["resume"]
    code = b["code"]
    stamp = _dt.datetime.now()
    d = _Doc()
    d.p(f"{b['title']} ({code})", "Title")
    d.p(f"Book report, {stamp:%B} {stamp.day}, {stamp:%Y, %H:%M}. Book Command Center {__version__}, record revision {r['revision']}, "
        f"last folder scan {(r['last_scan'] or 'never')[:16]}. A snapshot of the record: it approves, publishes and sends nothing.",
        small=True)
    d.h("Where it stands")
    d.p(f"Stage: {b['stage']}" + ("" if r["book"]["stage_confirmed"] else " (imported, not yet confirmed by you)"))
    d.p(f"Parts accepted: {len(s['accepted'])} of {len(s['units'])}")
    d.p(f"Working conversation: {b['conversation'] or 'not recorded'}")
    d.h("Restrictions")
    d.bullets([f"{h['unit']}: {h['text']} (set {h['set_at'][:10]})" for h in r["holds"]], "No holds.")
    d.h("Next authorized action")
    na = r["authorization"]["next_action"]
    d.p(f"{na['text']}" + (f" (for {na['assigned_to']})" if na["assigned_to"] else "") + f", set {na['set_at'][:10]}" if na
        else "None: AIs are told to ask you first.")
    d.h("Waiting on you")
    d.bullets([(f"{n} " if n > 1 or "no next action" not in t else "") + t for n, t, _ in s["on_jason"]], "Nothing.")
    d.h("Waiting on an AI")
    d.bullets([f"A{a['id']}: {a['ai']}, {a['task']}, " + (", ".join(json.loads(a["scope"])) if a["scope"] else "whole book")
               + f" (assigned {a['created'][:10]})" for a in s["on_ai"]], "No open assignments.")
    d.h("Parts")
    if s["units"]:
        d.table(["Part", "Accepted file", "Words", "Accepted", "Evidence", "Status"],
                [[u["label"], u["accepted"]["src_name"] if u["accepted"] else "—", u["accepted"]["words"] if u["accepted"] else "",
                  u["accepted"]["accepted_at"][:10] if u["accepted"] else "", u["accepted"]["evidence"] if u["accepted"] else "",
                  u["status"]] for u in s["units"]])
    else:
        d.p("No parts found.")
    sm = clearance.summary(con, code)
    d.h("Review issues")
    d.p(f"Open: {sm['open']}" + ("" if not any(sm["by_category"].values()) else " (" + ", ".join(
        f"{v} {k}" for k, v in sm["by_category"].items() if v) + ")"))
    d.h("Production files")
    rows = []
    for f in fidelity.candidates(con, code):
        rel, lapsed = production.release(con, f)
        rows.append([f["name"], f"approved {rel['at'][:10]}" if rel and not lapsed else f"approval lapsed: {lapsed}" if rel
                     else "not approved"])
    if rows:
        d.table(["File", "Release"], rows)
    else:
        d.p("No whole-book files found.")
    reg = sources.register(con, code)
    d.h("Sources")
    if reg:
        n = {k: sum(1 for x in reg if x["status"] == k) for k in sources.STATUS}
        d.p(", ".join(f"{v} {sources.STATUS[k]}" for k, v in n.items()) + f"; {len(sources.pending(con, code))} change(s) waiting for you.")
        d.bullets([f"{x['key']}: {x['title']} ({sources.STATUS[x['status']]}: {x['reason']})" for x in reg if x["status"] != "in_use"], "")
    else:
        d.p("No sources recorded.")
    d.h("Done last")
    d.bullets([f"{ev['at'][:16]} {ev['who']}: {ev['action']} ({ev['target']})" for ev in s["recent"]], "Nothing recorded yet.")
    folder = Path(cfg["_export"]) / "Reports"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{code} Report {stamp:%Y-%m-%d %H%M%S}.docx"
    n = 2
    while path.exists():
        path = folder / f"{code} Report {stamp:%Y-%m-%d %H%M%S} ({n}).docx"
        n += 1
    path.write_bytes(d.bytes())
    log(con, who, "wrote a Word report", code, after=str(path))
    con.commit()
    return path
