"""Load the starting records (books, listings, cleanup list) the first time."""
from __future__ import annotations

import json
from pathlib import Path

from .db import APP_DIR, log, meta_get, meta_set, now

SEED = APP_DIR / "seed" / "books.json"
LISTINGS = APP_DIR / "seed" / "listings.json"
EXAMPLE = APP_DIR / "seed" / "books.example.json"
SEED_MISSING_NOTE = ("The starting catalog (seed/books.json) is not installed, so there are no books yet. It is private and is not kept "
                     "in the code repository. Put your catalog file at: {path}  (see seed/books.example.json for the format), "
                     "then start the program again. Books are added the next time it starts; nothing is lost.")


def seed_path() -> Path:
    """Where the starting catalog is looked for: BCC_SEED if set, otherwise seed/books.json beside the program."""
    import os
    return Path(os.environ["BCC_SEED"]) if os.environ.get("BCC_SEED") else SEED


def seed_missing() -> bool:
    return not seed_path().is_file()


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


def read_catalog(path):
    """(data, None) for a usable catalog file, or (None, what is wrong with it). Read like config.json (a byte-order mark,
    as Notepad and PowerShell write, is fine), and checked before anything is imported, so a half-valid file adds nothing."""
    where = f"The catalog file {path} could not be used"
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except UnicodeDecodeError:
        return None, where + ": it is not UTF-8 text. Save it again as UTF-8 (Notepad: Save as, Encoding UTF-8)."
    except ValueError as ex:
        return None, where + f": it is not valid JSON ({ex}). A missing comma or bracket is the usual cause."
    except OSError as ex:
        return None, where + f": {ex}."
    if not isinstance(data, dict) or not isinstance(data.get("books"), list):
        return None, where + ': it must be one JSON object with a "books" list (see seed/books.example.json).'
    for i, b in enumerate(data["books"], 1):
        if not isinstance(b, dict):
            return None, where + f": book {i} in the list is not an object."
        for key in ("code", "title", "stage"):
            if not isinstance(b.get(key), str) or not b.get(key).strip():
                name = b.get("code") if isinstance(b.get("code"), str) else f"number {i}"
                return None, where + f': book {name} has no "{key}".'
    for key in ("extra_listings", "cleanup"):
        if key in data and not isinstance(data[key], list):
            return None, where + f': "{key}" must be a list.'
    return data, None


def seed(con, force: bool = False) -> int:
    """Import the starting catalog. If the catalog file is not there (it is private and not in the repository) the program
    still starts, with an empty catalog and a clear note, and picks the books up the next time it starts with the file in place."""
    path = seed_path()
    if not path.is_file():
        if not meta_get(con, "seed_missing_noted"):
            meta_set(con, "seed_missing_noted", now())
            log(con, "program", "no starting catalog file", "catalog", note=SEED_MISSING_NOTE.format(path=path))
            con.commit()
        return 0
    data, problem = read_catalog(path)
    if problem:
        # (0.4.6) A damaged catalog file must not stop the program from starting: nothing is imported or changed, the
        # record stays as it was, and the problem is shown (on the command line and on Today) until the file is fixed.
        if meta_get(con, "seed_problem") != problem:
            meta_set(con, "seed_problem", problem)
            log(con, "program", "catalog file not read", "catalog", note=problem)
            con.commit()
        return 0
    if meta_get(con, "seed_problem"):
        con.execute("DELETE FROM meta WHERE key='seed_problem'")
        con.commit()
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
