# Book Command Center (BCC): handoff for Claude Code

BCC is Jason Moon's local, offline Windows program for managing his books. It keeps a record of:

- his 45 registered books, and where each book's files live
- which version of each part he has accepted, compared with the newest file found
- review rounds and findings
- physical-book lookups
- Publishing Checker runs
- read-only access for AIs, plus assignments and work receipts (0.4)

The stack is Python stdlib only: SQLite with FTS5, an `http.server` dashboard at 127.0.0.1:8765, and `.bat` launchers. There are no dependencies (`pypdf` is optional).

**Current code version: 0.4.23** (Dec 26, 2026, Claude, claude-opus-5-6): thirty repairs from a paid code check (README, "New in 0.4.23"); `web._action` holds LOCK and rolls back before letting go, `web.NO_ENTER` goes first in any form whose buttons decide something, `logic._relocate_vault` maps a moved backup by fingerprint; `tests/test_release_0423.py`. Not installed. 0.4.22 (Dec 25): `web.page` shows the address's msg/err on every page (`_answer`), `_short` keeps a message under the 64 KB address limit, `back` keeps the page's own query, and `checker_handoff.VERIFIED_CHECKERS` lists the Checker builds that passed `tests/test_checker_handoff.py` (add one only after running it with BCC_TEST_CHECKER); `tests/test_release_0422.py`. Not installed. 0.4.21 (same day): `scan.epub_text` unquotes spine addresses, `docx_text` keeps `w:noBreakHyphen` (EXTRACT_VERSION 4), and `outputs._member_name` follows Jason's listening ZIP rule (Book Guide v1.21): `01 - ` + the file's standard name, only the parts as members, the manifest in the ZIP comment (FORMAT_VERSION 2); `tests/test_release_0421.py`. Not installed. 0.4.20 (same day): repairs in `citations._markers`, `papers.index`, `mcp_server`, `sources._whole` and the report tables; see the README's "New in 0.4.20" and `tests/test_release_0420.py`. Not installed. 0.4.19 (Dec 5, 2026): the MCP server (Plan v2 Phase 4): `bookcc/mcp_server.py`, stdlib only and no imports from the package (runs as a script), stdio JSON-RPC, tools `bcc_get` (/api paths only, `/original` refused) and `bcc_submit_receipt`, forwarding to the running dashboard at 127.0.0.1:<config port>; no access of its own. `tests/test_release_0419.py`. 0.4.18 (Dec 4): cross-book comparison and per-book citation checks (Pitch and Plan v2 step 4): `bookcc/compare.py` (8-word runs shared by long paragraphs of two books' accepted parts, on demand at `/compare`), `bookcc/citations.py` (`books.citation_style`, None = not checked; "chapter-notes" checks note numbering and the source register), the book page's Citations section and `/book/CODE/citations`, `tests/test_release_0418.py`. 0.4.17 (Dec 4): Word reports (Plan v2 Phase 5): `bookcc/reports.py` (a book report built from `resume.screen`, written to `_export/Reports` under a new name each time, reusing `outputs`' Word parts), the Resume screen's button, `tests/test_release_0417.py`. 0.4.16 (Dec 4): paper library and Zotero (Plan v2 Phase 3): `bookcc/papers.py` (own `papers` table and `paper_text` index, folders from `papers_folders`, read-only, re-reads only changed files), `bookcc/zotero.py` (opens `zotero_dir`'s zotero.sqlite read-only and immutable, nothing copied), the Papers page, `/api/papers?q=`, `tests/test_release_0416.py`. 0.4.15 (Dec 4): the Resume screen (Pitch and Plan v2 §5.4): `resume.screen` and `resume.recent`, `/book/CODE/resume`, `books.conversation` (set with `access.set_conversation`), `tests/test_release_0415.py`. See the README's "New in" notes. 0.4.14 (Nov 24): source records (Plan v2 §5.10): `bookcc/sources.py`, the `sources` and `source_changes` tables, the book page's Sources section, `/api/sources/CODE`, `docs/Sources-Import-Format.md`, `tests/test_release_0414.py`; see the README's "New in 0.4.14". 0.4.13 (Nov 24): production results kept separate (Pitch and Plan v2 §5.5): `bookcc/production.py`, the `production_results` table, the file's Production results page (`/book/CODE/fidelity/<file id>`), `epubcheck_jar` in config, `tests/test_release_0413.py`; see the README's "New in 0.4.13". 0.4.12 (Nov 22): source fidelity (Pitch and Plan v2 §5.5, build step 5): `bookcc/fidelity.py`, the Outputs section's list of whole-book files and `/book/CODE/fidelity/<file id>`, `tests/test_release_0412.py`; see the README's "New in 0.4.12". No API endpoint and no stored result yet. 0.4.11 (Nov 21): surgical repairs (Plan v2 §5.7): `bookcc/repair.py`, the part page's Surgical repair section, `/api/repair/RP<n>`, the gate in `logic.accept`, `tests/test_release_0411.py`; see the README's "New in 0.4.11". 0.4.10 (Nov 21): research dossiers (Plan v2 §5.10): `bookcc/research.py`, the book page's Research section, `/api/research/CODE`, `tests/test_release_0410.py`; see the README's "New in 0.4.10". Same local branch `claude/bcc-0.4.9`: 0.4.9 to 0.4.12 are in commit 2f11ffb, 0.4.13 and 0.4.14 in 8a2f9c8; 0.4.15 to 0.4.19 are uncommitted. Nothing is pushed. 0.4.9 (Nov 21): outputs from accepted parts (Plan v2 build step 3, assembly and listening): `bookcc/outputs.py`, the book page's Outputs section, `tests/test_release_049.py`; see the README's "New in 0.4.9". Branch `claude/bcc-0.4.9` (local). 0.4.8 (Nov 15): repairs from a second independent review (scan, handoff, assign, clearance, resume, names); see the README's "New in 0.4.8" and `tests/test_release_048.py`. Branch `claude/bcc-0.4.8`. 0.4.7 (Nov 13): a failed update on Windows rolls back even when the record and the installer spell the program folder differently (8.3 short name vs long name); the installer is tested end to end on Windows (`tests/test_install_synthetic.py`). Branch `claude/bcc-0.4.7-polish`. 0.4.6 (Nov 6): the whole program in the GitHub repository, a test workflow, and repairs (see the README's "New in 0.4.6"). Before that, 0.4.5: 0.4.4 joined with the GitHub line: the twelve security repairs from the Oct 28 review (PR #1 on github.com/moonj74-glitch/book-command-center) and the Publishing Checker coverage fix (a PASS (LIMITED COVERAGE) is never certified; the program starts without seed/books.json). Branch `reconcile/0.4.5-dashboard-on-security`. See the README's "New in 0.4.5".

**0.4.3** (Oct 31, 2026): the dashboard release. The record, the AI interface and the installer are 0.4.2's; the dashboard is new (Today, Work and results, result and assignment pages, System, a design served from `bookcc/static`, a Content-Security-Policy). See the README's "New in 0.4.3".

**0.4.2** (Oct 21, 2026). Two different builds were called 0.4.1, both from Claude's 0.4.0 (`e7e9253`):

- Claude's: sixteen repairs from two independent reviews plus a safer installer (commits `247bd68`..`7dd8a59` on `master`).
- GPT's: completion, duplicate, reuse and acceptance rules, retained output pages, and rollback of an interrupted copy. Codex ran all 98 0.4.0 tests on Windows with no skips before making it. It is recorded as received on branch `gpt-0.4.1` (`99b8eaa`, from `Book-Command-Center-Source-0.4.1.zip`, SHA-256 `84d423a5...92a09`).

0.4.2 is the merge of the two, with every test from both. See the README's "New in 0.4.2". It was built and tested in a cloud session (Linux) that could not reach the PC.

**On Jason's PC:** unverified. The live program identified itself as 0.3.1 on Oct 18 (GPT's inspection; a pre-0.3 database with 35 books, 1,112 file records, two accepted versions). Packages 0.4.2 to 0.4.7 were delivered, but no installation on the PC has been confirmed since. Never infer a live installation from tests of an isolated copy; ask what the installer window said (`data\install-log.txt`).

