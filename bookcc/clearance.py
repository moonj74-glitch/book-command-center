"""Finishing and source clearance (findings format, schema version 3; version 2 files are still accepted).

Review rounds, the reviews received in each, and every actionable finding as an issue with a
stable ID, tracked until it is resolved. The goal is an honest answer to one question:
"Are physical-book lookups the only thing still open for this book?"

Rules built in:
- Identity: every round, review, finding and observation has a key. Re-importing never duplicates anything
  and never changes a recorded decision or its history. If a known key arrives with different content, an
  import conflict is recorded and the existing record is kept until Jason keeps it or applies a correction.
- Findings are grouped by underlying problem, not by passage; each observation names the exact review
  (review_key) it comes from.
- Traceability: a round records the exact manuscript (version and SHA-256); a review records its file
  and fingerprint; each issue keeps every reviewer's own observation and where it is in their review.
- Importing records evidence only. It never accepts a chapter, authorizes a repair or changes a stage.
- "Physical lookup requested" needs the book, the question and the digital routes already tried.
  An incomplete request is filed as an online check and visibly marked as downgraded.
- "resolved-verified" needs the repaired file/version, what was checked, and who checked it.
- When an accepted part changes, every issue tied to it, open or resolved, is marked for recheck.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re

from .db import log, now

SCHEMA_VERSION = 3
SUPPORTED_SCHEMAS = (2, 3)
MANUSCRIPT_LINK_TEXT = {
    "stated": "fingerprint stated in the findings file",
    "frozen": "frozen by the program when the round was opened",
    "confirmed": "confirmed by Jason",
    "matched-unverified": "matched by file name only: not yet confirmed as the exact file reviewed",
    None: "no fingerprint",
}
CATEGORIES = {
    "mechanical": "Mechanical defect (typo, formatting, broken note/link)",
    "editorial": "Editorial repair (wording, structure, argument)",
    "digital-source": "Source check that can be done online",
    "physical-source": "Physical lookup requested (digital routes tried)",
    "decision": "Needs Jason's decision",
}
STATUSES = ["open", "in progress", "waiting-on-Jason", "deferred", "resolved-verified", "rejected-with-reason"]
CLOSED = ("resolved-verified", "rejected-with-reason")
UNFINISHED_EVEN_IF_PHYSICAL = ("deferred", "waiting-on-Jason")
ROUND_KINDS = ["first content review", "technical / listening review", "final EPUB review", "source-clearance review", "other"]


def _norm(s):
    return re.sub(r"\s+", " ", (s or "").strip().lower())


def _h(*parts):
    return hashlib.sha1("|".join(_norm(str(p)) for p in parts).encode("utf-8")).hexdigest()


def fingerprint(code, unit, locator, finding):
    return _h(code, unit or "", (locator or "")[:120], (finding or "")[:400])


def _next_issue_id(con, code):
    row = con.execute("SELECT issue_id FROM issues WHERE code=? ORDER BY id DESC LIMIT 1", (code,)).fetchone()
    n = int(row["issue_id"].split("-")[-1]) + 1 if row else 1
    return f"{code}-{n:04d}"


def physical_missing(fields: dict) -> list[str]:
    return [label for key, label in (("src_title", "the book's exact title"), ("question", "the question to answer"),
                                     ("digital_routes", "the digital routes already tried"))
            if not (fields.get(key) or "").strip()]


def check_physical(fields: dict):
    missing = physical_missing(fields)
    if missing:
        raise ValueError("A physical lookup request needs " + ", ".join(missing) + ". Until then it stays an online check.")


# ---------------------------------------------------------------- import conflicts
def _conflict(con, code, kind, target, field, existing, incoming, target_id=None):
    if (existing or "") == (incoming or ""):
        return 0
    # The same difference is raised once: while it is open, and never again after Jason has decided it.
    dup = con.execute("SELECT 1 FROM import_conflicts WHERE code=? AND kind=? AND target=? AND field=? AND incoming IS ? AND target_id IS ?",
                      (code, kind, target, field, incoming, target_id)).fetchone()
    if dup:
        return 0
    con.execute("INSERT INTO import_conflicts(code,kind,target,field,existing,incoming,found_at,target_id) VALUES(?,?,?,?,?,?,?,?)",
                (code, kind, target, field, existing, incoming, now(), target_id))
    return 1


FINDING_FIELDS = ("finding", "unit", "locator", "passage", "category", "severity")
CORRECTABLE = {
    "finding": ("issues", "issue_id", {"finding", "unit", "locator", "passage", "severity"}),
    "observation": ("observations", "obs_key", {"observation", "review_key", "review_locator", "remedy", "reviewer"}),
    "review": ("reviews", "review_key", {"reviewer", "file_name", "file_sha", "coverage", "parts_covered"}),
    "round": ("rounds", "round_key", {"manuscript_sha", "manuscript_name", "manuscript_version"}),
}


def open_conflicts(con, code):
    return con.execute("SELECT * FROM import_conflicts WHERE code=? AND status='open' ORDER BY id", (code,)).fetchall()


def resolve_conflict(con, conflict_id, action, reason, who="Jason"):
    """action 'keep': the existing record stands. action 'correct': the incoming value replaces it
    (a transcription correction). Either way the conflict, both values and the reason stay on record."""
    c = con.execute("SELECT * FROM import_conflicts WHERE id=?", (conflict_id,)).fetchone()
    if not c or c["status"] != "open":
        raise ValueError("No open conflict with that number")
    if not (reason or "").strip():
        raise ValueError("Give a reason for keeping or correcting.")
    if action not in ("keep", "correct"):
        raise ValueError("Unknown action")
    table, keycol, fields = CORRECTABLE[c['kind']]
    if c['kind'] == 'review':
        owner = 'id IN (SELECT v.id FROM reviews v JOIN rounds r ON r.id=v.round_id WHERE r.code=?)'
    elif c['kind'] == 'observation':
        owner = 'id IN (SELECT o.id FROM observations o JOIN issues i ON i.issue_id=o.issue_id WHERE i.code=?)'
    else:
        owner = 'code=?'
    rows = con.execute(f'SELECT id FROM {table} WHERE {keycol}=? AND {owner}' + (' AND id=?' if c['target_id'] is not None else ''),
                       (c['target'], c['code']) + ((c['target_id'],) if c['target_id'] is not None else ())).fetchall()
    if len(rows) != 1:
        raise ValueError('This conflict does not identify exactly one record in this book.')
    target_id = rows[0][0]
    if action == "correct" and c["kind"] == "finding" and c["field"] == "category":
        update_issue(con, c["target"], {"category": c["incoming"]}, who=who)    # category rules still apply
    elif action == "correct":
        table, keycol, fields = CORRECTABLE[c["kind"]]
        if c["field"] not in fields:
            raise ValueError("That field can't be corrected here")
        con.execute(f"UPDATE {table} SET {c['field']}=? WHERE id=?", (c["incoming"], target_id))
    if action == "correct" and c["kind"] == "finding":                          # later imports compare with the correction
        row = con.execute("SELECT * FROM issues WHERE issue_id=?", (c["target"],)).fetchone()
        snap = json.loads(row["imported_fields"]) if row["imported_fields"] else {f: row[f] for f in FINDING_FIELDS}
        snap[c["field"]] = c["incoming"]
        con.execute("UPDATE issues SET imported_fields=? WHERE issue_id=?", (json.dumps(snap), c["target"]))
        if row["status"] in CLOSED and c["field"] in ("finding", "unit", "locator", "passage"):
            con.execute("UPDATE issues SET needs_recheck=1, recheck_reason=? WHERE id=?",
                        (f"Corrected {c['field']}: check the earlier decision again.", target_id))
    if action == "correct" and c["kind"] == "round" and c["field"] == "manuscript_sha":
        con.execute("UPDATE rounds SET manuscript_link='stated', manuscript_sha_source=? WHERE id=?",
                    ("corrected from a findings file", target_id))
    con.execute("UPDATE import_conflicts SET status=?, decided_at=?, reason=? WHERE id=?",
                ("corrected" if action == "correct" else "kept", now(), reason, conflict_id))
    log(con, who, "import conflict " + ("corrected" if action == "correct" else "kept existing"),
        f"{c['kind']} {c['target']} · {c['field']}", before=c["existing"], after=c["incoming"] if action == "correct" else c["existing"],
        note=reason)
    con.commit()


def confirm_manuscript(con, round_id, note, who="Jason"):
    """Jason confirms the round's recorded manuscript is the exact file the reviewers received."""
    if not (note or "").strip():
        raise ValueError("Say how you know this is the file the reviewers received.")
    r = con.execute("SELECT * FROM rounds WHERE id=?", (round_id,)).fetchone()
    if not r["manuscript_sha"]:
        raise ValueError("This round has no fingerprint to confirm.")
    con.execute("UPDATE rounds SET manuscript_link='confirmed' WHERE id=?", (round_id,))
    log(con, who, "confirmed reviewed manuscript", f"round {round_id}", after=r["manuscript_sha"][:12], note=note)
    con.commit()


