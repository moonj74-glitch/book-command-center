"""Paper library (0.4.16, Plan v2 Phase 3): Jason's own papers, kept apart from the books, the AI dossiers and the source
register, so a remembered phrase finds the paper. Read-only: the folders named in config.json as "papers_folders" are
read (names, dates, fingerprints and text, only for search) and never changed. Only changed files are read again."""
from __future__ import annotations

import os
import sqlite3

from .db import log, meta_get, meta_set, now
from .scan import READABLE, is_cloud_only, long_path, pdf_ready, read_text, sha256

SKIP_DIRS = {".git", "__pycache__", "$RECYCLE.BIN", "System Volume Information"}


def _ensure(con) -> bool:
    """The papers' own text index (full-text search when SQLite has it). Returns whether it is full-text."""
    if not con.execute("SELECT 1 FROM sqlite_master WHERE name='paper_text'").fetchone():
        try:
            con.execute("CREATE VIRTUAL TABLE paper_text USING fts5(path UNINDEXED, name, body)")
        except sqlite3.OperationalError:
            con.execute("CREATE TABLE paper_text (path TEXT, name TEXT, body TEXT)")
    return bool(con.execute("SELECT 1 FROM sqlite_master WHERE name='paper_text' AND sql LIKE '%fts5%'").fetchone())


def folders(cfg) -> list:
    return [str(p) for p in (cfg.get("papers_folders") or []) if str(p).strip()]


def index(con, cfg, who="Jason") -> dict:
    """Reads the paper folders, read-only. New and changed papers are read; papers no longer there are marked gone.
    A paper that is only in the cloud is listed and not downloaded, and one that can't be opened (in use, no access)
    doesn't stop the rest: both have no fingerprint on record and are tried again at the next reading."""
    fl = folders(cfg)
    if not fl:
        raise ValueError('No paper folders are set. Put the folders that hold your papers in config.json as "papers_folders", '
                         'for example ["C:\\\\Users\\\\jason\\\\Dropbox\\\\Moon Book\\\\Papers"].')
    _ensure(con)
    seen, counts, missing = set(), {"added": 0, "changed": 0, "unchanged": 0, "gone": 0, "unreadable": 0, "not_here": 0, "not_opened": 0}, []
    new_reader = pdf_ready() and meta_get(con, "papers_pdf_reader") != "1"      # PDFs without words get one more look
    for root in fl:
        if not os.path.isdir(long_path(root)):
            missing.append(root)
            continue
        top = long_path(root, force=True)
        for dirpath, dirs, names in os.walk(top):
            sub = dirpath[len(top):].lstrip("\\/")
            here = os.path.join(root, sub) if sub else root          # the record keeps the ordinary path
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
            for n in names:
                ext = os.path.splitext(n)[1].lower()
                if ext not in READABLE or n.startswith("~$"):
                    continue
                path, io = os.path.join(here, n), os.path.join(dirpath, n)
                try:
                    st = os.stat(io)
                except FileNotFoundError:
                    continue
                except OSError:
                    counts["not_opened"] += 1
                    seen.add(path)
                    continue
                seen.add(path)
                old = con.execute("SELECT * FROM papers WHERE path=?", (path,)).fetchone()
                if old and old["present"] and old["size"] == st.st_size and old["mtime"] == st.st_mtime \
                        and old["sha256"] and not (ext == ".pdf" and old["words"] is None and new_reader):
                    counts["unchanged"] += 1
                    continue
                away = is_cloud_only(st)
                try:
                    sha = None if away else sha256(io)
                except OSError:
                    sha = None
                    if old and old["sha256"]:                   # in use for now: keep the last reading
                        counts["not_opened"] += 1
                        if not old["present"]:
                            con.execute("UPDATE papers SET present=1 WHERE path=?", (path,))
                        continue
                if sha is None:
                    counts["not_here" if away else "not_opened"] += 1
                paras = read_text(io, ext) if sha else None
                body = "\n".join(paras or [])
                title = next((p.strip() for p in paras or [] if p.strip()), None)
                row = (n, root, ext, st.st_size, st.st_mtime, sha, len(body.split()) if paras is not None else None,
                       (title or "")[:200] or None, now())
                if old:
                    con.execute("UPDATE papers SET name=?, folder=?, ext=?, size=?, mtime=?, sha256=?, words=?, title=?, "
                                "seen=?, present=1 WHERE path=?", row + (path,))
                    if sha:
                        counts["unchanged" if old["present"] and old["sha256"] == sha else
                               "changed" if old["present"] and old["sha256"] else "added"] += 1
                else:
                    con.execute("INSERT INTO papers(name, folder, ext, size, mtime, sha256, words, title, seen, path, present) "
                                "VALUES(?,?,?,?,?,?,?,?,?,?,1)", row + (path,))
                    if sha:
                        counts["added"] += 1
                con.execute("DELETE FROM paper_text WHERE path=?", (path,))
                if paras is None:
                    counts["unreadable"] += bool(sha)
                else:
                    con.execute("INSERT INTO paper_text(path, name, body) VALUES(?,?,?)", (path, n, body))
    for r in con.execute("SELECT path, folder FROM papers WHERE present=1").fetchall():
        if r["path"] not in seen and r["folder"] not in missing:      # a folder that can't be reached isn't "gone"
            con.execute("UPDATE papers SET present=0 WHERE path=?", (r["path"],))
            counts["gone"] += 1
    if not pdf_ready() or not (missing or counts["not_opened"]):
        meta_set(con, "papers_pdf_reader", "1" if pdf_ready() else "0")
    meta_set(con, "papers_indexed", now())
    log(con, who, "read the paper folders", "papers", after=", ".join(f"{v} {k}" for k, v in counts.items() if v) or "nothing found",
        note=("not reachable: " + "; ".join(missing)) if missing else None)
    con.commit()
    return dict(counts, missing=missing)


