"""The database (one SQLite file) and the settings file."""
from __future__ import annotations

import datetime as _dt
import json
import os
import sqlite3
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent

DEFAULT_CONFIG = {
    "roots": {
        "icloud": r"C:\Users\jason\iCloudDrive",
        "moonbook": r"C:\Users\jason\Dropbox\Moon Book",
        "downloads": r"C:\Users\jason\Downloads",
    },
    "scan_books": "all",
    "scan_downloads": False,
    "hash_media": False,
    "max_text_mb": 20,
    "data_dir": "data",
    "export_dir": "data/export",
    "publishing_checker_dir": r"C:\Users\jason\Documents\Codex\Publishing Checker",
    "publishing_checker_sha256": None,
    "port": 8765,
    "handoff_dir": "data/handoffs",
    "handoff_max_mb": 300,
    "folder_check_depth": 3,
    "workflow_rules": None,
    "epubcheck_jar": None,
    "papers_folders": [],
    "zotero_dir": None,
}

STAGES = ["Chapter work and development", "Finishing and review", "Publishing", "Published",
          "Memoir development", "Paused", "Archived"]

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS books (
  code TEXT PRIMARY KEY, title TEXT, subtitle TEXT, stage TEXT, stage_source TEXT, stage_date TEXT,
  catalog_no INTEGER, aliases TEXT, working TEXT, dropbox TEXT, pilot INTEGER DEFAULT 0, notes TEXT, checker_options TEXT);
CREATE TABLE IF NOT EXISTS files (
  id INTEGER PRIMARY KEY, path TEXT UNIQUE, root_kind TEXT, folder_book TEXT, rel TEXT, name TEXT,
  ext TEXT, kind TEXT, size INTEGER, mtime REAL, sha256 TEXT, fp_method TEXT, present INTEGER DEFAULT 1,
  last_seen_scan INTEGER, first_seen TEXT, words INTEGER, first_line TEXT,
  book TEXT, unit TEXT, version INTEGER, version_label TEXT, doc_type TEXT, reviewer TEXT, type_no INTEGER, tags TEXT,
  copy_no INTEGER, confidence TEXT, reasons TEXT, role TEXT, standard INTEGER, title TEXT, override INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS files_book_unit ON files(book, unit);
CREATE INDEX IF NOT EXISTS files_sha ON files(sha256);
CREATE TABLE IF NOT EXISTS overrides (
  path TEXT PRIMARY KEY, book TEXT, unit TEXT, version INTEGER, doc_type TEXT, role TEXT, note TEXT, at TEXT);
CREATE TABLE IF NOT EXISTS accepted (
  id INTEGER PRIMARY KEY, code TEXT, unit TEXT, sha256 TEXT, src_path TEXT, src_name TEXT, vault_path TEXT,
  first_line TEXT, words INTEGER, accepted_at TEXT, by TEXT, evidence TEXT, superseded_at TEXT, src_mtime REAL);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY, at TEXT, who TEXT, action TEXT, target TEXT, before TEXT, after TEXT, note TEXT);
CREATE TABLE IF NOT EXISTS listings (
  id INTEGER PRIMARY KEY, code TEXT, format TEXT, destination TEXT, status TEXT, next_action TEXT,
  evidence_date TEXT, platform_id TEXT, price TEXT, submitted TEXT, first_live TEXT, detail TEXT, source TEXT);
CREATE TABLE IF NOT EXISTS checks (
  id INTEGER PRIMARY KEY, code TEXT, kind TEXT, at TEXT, result TEXT, exit_code INTEGER,
  report_path TEXT, inputs TEXT);
CREATE TABLE IF NOT EXISTS scans (
  id INTEGER PRIMARY KEY, started TEXT, finished TEXT, seen INTEGER, new INTEGER, changed INTEGER,
  missing INTEGER, read_errors INTEGER, cloud_only INTEGER, notes TEXT);
CREATE TABLE IF NOT EXISTS expected_parts (
  code TEXT, unit TEXT, ord INTEGER, PRIMARY KEY(code, unit));