# ---------------------------------------------------------------- rounds and reviews
def _manuscript_sha(con, code, ms: dict):
    """Use the stated fingerprint; otherwise look the file up in the scan; otherwise the accepted manuscript."""
    if ms.get("sha256"):
        return ms["sha256"], "stated in the findings file"
    if ms.get("_frozen"):
        return ms["_frozen"], "frozen by the program when the round was opened"
    name = ms.get("file")
    if name:
        rows = con.execute("SELECT DISTINCT sha256 FROM files WHERE name=? AND present=1 AND fp_method LIKE 'sha256%'",
                           (name,)).fetchall()
        if len(rows) == 1:
            return rows[0][0], "matched by file name in the folder scan"
        acc = con.execute("SELECT sha256, src_name FROM accepted WHERE code=? AND unit='M' AND superseded_at IS NULL",
                          (code,)).fetchone()
        if acc and acc["src_name"] == name:
            return acc["sha256"], "the accepted manuscript of the same name"
    return None, None


def create_round(con, code, kind, purpose, reviewers, manuscript=None, prompt=None, note=None, key=None,
                 parts=None, who="Jason", commit=True):
    """manuscript: {'file','version','sha256'} or None to freeze the currently accepted manuscript."""
    from .logic import expected_parts
    if manuscript is None:
        acc = con.execute("SELECT * FROM accepted WHERE code=? AND unit='M' AND superseded_at IS NULL", (code,)).fetchone()
        manuscript = {"file": acc["src_name"], "_frozen": acc["sha256"]} if acc else {}
    sha, sha_src = _manuscript_sha(con, code, manuscript)
    link = None
    if sha:
        link = ("stated" if sha_src.startswith("stated") else "frozen" if sha_src.startswith("frozen")
                else "matched-unverified")
    parts = parts or expected_parts(con, code)
    if key is None:
        base_key = _h(code, kind, purpose, sha or manuscript.get("file") or now())
        key, sequence = base_key, 1
        while con.execute('SELECT 1 FROM rounds WHERE code=? AND round_key=?', (code, key)).fetchone():
            sequence += 1
            key = f'{base_key}:round:{sequence}'
    cur = con.execute("INSERT INTO rounds(code,kind,purpose,manuscript_name,manuscript_version,manuscript_sha,"
                      "manuscript_sha_source,manuscript_link,reviewers,prompt,created,note,round_key,parts)"
                      " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                      (code, kind, purpose, manuscript.get("file"), manuscript.get("version"), sha, sha_src, link,
                       json.dumps(reviewers), prompt, now(), note, key, json.dumps(parts)))
    log(con, who, "opened review round", code, after=f"{kind}: {', '.join(reviewers)}",
        note=None if sha else "No manuscript fingerprint recorded for this round")
    if commit:
        con.commit()
    return cur.lastrowid