**History:** 0.3.1 as received → 0.3.2 (repairs, Oct 16) → 0.4.0 (Oct 18, not installed) → two different 0.4.1 builds (Claude's, Oct 19; GPT's, Oct 18; neither installed) → 0.4.2 (Oct 21, their merge) → 0.4.3 (Oct 31, the dashboard) → 0.4.4 (Nov 1, robustness on the PC) → 0.4.5 (Nov 6, joined with the GitHub security and checker work) → 0.4.6 (Nov 6, the whole program in the repository; repairs) → 0.4.7 (Nov 13, Windows rollback repair) → 0.4.8 (Nov 15, second review's repairs). The zip has no `.git` folder: start a fresh repository from it (`git init`).

Design points to keep:

- Packet fingerprints are of the bytes actually copied.
- A packet is current only if rebuilding it would carry the same content (`handoff.check` / `access.task_signature`), under the same authority (accepted parts, holds, next action) and the same chapter list.
- A missing drive root never marks files gone.
- Removed folders stay removed (origin `removed by Jason`). The folder check doesn't suggest them to that book again, and their files don't count as the book's "missing" material.
- Holds block acceptance unless `despite_hold`.
- Acceptance takes only the bytes the last scan recorded: a file edited since is refused until rescanned.
- Backups drop `file_text`; a restore sets `reindex_text`.
- Every change is saved by the function that makes it (`handoff.mark_outdated` commits). A dashboard action that fails rolls back, and a findings file is validated whole before anything is written.
- One unreadable file never stops a scan (`handle_safely`, per-member guard in `index_zip`). It is named in `stats["unreadable"]` and keeps its last record.
- Files are opened through `scan.long_path()`: Windows needs the `\\?\` form at 260+ characters (Jason has a 270-character path). Stored paths stay ordinary.
- A review recorded in a round is matched to a file by fingerprint, else by name among this book's own files only.
- (0.4) Read endpoints never write. A test checks `total_changes` across every GET. Caches are in memory only.
- (0.4) Authority comes only from Jason's records: a next action, or an assignment he made. `resume._next` derives the next eligible action from them and never from a task name.
- (0.4) Receipt states never stand in for each other: `state` received / validated / failed is set by `assign.validate`, and `jason_state` is set only by `assign.decide`, which is called only from the dashboard. There is deliberately no CLI or API route to it. `POST /api/receipts` (token-bound) is the only API write.
- (0.4) Coverage: only page fingerprints (`chunk_sha256`) covering every character count as *verified extracted-text coverage*, never proof of reading or understanding. Whole-file and whole-text fingerprints count as *declared*: `text_sha256` is printed on every page, so citing it proves nothing. (0.4.1) `chunk_sha256` = SHA-256 of `"<start>-<end>\n"` + the page text (`reading.page_digest`), so a whole-range citation can't be made from `text_sha256`.
- (0.4.1) Text on record always belongs to the recorded fingerprint and the current extractor (`files.text_ver` = `scan.EXTRACT_VERSION`). A changed file whose new text can't be taken has none (`scan`), text from an older extractor is refused until rescanned (`reading.text_of`), and a `next` link carries `text=` so pages of two versions are never joined (409).
- (0.4.1) A packet replaces only the same AI's (or the general) earlier packets for the same book and task, except one for another assignment still open; other AIs' packets stay current (parallel reviews). Withdrawing an assignment marks its packets out of date.
- (0.4.1) The "every part is required" rule for a book without a manuscript applies to `assign.READS_THE_BOOK` (review, finishing) only: drafting and research may start before any text exists.
- (0.4.1) `/api/changes` pages by file id (`after=`), never by offset. A restore numbers its history entry after everything the replaced record had (`logic.keep_revision_rising`), so the revision never goes backwards; `since` beyond the record is refused.
- (0.4.1) Duplicate/reuse identity: exact prompt, purpose, workflow rules and `RULES_VERSION`, inputs, scope, AI and round. Reuse only a complete (`claims.complete` true), current, revalidated, undeclined result whose output text was kept (`/api/receipt/ID/output` pages it). A valid receipt of partial work is not a completed result.
- (0.4.1) A receipt is validated before it is recorded. Without the AI's own `receipt_key`, it is keyed by everything recorded (attempts after a failure: `key:2`, `key:3`...), and 0.4.0's and GPT 0.4.1's older default keys are found too. The same receipt is recorded once, a resend failing for the same reasons adds nothing, a corrected one is recorded beside the failed one. An explicit `receipt_key` reused with different content is refused (`identical()`).
- (0.4.1) `assign.decide` rechecks validation and the assignment's state before Jason's acceptance.
- Zip members are matched by `substr(path, 1, n) = zip + "::"`, never `LIKE` (underscores and percent signs in names are wildcards there).
- (0.4.2) The installer plans its file list before copying (a partly copied file is rolled back) and records it in the backup's `MANIFEST.json` (`update_writes`); `--restore` takes out only those files. `remove_stale` takes out only `.py` files in `bookcc`/`tests`.
- (0.4.3) Dashboard pages never write (a test GETs every page and compares `total_changes`). No inline `<script>` and no `on…=` attributes: the CSP forbids them; behaviour lives in `static/app.js` and works by event delegation. Everything still works with scripts off. Text from AIs is always `html.escape`d.
- (0.4.3) Keep the code valid on Python 3.8: no backslash and no reuse of the enclosing quote inside an f-string expression (compute the piece first). `uv python install 3.8` gives a 3.8 to run the suite on.
- (0.4.4) Every `.bat` calls `bookcc\find_python.cmd` (one place that finds Python: `BCC_PYTHON`, pythoncore 3.14→3.8, python.org per-user and all-users installs, then `py -3` and `python` only if they really run). Batch files are ASCII with CRLF line endings; inside a `( … )` block never echo an unescaped `)`. Test them with Wine's cmd (`apt-get install wine64`, then `wine cmd /c file.cmd`); the test harness from 0.4.4 set fake `LOCALAPPDATA`/`ProgramFiles` folders with empty `python.exe` files.
- (0.4.4) `start`, `serve` and `scan` take `data\running.lock` (`db.running_lock`: msvcrt on Windows, flock elsewhere) before anything else and hold it until the program ends. Held by another copy → `start` opens the running dashboard (or says the first is still scanning) and exits 0; `scan` refuses; the installer's `in_use` says BCC is running. Lock free but the port answers: BCC → open it; something else → a plain message, exit 1. On Windows the dashboard binds without address reuse, so it can't share a port. `web.serve` returns 1 if it can't bind.
- (0.4.4) Backup retention lives in `logic.backup_plan`: only files named exactly `bookcc YYYYMMDD-HHMMSS before-scan.db` (with a real date) are automatic; keep the newest 20 plus one per week for 26 weeks. Before-restore copies: newest 10. Everything else (manual, copies, renamed, update zips, the vault mirror) is never touched.
- (0.4.4) `/help` renders README.md with `helpdoc.render` (escape first, then a few Markdown forms; no links or HTML pass through). "New in X" lines get the anchor `new-X-Y-Z`; Today's one-time note links to the current version's. Keep a "New in" line for every release.
- (0.4.4) The installer runs the whole suite inside Jason's installed folder, and a failure rolls the update back. So no test may depend on a file the program package does not ship or update (CLAUDE.md, planning/, an old config.json): an earlier version unzipped from the source package can leave stale ones there. A docs check of CLAUDE.md runs only where `.git` exists. Always test an update over a mixed old install (0.3.1 source + 0.2.2 leftovers + a pre-0.3 database) before delivering.
- (0.4.6) The GitHub repository (github.com/moonj74-glitch/book-command-center, private) holds the whole program: code, tests, README, launchers, docs, planning, `config.example.json`. Never in it (`.gitignore`): `data/`, `config.json`, and the private catalog and file listings (`seed/books.json`, `seed/listings.json`, `tests/pilot-listings/`). Tests needing those use `tests/_private.py` (`needs_private`, `needs_release_files`) and are skipped with the reason; `.github/workflows/tests.yml` runs the suite on Linux (Python 3.8, 3.13) and Windows. `*.bat`/`*.cmd` are `-text` in `.gitattributes` so their CRLF endings are kept. The release zip is built from a folder that also has the private files.
- (0.4.5) Dashboard pages need a session (PR #1): the launcher opens `/#<one-time key>`, `static/login.js` posts it to `/session` (no inline script: the CSP is `script-src 'self'`). A start that finds the dashboard running writes a fresh one-time key to `data/dashboard-login.key` (0600, used once, 10 minutes; `web.issue_login_key` / `_take_login_key`) and opens the browser with it. `/api` and `/static` answer without a session; the installer's checks send the session cookie.
- (0.4.5) Publishing Checker exit 0 means PASS or PASS (LIMITED COVERAGE): `logic.interpret_checker` reads the report's last `RESULT:` line, failing closed; only coverage "full" with no manifest problems is certified. `check_coverage` re-judges rows saved before 0.4.5 from their reports.
- (0.4.5) Python 3.8: no `Path.is_relative_to` (3.9+); use `security.is_within`.
- (0.4.7) Windows spells one folder two ways (8.3 short name, long name). Compare stored paths with a folder through `security.contained` (as written, then by real spelling; links, network and device paths refused first), never as text alone: `install._same_folder_other_spelling` does this for the vault during a restore or rollback. The installer marks its own test run with `BCC_INSTALLER_TEST_RUN`; tests of the installer itself skip there.
- (0.4.6) `interpret_checker`: a pass only from the saved report's last line; exit 1 is DIFFERENCES only when a report or the output says so (a crash also exits 1). The checker runs with `PYTHONUTF8`. Stored results are shown through `logic.check_summary` / `web._check_chip`, which re-judge pre-0.4.5 rows. Old report paths are read through `security.local_path` + `bounded_read` (no UNC).
- (0.4.6) `seed.read_catalog` validates the catalog before importing (utf-8-sig); a bad file imports nothing, sets `meta.seed_problem` (shown by the CLI and Today) and is retried at every start. `/api` gives `install` (`db.install_id`), so a start tells its own dashboard from another copy's on the same port; `data/running.cmd` names the command holding the lock.
- Known limit: an AI names itself, and anyone holding an assignment's receipt token can send its receipt. Since 0.4.5 the token is not in `/api/assignment/ID` (only in the copied instructions and the packet). Jason's acceptance is the safeguard.
- (0.4) Equivalence is strict: a chapter is "in the manuscript" only if its whole text occurs once, with only whitespace allowed to differ.
- (0.4) Revisions: `db.revision()` is the newest `events.id`. A scan stamps `files.changed_rev`/`change_kind` only for real content changes (new, changed, back, gone; `dropped` when a folder is removed). A re-read or an eviction to online-only is not a change.
- (0.4) `scan.EXTRACT_VERSION`: raise it when text extraction changes, and every document is read again at the next scan. 0.3.x text is version 1.
- (0.4.14) Sources (`sources.py`): an import (`import_file`, dashboard only) re-hashes the file, validates it whole, adds new keys as in_use and never updates a known one: a different fingerprint becomes a pending `source_changes` row (kind details), and `proposed_status` a pending row of kind status. Only `set_status` (Jason, reason required; `units` limits an exclusion) and `decide_change` change a source. `cited` flags excluded (this book, this part) and disproven (any book) sources in a dossier's text by DOI, URL, or a 4+ word title.
- (0.4.13) Production (`production.py`): one table, `production_results` (kind format / inspection / release), every row tied to the file id and sha256; `_latest` only finds rows for the file's current fingerprint. `_path` re-hashes the file on disk before EPUBCheck or approval. A release row stores `basis` (chapter list and accepted shas): it is current only while that equals `_basis` now. Approval needs fidelity matches (minor only with `accept_minor`), a passing format row for EPUBs, an inspection row with result fine, and no hold. EPUBCheck runs `java -jar <epubcheck_jar> <file>` and parses its 'Messages:' line; anything unreadable records nothing.
- (0.4.12) Fidelity (`fidelity.py`): `outputs.readiness` gives the parts (a hold doesn't block a check; a missing part does). Paragraphs are compared after `norm()` (NFKC, quotes, dashes, spacing, case; a number glued to a word becomes its own token); a replaced block is then compared token by token, so only words or punctuation can differ, and whole paragraphs added at a block edge on a part boundary are extra text (front and back matter), not a change. Number tokens the file adds are note markers (ignored); a changed or removed number is a wording difference. A part's opening paragraph repeated elsewhere (a contents page) is not 'accepted text repeated'. An accepted part with no text can't be checked. A part with a wording difference names another scanned version whose long paragraphs (over 20 characters) are 90%+ in the file. Read-only; nothing is stored.
- (0.4.11) Repairs (`repair.py`): an order (dashboard only, one open per part) records the accepted base (id, sha256, paragraph count) and 1-based paragraph ranges. `check()` runs `difflib.SequenceMatcher` over the base's paragraphs (`reading.text_of` of `A<id>`) and the candidate's (`F<id>`): a replaced or removed paragraph must be authorized, an insertion must touch an authorized neighbour. `logic.accept` calls `repair.gate` before copying anything: with an order open only `in_scope` passes, and accepting closes the order. A base no longer accepted, or reading to a different paragraph count, is `cannot_check`. Text only; passing is not approval.
- (0.4.10) Research (`research.py`): dossiers are files with `doc_type='RES'` (by name, not by folder: research folders also hold original sources). `check_text` works on the stored paragraphs (no heading styles): a heading is a `#` line or a short line not ending like a sentence; a section counts only with a non-heading paragraph under it. Computed at every read, no table. Jason's decision (`research_decisions`, dashboard only) is bound to the file's sha256 and records the structure state beside it; a different sha means it no longer counts. `ready` with an incomplete check needs a note; no decision without a sha (online-only). The API never returns text.
- (0.4.9) Outputs (`outputs.py`): identity is `fingerprint(kind, parts)` = kind + `FORMAT_VERSION` + ordered (unit, accepted sha256) (+ `EXTRACT_VERSION` for text kinds; + each part's src_name, first_line and words for the listening ZIP, whose member names and manifest come from them; since 0.4.21 the manifest is the ZIP's comment), so a rebuild from unchanged parts is `reused`, and a missing file is rebuilt only if the bytes come out identical (ZIP members carry a fixed date). `output_parts` records the accepted version of each part; `state()` judges current from them and the chapter list at every read; `mark_outdated` (called by `accept`, `unaccept`, `set_expected_parts`) stamps `stale_at` and lapses an approval into `lapsed`, so an approval is never carried forward, not even when the old version is accepted again. Building refuses anything partial (no chapter list, a listed part not accepted, an accepted part not listed, a hold on the book, `M` or a listed part, a vault file off its fingerprint). Files go only to `data/outputs/<CODE>/`, written beside the final name, checked, then `os.replace`d. Approve/withdraw are dashboard only; approval is refused while a hold applies. A text assembly records in `outputs.left_out` what it did not carry (pictures, foot/endnotes, tables as paragraphs, non-Word layout), shown on the book page.
- (0.4) Releases carry `config.example.json`, never `config.json`. `cli._first_settings` and the installer create `config.json` only when it's missing.

## Where everything is

| What | Where |
|---|---|
| This code | This repo. It is the program folder as installed on the PC. |
| Installed program | `C:\Users\jason\Documents\Book Command Center` (on Jason's PC) |
| Its database, vault of accepted files, backups, reports, export | `...\Book Command Center\data\` on the PC only. **Never in this repo.** |
| Working books | iCloud Drive: `C:\Users\jason\iCloudDrive\<book folder>` |
| Published / final-phase books | Dropbox: `C:\Users\jason\Dropbox\Moon Book\AAA - Published`, `AAA - Publishing`, `AAA = Working Towards Publishing\<category>\` |
| Downloads | `C:\Users\jason\Downloads`. A fallback only; not scanned by default. |
| Handoff packets for cloud AIs (0.3) | `C:\Users\jason\Dropbox\Moon Book\00 Catalog and Project Control\BCC Handoffs` |
| Book catalog source (Oct 5) | `Dropbox\Moon Book\00 Catalog and Project Control`. Imported into `seed/books.json`. |
| Publishing Checker | `C:\Users\jason\Documents\Codex\Publishing Checker`. Its code is in the GitHub repo `moonj74-glitch/publishing-checker`. |
| Findings format (schema 3, approved by GPT Oct 11) | `docs/Findings-Import-Format.md` |
| AI access guide (0.3) | `docs/BCC-AI-Access-Guide.md` |
| File naming standard v1.2 | `docs/Book-File-Naming-Standard-v1.2.md` |
| Plans | `planning/` (Plan v2, Pitch and Plan v2) |
| Same docs, for chat | The claude.ai project "Video Games": `claude/findings-import-format-v3.md`, `claude/bcc-ai-access-guide.md`, `claude/book-command-center-pitch-and-expansion-plan.md` |

## Code map (`bookcc/`)

| Module | Role |
|---|---|
| `db.py` | Schema, migrations, config loading. Defaults: `scan_books: "all"`, `handoff_dir`. |
| `seed.py` | Imports books, listings and the cleanup list; syncs new seed books; folder register sync (catalog folders vs. Jason's) |
| `names.py` | File name parser: standard `CODE UNITvN [TYPEn] [Reviewer] - Title`, plus about 15 legacy patterns. NSH is ambiguous and resolved by folder; HCD is read as HCDD and OD as ODF. |
| `scan.py` | Read-only scan of the registered folders. Online-only files are listed, not downloaded. Records access-denied files. |
| `logic.py` | Units (accepted vs. newest), flags, accept/unaccept into the vault, chapter list, Publishing Checker manifest and certification, export, backup, verify, restore |
| `clearance.py` | Review rounds, reviews, issues and observations, the schema 3 importer, import conflicts, the honest verdict |
| `access.py` (0.3) | Folder register, read-only folder check with proposals, per-file and per-task access, holds, next authorized action |
| `api.py` (0.3) | Read-only JSON at `/api/...`. Also `py -3 -m bookcc api /api/book/CODE`. |
| `handoff.py` (0.3) | Dropbox packets (originals + text + manifest with fingerprints), OUTDATED marking, retrieval tests |
| `web.py` | Dashboard: session sign-in (0.4.5), CSRF token on every form, Host and Origin checks, POST to `/api` returns 405. Pages: Today (`/`), `/work`, `/receipt/ID`, `/assignment/ID`, `/system`, books, parts, issues, and the older lists. Every HTML answer carries `CSP` (scripts only from `/static/`) |
| `helpdoc.py` (0.4.4) | README.md → HTML for `/help` (escaped; headings, lists, tables, code, bold/italic, kbd) |
| `security.py` (0.4.5) | Path containment (`is_within`, `contained`, registered folders), vault reads with fingerprint checks, size limits for documents and archives |
| `find_python.cmd` (0.4.4) | In `bookcc/`: the one Python finder every launcher calls |
| `static/` (0.4.3) | `app.css` (design tokens, light/dark, phone, print), `app.js` (theme, `/` to search, confirmations, busy buttons, library filter, copy buttons), `theme.js` (applies the theme before drawing), `icon.svg`. Served only by name from this folder |
| `cli.py` | `start`, `serve`, `scan`, `folders`, `api` (path and query parsed as the dashboard does), `handoff [--fresh]`, `assign`, `card`, `receipt`, `receipts-import`, `export`, `status`, `backup`, `verify`, `restore`. `BCC_APP_DIR` points it at another app folder (tests). |
| `reading.py` (0.4) | Source references (`F<id>` file, `A<id>` accepted version); paged text with `chunk_sha256` and continuation; strict manuscript/chapter equivalence |
| `outputs.py` (0.4.9) | Manuscript (.docx/.txt) and listening ZIP built from accepted parts, their lineage, out-of-date marking, Jason's approval |
| `mcp_server.py` (0.4.19) | MCP bridge for Claude Desktop, Claude Code and Codex to the running dashboard's /api; no access of its own |
| `compare.py` (0.4.18) | Passages shared by two books' accepted parts (near-verbatim), read-only |
| `citations.py` (0.4.18) | Per-book citation style and the chapter-notes check (numbering, register) |
| `reports.py` (0.4.17) | Word book report from the Resume screen's facts, to the export folder |
| `papers.py` (0.4.16) | Jason's own papers: read-only index of `papers_folders`, phrase search |
| `zotero.py` (0.4.16) | Zotero library, read-only and immutable, searched afresh each time |
| `sources.py` (0.4.14) | Source register per book: import (adds only), pending changes and status suggestions, Jason's status with reason, citation flags |
| `production.py` (0.4.13) | EPUBCheck result, Jason's reading inspection and release approval per exact file; approval lapses when the accepted basis changes |
| `fidelity.py` (0.4.12) | Source fidelity: whole-book files found vs the accepted parts, paragraph by paragraph (read-only) |
| `repair.py` (0.4.11) | Surgical repair orders (base, authorized and protected paragraphs, checks), the paragraph scope check, the gate on acceptance |
| `research.py` (0.4.10) | Research dossier structure check (sections present) and Jason's readiness decision per exact file |
| `assign.py` (0.4) | Assignments (duplicates, reuse, repeats), work receipts and their validation, Jason's decision, staleness, receipt import from the handoff folder, `RULES` / `RULES_VERSION` |
| `resume.py` (0.4) | `/api/resume` (compact task answer, next eligible action) and `/api/changes` (since a revision, paged) |
| `install.py` (0.4) | **Install or Update.bat**: in-use check, proven backup (database copy, vault, config, program files), program-file copy, old code in `bookcc`/`tests` taken out (kept in the backup), the installed copy's own check on a spare port, the tests, automatic rollback; asks before making a new empty install (`--new` skips the question); `--restore ZIP` |

**Tests:** `py -3 -m unittest discover -s tests -t .` (or **Run Tests.bat**). 0.4.7: 261 tests with the private files present (6 skipped: two need a real Publishing Checker, `PUBLISHING_CHECKER_DIR`; the rest Windows-only) and 135 on a clean checkout of the repository, where those needing the private catalog are skipped with the reason. Python 3.8 or later: run on 3.8 and 3.13 (Linux), and on Windows by `.github/workflows/tests.yml`.

- The fixture rebuilds the real folder listings in `tests/pilot-listings/`: HIM, NSHAA, TEM, WSW, plus MOC as the non-pilot book.
- `tests/test_access.py` holds the 0.3 acceptance tests.
- `tests/test_repairs_032.py` has one test per 0.3.2 repair, on its own stand-in PC. Twelve of its 13 fail on 0.3.1.
- Windows-only behavior (long paths, file attributes for online-only files) can't run on Linux. `long_path()` takes `nt=True` so its logic is tested anyway, and `GenuineLongPathOnWindows` runs on the PC.
- `tests/test_release_040.py` covers 0.4 through real HTTP requests and real `python -m bookcc` runs. `tests/test_install.py` updates a stand-in earlier install (normal update, refusal while running, rollback of a broken release, first install).
- `tests/test_release_041.py` (GPT's 0.4.1, 12 tests): synthetic records only. Its fixture records `text_ver` like a scan (0.4.2 refuses text without that binding); no assertion was changed.
- `tests/test_repairs_041.py`: one test per 0.4.1 repair. `Repairs` and `Restore` (12) fail on 0.4.0; `SecondReview` (5) fail on the first 0.4.1 repairs. `tests/test_install.py` also updates a database made by 0.3.1 (`tests/old-schemas/0.3.1.sql`, taken from a real one) and checks the layout matches a new one.
- `tests/test_robustness_044.py`: backup retention, starting twice, a foreign program on the port, the launchers (and, on Windows, the finder in the real cmd), every guide naming the installed version, Help and its escaping.
- `tests/test_dashboard_043.py`: every page answers and changes nothing; only local files; the policy; escaping of AI text; paged results; deciding on the result page; assignment pages and their copy text; menu counts; book summary; System and Back up now; Search and History filters; the error page.
- `tests/measure_workflows.py` (not a test): the response sizes of five AI workflows, 0.3.2 routes vs 0.4, on a 91,000-word stand-in book.

## Rules (Jason's, non-negotiable)

**What the program itself may do**

- Scanning, the folder check and AI access are read-only. The program never moves, renames, deletes or uploads Jason's files. It writes only to its own `data\` folder and to the handoff folder.
- Accepting a version, setting a stage, setting holds, setting the next authorized action, and approving cleanup are Jason's decisions, made only in the dashboard.
- Importing findings records evidence only. It never accepts, repairs or changes a stage.
- Imports never overwrite. A difference becomes an import conflict, and Jason keeps the existing value or applies the correction, with a reason.
- Verdicts are honest. "Only physical-book lookups remain" requires complete reviews, linked manuscripts and no other open work. "Review incomplete" is kept separate from "no open issues".
- A listing is not access. Never call a book accessible because its title appears.

**How to work with Jason**

- Email is drafts only, never sent.
- Make surgical fixes and deliver corrected files. Don't hand Jason a list of things to check.
- Don't spend credits on unrequested work.
- When he asks "why", answer; don't start building.
- If a forwarded memo has already been run, reply only `duplicate`.
- Start and end replies about this program with the version identifier, e.g. `BCC 0.3`.
- Never publish anything to a hosted web page unless he asks.
- Zip deliverables contain only what's needed.

**His workflow**

- GPT does the architecture and writes the prompts and reviews. Perplexity does research. Claude drafts, reviews and builds.
- Each manuscript gets a 5–8 AI review (ChatGPT, Claude, Perplexity, Meta, DeepSeek...).
- He forwards GPT's code reviews. Implement them surgically and test.

## Next steps (as of Nov 15, 2026)

1. **Jason's PC test of 0.4.8** (delivered Nov 15, `Book-Command-Center-0.4.8.zip`; it replaces 0.4.7): unzip, run **Install or Update.bat**, then
   **Start Book Command Center.bat**. Success: the window ends "Done. Book Command Center 0.4.8 is installed" and Today shows his books
   and accepted chapters. The installer backs up first and rolls back by itself; its log is `data\install-log.txt`.
   - A cloud session can reach the PC only when it is linked to Jason's computer through the Claude desktop app.
   - After installing, the first start scans every book: the first real scan of the catalog.
2. **Branches and PRs** (github.com/moonj74-glitch/book-command-center): draft PR #2 (`reconcile/0.4.5-dashboard-on-security`, 0.4.6,
   includes PR #1) is waiting for Jason; `claude/bcc-0.4.7-polish` (0.4.7) builds on it, and `claude/bcc-0.4.8` (0.4.8) on that. Nothing is merged into `main` without his say.
3. **Folders** (from Oct 16): two suggestions wait for Jason (JTF1 ← iCloud "The Jesus They Forgot"; WSGL ← iCloud "When science gets
   lucky"); still without a folder: CLAIR, WCM, MEM, SOP.
4. **Then, on the PC:** the retrieval test (Handoffs page), the WSW pilot acceptance and checker run, the WS source-clearance pilot
   (import a schema 3 findings file twice), and the cleanup items waiting for Jason's go.
5. **Later (not planned):** findings submitted by AIs straight into the issue list. No background automation, hosting or paid services.

## Book codes added after the Oct 5 catalog (seed)

Oct 14: `CEMP` Christianity and Empire · `CRI` Christianity Reimagined · `JESUSGLOBAL` The Global Reinvention of Jesus · `WCM` What We Call Magic · `WSGL` When Science Got Lucky

Oct 16: `AIM` Art Is Medicine · `FSTR` Famous and Strange · `TNA` From Theosophy to the New Age · `CLAIR` Knowing the Unknowable · `WWTS` Why We Tell Stories

None of these has a folder registered yet; the folder check proposes them. Their stages are unconfirmed. Book codes can be up to 12 characters.

## Continuation boundaries (from GPT's 0.4.1, still in force)

Keep the exact prompt, purpose and rule versions in duplicate/reuse identity. Retain the distinction between a valid partial-work receipt and completed reusable work. Reuse only results with retained output text and no decline; output paging is read-only. Do not replace the original twelve regression assertions with weaker checks. The older duplicate test now resends the exact prompt; changed prompts are explicitly tested as new work. Installer rollback plans its file list before copying, including a partially written last file. No manuscripts, private database, vault or personal config belong in either release ZIP.

Efficiency figures: response bytes are measured by `tests/measure_workflows.py` (re-run on 0.4.2: 38%, 33%, 95%, 49% less, and 286 bytes for an unchanged repeat); token figures are estimates (characters / 4), never measured usage. A reused packet or reused result is a reference to earlier work, not a new review. Do not claim full document or semantic review merely from page fingerprints. Scope remains the local BCC release; EPUB/audiobook production, public hosting, paid services and recurring automation are not completed by this update.
