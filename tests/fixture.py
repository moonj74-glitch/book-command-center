"""Build a stand-in copy of the four pilot book folders from their real file
listings (names, folders and dates only; the contents are made up)."""
from __future__ import annotations

import json
import os
import re
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
LISTINGS = HERE / "pilot-listings"
MAP = [("C:\\Users\\jason\\Dropbox\\Moon Book", "Moon Book"), ("C:\\Users\\jason\\iCloudDrive", "iCloudDrive")]

DOCX_CT = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
           '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
           '<Default Extension="xml" ContentType="application/xml"/>'
           '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
RELS = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')


def make_docx(path: Path, paragraphs: list[str]):
    body = "".join(f'<w:p><w:r><w:t xml:space="preserve">{_x(p)}</w:t></w:r></w:p>' for p in paragraphs)
    doc = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
           f'<w:body>{body}</w:body></w:document>')
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("[Content_Types].xml", DOCX_CT)
        z.writestr("_rels/.rels", RELS)
        z.writestr("word/document.xml", doc)


def _x(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def heading_for(name: str) -> str:
    stem = os.path.splitext(name)[0]
    m = re.search(r"(?:Ch|Chapter)[ _-]?(\d+)[ _-]+(.*)", stem)
    if m:
        title = re.split(r"[-_ ](?:rev\d|final|repaired|Final|Download|Fresh)", m.group(2))[0]
        return f"Chapter {int(m.group(1))}: {re.sub(r'[-_]+', ' ', title).strip()}"
    return re.sub(r"[-_]+", " ", stem)


def build(dest: Path) -> dict:
    roots = {}
    for jf in sorted(LISTINGS.glob("*.json")):
        d = json.loads(jf.read_text(encoding="utf-8"))
        root = d["root"]
        local = None
        for win, sub in MAP:
            if root.startswith(win):
                local = dest / sub / root[len(win):].lstrip("\\").replace("\\", "/")
        if local is None:
            continue
        # Jason moved this book on Oct 8: the fixture uses the new folder name
        local = Path(str(local).replace("Interconnectedness and New Discoveries", "Wrong Size of The World"))
        local.mkdir(parents=True, exist_ok=True)
        for ent in d["entries"]:
            p = local / ent["name"].replace("\\", "/")
            if ent["type"] == "dir":
                p.mkdir(parents=True, exist_ok=True)
                continue
            p.parent.mkdir(parents=True, exist_ok=True)
            ext = p.suffix.lower()
            words = ("lorem ipsum dolor sit amet " * 140).split()
            if ext == ".docx":
                make_docx(p, [heading_for(p.name), f"Text of {p.name}.", " ".join(words)])
            elif ext in (".md", ".txt"):
                p.write_text(f"# {heading_for(p.name)}\n\nText of {p.name}.\n\n" + " ".join(words), encoding="utf-8")
            else:
                p.write_bytes(f"stand-in for {p.name}".encode())
            mt = ent.get("mtimeMs")
            if mt:
                os.utime(p, (mt / 1000, mt / 1000))
    roots["icloud"] = str(dest / "iCloudDrive")
    roots["moonbook"] = str(dest / "Moon Book")
    roots["downloads"] = str(dest / "Downloads")
    (dest / "Downloads").mkdir(exist_ok=True)
    return roots
