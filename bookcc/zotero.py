"""Zotero, read-only (0.4.16, Plan v2 Phase 3). Reads Jason's Zotero library (zotero.sqlite in Zotero's data directory,
named in config.json as "zotero_dir") without changing it: the file is opened read-only and immutable, so Zotero can
stay open and nothing is ever written to it. Nothing is copied into BCC's database; each search reads Zotero afresh."""
from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from urllib.parse import quote

SKIP_TYPES = ("attachment", "note", "annotation")
SHOWN = ("title", "date", "DOI", "url", "publicationTitle", "bookTitle", "publisher")


def library_path(cfg):
    d = cfg.get("zotero_dir")
    if not d:
        return None
    p = Path(d)
    return p if p.suffix.lower() == ".sqlite" else p / "zotero.sqlite"


def _open(cfg):
    p = library_path(cfg)
    if not p:
        raise ValueError('Zotero isn\'t set up. Put Zotero\'s data directory (Zotero: Edit → Settings → Advanced → Files and '
                         'Folders → Data Directory Location) in config.json as "zotero_dir".')
    if not os.path.isfile(p):
        raise ValueError(f"Zotero's library isn't at {p}. Check \"zotero_dir\" in config.json.")
    full = p.resolve().as_posix()                # as_uri() puts a network drive's name where SQLite allows none
    try:
        con = sqlite3.connect("file://" + ("" if full.startswith("/") else "/") + quote(full) + "?mode=ro&immutable=1", uri=True)
    except sqlite3.Error as ex:
        raise ValueError(f"Zotero's library couldn't be read ({ex}). Nothing was changed.")
    con.row_factory = sqlite3.Row
    return con


def search(cfg, q, limit=40) -> list:
    """Zotero items whose fields or creators contain every word of q (title, authors, year, DOI, journal…)."""
    words = [w for w in (q or "").split() if w]
    if not words:
        return []
    con = _open(cfg)
    try:
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        where = ["t.typeName NOT IN (?,?,?)"]
        args = list(SKIP_TYPES)
        if "deletedItems" in tables:
            where.append("i.itemID NOT IN (SELECT itemID FROM deletedItems)")
        for w in words:
            like = f"%{w}%"
            where.append("(i.itemID IN (SELECT d.itemID FROM itemData d JOIN itemDataValues v ON v.valueID=d.valueID "
                         "WHERE v.value LIKE ?) OR i.itemID IN (SELECT ic.itemID FROM itemCreators ic JOIN creators c "
                         "ON c.creatorID=ic.creatorID WHERE c.lastName LIKE ? OR c.firstName LIKE ?))")
            args += [like, like, like]
        rows = con.execute("SELECT i.*, t.typeName FROM items i JOIN itemTypes t ON t.itemTypeID=i.itemTypeID "
                           f"WHERE {' AND '.join(where)} ORDER BY i.dateModified DESC LIMIT ?", args + [limit]).fetchall()
        return [_item(con, r, tables) for r in rows]
    except sqlite3.DatabaseError as ex:
        raise ValueError(f"Zotero's library couldn't be read ({ex}). Nothing was changed.")
    finally:
        con.close()


def _item(con, r, tables) -> dict:
    fields = {f: v for f, v in con.execute(
        "SELECT f.fieldName, v.value FROM itemData d JOIN fields f ON f.fieldID=d.fieldID JOIN itemDataValues v "
        "ON v.valueID=d.valueID WHERE d.itemID=?", (r["itemID"],)) if f in SHOWN}
    authors = [(" ".join(x for x in (c["firstName"], c["lastName"]) if x)) for c in con.execute(
        "SELECT c.firstName, c.lastName FROM itemCreators ic JOIN creators c ON c.creatorID=ic.creatorID WHERE ic.itemID=? "
        "ORDER BY ic.orderIndex", (r["itemID"],))]
    colls = [c[0] for c in con.execute("SELECT c.collectionName FROM collectionItems ci JOIN collections c "
                                       "ON c.collectionID=ci.collectionID WHERE ci.itemID=?", (r["itemID"],))] \
        if "collectionItems" in tables else []
    group = con.execute("SELECT groupID FROM groups WHERE libraryID=?", (r["libraryID"],)).fetchone() \
        if "groups" in tables and "libraryID" in r.keys() else None
    return {"key": r["key"], "type": r["typeName"], "title": fields.get("title") or "(no title)", "authors": authors,
            "year": (fields.get("date") or "")[:4] or None, "doi": fields.get("DOI"), "url": fields.get("url"),
            "in": fields.get("publicationTitle") or fields.get("bookTitle") or fields.get("publisher"),
            "collections": colls, "zotero_link": f"zotero://select/{f'groups/{group[0]}' if group else 'library'}/items/{r['key']}"}
