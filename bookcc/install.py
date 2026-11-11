"""Install or update the Book Command Center on this PC from an unzipped release (0.4).

Double-click "Install or Update.bat" in the unzipped release folder, or run:
    py -3 -m bookcc.install ["C:\\Users\\jason\\Documents\\Book Command Center"] [--skip-tests] [--new]
(--new: there is no Book Command Center there yet, and a new one should be made without asking)

What it does, in order (and nothing else):
 1. Stops if BCC is running (its port answers) or its database is in use.
 2. Backs up the database (a consistent copy), the vault of accepted files, config.json and the current program files
    into one zip in data\\backups, then proves the zip: every file's fingerprint, the database's integrity, and its
    record counts.
 3. Replaces only the program files (bookcc, seed, docs, tests, the .bat launchers, README, config.example.json),
    and takes out old code in bookcc and tests that this version no longer has. data\\ and config.json are never
    touched.
 4. Checks the installed copy: its version, that every record is still there, the database's integrity, the dashboard
    and AI interface answering real requests on a spare port, and (unless --skip-tests) the test suite.
 5. If anything in 3 or 4 fails, puts the previous program files and database back from the backup.

Also:  py -3 -m bookcc.install --restore BACKUP.zip [TARGET]   puts a backup made here back in place.
"""
from __future__ import annotations

import datetime as _dt
from contextlib import ExitStack
import hashlib
import json
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path, PurePath

from .logic import _revision_of, keep_revision_rising, _validate_backup_db   # noqa: E402
from .security import is_within                                              # noqa: E402

RELEASE = Path(__file__).resolve().parent.parent
APP_DIRS = ("bookcc", "seed", "docs", "tests")
APP_GLOBS = ("*.bat", "README.md", "config.example.json")
COUNTED = ("books", "accepted", "files", "events", "holds", "next_actions", "issues", "rounds", "reviews",
           "observations", "handoffs", "folders", "expected_parts", "listings", "checks", "assignments", "receipts")


def say(*a):
    print(*a, flush=True)


def default_target() -> Path:
    return Path(os.path.expanduser("~")) / "Documents" / "Book Command Center"


def version_of(folder: Path):
    p = Path(folder) / "bookcc" / "__init__.py"
    if not p.is_file():
        return None
    m = re.search(r'__version__\s*=\s*"([^"]+)"', p.read_text(encoding="utf-8"))
    return m.group(1) if m else None


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _settings(target: Path) -> dict:
    cfg = {"port": 8765, "data_dir": "data"}
    p = target / "config.json"
    if p.is_file():
        try:
            cfg.update({k: v for k, v in json.loads(p.read_text(encoding="utf-8-sig")).items() if not k.startswith("_")})
        except ValueError:
            pass
    data = Path(cfg.get("data_dir") or "data")
    cfg["_data"] = data if data.is_absolute() else target / data
    return cfg


def app_files(folder: Path) -> list:
    """The program's own files in a folder, relative to it (never data\\ or config.json)."""
    out = []
    for d in APP_DIRS:
        base = folder / d
        if base.is_dir():
            out += [p.relative_to(folder) for p in base.rglob("*") if p.is_file() and "__pycache__" not in p.parts]
    for g in APP_GLOBS:
        out += [p.relative_to(folder) for p in folder.glob(g) if p.is_file()]
    return sorted(set(out))


# ---------------------------------------------------------------- 1. is it in use?
def in_use(target: Path):
    cfg = _settings(target)
    from .db import is_running
    if is_running(cfg["_data"]):
        return "Book Command Center is running (scanning or open). Close its black window first."
    try:
        with socket.create_connection(("127.0.0.1", int(cfg.get("port", 8765))), timeout=1):
            return f"Book Command Center is running (it answers on port {cfg.get('port', 8765)}). Close its black window first."
    except OSError:
        pass
    db = Path(cfg["_data"]) / "bookcc.db"
    if db.is_file():
        con = sqlite3.connect(str(db), timeout=1)
        try:
            con.execute("BEGIN EXCLUSIVE")
            con.rollback()
        except sqlite3.OperationalError:
            return "The database is in use (a scan or another BCC window?). Close it first."
        finally:
            con.close()
    return None


