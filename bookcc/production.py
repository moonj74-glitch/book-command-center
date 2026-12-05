"""Production results, kept separate (0.4.13, Pitch and Plan v2 §5.5), for one exact whole-book file (by fingerprint):

1. Source fidelity: fidelity.check, live (the text matches the accepted parts).
2. Format validation: EPUBCheck's result, with its version (EPUBs only; conformance with the EPUB standard, nothing more).
3. Reading inspection: Jason's own checklist (navigation, note links, pictures, reading order, the readers it's for).
4. Release approval: Jason's decision about that exact file.

No result opens another. The approval needs the other three to be in order when it is made, and lapses by itself when
the file or an accepted part it was checked against changes. Nothing here publishes, uploads or sends anything."""
from __future__ import annotations

import json
import os
import re
import subprocess

from . import fidelity, outputs
from .db import log, now
from .scan import long_path, sha256
from .security import registered_path

INSPECTION = [("navigation", "The contents and navigation work"),
              ("notes", "Note links go to the note and back"),
              ("images", "Pictures show, sharp and in place"),
              ("order", "The reading order is right"),
              ("readers", "It looks right in the readers it's meant for (Kindle, Apple Books, Kobo…)")]
ANSWERS = {"fine": "fine", "problem": "a problem", "na": "doesn't apply"}
_COUNTS = re.compile(r"Messages:\s*(\d+)\s*fatals?\s*/\s*(\d+)\s*errors?\s*/\s*(\d+)\s*warnings?(?:\s*/\s*(\d+)\s*infos?)?", re.I)


def _basis(con, code) -> str:
    """The accepted parts (and their order) a fidelity result was made against."""
    r = outputs.readiness(con, code)
    return json.dumps({"chapters": r["expected"], "parts": [[p["unit"], p["accepted"]["sha256"]] for p in r["parts"]]})


def _latest(con, f, kind):
    return con.execute("SELECT * FROM production_results WHERE file_id=? AND sha256=? AND kind=? AND withdrawn_at IS NULL "
                       "ORDER BY id DESC LIMIT 1", (f["id"], f["sha256"], kind)).fetchone()


def _path(con, cfg, f) -> str:
    """The file on disk, checked to be the exact version scanned (the one every result here names)."""
    if "::" in (f["path"] or ""):
        raise ValueError("That file is inside a zip. Unzip it into the book's folder and scan again.")
    path = long_path(str(registered_path(con, cfg, f)))
    if not os.path.exists(path):
        raise ValueError("The file is no longer at that location. Scan again.")
    if not f["sha256"] or sha256(path) != f["sha256"]:
        raise ValueError(f"{f['name']} has changed since the last scan, so it isn't the version shown here. Nothing was "
                         "recorded. Scan again, then check the new version.")
    return path


def release(con, f):
    """(the latest release approval of this exact file or None, why it no longer counts or None). Cheap: no text compared."""
    rel = con.execute("SELECT * FROM production_results WHERE file_id=? AND kind='release' AND withdrawn_at IS NULL "
                      "ORDER BY id DESC LIMIT 1", (f["id"],)).fetchone()      # any version of the file, so a lapse shows
    if not rel:
        return None, None
    used = json.loads(rel["detail"])
    if rel["sha256"] != f["sha256"]:
        return rel, "the file changed since it was approved (a new version needs its own results)"
    if rel["basis"] != _basis(con, f["book"]):
        return rel, "an accepted part or the chapter list changed since it was approved"
    if any(used.get(k) and con.execute("SELECT withdrawn_at FROM production_results WHERE id=?", (used[k],)).fetchone()[0]
           for k in ("format", "inspection")):
        return rel, "a result it relied on (EPUBCheck or the reading inspection) was withdrawn"
    return rel, None


def status(con, f) -> dict:
    rel, lapsed = release(con, f)
    return {"fidelity": fidelity.check(con, f), "format": _latest(con, f, "format"), "format_applies": f["kind"] == "epub",
            "inspection": _latest(con, f, "inspection"), "release": rel, "release_current": bool(rel) and not lapsed,
            "release_lapsed": lapsed}


