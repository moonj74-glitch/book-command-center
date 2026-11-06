"""Command line: py -3 -m bookcc <command>

  start              scan, then open the dashboard (what the launcher does)
  serve              open the dashboard without scanning
  scan               read-only scan of the book folders
  export             write CATALOG.md and one page per book
  status             short text summary
  backup             back up the database (and mirror the vault) now
  verify             check every accepted file against its fingerprint; repair from the mirror
  restore FILE       restore the database from a backup (the current one is kept)
  folders            read-only folder check: which registered folders exist, and suggestions to confirm
  api PATH           print what the read-only AI interface returns, e.g.  api /api/book/MOC
                     (works without the dashboard running; for AIs with a shell on this PC)
  handoff CODE TASK [--fresh]
                     write a handoff packet for cloud AIs (TASK: review, finishing, research, drafting). An identical
                     current packet is reused unless --fresh
  assign CODE TASK AI PROMPT_FILE [--scope C3,C4] [--round N] [--purpose TEXT] [--repeat]
                     Jason's command: assign work to one AI with the exact prompt in PROMPT_FILE
  card ID            print an assignment card (prompt, inputs, rules, receipt token) to give to the AI
  receipt FILE       record a work receipt (JSON) for its assignment; BCC validates it. Only Jason accepts results,
                     in the dashboard
  receipts-import    record the receipts cloud AIs saved in the handoff folder's 'receipts' subfolder
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from . import access, api, assign, handoff, logic
from .db import connect, load_config, meta_get
from .scan import scan
from .seed import seed


def _first_settings(app=None):
    """The release carries config.example.json, not config.json, so Jason's own settings are never overwritten.
    On the very first start the example becomes config.json; an existing config.json is never touched."""
    import shutil
    from .db import APP_DIR
    folder = Path(app) if app else APP_DIR
    if not (folder / "config.json").exists() and (folder / "config.example.json").is_file():
        shutil.copy2(folder / "config.example.json", folder / "config.json")


_RUNNING = []          # the running lock, held until this program ends


def _hold_running_lock(cfg, cmd):
    """Only one copy scans or serves at a time. If another holds the lock it is running, perhaps still scanning before
    its dashboard opens, or busy: a second start opens it (or says it is on its way) instead of scanning beside it."""
    from .db import running_lock
    f = running_lock(cfg["_data"])
    what = Path(cfg["_data"]) / "running.cmd"            # which command holds the lock, for a start that finds it held
    if f is not None:
        _RUNNING.append(f)
        try:
            what.write_text(cmd, encoding="ascii")
        except OSError:
            pass
        return None
    try:
        holder = what.read_text(encoding="ascii").strip()
    except OSError:
        holder = ""
    port = int(cfg.get("port", 8765))
    url = f"http://127.0.0.1:{port}/"
    if cmd == "scan":
        print("Book Command Center is running in another window. Use Scan folders now in its dashboard "
              f"({url}), or close it first.")
        return 1
    try:
        import socket
        with socket.create_connection(("127.0.0.1", port), timeout=1):
            answering = True
    except OSError:
        answering = False
    if answering:
        print(f"Book Command Center is already running at {url}")
        print("Opening it in your browser. Its own window is open somewhere; you can close this one.")
        if not os.environ.get("BCC_NO_BROWSER"):
            import webbrowser
            from .web import issue_login_key
            webbrowser.open(url + "#" + issue_login_key(cfg))   # signs this browser in, once
    elif holder == "scan":
        print("A folder scan (Scan Folders Only) is running in another window, so the dashboard can't start yet.")
        print("When the scan has finished, start Book Command Center again.")
        return 1
    else:
        print("Book Command Center is already starting in another window: it scans first, then opens the dashboard "
              "by itself. You can close this window.")
    return 0


def _already_running(cfg):
    """Started again while it is already running (a second double-click): open the running dashboard instead of
    scanning beside it and failing on the busy port. Returns an exit code to stop with, or None to carry on."""
    import json
    import socket
    import urllib.request
    port = int(cfg.get("port", 8765))
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=1):
            pass
    except OSError:
        return None                                              # the port is free: start normally
    url = f"http://127.0.0.1:{port}/"
    import urllib.error
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        req = urllib.request.Request(url + "api", headers={"Host": f"127.0.0.1:{port}"})
        try:
            index = json.loads(opener.open(req, timeout=8).read().decode("utf-8"))
            program, other = index.get("program", ""), index.get("install")
        except urllib.error.URLError as ex:                      # a timeout while connecting comes wrapped
            raise ex.reason if isinstance(ex.reason, (socket.timeout, TimeoutError)) else ex
    except (socket.timeout, TimeoutError):                       # something there, but it didn't answer in time
        print(f"Something on port {port} did not answer in time.")
        print("If Book Command Center is already open and busy (a scan or a check), wait for it to finish and use "
              "that window.")
        print('If it is not, another program may be using the port: close it, or set "port" in config.json.')
        return 1
    except Exception:                                            # noqa: BLE001 - anything else on the port
        program, other = "", None
    if not program.startswith("Book Command Center"):
        print(f"Another program is using port {port}, so the dashboard can't start there.")
        print('Close that program, or give Book Command Center another port: set "port" in config.json (for example 8766).')
        return 1
    from .db import install_id
    if other and other != install_id(cfg["_data"]):
        # This install holds its own lock, so the one answering is another copy (another program folder) on the same port.
        print(f"Another copy of Book Command Center ({program}, from a different program folder) is using port {port}.")
        print("Close that copy's black window first, or give one of them another port: set \"port\" in its config.json "
              "(for example 8766).")
        return 1
    print(f"{program} is already running at {url}")
    print("Opening it in your browser. Its own window is open somewhere; you can close this one.")
    if not os.environ.get("BCC_NO_BROWSER"):
        import webbrowser
        from .web import issue_login_key
        webbrowser.open(url + "#" + issue_login_key(cfg))   # signs this browser in, once (the dashboard needs a sign-in)
    return 0


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    for stream in (sys.stdout, sys.stderr):        # output piped on Windows: a character its code page lacks is shown
        try:                                       # as "?" rather than stopping after the work was already recorded
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    cmd = argv[0] if argv else "start"
    app = os.environ.get("BCC_APP_DIR") or None                 # another app folder: used by the tests
    _first_settings(app)
    cfg = load_config(app)
    if cmd in ("start", "serve", "scan"):
        stop = _hold_running_lock(cfg, cmd)
        if stop is not None:
            return stop
    if cmd in ("start", "serve"):
        stop = _already_running(cfg)
        if stop is not None:                                     # 0: opened the running one; 1: the port is taken
            return stop
    if cmd == "restore":
        if len(argv) < 2:
            print("Usage: restore <backup file>")
            return 2
        kept = logic.restore(cfg, argv[1])
        print(f"Restored. The database you had before was kept at: {kept}")
        return 0
    con = connect(cfg)
    try:
        api.CFG = cfg
        n = 0 if cmd == "api" and con.execute("SELECT 1 FROM meta WHERE key='seeded'").fetchone() else seed(con)
        if n:
            print(f"First run: imported {n} books from the Book Catalog (stages marked 'imported, unconfirmed').")
        from . import seed as _seed
        if _seed.seed_missing():
            print("Note: " + _seed.SEED_MISSING_NOTE.format(path=_seed.seed_path()))
        elif meta_get(con, "seed_problem"):
            print("Note: " + meta_get(con, "seed_problem") + " The program started with your record unchanged.")
        if cmd in ("start", "scan", "folders"):
            r = access.folder_check(con, cfg)
            print(f"Folder check (read-only): {r['found']} registered folders found, {len(r['not_found'])} not found, "
                  f"{r['proposals']} new suggestion(s) waiting in the dashboard (Folders).")
            if cmd == "folders":
                for x in r["not_found"]:
                    print("  Not found:", x)
                for p in access.open_proposals(con):
                    print(f"  Suggestion: {p['code']} <- {p['root_kind']}: {p['rel']} ({p['strength']}: {p['reason']})")
                nf = [b["code"] for b in con.execute("SELECT code FROM books") if access.folder_state(con, b["code"])["state"] == "no folder registered"]
                if nf:
                    print("  No folder registered:", ", ".join(nf))
                return 0
        if cmd == "api":
            status, payload = api.handle(con, argv[1] if len(argv) > 1 else "/api")
            if isinstance(payload, tuple):
                print(json.dumps({"error": "Originals are served by the dashboard (/api/file/ID/original) or in handoff packets."}))
                return 2
            sys.stdout.reconfigure(encoding="utf-8")
            print(json.dumps(payload, ensure_ascii=False, indent=1, default=str))
            return 0 if status == 200 else 1
        if cmd == "handoff":
            args = [a for a in argv[1:] if a != "--fresh"]
            if not args:
                print("Usage: handoff CODE [review|finishing|research|drafting] [--fresh]")
                return 2
            r = handoff.create(con, cfg, args[0].upper(), args[1] if len(args) > 1 else "review", who="Jason (command line)",
                               force="--fresh" in argv)
            print(("Reused (nothing has changed): " if r.get("reused") else "") + f"{r['packet_id']} at {r['path']}\n{r['summary']['text']}")
            for u in r["summary"]["unavailable"]:
                print("  Not included:", u)
            return 0
        if cmd == "assign":
            opts, pos, i = {}, [], 1
            while i < len(argv):
                if argv[i] in ("--scope", "--round", "--purpose"):
                    opts[argv[i][2:]] = argv[i + 1] if i + 1 < len(argv) else ""
                    i += 2
                else:
                    pos.append(argv[i])
                    i += 1
            if len(pos) < 4 or not os.path.isfile(pos[3]):
                print("Usage: assign CODE TASK AI PROMPT_FILE [--scope C3,C4] [--round N] [--purpose TEXT] [--repeat]")
                return 2
            with open(pos[3], encoding="utf-8-sig") as fh:
                prompt = fh.read()
            r = assign.create(con, pos[0], pos[1], pos[2], prompt, scope=opts.get("scope"), purpose=opts.get("purpose"),
                              round_id=opts.get("round"), repeat="--repeat" in argv, workflow_rules=cfg.get("workflow_rules"),
                              who="Jason (command line)")
            print(f"A{r['id']}: {r['outcome']}" + (f". {r['why']}" if r.get("why") else "")
                  + (f"\n  {r['warning']}" if r.get("warning") else ""))
            return 0
        if cmd == "card":
            sys.stdout.reconfigure(encoding="utf-8")
            print(json.dumps(assign.card(con, int(argv[1])), ensure_ascii=False, indent=1))
            return 0
        if cmd == "receipt":
            if len(argv) < 2:
                print("Usage: receipt FILE.json")
                return 2
            with open(argv[1], encoding="utf-8-sig") as fh:
                data = json.load(fh)
            try:
                r = assign.submit(con, data, via="command line")
            except (PermissionError, LookupError, ValueError) as ex:
                con.rollback()
                print(f"Not recorded: {ex}")
                return 1
            print(f"R{r['receipt']}: {r['state']}" + ("" if r["created"] else " (already recorded)"))
            for x in r["validation"].get("problems", []):
                print("  Problem:", x)
            return 0 if r["state"] == "validated" else 1
        if cmd == "receipts-import":
            r = assign.import_receipts(con, cfg, who="Jason (command line)")
            print(f"{len(r['recorded'])} receipt(s) recorded, {len(r['not_recorded'])} not recorded ({r['folder']})")
            for x in r["recorded"]:
                print(f"  R{x['receipt']}: {x['state']}  ({x['file']})")
            for x in r["not_recorded"]:
                print(f"  Not recorded: {x['file']}: {x['why']}")
            return 0
        if cmd in ("start", "scan"):
            logic.backup(con, cfg, "before-scan")
            print("Scanning book folders (read-only)...")
            s = scan(con, cfg, progress=lambda k: print(f"  {k} files..."))
            print(f"Done: {s['seen']} files, {s['new']} new, {s['changed']} changed, {s['missing']} gone, "
                  f"{s['cloud_only']} online-only (listed, not downloaded).")
            for f in s["folders_missing"]:
                print(f"  Folder not found: {f}")
            for f in s["unreadable"]:
                print(f"  Could not be read (skipped; its last known record is kept): {f}")
            for r in s["roots_missing"]:
                print(f"  WARNING: the {r} folder itself was not found. Is it installed and running?")
            n_out = 0 if s["roots_missing"] else handoff.sweep(con, cfg)
            if n_out:
                print(f"  {n_out} handoff packet(s) are now out of date (marked in the program and in their folders).")
            if cmd == "scan":
                return 0
        if cmd in ("start", "serve"):
            from .web import serve
            return serve(con, cfg) or 0
        if cmd == "export":
            r = logic.export(con, cfg)
            print(f"Exported revision {r['revision']} to {r['dir']}")
            return 0
        if cmd == "backup":
            print("Backup written:", logic.backup(con, cfg, "manual"))
            return 0
        if cmd == "verify":
            r = logic.verify(con, cfg)
            print(f"Database: {r['database']}. Accepted files verified: {r['ok']} of {r['accepted']}.")
            for x in r["restored_from_mirror"]:
                print("  Restored from backup mirror:", x)
            for x in r["problems"]:
                print("  PROBLEM:", x)
            return 0 if not r["problems"] else 1
        if cmd == "status":
            for b in con.execute("SELECT * FROM books ORDER BY code"):
                units = logic.book_units(con, b["code"])
                fl = [f for f in logic.flags(con, b["code"]) if f["level"] == "warn"]
                fs = access.folder_state(con, b["code"])["state"]
                print(f"{b['code']:11} {b['title'][:36]:36} {fs:28} parts:{len(units):3} accepted:{sum(1 for u in units if u['accepted']):3} flags:{len(fl)}")
            return 0
        print(__doc__)
        return 2
    finally:
        con.close()                                          # (0.4.6) Windows can't remove an open database file