# ---------------------------------------------------------------- the record before and after
def counts(db: Path) -> dict:
    con = sqlite3.connect(Path(db).resolve().as_uri() + "?mode=ro", uri=True)   # read-only; spaces in the path encoded
    try:
        have = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        out = {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in COUNTED if t in have}
        out["_integrity"] = con.execute("PRAGMA integrity_check").fetchone()[0]
        out["_accepted_fingerprints"] = sorted(r[0] for r in con.execute("SELECT sha256 FROM accepted")) if "accepted" in have else []
        return out
    finally:
        con.close()


# ---------------------------------------------------------------- 2. the backup
def backup(target: Path, old: str, new: str, planned=()) -> dict:
    """`planned`: the program files the update will write. Kept in the manifest, so restoring this backup later takes
    out only files the update added, never anything else in the folder."""
    cfg = _settings(target)
    data = Path(cfg["_data"])
    out_dir = data / "backups"
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    zpath = out_dir / f"pre-update {old or 'unknown'} to {new} {stamp}.zip"
    manifest = {"made": stamp, "from_version": old, "to_version": new, "target": str(target), "data_root": str(data), "members": {},
                "update_writes": sorted(planned)}
    db = data / "bookcc.db"
    with tempfile.TemporaryDirectory() as tmp:
        members = []
        if db.is_file():
            copy = Path(tmp) / "bookcc.db"
            src, dst = sqlite3.connect(str(db)), sqlite3.connect(str(copy))
            try:
                src.backup(dst)                         # a consistent copy, not a file copy of a live database
            finally:
                dst.close()
                src.close()
            members.append(("database/bookcc.db", copy))
            manifest["record"] = counts(copy)
        vault = data / "vault"
        if vault.is_dir():
            members += [("vault/" + p.relative_to(vault).as_posix(), p) for p in sorted(vault.rglob("*")) if p.is_file()]
        if (target / "config.json").is_file():
            members.append(("config/config.json", target / "config.json"))
        members += [("app/" + rel.as_posix(), target / rel) for rel in app_files(target)]
        with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
            for name, path in members:
                manifest["members"][name] = {"sha256": _sha(path), "size": path.stat().st_size}
                z.write(path, name)
            z.writestr("MANIFEST.json", json.dumps(manifest, indent=1))
    proof = verify_backup(zpath)
    return {"zip": str(zpath), "files": len(manifest["members"]), "record": manifest.get("record"), "proof": proof}


def _safe_relative(value):
    # The same policy applies on Windows and POSIX. Never normalize away traversal.
    if not isinstance(value, str) or not value or '\\' in value or ':' in value:
        raise ValueError("Unsafe path in backup")
    parts = value.split('/')
    reserved = {'CON', 'PRN', 'AUX', 'NUL', *(f'COM{i}' for i in range(1, 10)), *(f'LPT{i}' for i in range(1, 10))}
    if any(not p or p in ('.', '..') or p.endswith(('.', ' ')) or
           any(ord(c) < 32 for c in p) or p.split('.')[0].upper() in reserved for p in parts):
        raise ValueError("Unsafe path in backup")
    return value


def _app_relative(value):
    value = _safe_relative(value)
    parts = value.split('/')
    if not ((len(parts) > 1 and parts[0] in APP_DIRS) or
            (len(parts) == 1 and (value in ('README.md', 'config.example.json') or value.lower().endswith('.bat')))):
        raise ValueError("Backup cleanup or program entry is outside the program files")
    return value


def _contained(root, rel):
    root = Path(root).resolve()
    dest = root / _safe_relative(rel)
    if not is_within(dest.resolve(), root):
        raise ValueError("Backup destination follows a link outside its folder")
    return dest