CREATE TABLE IF NOT EXISTS rounds (
  id INTEGER PRIMARY KEY, code TEXT, kind TEXT, purpose TEXT, manuscript_name TEXT, manuscript_sha TEXT,
  reviewers TEXT, prompt TEXT, created TEXT, closed TEXT, note TEXT, round_key TEXT, manuscript_version TEXT,
  parts TEXT, manuscript_sha_source TEXT, manuscript_link TEXT);
CREATE TABLE IF NOT EXISTS reviews (
  id INTEGER PRIMARY KEY, round_id INTEGER, reviewer TEXT, file_name TEXT, file_sha TEXT, scope TEXT,
  coverage TEXT, received TEXT, note TEXT, parts_covered TEXT, review_key TEXT, UNIQUE(round_id, review_key));
CREATE TABLE IF NOT EXISTS observations (
  id INTEGER PRIMARY KEY, issue_id TEXT, reviewer TEXT, observation TEXT, review_locator TEXT, remedy TEXT,
  review_file TEXT, obs_key TEXT, added TEXT, review_key TEXT, UNIQUE(issue_id, obs_key));
CREATE TABLE IF NOT EXISTS import_conflicts (
  id INTEGER PRIMARY KEY, code TEXT, kind TEXT, target TEXT, field TEXT, existing TEXT, incoming TEXT,
  found_at TEXT, status TEXT DEFAULT 'open', decided_at TEXT, reason TEXT);
CREATE TABLE IF NOT EXISTS issues (
  id INTEGER PRIMARY KEY, issue_id TEXT UNIQUE, code TEXT, round_id INTEGER, reviewers TEXT, unit TEXT,
  locator TEXT, passage TEXT, finding TEXT, severity TEXT, category TEXT, status TEXT, disposition TEXT,
  fingerprint TEXT UNIQUE, src_title TEXT, src_author TEXT, src_edition TEXT, src_locator TEXT, question TEXT,
  digital_routes TEXT, evidence TEXT, accepted_sha TEXT, needs_recheck INTEGER DEFAULT 0, created TEXT, updated TEXT,
  import_key TEXT, downgraded INTEGER DEFAULT 0, downgrade_reason TEXT, verified_file TEXT, what_checked TEXT,
  checked_by TEXT, checked_at TEXT, recheck_reason TEXT, imported_fields TEXT);
CREATE TABLE IF NOT EXISTS folders (
  id INTEGER PRIMARY KEY, code TEXT, root_kind TEXT, rel TEXT, origin TEXT, active INTEGER DEFAULT 1,
  state TEXT DEFAULT 'unchecked', checked_at TEXT, added_at TEXT, note TEXT, UNIQUE(code, root_kind, rel));
CREATE TABLE IF NOT EXISTS folder_proposals (
  id INTEGER PRIMARY KEY, code TEXT, root_kind TEXT, rel TEXT, reason TEXT, strength TEXT, status TEXT DEFAULT 'open',
  found_at TEXT, decided_at TEXT, note TEXT, UNIQUE(code, root_kind, rel));
CREATE TABLE IF NOT EXISTS holds (
  id INTEGER PRIMARY KEY, code TEXT, unit TEXT, text TEXT, set_by TEXT, set_at TEXT, cleared_at TEXT, cleared_note TEXT);
CREATE TABLE IF NOT EXISTS next_actions (
  id INTEGER PRIMARY KEY, code TEXT, text TEXT, assigned_to TEXT, set_by TEXT, set_at TEXT, cleared_at TEXT, cleared_note TEXT);
CREATE TABLE IF NOT EXISTS handoffs (
  id INTEGER PRIMARY KEY, packet_id TEXT UNIQUE, code TEXT, task TEXT, created TEXT, path TEXT, manifest TEXT,
  state TEXT DEFAULT 'current', outdated_at TEXT, outdated_reason TEXT, assigned_to TEXT, note TEXT);
CREATE TABLE IF NOT EXISTS access_tests (
  id INTEGER PRIMARY KEY, ai TEXT, folder TEXT, token TEXT, created TEXT, reported TEXT, result TEXT, checked_at TEXT, note TEXT);
CREATE TABLE IF NOT EXISTS cleanup (
  id INTEGER PRIMARY KEY, text TEXT, status TEXT, decided_at TEXT, note TEXT);