def record_review(con, round_id, reviewer, file_name=None, file_sha=None, scope=None, coverage=None, note=None,
                  parts_covered=None, key=None, who="Jason", commit=True):
    key = key or file_sha or _h(round_id, reviewer, file_name or now())
    owner = con.execute('SELECT code FROM rounds WHERE id=?', (round_id,)).fetchone()
    if not owner:
        raise ValueError('No such review round.')
    old = con.execute("SELECT * FROM reviews WHERE round_id=? AND review_key=?", (round_id, key)).fetchone()
    if old:
        code = con.execute("SELECT code FROM rounds WHERE id=?", (old["round_id"],)).fetchone()[0]
        for field, val in (("reviewer", reviewer), ("file_name", file_name), ("file_sha", file_sha), ("coverage", coverage)):
            if val is not None:
                _conflict(con, code, "review", key, field, old[field], val, old['id'])
        if parts_covered is not None and set(parts_covered) != set(json.loads(old["parts_covered"] or "[]")):
            _conflict(con, code, "review", key, "parts_covered", old["parts_covered"], json.dumps(sorted(set(parts_covered))), old["id"])
        if commit:
            con.commit()
        return key
    con.execute("INSERT INTO reviews(round_id,reviewer,file_name,file_sha,scope,coverage,received,note,parts_covered,review_key)"
                " VALUES(?,?,?,?,?,?,?,?,?,?)",
                (round_id, reviewer, file_name, file_sha, scope, coverage, now(), note,
                 json.dumps(parts_covered or []), key))
    log(con, who, "recorded review", f"round {round_id}", after=f"{reviewer} ({coverage or 'coverage not stated'})")
    if commit:
        con.commit()
    return key


def round_status(con, rnd):
    expected = json.loads(rnd["reviewers"] or "[]")
    parts = set(json.loads(rnd["parts"] or "[]"))
    reviews = con.execute("SELECT * FROM reviews WHERE round_id=? ORDER BY id", (rnd["id"],)).fetchall()
    by_reviewer = {}
    for r in reviews:
        by_reviewer.setdefault(r["reviewer"], []).append(r)
    complete, partial = [], {}
    for name, rs in by_reviewer.items():
        if any((r["coverage"] or "").lower() == "complete" for r in rs):
            complete.append(name)
            continue
        covered = set()
        for r in rs:
            covered |= set(json.loads(r["parts_covered"] or "[]"))
        if parts and parts <= covered:
            complete.append(name)              # several partial reviews add up to complete coverage
        else:
            partial[name] = sorted(parts - covered) if parts else None
    missing = [r for r in expected if r not in by_reviewer]
    return {"expected": expected, "reviews": by_reviewer, "complete": complete, "partial": partial, "missing": missing,
            "parts": sorted(parts)}