def _manifest(z):
    from .security import zip_admit, zip_read
    zip_admit(z, total=2 * 1024**3, member=512 * 1024**2, count=10000)
    manifest = json.loads(zip_read(z, 'MANIFEST.json', 4 * 1024**2))
    members = manifest.get('members')
    if not isinstance(members, dict):
        raise ValueError("Invalid backup manifest")
    names = z.namelist()
    if len(names) != len(set(n.casefold() for n in names)) or set(names) != set(members) | {'MANIFEST.json'}:
        raise ValueError("Backup contains duplicate or unlisted entries")
    for name, meta in members.items():
        _safe_relative(name)
        kind, _, rel = name.partition('/')
        if kind == 'app':
            _app_relative(rel)
        elif kind == 'vault':
            _safe_relative(rel)
        elif name not in ('config/config.json', 'database/bookcc.db'):
            raise ValueError("Unsupported backup entry")
        if not isinstance(meta, dict) or meta.get('size') != z.getinfo(name).file_size:
            raise ValueError("Invalid backup member size")
    planned = manifest.get('update_writes', [])
    if not isinstance(planned, list):
        raise ValueError("Invalid backup cleanup list")
    for rel in planned:
        _app_relative(rel)
    return manifest


def verify_backup(zpath) -> str:
    """Opens the backup again and proves it: no damaged member, every fingerprint as recorded, and the database copy
    whole, with the same records. Raises if anything is wrong."""
    with zipfile.ZipFile(zpath) as z:
        manifest = _manifest(z)                  # validate every destination before extracting or writing anything
        for name, m in manifest["members"].items():
            _copy_checked_member(z, name, m)
        if "database/bookcc.db" in manifest["members"]:
            with tempfile.TemporaryDirectory() as tmp:
                db = Path(tmp) / 'database' / 'bookcc.db'
                db.parent.mkdir()
                with db.open('wb') as out:
                    _copy_checked_member(z, 'database/bookcc.db', manifest['members']['database/bookcc.db'], out)
                c = counts(Path(tmp) / "database" / "bookcc.db")
                if c["_integrity"] != "ok" or c != manifest.get("record"):
                    raise RuntimeError("The backup's database copy is not whole.")
                con = sqlite3.connect(Path(tmp) / 'database' / 'bookcc.db')
                try:
                    _validate_backup_db(con)
                finally:
                    con.close()
    return f"{len(manifest['members'])} files, every fingerprint checked, database integrity ok"


def _copy_checked_member(z, name, meta, out=None):
    digest, size = hashlib.sha256(), 0
    with z.open(name) as src:
        while True:
            block = src.read(min(65536, meta['size'] - size + 1))
            if not block:
                break
            size += len(block)
            if size > meta['size']:
                raise ValueError('Backup member expanded beyond its admitted size.')
            digest.update(block)
            if out is not None:
                out.write(block)
    if size != meta['size'] or digest.hexdigest() != meta['sha256']:
        raise ValueError(f'Backup member failed verification: {name}')


def _same_folder_other_spelling(path, data_dir) -> bool:
    """(0.4.7) Whether a recorded accepted-file path is inside this install's vault although it is written differently:
    Windows can name one folder by its short 8.3 name (C:\\Users\\RUNNER~1\\...) or its long name, in any letter case, and
    a record made in one spelling looked "outside the vault" when the installer named the folder the other way, so a
    failed update stopped its own rollback. security.contained compares real spellings only for a local path with no
    link, junction, network or device part (it refuses those before touching them), so nothing outside is let in."""
    from .security import contained
    try:
        contained(Path(data_dir) / 'vault', path)
        return True
    except (ValueError, OSError):
        return False


def _relocate_vault_records(con, cfg, manifest, z, parts):
    """Map a moved backup to its restored bytes, never read its old absolute paths."""
    from .security import zip_read
    destination = PurePath(cfg['_data']) / 'vault'
    original = manifest.get('data_root')
    if not original and manifest.get('target'):
        settings = {}
        if 'config/config.json' in manifest['members']:
            settings = json.loads(zip_read(z, 'config/config.json', 4 * 1024**2).decode('utf-8-sig'))
        data_dir = PurePath(settings.get('data_dir', 'data'))
        original = data_dir if data_dir.is_absolute() else PurePath(manifest['target']) / data_dir
    source = PurePath(original) / 'vault' if original else None
    for path, fingerprint in con.execute('SELECT vault_path,sha256 FROM accepted').fetchall():
        old = PurePath(path)
        if not old.is_absolute() or '..' in old.parts:
            raise ValueError('Backup contains an invalid accepted-file path.')
        if is_within(old, destination) or _same_folder_other_spelling(path, cfg['_data']):
            continue
        if 'vault' not in parts or source is None or not source.is_absolute() or '..' in source.parts:
            raise ValueError('Restore the complete vault to relocate this database.')
        if not is_within(old, source):
            raise ValueError('Accepted file is outside the backup vault.')
        relative = _safe_relative(old.relative_to(source).as_posix())
        member = manifest['members'].get('vault/' + relative)
        if not member or member['sha256'] != fingerprint:
            raise ValueError('The relocated accepted file has no matching verified backup member.')
        mapped = _contained(Path(cfg['_data']), 'vault/' + relative)
        con.execute('UPDATE accepted SET vault_path=? WHERE vault_path=?', (str(mapped), path))
    con.commit()


