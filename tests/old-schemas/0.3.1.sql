-- The database layout Book Command Center 0.3.1 created (taken from a database it made), for the upgrade test.

CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE books (
  code TEXT PRIMARY KEY, title TEXT, subtitle TEXT, stage TEXT, stage_source TEXT, stage_date TEXT,
  catalog_no INTEGER, aliases TEXT, working TEXT, dropbox TEXT, pilot INTEGER DEFAULT 0, notes TEXT);
CREATE TABLE files (
  id INTEGER PRIMARY KEY, path TEXT UNIQUE, root_kind TEXT, folder_book TEXT, rel TEXT, name TEXT,
  ext TEXT, kind TEXT, size INTEGER, mtime REAL, sha256 TEXT, fp_method TEXT, present INTEGER DEFAULT 1,
  last_seen_scan INTEGER, first_seen TEXT, words INTEGER, first_line TEXT,
  book TEXT, unit TEXT, version INTEGER, version_label TEXT, doc_type TEXT, reviewer TEXT, type_no INTEGER, tags TEXT,
  copy_no INTEGER, confidence TEXT, reasons TEXT, role TEXT, standard INTEGER, title TEXT, override INTEGER DEFAULT 0, cloud_now INTEGER DEFAULT 0);
CREATE TABLE overrides (
  path TEXT PRIMARY KEY, book TEXT, unit TEXT, version INTEGER, doc_type TEXT, role TEXT, note TEXT, at TEXT);
CREATE TABLE accepted (
  id INTEGER PRIMARY KEY, code TEXT, unit TEXT, sha256 TEXT, src_path TEXT, src_name TEXT, vault_path TEXT,
  first_line TEXT, words INTEGER, accepted_at TEXT, by TEXT, evidence TEXT, superseded_at TEXT, src_mtime REAL, decision_source TEXT, scope TEXT);
CREATE TABLE events (
  id INTEGER PRIMARY KEY, at TEXT, who TEXT, action TEXT, target TEXT, before TEXT, after TEXT, note TEXT);
CREATE TABLE listings (
  id INTEGER PRIMARY KEY, code TEXT, format TEXT, destination TEXT, status TEXT, next_action TEXT,
  evidence_date TEXT, platform_id TEXT, price TEXT, submitted TEXT, first_live TEXT, detail TEXT, source TEXT);
CREATE TABLE checks (
  id INTEGER PRIMARY KEY, code TEXT, kind TEXT, at TEXT, result TEXT, exit_code INTEGER,
  report_path TEXT, inputs TEXT, certified INTEGER, problems TEXT, stale_at TEXT, stale_reason TEXT);
CREATE TABLE scans (
  id INTEGER PRIMARY KEY, started TEXT, finished TEXT, seen INTEGER, new INTEGER, changed INTEGER,
  missing INTEGER, read_errors INTEGER, cloud_only INTEGER, notes TEXT);
CREATE TABLE expected_parts (
  code TEXT, unit TEXT, ord INTEGER, PRIMARY KEY(code, unit));
CREATE TABLE rounds (
  id INTEGER PRIMARY KEY, code TEXT, kind TEXT, purpose TEXT, manuscript_name TEXT, manuscript_sha TEXT,
  reviewers TEXT, prompt TEXT, created TEXT, closed TEXT, note TEXT, round_key TEXT, manuscript_version TEXT,
  parts TEXT, manuscript_sha_source TEXT, manuscript_link TEXT);
CREATE TABLE reviews (
  id INTEGER PRIMARY KEY, round_id INTEGER, reviewer TEXT, file_name TEXT, file_sha TEXT, scope TEXT,
  coverage TEXT, received TEXT, note TEXT, parts_covered TEXT, review_key TEXT UNIQUE);
CREATE TABLE observations (
  id INTEGER PRIMARY KEY, issue_id TEXT, reviewer TEXT, observation TEXT, review_locator TEXT, remedy TEXT,
  review_file TEXT, obs_key TEXT UNIQUE, added TEXT, review_key TEXT);
CREATE TABLE import_conflicts (
  id INTEGER PRIMARY KEY, code TEXT, kind TEXT, target TEXT, field TEXT, existing TEXT, incoming TEXT,
  found_at TEXT, status TEXT DEFAULT 'open', decided_at TEXT, reason TEXT);
CREATE TABLE issues (
  id INTEGER PRIMARY KEY, issue_id TEXT UNIQUE, code TEXT, round_id INTEGER, reviewers TEXT, unit TEXT,
  locator TEXT, passage TEXT, finding TEXT, severity TEXT, category TEXT, status TEXT, disposition TEXT,
  fingerprint TEXT UNIQUE, src_title TEXT, src_author TEXT, src_edition TEXT, src_locator TEXT, question TEXT,
  digital_routes TEXT, evidence TEXT, accepted_sha TEXT, needs_recheck INTEGER DEFAULT 0, created TEXT, updated TEXT,
  import_key TEXT, downgraded INTEGER DEFAULT 0, downgrade_reason TEXT, verified_file TEXT, what_checked TEXT,
  checked_by TEXT, checked_at TEXT, recheck_reason TEXT, imported_fields TEXT);
CREATE TABLE folders (
  id INTEGER PRIMARY KEY, code TEXT, root_kind TEXT, rel TEXT, origin TEXT, active INTEGER DEFAULT 1,
  state TEXT DEFAULT 'unchecked', checked_at TEXT, added_at TEXT, note TEXT, UNIQUE(code, root_kind, rel));
CREATE TABLE folder_proposals (
  id INTEGER PRIMARY KEY, code TEXT, root_kind TEXT, rel TEXT, reason TEXT, strength TEXT, status TEXT DEFAULT 'open',
  found_at TEXT, decided_at TEXT, note TEXT, UNIQUE(code, root_kind, rel));
CREATE TABLE holds (
  id INTEGER PRIMARY KEY, code TEXT, unit TEXT, text TEXT, set_by TEXT, set_at TEXT, cleared_at TEXT, cleared_note TEXT);
CREATE TABLE next_actions (
  id INTEGER PRIMARY KEY, code TEXT, text TEXT, assigned_to TEXT, set_by TEXT, set_at TEXT, cleared_at TEXT, cleared_note TEXT);
CREATE TABLE handoffs (
  id INTEGER PRIMARY KEY, packet_id TEXT UNIQUE, code TEXT, task TEXT, created TEXT, path TEXT, manifest TEXT,
  state TEXT DEFAULT 'current', outdated_at TEXT, outdated_reason TEXT, assigned_to TEXT, note TEXT, files_cleared TEXT);
CREATE TABLE access_tests (
  id INTEGER PRIMARY KEY, ai TEXT, folder TEXT, token TEXT, created TEXT, reported TEXT, result TEXT, checked_at TEXT, note TEXT);
CREATE TABLE cleanup (
  id INTEGER PRIMARY KEY, text TEXT, status TEXT, decided_at TEXT, note TEXT);
CREATE VIRTUAL TABLE file_text USING fts5(path UNINDEXED, name, body);
CREATE INDEX files_book_unit ON files(book, unit);
CREATE INDEX files_sha ON files(sha256);
CREATE INDEX issues_key ON issues(code, import_key);
CREATE INDEX files_name ON files(name);