def close_round(con, round_id, who="Jason"):
    """Closing intake. It approves nothing."""
    con.execute("UPDATE rounds SET closed=? WHERE id=?", (now(), round_id))
    log(con, who, "closed review intake", f"round {round_id}", note="Closing intake is not approval of any change.")
    con.commit()


# ---------------------------------------------------------------- issues
def _add_observations(con, code, issue_id, observations, round_id=None):
    """Returns (added, unlinked). Each observation should name the review it came from (review_key)."""
    added, unlinked = 0, 0
    known_reviews = {r["review_key"]: r for r in con.execute("SELECT * FROM reviews WHERE round_id=?", (round_id,))} if round_id else {}
    for o in observations or []:
        k = o.get("key") or _h(issue_id, o.get("reviewer"), o.get("observation") or "", o.get("review_locator") or "")
        rk = o.get("review_key") or None
        if not rk or rk not in known_reviews:
            unlinked += 1                      # shown as a review gap until the review it names is recorded
        old = con.execute("SELECT * FROM observations WHERE issue_id=? AND obs_key=?", (issue_id, k)).fetchone()
        if old:
            for field in ("observation", "review_key", "review_locator", "reviewer"):
                if o.get(field) is not None:
                    _conflict(con, code, "observation", k, field, old[field], o.get(field), old['id'])
            continue
        con.execute("INSERT INTO observations(issue_id,reviewer,observation,review_locator,remedy,review_file,obs_key,added,review_key)"
                    " VALUES(?,?,?,?,?,?,?,?,?)",
                    (issue_id, o.get("reviewer") or (known_reviews.get(rk)["reviewer"] if rk in known_reviews else None),
                     o.get("observation"), o.get("review_locator"), o.get("remedy"),
                     known_reviews[rk]["file_name"] if rk in known_reviews else o.get("review_file"), k, now(), rk))
        added += 1
    return added, unlinked


def add_issue(con, code, data: dict, round_id=None, who="Jason") -> tuple[str, str]:
    """Returns (issue_id, outcome): 'created', 'already', 'already+observations', 'conflict' or
    'conflict+observations'. A finding whose key or fingerprint is already recorded is never overwritten;
    any field that differs is recorded as an import conflict for Jason to decide."""
    fp = fingerprint(code, data.get("unit"), data.get("locator"), data.get("finding"))
    key = data.get("key") or fp
    obs = data.get("observations") or [{"reviewer": r, "observation": data.get("finding")} for r in data.get("reviewers") or []]
    old = con.execute("SELECT * FROM issues WHERE code=? AND (import_key=? OR fingerprint=?)", (code, key, fp)).fetchone()
    if old:
        # Compare with the finding as it was first imported, not with Jason's later edits (a reclassification
        # or a visible downgrade is a decision, not a disagreement between imports).
        orig = json.loads(old["imported_fields"]) if old["imported_fields"] else dict(old)
        n = 0
        for field in FINDING_FIELDS:
            if data.get(field) is not None:
                n += _conflict(con, code, "finding", old["issue_id"], field, orig.get(field), data.get(field))
        added, _ = _add_observations(con, code, old["issue_id"], obs, round_id or old["round_id"])
        if n:
            return old["issue_id"], "conflict+observations" if added else "conflict"
        return old["issue_id"], "already+observations" if added else "already"
    cat = data.get("category") or "editorial"
    if cat not in CATEGORIES:
        raise ValueError(f"Unknown category '{cat}'")
    src = data.get("source") or {}
    routes = data.get("digital_routes")
    fields = dict(src_title=src.get("title"), question=data.get("question"),
                  digital_routes="; ".join(routes) if isinstance(routes, list) else routes)
    downgraded, reason = 0, None
    if cat == "physical-source":
        missing = physical_missing(fields)
        if missing:
            cat, downgraded = "digital-source", 1
            reason = "Filed as a physical lookup but missing " + ", ".join(missing) + "; kept as an online check."
    acc = con.execute("SELECT sha256 FROM accepted WHERE code=? AND unit=? AND superseded_at IS NULL",
                      (code, data.get("unit") or "M")).fetchone()
    iid = _next_issue_id(con, code)
    imported = json.dumps(dict({f: data.get(f) for f in FINDING_FIELDS}, category=data.get("category") or "editorial"))
    reviewers = sorted({o.get("reviewer") for o in obs if o.get("reviewer")})
    con.execute("INSERT INTO issues(issue_id,code,round_id,reviewers,unit,locator,passage,finding,severity,category,status,"
                "fingerprint,import_key,src_title,src_author,src_edition,src_locator,question,digital_routes,accepted_sha,"
                "downgraded,downgrade_reason,created,updated,imported_fields) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (iid, code, round_id, json.dumps(reviewers), data.get("unit"), data.get("locator"), data.get("passage"),
                 data.get("finding"), (data.get("severity") or "medium").lower(), cat, "open", fp, key,
                 fields["src_title"], src.get("author"), src.get("edition"), src.get("locator"), fields["question"],
                 fields["digital_routes"], acc["sha256"] if acc else None, downgraded, reason, now(), now(), imported))
    _add_observations(con, code, iid, obs, round_id)
    return iid, "created"