def restore(zpath, target: Path, parts=("app", "database", "vault", "config"), remove=None) -> list:
    """Puts a backup made by this installer back. The database being replaced is kept beside it first. `remove`: program
    files the update wrote that the backup doesn't have (so the previous version is exactly as it was); by default the
    update's own list from the backup's manifest. Nothing else in the folder is touched."""
    zpath, target = Path(zpath), Path(target)
    verify_backup(zpath)
    cfg = _settings(target)
    data = Path(cfg["_data"])
    done = []
    with zipfile.ZipFile(zpath) as z:
        manifest = _manifest(z)
        planned = manifest.get('update_writes', []) if remove is None else remove
        cleanup = [_app_relative(rel) for rel in planned] if 'app' in parts else []
        had = {n[4:].casefold() for n in manifest['members'] if n.startswith('app/')}
        cleanup = [(rel, _contained(target, rel)) for rel in cleanup if rel.casefold() not in had]
        destinations = []
        for name in manifest["members"]:
            kind, _, rel = name.partition("/")
            if kind not in parts:
                continue
            root, relative = (data, 'vault/' + rel) if kind == 'vault' else ((data, 'bookcc.db') if kind == 'database' else (target, rel))
            destinations.append((name, kind, _contained(root, relative)))
        cache = _contained(target, 'bookcc/__pycache__') if 'app' in parts else None
        needed = sum(manifest['members'][name]['size'] for name, _, _ in destinations)
        needed += sum(dest.stat().st_size for _, _, dest in destinations if dest.is_file())
        # Every byte is expanded and fingerprinted in staging before touching destinations.
        # Each staging folder is beside its destination, including data on a second drive.
        with ExitStack() as stack:
            staging_dirs = {}
            for _, _, dest in destinations:
                parent = dest.parent
                parent.mkdir(parents=True, exist_ok=True)
                if parent not in staging_dirs:
                    if shutil.disk_usage(parent).free < needed + 16 * 1024**2:
                        raise ValueError('Not enough disk space to stage the complete restore safely.')
                    staging_dirs[parent] = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix='.bcc-restore-', dir=parent)))
            staged = []
            for i, (name, kind, dest) in enumerate(destinations):
                stage = staging_dirs[dest.parent] / str(i)
                with stage.open('wb') as out:
                    _copy_checked_member(z, name, manifest['members'][name], out)
                if kind == 'database':
                    checked = sqlite3.connect(stage)
                    try:
                        _validate_backup_db(checked)
                        _relocate_vault_records(checked, cfg, manifest, z, parts)
                        _validate_backup_db(checked, cfg)
                    finally:
                        checked.close()
                if kind == 'config':
                    settings = json.loads(stage.read_text(encoding='utf-8-sig'))
                    restored_data = Path(settings.get('data_dir', 'data'))
                    if not restored_data.is_absolute():
                        restored_data = target / restored_data
                    if restored_data != data:
                        settings['data_dir'] = str(data)
                        stage.write_text(json.dumps(settings, indent=2), encoding='utf-8')
                staged.append((name, kind, dest, stage))
            for name, kind, dest, stage in staged:
                rev = 0
                if kind == 'database' and dest.exists():
                    keep = data / 'backups' / f"bookcc before restore {_dt.datetime.now().strftime('%Y%m%d-%H%M%S-%f')}.db"
                    keep.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(dest, keep)
                    rev = _revision_of(dest)
                if kind == 'database':
                    keep_revision_rising(stage, rev, f'restored from {zpath.name}')
                dest.parent.mkdir(parents=True, exist_ok=True)
                os.replace(stage, dest)
                done.append(name)
    for rel, dest in cleanup:
        dest.unlink(missing_ok=True)
        done.append('removed ' + rel)
    if cache is not None:
        shutil.rmtree(cache, ignore_errors=True)
    return done