CREATE TABLE IF NOT EXISTS assignments (
  id INTEGER PRIMARY KEY, code TEXT, task TEXT, scope TEXT, ai TEXT, purpose TEXT, round_id INTEGER,
  prompt TEXT, prompt_sha TEXT, inputs TEXT, input_signature TEXT, rules_version TEXT, workflow_rules TEXT,
  bcc_version TEXT, receipt_token TEXT, state TEXT DEFAULT 'open', repeat_of INTEGER, created TEXT, created_by TEXT,
  closed_at TEXT, note TEXT);
CREATE INDEX IF NOT EXISTS assignments_book ON assignments(code, task);
CREATE TABLE IF NOT EXISTS receipts (
  id INTEGER PRIMARY KEY, receipt_key TEXT UNIQUE, assignment_id INTEGER, code TEXT, ai TEXT, received_at TEXT, via TEXT,
  output_name TEXT, output_sha256 TEXT, output_text TEXT, coverage TEXT, claims TEXT, notes TEXT, rules_version TEXT,
  input_fingerprints TEXT, validation TEXT, state TEXT DEFAULT 'received', validated_at TEXT,
  jason_state TEXT DEFAULT 'pending', jason_at TEXT, jason_note TEXT);
CREATE INDEX IF NOT EXISTS receipts_assignment ON receipts(assignment_id);
CREATE TABLE IF NOT EXISTS outputs (
  id INTEGER PRIMARY KEY, code TEXT, kind TEXT, fingerprint TEXT UNIQUE, path TEXT, file_sha256 TEXT, size INTEGER,
  words INTEGER, chapter_list TEXT, created_at TEXT, stale_at TEXT, stale_reason TEXT,
  approved_at TEXT, approved_note TEXT, lapsed TEXT, left_out TEXT);
CREATE TABLE IF NOT EXISTS output_parts (
  output_id INTEGER, ord INTEGER, unit TEXT, accepted_id INTEGER, accepted_sha256 TEXT, src_name TEXT,
  member TEXT, words INTEGER, PRIMARY KEY(output_id, ord));
CREATE INDEX IF NOT EXISTS output_parts_unit ON output_parts(unit);
CREATE TABLE IF NOT EXISTS research_decisions (
  id INTEGER PRIMARY KEY, code TEXT, file_id INTEGER, name TEXT, sha256 TEXT, decision TEXT, structure TEXT, check_version INTEGER,
  note TEXT, at TEXT, by TEXT, withdrawn_at TEXT);
CREATE INDEX IF NOT EXISTS research_decisions_file ON research_decisions(file_id);
CREATE TABLE IF NOT EXISTS sources (
  id INTEGER PRIMARY KEY, code TEXT, key TEXT, title TEXT, authors TEXT, year INTEGER, doi TEXT, url TEXT, edition TEXT, access TEXT,
  supports TEXT, fingerprint TEXT, status TEXT DEFAULT 'in_use', reason TEXT, units TEXT, decided_at TEXT, decided_by TEXT,
  from_file TEXT, from_sha256 TEXT, created TEXT, UNIQUE(code, key));
CREATE TABLE IF NOT EXISTS source_changes (
  id INTEGER PRIMARY KEY, source_id INTEGER, kind TEXT, fingerprint TEXT, proposed TEXT, from_file TEXT, from_sha256 TEXT, at TEXT,
  state TEXT, decided_at TEXT, note TEXT);
CREATE TABLE IF NOT EXISTS production_results (
  id INTEGER PRIMARY KEY, code TEXT, file_id INTEGER, name TEXT, sha256 TEXT, kind TEXT, result TEXT, detail TEXT, basis TEXT,
  note TEXT, at TEXT, by TEXT, withdrawn_at TEXT, withdrawn_note TEXT);