def observations(con, issue_id):
    return con.execute("SELECT * FROM observations WHERE issue_id=? ORDER BY id", (issue_id,)).fetchall()


def update_issue(con, issue_id, changes: dict, who="Jason"):
    row = con.execute("SELECT * FROM issues WHERE issue_id=?", (issue_id,)).fetchone()
    if not row:
        raise ValueError("No such issue")
    merged = dict(row)
    merged.update({k: v for k, v in changes.items() if v is not None and k != "rechecked"})
    if merged.get("category") not in CATEGORIES:
        raise ValueError("Unknown category")
    if merged.get("status") not in STATUSES:
        raise ValueError("Unknown status")
    if merged["category"] == "physical-source":
        check_physical(merged)
    if merged["status"] == "resolved-verified":
        need = [lab for k, lab in (("verified_file", "the repaired file or version"), ("what_checked", "what was checked"),
                                   ("checked_by", "who checked it")) if not (merged.get(k) or "").strip()]
        if need:
            raise ValueError("Verified needs " + ", ".join(need) + ".")
        if row["status"] != "resolved-verified" or changes.get("what_checked"):
            merged["checked_at"] = now()
    if merged["status"] in CLOSED and not (merged.get("disposition") or "").strip():
        raise ValueError("Say how it was resolved, or why the finding was rejected.")
    recheck = row["needs_recheck"]
    if row["needs_recheck"] and changes.get("rechecked"):
        if not (changes.get("what_checked") or "").strip():
            raise ValueError("To clear a recheck, say what was checked against the new text.")
        recheck = 0
    keys = ["category", "status", "disposition", "src_title", "src_author", "src_edition", "src_locator", "question",
            "digital_routes", "evidence", "severity", "verified_file", "what_checked", "checked_by", "checked_at"]
    con.execute(f"UPDATE issues SET {', '.join(k + '=?' for k in keys)}, needs_recheck=?, "
                f"recheck_reason=CASE WHEN ?=0 THEN NULL ELSE recheck_reason END, updated=? WHERE issue_id=?",
                [merged.get(k) for k in keys] + [recheck, recheck, now(), issue_id])
    log(con, who, "updated issue", issue_id, before=f"{row['category']} / {row['status']}",
        after=f"{merged['category']} / {merged['status']}", note=merged.get("disposition"))
    con.commit()


def mark_recheck(con, code, unit, reason):
    """An accepted part changed: every issue tied to it, open or resolved, must be looked at again."""
    from .logic import part_code
    # Include earlier imports without rewriting their original spelling or keys.
    units = con.execute("SELECT DISTINCT unit FROM issues WHERE code=?", (code,)).fetchall()
    con.executemany("UPDATE issues SET needs_recheck=1, recheck_reason=?, updated=? WHERE code=? AND unit IS ?",
                    [(reason, now(), code, u) for u, in units if unit == "M" or part_code(u) in ("", "M", unit)])


# ---------------------------------------------------------------- import
def _csv_payload(text):
    """One row per observation. Rows that share a finding_key are one finding; its fields are taken from
    the first row, and later rows that disagree are reported as conflicts by the importer."""
    rows = list(csv.DictReader(io.StringIO(text)))
    need = {"finding_key", "observation_key", "review_key", "finding"}
    if rows and not need <= set(rows[0]):
        raise ValueError("CSV needs the columns " + ", ".join(sorted(need)) + " (one row per reviewer observation).")
    findings, order = {}, []
    for r in rows:
        fk = (r.get("finding_key") or "").strip()
        if not fk:
            continue
        if fk not in findings:
            order.append(fk)
            findings[fk] = dict(
                key=fk, unit=r.get("unit"), locator=r.get("locator"), passage=r.get("passage"), finding=r.get("finding"),
                severity=r.get("severity"), category=r.get("category"), observations=[],
                source={"title": r.get("source_title"), "author": r.get("source_author"),
                        "edition": r.get("source_edition"), "locator": r.get("source_locator")},
                question=r.get("question"),
                digital_routes=[x.strip() for x in (r.get("digital_routes") or "").split(";") if x.strip()],
                _rows=[])
        findings[fk]["_rows"].append(r)
        findings[fk]["observations"].append({
            "key": r.get("observation_key"), "review_key": r.get("review_key"), "reviewer": r.get("reviewer"),
            "observation": r.get("observation"), "review_locator": r.get("review_locator"), "remedy": r.get("remedy")})
    return {"issues": [findings[k] for k in order]}