# ---------------------------------------------------------------- 3. the program files
def copy_app(release: Path, target: Path) -> list:
    written = []
    for rel in app_files(release):
        dest = target / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(release / rel, dest)
        written.append(rel.as_posix())
    shutil.rmtree(target / "bookcc" / "__pycache__", ignore_errors=True)
    if not (target / "config.json").exists() and (release / "config.example.json").is_file():
        shutil.copy2(release / "config.example.json", target / "config.json")          # a first install only
        written.append("config.json (new, from config.example.json)")
    return written


def remove_stale(release: Path, target: Path) -> list:
    """Python code an earlier version left behind (a module or test the release no longer has). An install made by
    copying one version over another keeps them, and an old test run against new code fails for no real reason. Only
    .py files in bookcc and tests are taken out; anything else in the folder is left alone. They are in the backup,
    and a rollback puts them back."""
    keep = {rel.as_posix() for rel in app_files(release)}
    gone = []
    for rel in app_files(target):
        if rel.parts[0] in ("bookcc", "tests") and rel.suffix == ".py" and rel.as_posix() not in keep:
            (target / rel).unlink()
            gone.append(rel.as_posix())
    return gone


# ---------------------------------------------------------------- 4. the check, run by the installed copy itself
def check_installed(target: Path, expect: str, before: dict) -> dict:
    """Runs inside the installed program (python -m bookcc.install --check): the version, every record, the database's
    integrity, and real requests to the dashboard and the AI interface on a spare port."""
    import threading
    import urllib.request
    sys.path.insert(0, str(target))
    import bookcc
    from bookcc import api, web
    from bookcc.db import connect, load_config
    from bookcc.seed import seed
    problems = []
    if bookcc.__version__ != expect:
        problems.append(f"installed version is {bookcc.__version__}, expected {expect}")
    cfg = load_config(target)
    con = connect(cfg)                                   # brings the database up to this version's layout
    seed(con)
    api.CFG = cfg
    after = counts(Path(cfg["_data"]) / "bookcc.db")
    if after["_integrity"] != "ok":
        problems.append("database integrity: " + after["_integrity"])
    for t, n in before.items():
        if t.startswith("_"):
            continue
        if after.get(t, 0) < n:
            problems.append(f"{t}: {n} records before, {after.get(t, 0)} after")
    if after["_accepted_fingerprints"] != before.get("_accepted_fingerprints", []):
        problems.append("the accepted versions changed")
    vault_bad = [a["vault_path"] for a in con.execute("SELECT vault_path, sha256 FROM accepted")
                 if not os.path.exists(a["vault_path"]) or _sha(Path(a["vault_path"])) != a["sha256"]]
    if vault_bad:
        problems.append(f"{len(vault_bad)} vault file(s) missing or changed")
    srv = web.ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
    port = srv.server_address[1]
    web._con, web._cfg = con, dict(cfg, port=port)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    first = con.execute("SELECT code FROM books ORDER BY code LIMIT 1").fetchone()
    answers = {}
    try:
        for path in ["/", "/api", "/api/books", "/api/work", "/api/assignments"] + ([f"/api/resume/{first[0]}"] if first else []):
            req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", headers={"Host": f"127.0.0.1:{port}", 'Cookie': f'bcc_session={web.SESSION}'})
            try:
                r = opener.open(req, timeout=60)
                body = r.read()
                answers[path] = {"status": r.status, "bytes": len(body)}
                if path == "/api/books" and json.loads(body)["count"] != after.get("books"):
                    problems.append("/api/books doesn't list every registered book")
                if path == "/api" and json.loads(body)["program"] != f"Book Command Center {expect}":
                    problems.append("/api reports the wrong version")
            except Exception as ex:                       # noqa: BLE001 - every failure is reported
                answers[path] = {"status": getattr(ex, "code", None), "error": str(ex)[:200]}
                problems.append(f"{path} did not answer: {ex}")
    finally:
        srv.shutdown()
        srv.server_close()
        con.close()
    return {"ok": not problems, "problems": problems, "version": bookcc.__version__, "answers": answers,
            "record": {k: v for k, v in after.items() if not k.startswith("_")}}