def search(con, q, limit=40) -> list:
    """Papers containing the phrase (exactly, then all its words), newest first among equals."""
    q = (q or "").strip()
    if not q or not con.execute("SELECT 1 FROM sqlite_master WHERE name='paper_text'").fetchone():
        return []
    fts = _ensure(con)
    sql = ("SELECT p.*, {snip} snip FROM paper_text t JOIN papers p ON p.path=t.path WHERE {where} AND p.present=1 "
           "ORDER BY {order} LIMIT ?")
    if fts:
        words = [w.replace('"', "") for w in q.split() if w.replace('"', "")]
        for match in ('"' + " ".join(words) + '"', " ".join(f'"{w}"' for w in words)):
            try:
                rows = con.execute(sql.format(snip="snippet(paper_text, 2, '[[', ']]', ' … ', 18)", where="paper_text MATCH ?",
                                              order="rank"), (match, limit)).fetchall()
            except sqlite3.OperationalError:
                rows = []
            if rows:
                return rows
        return []
    return con.execute(sql.format(snip="substr(t.body, max(instr(lower(t.body), lower(?)) - 80, 1), 200)",
                                  where="(t.body LIKE ? OR t.name LIKE ?)", order="p.mtime DESC"),
                       (q, f"%{q}%", f"%{q}%", limit)).fetchall()


def listing(con, limit=200) -> list:
    return con.execute("SELECT * FROM papers WHERE present=1 ORDER BY mtime DESC LIMIT ?", (limit,)).fetchall()


def summary(con) -> dict:
    n = con.execute("SELECT COUNT(*), SUM(words IS NULL AND sha256 IS NOT NULL), SUM(sha256 IS NULL) FROM papers "
                    "WHERE present=1").fetchone()
    return {"papers": n[0] or 0, "unreadable": n[1] or 0, "not_read_yet": n[2] or 0, "indexed": meta_get(con, "papers_indexed")}