def _check_types(where, obj, texts, lists):
    """Fields that must be text (or absent), and fields that must be lists of text (or absent)."""
    for f in texts:
        if obj.get(f) is not None and not isinstance(obj[f], str):
            raise ValueError(f"{where}: '{f}' must be text (in quotes), not {type(obj[f]).__name__}. Nothing was imported.")
    for f in lists:
        v = obj.get(f)
        if v is not None and not (isinstance(v, list) and all(isinstance(x, (dict if f == "observations" else str)) for x in v)):
            kind = "objects" if f == "observations" else "text items"
            raise ValueError(f"{where}: '{f}' must be a list of {kind}. Nothing was imported.")


def _check_payload(payload):
    """The whole file is checked before anything is recorded, so a file that is refused leaves nothing behind
    (not its round, not its reviews, not its first findings)."""
    for name in ("issues", "reviews"):
        if payload.get(name) is not None and not isinstance(payload[name], list):
            raise ValueError(f"'{name}' must be a list. Nothing was imported.")
    if payload.get("round") is not None and not isinstance(payload["round"], dict):
        raise ValueError("'round' must be an object. Nothing was imported.")
    if any(not isinstance(rv, dict) for rv in payload.get("reviews") or []):
        raise ValueError("Each review must be an object. Nothing was imported.")
    rnd = payload.get("round") or {}
    _check_types("'round'", rnd, ("key", "kind", "purpose", "prompt", "manuscript_file"),
                 ("expected_reviewers", "reviewers", "parts"))
    if rnd.get("manuscript") is not None:
        if not isinstance(rnd["manuscript"], dict):
            raise ValueError("'round' → 'manuscript' must be an object. Nothing was imported.")
        _check_types("'round' → 'manuscript'", rnd["manuscript"], ("file", "sha256"), ())
        if rnd["manuscript"].get("version") is not None and (isinstance(rnd["manuscript"]["version"], bool) or not
                                                            isinstance(rnd["manuscript"]["version"], (str, int, float))):
            raise ValueError("'round' → 'manuscript' → 'version' must be text. Nothing was imported.")
    for n, rv in enumerate(payload.get("reviews") or [], 1):
        _check_types(f"review {n}", rv, ("key", "reviewer", "file", "sha256", "scope", "coverage", "note"), ("parts_covered",))
    bad = []
    for n, item in enumerate(payload.get("issues") or [], 1):
        if not isinstance(item, dict):
            raise ValueError(f"Finding {n} is not an object. Nothing was imported.")
        _check_types(f"finding {n}", item, FINDING_FIELDS + ("key", "question"), ("reviewers", "observations"))
        if item.get("source") is not None:
            if not isinstance(item["source"], dict):
                raise ValueError(f"finding {n} → 'source' must be an object. Nothing was imported.")
            _check_types(f"finding {n} → 'source'", item["source"], ("title", "author", "edition", "locator"), ())
        routes = item.get("digital_routes")
        if routes is not None and not isinstance(routes, str):
            _check_types(f"finding {n}", item, (), ("digital_routes",))
        for m, o in enumerate(item.get("observations") or [], 1):
            if not isinstance(o, dict):
                raise ValueError(f"finding {n} → observation {m} is not an object. Nothing was imported.")
            _check_types(f"finding {n} → observation {m}", o,
                         ("key", "review_key", "reviewer", "observation", "review_locator", "remedy", "review_file"), ())
        if not (item.get("finding") or "").strip():
            continue
        cat = item.get("category") or "editorial"
        if cat not in CATEGORIES:
            bad.append(f"finding {n} ({item.get('key') or (item.get('finding') or '')[:40]}): '{cat}'")
    if bad:
        raise ValueError("Unknown category in " + "; ".join(bad[:5]) + (f" and {len(bad) - 5} more" if len(bad) > 5 else "")
                         + f". Use one of: {', '.join(CATEGORIES)}. Nothing was imported.")


def import_findings(con, code, payload, round_id=None, who="Claude (import)") -> dict:
    """Import a findings file. JSON (schema 3, or 2) carries its own round and reviews; CSV must be imported
    into a round chosen at import time. Records evidence only: nothing is accepted, repaired or approved."""
    is_csv = False
    if isinstance(payload, (bytes, str)):
        text = (payload.decode("utf-8-sig") if isinstance(payload, bytes) else payload).strip()
        if text.startswith("{"):
            payload = json.loads(text)
        else:
            is_csv = True
            payload = _csv_payload(text)
    if not isinstance(payload, dict):
        raise ValueError("That is not a findings file (expected a JSON object or a CSV). Nothing was imported.")
    if payload.get("book") and payload["book"] != code:
        raise ValueError(f"This file is for {payload['book']}, not {code}.")
    _check_payload(payload)
    if not is_csv and payload.get("schema_version") not in SUPPORTED_SCHEMAS:
        raise ValueError(f"Findings files must say \"schema_version\": {SCHEMA_VERSION}.")
    if is_csv:
        if not round_id:
            raise ValueError("A CSV has no round information. Choose the review round it belongs to before importing.")
        if not con.execute("SELECT 1 FROM rounds WHERE id=? AND code=?", (round_id, code)).fetchone():
            raise ValueError("That round does not belong to this book.")
    try:
        out = _import(con, code, payload, round_id, who)
    except BaseException:
        con.rollback()                      # all or nothing: a refused file leaves no round, review or finding behind
        raise
    con.commit()
    return out