def _child_env() -> dict:
    """On Windows a Python writing into a pipe uses the old code page, so an accented letter or a dash in a traceback
    would arrive garbled (or stop the installer). The checks run in UTF-8, and anything odd is shown, never fatal."""
    return dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")


def _run_check(target: Path, expect: str, before: dict) -> dict:
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
        json.dump(before, f)                      # a file, not the command line: Windows limits its length
    try:
        p = subprocess.run([sys.executable, "-B", "-m", "bookcc.install", "--check", str(target), expect, f.name],
                           cwd=str(target), capture_output=True, text=True, encoding="utf-8", errors="replace",
                           env=_child_env(), timeout=900)
    finally:
        os.unlink(f.name)
    try:
        return json.loads(p.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"ok": False, "problems": ["the installed program could not start: " + (p.stderr or p.stdout)[-1500:]]}


def _run_tests(target: Path) -> dict:
    p = subprocess.run([sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests", "-t", "."], cwd=str(target),
                       capture_output=True, text=True, encoding="utf-8", errors="replace",
                       env=dict(_child_env(), BCC_INSTALLER_TEST_RUN="1"), timeout=1800)   # (0.4.7) tests of the installer itself skip
    tail = (p.stderr or "").strip().splitlines()
    ran = next((l for l in tail if l.startswith("Ran ")), "")
    return {"ok": p.returncode == 0, "summary": " ".join([ran] + tail[-1:]), "output": (p.stderr or "")[-4000:]}


# ---------------------------------------------------------------- the whole update
def _confirm_new(target: Path) -> bool:
    """No Book Command Center in the target folder. Making a new, empty one there must be a deliberate choice: if the
    real one is somewhere else (Documents moved into OneDrive, for example), a silent new install would look like an
    update while the real records stayed on the old version."""
    others = [p for p in (Path(os.path.expanduser("~")) / "OneDrive" / "Documents" / "Book Command Center",)
              if p != target and (p / "bookcc" / "__init__.py").is_file()]
    say(f"No Book Command Center was found in {target}.")
    for p in others:
        say(f"   There is one in {p}. To update that one, run:  Install or Update.bat \"{p}\"")
    if not (sys.stdin and sys.stdin.isatty()):                  # nobody at a console to answer: never assume yes
        return False
    try:
        answer = input("Make a NEW, empty Book Command Center there? Type yes to go ahead: ")
    except EOFError:
        answer = ""
    return answer.strip().lower() in ("yes", "y")


def install(target: Path, release: Path = RELEASE, run_tests=True, new_ok=False) -> dict:
    target, release = Path(target).resolve(), Path(release).resolve()
    new, old = version_of(release), version_of(target)
    st = _settings(target)
    has_record = (Path(st["_data"]) / "bookcc.db").is_file() or ("roots" in st and (target / "config.json").is_file())
    if not old and has_record:
        old = "unknown"                 # settings or records but no readable version (a copy cut off): an update
    report = {"target": str(target), "from": old, "to": new, "ok": False}
    if not old and target != release and not new_ok and not _confirm_new(target):
        report["stopped"] = f"no existing Book Command Center in {target}; nothing was installed"
        say("STOPPED: " + report["stopped"] + ". Give the program folder's path if it is somewhere else.")
        return report
    say(f"Book Command Center {new}: installing into {target}" + (f" (installed now: {old})" if old else " (new install)"))
    why = in_use(target) if target.exists() else None
    if why:
        report["stopped"] = why
        say("STOPPED: " + why)
        return report
    target.mkdir(parents=True, exist_ok=True)
    db = Path(_settings(target)["_data"]) / "bookcc.db"
    before = counts(db) if db.is_file() else {}
    if before and before["_integrity"] != "ok":
        report["stopped"] = "the current database fails its integrity check; nothing was changed"
        say("STOPPED: " + report["stopped"])
        return report
    say("1. Backing up the database, vault, settings and program files...")
    planned = [] if target == release else [p.as_posix() for p in app_files(release)]
    try:
        b = backup(target, old, new, planned)
    except Exception as ex:                                # noqa: BLE001 - no proven backup, so no change at all
        report["stopped"] = f"the backup could not be made or proven ({ex}); nothing was changed"
        say("STOPPED: " + report["stopped"])
        _log(target, report)
        return report
    report["backup"] = b["zip"]
    say(f"   {b['zip']}\n   proven: {b['proof']}")
    same_folder = target == release
    written = []
    try:
        if same_folder:
            say("2. The release was unzipped into this folder itself, so its program files are already in place.")
        else:
            say("2. Replacing the program files (data and config.json are not touched)...")
            # The rollback list is planned before copying: a copy can leave a partly written file and stop before
            # copy_app returns.
            written = planned
            copied = copy_app(release, target)
            report["written"] = len(copied)
            stale = remove_stale(release, target)
            if stale:
                report["removed_old"] = stale
                say(f"   Took out {len(stale)} old program file(s) this version doesn't have (kept in the backup): "
                    + ", ".join(stale))
        say("3. Checking the installed program...")
        ck = _run_check(target, new, before)
        report["check"] = ck
        if ck["ok"] and run_tests:
            say("4. Running the test suite on this PC...")
            tr = _run_tests(target)
            report["tests"] = tr["summary"]
            if not tr["ok"]:
                ck = dict(ck, ok=False, problems=ck["problems"] + ["tests failed: " + tr["summary"]])
                report["tests_output"] = tr["output"]
        if not ck["ok"]:
            raise RuntimeError("; ".join(ck["problems"]))
    except Exception as ex:                                # put everything back as it was
        report["failed"] = str(ex)
        say("FAILED: " + str(ex))
        if not same_folder:
            say("Putting the previous program files and database back from the backup...")
            try:
                restore(b["zip"], target, parts=("app", "database"),
                        remove=[w for w in written if not w.startswith("config.json")])
                report["rolled_back"] = True
                say(f"Restored. The previous version ({old}) is in place." if old else
                    "Removed. The new program files were taken out again.")
            except Exception as rex:                       # noqa: BLE001 - say exactly how to finish it by hand
                report["rollback_failed"] = str(rex)
                say(f"The automatic restore did not finish ({rex}). Close anything using the folder, then in a\n"
                    f'Command Prompt run:\n   cd /d "{release}"\n   py -3 -m bookcc.install --restore "{b["zip"]}" "{target}"')
        _log(target, report)
        return report
    report["ok"] = True
    _log(target, report)
    say(f"Done. Book Command Center {new} is installed in {target}.")
    for path, a in ck["answers"].items():
        say(f"   {path}: {a.get('status')}")
    say(f"   Records: {ck['record'].get('books', 0)} books, {ck['record'].get('accepted', 0)} accepted versions, "
        f"{ck['record'].get('files', 0)} files on record. Tests: {report.get('tests', 'skipped')}")
    return report


def _log(target: Path, report: dict):
    try:
        p = Path(_settings(target)["_data"]) / "install-log.txt"
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "a", encoding="utf-8") as f:
            f.write(_dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S") + " " + json.dumps(report, ensure_ascii=False) + "\n")
    except OSError:
        pass


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["--check"]:
        res = check_installed(Path(argv[1]), argv[2], json.loads(Path(argv[3]).read_text(encoding="utf-8")))
        print(json.dumps(res))
        return 0 if res["ok"] else 1
    if argv[:1] == ["--restore"]:
        target = Path(argv[2]) if len(argv) > 2 else default_target()
        why = in_use(target)
        if why:
            say("STOPPED: " + why)
            return 1
        done = restore(argv[1], target)               # takes out only what that update added (from its manifest)
        say(f"Restored {len(done)} files from {argv[1]} into {target}.")
        return 0
    args = [a for a in argv if not a.startswith("--")]
    r = install(Path(args[0]) if args else default_target(), run_tests="--skip-tests" not in argv, new_ok="--new" in argv)
    return 0 if r["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
