"""Load the starting records (books, listings, cleanup list) the first time."""
from __future__ import annotations

import json
from pathlib import Path

from .db import APP_DIR, log, meta_get, meta_set, now

SEED = APP_DIR / "seed" / "books.json"
LISTINGS = APP_DIR / "seed" / "listings.json"


def sync_locations(con, data) -> int:
    """Keep folder names and aliases in step with the seed file (they can't be edited in the dashboard yet)."""
    changed = 0
    for b in data["books"]:
        row = con.execute("SELECT working, dropbox, aliases FROM books WHERE code=?", (b["code"],)).fetchone()
        if not row:
            continue
        new = (b.get("working"), b.get("dropbox"), json.dumps(b.get("aliases") or []))
        con.execute("UPDATE books SET pilot=? WHERE code=?", (1 if b.get("pilot") else 0, b["code"]))
        if tuple(row) != new:
            con.execute("UPDATE books SET working=?, dropbox=?, aliases=? WHERE code=?", (*new, b["code"]))
            log(con, "program", "updated folder names", b["code"], before=list(row), after=list(new))
            changed += 1
    con.commit()
    return changed


def _seed_folders(b):
    out = []
    if b.get("working"):
        out.append(("icloud", b["working"]))
    if b.get("dropbox"):
        out.append(("dropbox", b["dropbox"]))
    for f in b.get("folders") or []:
        out.append((f["root"], f["rel"]))
    return out


def sync_folders(con, data) -> None:
    """The folder register. Catalog folders come from the seed file; folders Jason adds (or confirms from a
    folder check) are never removed by a seed update. A catalog folder that the seed no longer lists is retired."""
    for b in data["books"]:
        want = set(_seed_folders(b))
        for root, rel in want:
            if not con.execute("SELECT 1 FROM folders WHERE code=? AND root_kind=? AND rel=?", (b["code"], root, rel)).fetchone():
                con.execute("INSERT INTO folders(code,root_kind,rel,origin,added_at) VALUES(?,?,?,?,?)",
                            (b["code"], root, rel, "catalog", now()))
            else:
                con.execute("UPDATE folders SET active=1 WHERE code=? AND root_kind=? AND rel=? AND origin='catalog'",
                            (b["code"], root, rel))
        for r in con.execute("SELECT * FROM folders WHERE code=? AND origin='catalog' AND active=1", (b["code"],)).fetchall():
            if (r["root_kind"], r["rel"]) not in want:
                con.execute("UPDATE folders SET active=0 WHERE id=?", (r["id"],))
                log(con, "program", "retired catalog folder", b["code"], before=r["rel"],
                    note="The catalog no longer lists this folder for the book.")
    con.commit()


def sync_books(con, data) -> int:
    """Books added to the seed file after the first import are added too, with unconfirmed stages."""
    n = 0
    for b in data["books"]:
        if con.execute("SELECT 1 FROM books WHERE code=?", (b["code"],)).fetchone():
            continue
        con.execute(
            "INSERT INTO books(code,title,subtitle,stage,stage_source,stage_date,catalog_no,aliases,working,dropbox,pilot)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (b["code"], b["title"], b.get("subtitle"), b["stage"], "imported, unconfirmed", b.get("added", "2026-10-05"),
             b.get("catalog_no"), json.dumps(b.get("aliases") or []), b.get("working"), b.get("dropbox"),
             1 if b.get("pilot") else 0))
        log(con, "program", "added book to the register", b["code"], after=b["title"],
            note=b.get("added_from") or "from the seed file; stage unconfirmed")
        n += 1
    con.commit()
    return n


def seed_present() -> bool:
    return SEED.is_file()


def seed(con, force: bool = False) -> int:
    """Import the starting records. The Book Catalog (seed/books.json) is private and is not in the
    source repository, so a clean checkout has none: the register then starts empty (noted once in
    the event log) and the full first import runs whenever the catalog is put in place later."""
    if not seed_present():
        if not meta_get(con, "seed_missing_noted"):
            log(con, "program", "started without a starting catalog", "catalog",
                note=f"{SEED} is not present; the register starts empty. Books are imported when the catalog is added.")
            meta_set(con, "seed_missing_noted", now())
            con.commit()
        return 0
    data = json.loads(SEED.read_text(encoding="utf-8"))
    if meta_get(con, "seeded") and not force:
        sync_books(con, data)
        sync_locations(con, data)
        sync_folders(con, data)
        return 0
    n = 0
    for b in data["books"]:
        exists = con.execute("SELECT 1 FROM books WHERE code=?", (b["code"],)).fetchone()
        if exists:
            continue
        con.execute(
            "INSERT INTO books(code,title,subtitle,stage,stage_source,stage_date,catalog_no,aliases,working,dropbox,pilot)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (b["code"], b["title"], b.get("subtitle"), b["stage"], "imported, unconfirmed", b.get("added", "2026-10-05"),
             b.get("catalog_no"), json.dumps(b.get("aliases") or []), b.get("working"), b.get("dropbox"),
             1 if b.get("pilot") else 0))
        n += 1
    rows = []
    if LISTINGS.exists():
        rows += [dict(r, _src="Master Publishing Register (reviewed 2026-09-18)")
                 for r in json.loads(LISTINGS.read_text(encoding="utf-8"))]
    rows += [dict(r, _src="Jason Moon Book Catalog 2026-10-05") for r in data.get("extra_listings", [])]
    for r in rows:
        # The Master Publishing Register uses its own short IDs. Inside the register only,
        # "NSH" means Not So Human After All and "OD" means Ordinary Defiance.
        # (In file names, NSH is Natural Shaman: see the naming standard.)
        code = {"NSH": "NSHAA", "OD": "ODF"}.get(r["Book ID"], r["Book ID"])
        con.execute(
            "INSERT INTO listings(code,format,destination,status,next_action,evidence_date,platform_id,price,"
            "submitted,first_live,detail,source) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (code, r.get("Format"), r.get("Destination"), r.get("Status"), r.get("Next action"),
             r.get("Status evidence date"), _str(r.get("Platform book / project ID")), _str(r.get("US price")),
             _str(r.get("Submitted")), _str(r.get("First verified live")), r.get("Evidence and edition detail"),
             r["_src"]))
    for text in data.get("cleanup", []):
        con.execute("INSERT INTO cleanup(text,status) VALUES(?,?)", (text, "waiting for Jason's go"))
    meta_set(con, "seeded", now())
    sync_folders(con, data)
    log(con, "program", "imported starting records", "catalog",
        note=f"{n} books from the Book Catalog (2026-10-05); stages marked 'imported, unconfirmed'")
    con.commit()
    return n


def _str(v):
    return None if v is None else str(v)