def _import(con, code, payload, round_id, who):
    conflicts_before = con.execute("SELECT COUNT(*) FROM import_conflicts WHERE code=? AND status='open'", (code,)).fetchone()[0]
    rnd = payload.get("round")
    if rnd and not round_id:
        ms = rnd.get("manuscript") or ({"file": rnd.get("manuscript_file")} if rnd.get("manuscript_file") else {})
        key = rnd.get("key")
        existing = None
        if key:
            existing = con.execute("SELECT * FROM rounds WHERE code=? AND round_key=?", (code, key)).fetchone()
            if existing and ms.get("sha256"):
                if existing["manuscript_sha"] == ms["sha256"] and existing["manuscript_link"] == "matched-unverified":
                    con.execute("UPDATE rounds SET manuscript_link='stated', manuscript_sha_source=? WHERE id=?",
                                ("stated in a later findings file", existing["id"]))
                else:
                    _conflict(con, code, "round", key, "manuscript_sha", existing["manuscript_sha"], ms["sha256"], existing['id'])
        else:
            sha, _ = _manuscript_sha(con, code, ms)
            key = _h(code, rnd.get("kind"), rnd.get("purpose"), sha or ms.get("file"))
            existing = con.execute("SELECT id FROM rounds WHERE code=? AND round_key=?", (code, key)).fetchone()
        round_id = existing["id"] if existing else create_round(
            con, code, rnd.get("kind") or "other", rnd.get("purpose"),
            rnd.get("expected_reviewers") or rnd.get("reviewers") or [], manuscript=ms, prompt=rnd.get("prompt"),
            key=key, parts=rnd.get("parts"), who=who, commit=False)
    if round_id and not con.execute('SELECT 1 FROM rounds WHERE id=? AND code=?', (round_id, code)).fetchone():
        raise ValueError('That review round does not belong to this book.')
    if not round_id and payload.get("issues"):
        raise ValueError("Findings must belong to a review round: include a 'round' section or choose a round.")
    for rv in payload.get("reviews") or []:
        record_review(con, round_id, rv.get("reviewer"), rv.get("file"), rv.get("sha256"), rv.get("scope"),
                      rv.get("coverage"), rv.get("note"), rv.get("parts_covered"), key=rv.get("key"), who=who,
                      commit=False)
    out = {"round_id": round_id, "created": [], "already": [], "observations_added": [], "downgraded": [],
           "conflicted": [], "conflicts": 0, "unlinked": 0}
    for item in payload.get("issues") or []:
        if not (item.get("finding") or "").strip():
            continue
        iid, outcome = add_issue(con, code, item, round_id, who=who)
        if outcome.startswith("conflict"):
            out["conflicted"].append(iid)
            if outcome.endswith("observations"):
                out["observations_added"].append(iid)
        elif outcome == "created":
            out["created"].append(iid)
            if con.execute("SELECT downgraded FROM issues WHERE issue_id=?", (iid,)).fetchone()[0]:
                out["downgraded"].append(iid)
        elif outcome == "already+observations":
            out["observations_added"].append(iid)
        else:
            out["already"].append(iid)
        for r in item.get("_rows", [])[1:]:          # CSV rows of one finding must agree on the finding's fields
            for field in ("finding", "unit", "locator", "category"):
                if (r.get(field) or None) and r.get(field) != item.get(field):
                    _conflict(con, code, "finding", iid, field, item.get(field), r.get(field))
    out["unlinked"] = _unlinked(con, code)
    out["conflicts"] = con.execute("SELECT COUNT(*) FROM import_conflicts WHERE code=? AND status='open'",
                                   (code,)).fetchone()[0] - conflicts_before
    log(con, who, "imported findings", code,
        after=f"{len(out['created'])} new, {len(out['already']) + len(out['observations_added']) + len(out['conflicted'])} already recorded, "
              f"{len(out['downgraded'])} downgraded, {out['conflicts']} conflict(s), {out['unlinked']} observation(s) without a review link",
        note="Import records review evidence only. It accepts nothing, authorizes no repair and changes no stage.")
    return out


# ---------------------------------------------------------------- the honest summary
def _unlinked(con, code):
    return con.execute("SELECT COUNT(*) FROM observations o JOIN issues i ON i.issue_id=o.issue_id "
                       "WHERE i.code=? AND (o.review_key IS NULL OR o.review_key='' OR NOT EXISTS "
                       "(SELECT 1 FROM reviews r WHERE r.review_key=o.review_key AND r.round_id IN (SELECT id FROM rounds WHERE code=i.code)))", (code,)).fetchone()[0]