CREATE INDEX IF NOT EXISTS production_results_file ON production_results(file_id);
CREATE TABLE IF NOT EXISTS papers (
  id INTEGER PRIMARY KEY, path TEXT UNIQUE, name TEXT, folder TEXT, ext TEXT, size INTEGER, mtime REAL, sha256 TEXT,
  words INTEGER, title TEXT, seen TEXT, present INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS repairs (
  id INTEGER PRIMARY KEY, code TEXT, unit TEXT, base_accepted_id INTEGER, base_sha256 TEXT, base_name TEXT,
  base_paragraphs INTEGER, extract_version INTEGER, allowed TEXT, protected TEXT, checks TEXT, note TEXT, created TEXT, by TEXT,
  state TEXT DEFAULT 'open', closed_at TEXT, closed_note TEXT, result_sha256 TEXT);
"""


def now() -> str:
    return _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def load_config(app_dir: Path | None = None) -> dict:
    app_dir = Path(app_dir or APP_DIR)
    cfg_path = app_dir / "config.json"
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    if cfg_path.exists():
        user = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
        for k, v in user.items():
            if k.startswith("_"):
                continue
            if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                cfg[k].update(v)
            else:
                cfg[k] = v
    cfg["_app_dir"] = str(app_dir)
    data = Path(cfg["data_dir"])
    if not data.is_absolute():
        data = app_dir / data
    cfg["_data"] = str(data)
    exp = Path(cfg["export_dir"])
    if not exp.is_absolute():
        exp = app_dir / exp
    cfg["_export"] = str(exp)
    hd = Path(cfg.get("handoff_dir") or "data/handoffs")
    if not hd.is_absolute():
        hd = app_dir / hd
    cfg["_handoffs"] = str(hd)
    return cfg


class BCCConnection(sqlite3.Connection):
    """Retain the trusted configuration separately from imported database rows."""


def connect(cfg: dict) -> sqlite3.Connection:
    data = Path(cfg["_data"])
    try:
        data.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(str(data / "bookcc.db"), check_same_thread=False, factory=BCCConnection)
    except (sqlite3.OperationalError, OSError) as ex:
        raise RuntimeError(f"Book Command Center could not open its database at {data / 'bookcc.db'}. "
                           "Check that the data folder is available and writable; no new empty library was substituted.") from ex
    con.bcc_config = cfg
    con.row_factory = sqlite3.Row
    con.create_function("pylower", 1, lambda s: (s or "").lower())      # SQLite's own lower() knows only A to Z
    con.execute("PRAGMA foreign_keys=ON")
    con.executescript(SCHEMA)
    _migrate(con)
    ensure_fts(con)
    return con


def _migrate(con) -> None:
    """Add columns introduced after a database was first created."""
    ccols = {r[1] for r in con.execute("PRAGMA table_info(checks)")}
    for col, typ in (("certified", "INTEGER"), ("problems", "TEXT"), ("stale_at", "TEXT"), ("stale_reason", "TEXT")):
        if col not in ccols:
            con.execute(f"ALTER TABLE checks ADD COLUMN {col} {typ}")
    icols = {r[1] for r in con.execute("PRAGMA table_info(issues)")}
    for col, typ in (("import_key", "TEXT"), ("downgraded", "INTEGER DEFAULT 0"), ("downgrade_reason", "TEXT"),
                     ("verified_file", "TEXT"), ("what_checked", "TEXT"), ("checked_by", "TEXT"), ("checked_at", "TEXT"),
                     ("recheck_reason", "TEXT"), ("imported_fields", "TEXT")):
        if col not in icols:
            con.execute(f"ALTER TABLE issues ADD COLUMN {col} {typ}")
    rcols = {r[1] for r in con.execute("PRAGMA table_info(rounds)")}
    ocols = {r[1] for r in con.execute("PRAGMA table_info(observations)")}
    if ocols and "review_key" not in ocols:
        con.execute("ALTER TABLE observations ADD COLUMN review_key TEXT")
    for col in ("round_key", "manuscript_version", "parts", "manuscript_sha_source", "manuscript_link"):
        if col not in rcols:
            con.execute(f"ALTER TABLE rounds ADD COLUMN {col} TEXT")
    rv = con.execute("SELECT sql FROM sqlite_master WHERE name='reviews'").fetchone()
    if rv and "UNIQUE(round_id, reviewer)" in rv[0]:
        # 0.2 allowed one review per reviewer per round; several partial reviews are now allowed
        con.executescript("""
            ALTER TABLE reviews RENAME TO reviews_old;
            CREATE TABLE reviews (id INTEGER PRIMARY KEY, round_id INTEGER, reviewer TEXT, file_name TEXT, file_sha TEXT,
              scope TEXT, coverage TEXT, received TEXT, note TEXT, parts_covered TEXT, review_key TEXT UNIQUE);
            INSERT INTO reviews(id, round_id, reviewer, file_name, file_sha, scope, coverage, received, note)
              SELECT id, round_id, reviewer, file_name, file_sha, scope, coverage, received, note FROM reviews_old;
            DROP TABLE reviews_old;""")
    con.execute("CREATE INDEX IF NOT EXISTS issues_key ON issues(code, import_key)")
    bcols = {r[1] for r in con.execute("PRAGMA table_info(books)")}
    if "conversation" not in bcols:       # 0.4.15: the working conversation for the book (Resume screen)
        con.execute("ALTER TABLE books ADD COLUMN conversation TEXT")
    if "checker_options" not in bcols:
        con.execute("ALTER TABLE books ADD COLUMN checker_options TEXT")
    if "citation_style" not in bcols:     # 0.4.18: Jason's citation style for the book (None = not checked)
        con.execute("ALTER TABLE books ADD COLUMN citation_style TEXT")
    fcols = {r[1] for r in con.execute("PRAGMA table_info(files)")}
    if "type_no" not in fcols:
        con.execute("ALTER TABLE files ADD COLUMN type_no INTEGER")
    con.execute("CREATE INDEX IF NOT EXISTS files_name ON files(name)")
    hcols = {r[1] for r in con.execute("PRAGMA table_info(handoffs)")}
    if hcols and "files_cleared" not in hcols:
        con.execute("ALTER TABLE handoffs ADD COLUMN files_cleared TEXT")
    if "cloud_now" not in fcols:          # 0.3.1: online-only right now (a file read earlier can be evicted later)
        con.execute("ALTER TABLE files ADD COLUMN cloud_now INTEGER DEFAULT 0")
    if "changed_rev" not in fcols:        # 0.4: the record revision (event id) of the scan that last changed the file
        con.execute("ALTER TABLE files ADD COLUMN changed_rev INTEGER")
        con.execute("ALTER TABLE files ADD COLUMN change_kind TEXT")
    if "text_ver" not in fcols:           # 0.4: which text extractor read it (0.3.x text is extractor version 1)
        con.execute("ALTER TABLE files ADD COLUMN text_ver INTEGER")
        con.execute("UPDATE files SET text_ver=1")
    if not con.execute("SELECT 1 FROM meta WHERE key='pdf_text_checked'").fetchone():
        # 0.4.23: earlier versions marked a PDF as read even when nothing was there to read it with; look once more
        con.execute("UPDATE files SET text_ver=NULL WHERE ext='.pdf' AND words IS NULL")
        con.execute("INSERT INTO meta(key, value) VALUES('pdf_text_checked', '1')")
    for table, old, constraint in (
        ('reviews', 'review_key TEXT UNIQUE', 'UNIQUE(round_id, review_key)'),
        ('observations', 'obs_key TEXT UNIQUE', 'UNIQUE(issue_id, obs_key)'),
    ):
        sql = con.execute("SELECT sql FROM sqlite_master WHERE name=?", (table,)).fetchone()[0]
        if old in sql:
            columns = ','.join('"' + r[1] + '"' for r in con.execute(f'PRAGMA table_info({table})'))
            replacement = sql.replace(old, old.replace(' UNIQUE', ''))
            replacement = replacement.rsplit(')', 1)[0] + ', ' + constraint + ')'
            con.execute(f'ALTER TABLE {table} RENAME TO {table}_scope_upgrade')
            con.execute(replacement)
            con.execute(f'INSERT INTO {table} ({columns}) SELECT {columns} FROM {table}_scope_upgrade')
            con.execute(f'DROP TABLE {table}_scope_upgrade')
    conflict_cols = {r[1] for r in con.execute('PRAGMA table_info(import_conflicts)')}
    if 'target_id' not in conflict_cols:
        con.execute('ALTER TABLE import_conflicts ADD COLUMN target_id INTEGER')
    # Old versions allowed repeated manual rounds with the same derived key.
    # Keep every row and its foreign-key identity; disambiguate only the key.
    seen = set()
    for row in con.execute('SELECT id,code,round_key FROM rounds WHERE round_key IS NOT NULL ORDER BY id').fetchall():
        rid, code, key = row
        if (code, key) in seen:
            suffix, candidate = 1, f'{key}:legacy:{rid}'
            while con.execute('SELECT 1 FROM rounds WHERE code=? AND round_key=?', (code, candidate)).fetchone():
                suffix += 1
                candidate = f'{key}:legacy:{rid}:{suffix}'
            con.execute('UPDATE rounds SET round_key=? WHERE id=?', (candidate, rid))
            key = candidate
        seen.add((code, key))
    con.execute('CREATE UNIQUE INDEX IF NOT EXISTS rounds_scoped_key ON rounds(code, round_key)')
    cols = {r[1] for r in con.execute("PRAGMA table_info(accepted)")}
    for col, typ in (("src_mtime", "REAL"), ("decision_source", "TEXT"), ("scope", "TEXT")):
        if col not in cols:
            con.execute(f"ALTER TABLE accepted ADD COLUMN {col} {typ}")
    con.commit()


def has_fts(con) -> bool:
    return bool(con.execute("SELECT 1 FROM sqlite_master WHERE name='file_text' AND sql LIKE '%fts5%'").fetchone())


def ensure_fts(con) -> None:
    if con.execute("SELECT 1 FROM sqlite_master WHERE name='file_text'").fetchone():
        return
    try:
        con.execute("CREATE VIRTUAL TABLE file_text USING fts5(path UNINDEXED, name, body)")
    except sqlite3.OperationalError:
        con.execute("CREATE TABLE file_text (path TEXT, name TEXT, body TEXT)")
    con.commit()


RUNNING_LOCK = "running.lock"


def install_id(data_dir) -> str:
    """A short fingerprint of this install's data folder (not the path itself), so a start can tell whether the
    Book Command Center answering its port is this same install or another copy using the same port."""
    import hashlib
    return hashlib.sha256(os.path.normcase(os.path.abspath(str(data_dir))).encode("utf-8")).hexdigest()[:16]


def running_lock(data_dir):
    """While Book Command Center runs (scanning or serving), it holds a lock on data\\running.lock, so a second start,
    a second scan or the installer can tell, even before the dashboard answers or while it is busy. Returns the open
    file (keep it open: the lock ends when it is closed or the program ends), or None if another copy holds it."""
    path = Path(data_dir) / RUNNING_LOCK
    path.parent.mkdir(parents=True, exist_ok=True)
    f = open(path, "a+")
    try:
        if os.name == "nt":
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f


def release_running_lock(f):
    try:
        if os.name == "nt":
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)
    except OSError:
        pass
    f.close()


def is_running(data_dir) -> bool:
    """True if another copy holds the running lock (checked by taking and releasing it)."""
    if not (Path(data_dir) / RUNNING_LOCK).exists():
        return False
    f = running_lock(data_dir)
    if f is None:
        return True
    release_running_lock(f)
    return False


def revision(con) -> int:
    """The record revision: the number of the newest entry in the history. Every recorded change (a scan, an
    acceptance, a hold, a receipt...) adds one, so "changes since revision N" is well defined."""
    return con.execute("SELECT COALESCE(MAX(id), 0) FROM events").fetchone()[0]


def meta_get(con, key, default=None):
    r = con.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return r[0] if r else default


def meta_set(con, key, value):
    con.execute("INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, str(value)))


def log(con, who, action, target, before=None, after=None, note=None):
    con.execute("INSERT INTO events(at,who,action,target,before,after,note) VALUES(?,?,?,?,?,?,?)",
                (now(), who, action, target, _s(before), _s(after), note))


def _s(v):
    if v is None or isinstance(v, str):
        return v
    return json.dumps(v, ensure_ascii=False)


def books(con):
    return con.execute("SELECT * FROM books ORDER BY COALESCE(catalog_no, 999), title").fetchall()


def book_reader_rows(con):
    out = []
    for b in books(con):
        out.append({"code": b["code"], "title": b["title"], "aliases": json.loads(b["aliases"] or "[]"),
                    "working": b["working"]})
    return out