def run_epubcheck(con, cfg, f, who="Jason") -> dict:
    """Runs EPUBCheck (Java and its .jar, named in config.json as "epubcheck_jar") on the exact scanned file."""
    if f["kind"] != "epub":
        raise ValueError("EPUBCheck checks EPUB files only.")
    jar = cfg.get("epubcheck_jar")
    if not jar or not os.path.isfile(jar):
        raise ValueError('EPUBCheck isn\'t set up. Install Java, download EPUBCheck from w3c.github.io/epubcheck, and put the path '
                         'of epubcheck.jar in config.json as "epubcheck_jar". Nothing was recorded.')
    path = _path(con, cfg, f)
    try:
        p = subprocess.run(["java", "-jar", jar, path], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=600)
    except FileNotFoundError:
        raise ValueError("Java isn't installed (or isn't on the PATH), so EPUBCheck can't run. Nothing was recorded.")
    except subprocess.TimeoutExpired:
        raise ValueError("EPUBCheck took more than 10 minutes and was stopped. Nothing was recorded.")
    out = (p.stdout or "") + "\n" + (p.stderr or "")
    m = _COUNTS.search(out)
    if not m:
        raise ValueError("EPUBCheck's report couldn't be read, so nothing was recorded. It said: " + out.strip()[-300:])
    fatals, errors, warnings, infos = (int(x or 0) for x in m.groups())
    version = (re.search(r"EPUB ?Check v?(\d[\w.\-]*)", out, re.I) or [None, "unknown"])[1]
    result = "pass" if fatals == errors == 0 else "fail"
    detail = {"version": version, "fatals": fatals, "errors": errors, "warnings": warnings, "infos": infos,
              "messages": [ln for ln in out.splitlines() if re.search(r"\b(FATAL|ERROR|WARNING)\b", ln)][:40]}
    _insert(con, f, "format", result, detail, None, None, who)
    log(con, who, "ran EPUBCheck", f"{f['book']} F{f['id']}", after=f"{result}: {fatals} fatal, {errors} errors, {warnings} warnings "
        f"(EPUBCheck {version}, sha256 {f['sha256'][:12]})")
    con.commit()
    return dict(detail, result=result)


def record_inspection(con, cfg, f, answers: dict, note=None, who="Jason"):
    """Jason's reading inspection of this exact file: every item answered."""
    _path(con, cfg, f)
    missing = [label for key, label in INSPECTION if answers.get(key) not in ANSWERS]
    if missing:
        raise ValueError("Answer every item of the reading inspection: " + "; ".join(missing) + ".")
    problems = [label for key, label in INSPECTION if answers[key] == "problem"]
    if problems and not (note or "").strip():
        raise ValueError("Say what the problem is in the note.")
    result = "problems" if problems else "fine"
    _insert(con, f, "inspection", result, {k: answers[k] for k, _ in INSPECTION}, None, note, who)
    log(con, who, "recorded reading inspection", f"{f['book']} F{f['id']}", after=f"{result} (sha256 {f['sha256'][:12]})", note=note)
    con.commit()


def approve(con, cfg, f, note=None, accept_minor=False, who="Jason"):
    """Jason's release approval of this exact file (dashboard only). It publishes nothing."""
    _path(con, cfg, f)
    st = status(con, f)
    fid, why = st["fidelity"], []
    if fid["state"] == "minor" and not accept_minor:
        why.append("source fidelity found punctuation differences: look at them, and tick the box to accept them")
    elif fid["state"] not in ("matches", "minor"):
        why.append(f"source fidelity: {fidelity.STATE_TEXT[fid['state']]} ({fid['why']})")
    if st["format_applies"] and not (st["format"] and st["format"]["result"] == "pass"):
        why.append("EPUBCheck hasn't passed for this exact file" if st["format"] else "EPUBCheck hasn't been run on this exact file")
    if not st["inspection"]:
        why.append("the reading inspection hasn't been recorded for this exact file")
    elif st["inspection"]["result"] != "fine":
        why.append("the reading inspection found problems")
    holds = [x for x in outputs.readiness(con, f["book"])["problems"] if x.startswith("Hold on")]
    why += holds
    if why:
        raise ValueError(f"{f['name']} can't be approved for release yet: " + "; ".join(why) + ". Nothing was recorded.")
    snap = {"state": fid["state"], "why": fid["why"], "check_version": fid["check_version"], "minor_accepted": fid["state"] == "minor",
            "format": st["format"]["id"] if st["format"] else None, "inspection": st["inspection"]["id"]}
    rid = _insert(con, f, "release", "approved", snap, _basis(con, f["book"]), note, who)
    log(con, who, "approved for release", f"{f['book']} F{f['id']}", after=f"PR{rid}: {f['name']} (sha256 {f['sha256'][:12]})", note=note)
    con.commit()
    return rid


def withdraw(con, rid, note, who="Jason"):
    r = con.execute("SELECT * FROM production_results WHERE id=? AND withdrawn_at IS NULL", (rid,)).fetchone()
    if not r:
        raise ValueError("No such result to withdraw.")
    if not (note or "").strip():
        raise ValueError("Say why it is withdrawn.")
    con.execute("UPDATE production_results SET withdrawn_at=?, withdrawn_note=? WHERE id=?", (now(), note.strip(), rid))
    log(con, who, f"withdrew {r['kind']} result", f"{r['code']} F{r['file_id']}", before=f"PR{rid}", note=note)
    con.commit()


def history(con, f):
    return con.execute("SELECT * FROM production_results WHERE file_id=? ORDER BY id DESC", (f["id"],)).fetchall()


def _insert(con, f, kind, result, detail, basis, note, who) -> int:
    return con.execute("INSERT INTO production_results(code,file_id,name,sha256,kind,result,detail,basis,note,at,by) "
                       "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                       (f["book"], f["id"], f["name"], f["sha256"], kind, result, json.dumps(detail), basis,
                        (note or "").strip() or None, now(), who)).lastrowid