def summary(con, code) -> dict:
    issues = con.execute("SELECT * FROM issues WHERE code=?", (code,)).fetchall()
    open_ = [i for i in issues if i["status"] not in CLOSED]
    by_cat = {c: [i for i in open_ if i["category"] == c] for c in CATEGORIES}
    rounds = con.execute("SELECT * FROM rounds WHERE code=? ORDER BY id", (code,)).fetchall()
    review_gaps, work = [], []
    if not rounds:
        review_gaps.append("No review round is recorded for this book yet.")
    for r in rounds:
        st = round_status(con, r)
        label = f"Round {r['id']} ({r['kind']})"
        if st["missing"]:
            review_gaps.append(f"{label}: no review received yet from {', '.join(st['missing'])}")
        elif not st["reviews"]:
            # a round no review was ever recorded in reviewed nothing, whoever was (or wasn't) expected
            review_gaps.append(f"{label}: no reviews recorded in round {r['id']}")
        for name, gaps in st["partial"].items():
            review_gaps.append(f"{label}: {name}'s coverage is partial" + (f" (not covered: {', '.join(gaps)})" if gaps else
                               " and the round has no part list to measure it against"))
        link = r["manuscript_link"] if r["manuscript_sha"] else None
        if link not in ("stated", "frozen", "confirmed"):
            review_gaps.append(f"{label}: reviewed manuscript is {MANUSCRIPT_LINK_TEXT[link]}")
    unlinked = _unlinked(con, code)
    if unlinked:
        review_gaps.append(f"{unlinked} reviewer observation(s) aren't linked to a recorded review "
                           "(no review_key, or one that names a review not on record)")
    conflicts = open_conflicts(con, code)
    if conflicts:
        work.append(f"{len(conflicts)} import conflict(s) waiting for a decision")
    for c in ("mechanical", "editorial", "digital-source", "decision"):
        if by_cat[c]:
            work.append(f"{len(by_cat[c])} open {CATEGORIES[c].lower()} issue(s)")
    stuck = [i for i in by_cat["physical-source"] if i["status"] in UNFINISHED_EVEN_IF_PHYSICAL]
    if stuck:
        work.append(f"{len(stuck)} physical lookup(s) are deferred or waiting on Jason")
    recheck = [i for i in issues if i["needs_recheck"]]
    if recheck:
        n_closed = sum(1 for i in recheck if i["status"] in CLOSED)
        work.append(f"{len(recheck)} issue(s) need rechecking because an accepted part changed"
                    + (f" ({n_closed} of them were already resolved)" if n_closed else ""))
    downgraded = [i for i in open_ if i["downgraded"]]
    physical_ready = [i for i in by_cat["physical-source"] if i["status"] not in UNFINISHED_EVEN_IF_PHYSICAL]
    if work or (review_gaps and open_):
        state = "more-remains"
    elif review_gaps:
        state = "review-incomplete"
    elif physical_ready:
        state = "only-physical"
    else:
        state = "nothing-open"
    return {"total": len(issues), "open": len(open_), "by_category": {c: len(v) for c, v in by_cat.items()},
            "physical": by_cat["physical-source"], "blockers": review_gaps + work, "review_gaps": review_gaps,
            "state": state, "only_physical_left": state == "only-physical", "downgraded": downgraded, "rounds": rounds,
            "conflicts": conflicts}


STATE_TEXT = {
    "only-physical": "Reviews complete: physical-book lookups are the only open items.",
    "nothing-open": "Reviews complete and no open issues are recorded.",
    "review-incomplete": "Review incomplete: no open issues recorded yet.",
    "more-remains": "Not yet: more than physical lookups remain.",
}


def physical_list(con, code=None) -> list:
    q = "SELECT * FROM issues WHERE category='physical-source' AND status NOT IN ('resolved-verified','rejected-with-reason')"
    args = ()
    if code:
        q += " AND code=?"
        args = (code,)
    return con.execute(q + " ORDER BY code, src_title, issue_id", args).fetchall()


def physical_list_markdown(con, code=None) -> str:
    rows = physical_list(con, code)
    L = ["# Physical lookups requested", "",
         f"_{len(rows)} open request(s), generated {now()}. Each lists the digital routes already tried. A request means "
         "the online routes tried so far did not settle the question; it does not prove a physical copy is the only way._", ""]
    current = None
    for r in rows:
        key = (r["src_title"], r["src_edition"])
        if key != current:
            current = key
            L += [f"## {r['src_title']}" + (f" — {r['src_author']}" if r["src_author"] else ""),
                  f"Edition: {r['src_edition'] or 'not stated'}", ""]
        L += [f"- **{r['issue_id']}** ({r['code']} {r['unit'] or ''}) · look at: {r['src_locator'] or 'locator not known'}"
              + (f" · status: {r['status']}" if r["status"] != "open" else ""),
              f"  - Question: {r['question']}",
              f"  - Manuscript passage: {(r['passage'] or '')[:300]}",
              f"  - Already tried online: {r['digital_routes']}", ""]
    return "\n".join(L)
