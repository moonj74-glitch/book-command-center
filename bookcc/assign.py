"""Assignments and work receipts (0.4).

An assignment is Jason's record of work given to one AI: the exact prompt, the book, the task and its scope, the exact
inputs (each with its fingerprint), and the rule versions that apply. Only Jason makes assignments (dashboard or
command line).

A work receipt is the AI's report of what it did: its output (named and fingerprinted), what it read (coverage), and
what it claims. A receipt has three separate states that never stand in for one another:
  received   the AI submitted it
  validated  BCC's deterministic receipt checks passed (recorded inputs, coverage, identity and rules)
  accepted   Jason accepted the result, in the dashboard. Nothing else can set this.
A receipt changes nothing else: it can't accept a manuscript, set or clear a hold, or approve anything.

Coverage. A page from /api/read carries chunk_sha256, a fingerprint of its place and its text; citing every page
verifies coverage of BCC's extracted text. It cannot prove that an AI read or understood it, or reviewed what text
extraction leaves out. Citing a fingerprint of the whole file ("sha256" with "whole": true) or of its whole text
("text_sha256") is a declared read: it is the route for AIs that read packets, and it is accepted as complete but
marked "declared", because a fingerprint can be copied without reading. Excerpts without page fingerprints count for
nothing. A full review needs every assigned source covered.
"""
from __future__ import annotations

import hashlib
import json
import re
import secrets

from . import __version__, access, reading
from .db import log, now, revision

RULES_VERSION = "bcc-rules-2"
RULES = [
    "Read-only: the AI interface cannot change files, accept versions, set or clear holds, or publish.",
    "Acceptance, stages, holds, next actions and assignments are Jason's decisions, made in the dashboard or on the command line.",
    "A listing is not access: check each source's 'access' before relying on it.",
    "Do no work on a book without a next authorized action or an assignment; if there is none, ask Jason.",
    "A work receipt reports work; BCC validates it and only Jason accepts it. A receipt cannot approve itself.",
    "A full review covers every assigned source completely. A page, an excerpt or a summary is not a complete read.",
]
SHA_RX = re.compile(r"[0-9a-f]{64}")
READS_THE_BOOK = ("review", "finishing")          # whole-book tasks that work from the book's existing text


def _sha(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def _ai(name: str) -> str:
    return re.sub(r"\s+", " ", (name or "").strip())


# ---------------------------------------------------------------- inputs
def task_inputs(con, code, task, scope=None) -> list:
    """The exact sources a task works from. A whole-book task needs the manuscript (or, without one, every chapter);
    a scoped task needs its parts. Chapters whose whole text is inside the manuscript say where, so the manuscript
    stretch can be read instead of the separate file. Supporting files (reviews, research...) come along, not required."""
    tm = access.task_materials(con, code, task)
    eq = reading.equivalence(con, tm["items"])
    has_ms = any(i["need"] == "manuscript" and reading.source_ref(i) for i in tm["items"])
    scope = scope or None
    out = []
    for it in tm["items"]:
        ref = reading.source_ref(it)
        need, unit = it["need"], it.get("unit")
        if scope:
            if need == "chapter" and unit not in scope:
                continue
            if need == "manuscript" and "M" not in scope:
                required = False
            else:
                required = need in ("manuscript", "chapter")
        else:
            required = (need == "manuscript" and has_ms) or (need == "chapter" and not has_ms)
        e = {"ref": ref, "need": need, "unit": unit if need != "manuscript" else "M", "name": it.get("name"),
             "version": it.get("version"), "sha256": it.get("sha256"), "access": it["access"],
             "accepted": bool(it.get("accepted")), "required": bool(required)}
        if ref in eq:
            e["in_manuscript"] = eq[ref]
        if not ref:
            e["unavailable"] = access.ACCESS_TEXT.get(it["access"], it["access"])
        out.append(e)
    if not scope and not has_ms and task in READS_THE_BOOK:
        # a review of a book without a manuscript reads its chapters, so a part on Jason's chapter list with no file
        # anywhere in the record is missing, not quietly left out (drafting and research may start before any text)
        have = {e["unit"] for e in out if e["need"] == "chapter"} | {r[0] for r in con.execute(
            "SELECT DISTINCT unit FROM files WHERE book=? AND present=1 AND unit IS NOT NULL", (code,))}
        for u in tm.get("outline") or []:
            if u not in have and u not in ("M", "COVER", "OUTLINE"):
                out.append({"ref": None, "need": "chapter", "unit": u, "name": None, "sha256": None, "access": "not on record",
                            "accepted": False, "required": True, "unavailable": "on the chapter list, but no file is on record"})
        if not any(e["required"] for e in out):              # no manuscript and no chapter at all: the work is blocked
            for e in out:
                if e["need"] == "manuscript":
                    e["required"] = True
    if scope:
        have = {e["unit"] for e in out if e["need"] in ("chapter", "manuscript") and (e["ref"] or e["required"])}
        for u in scope:
            if u not in have:
                out.append({"ref": None, "need": "manuscript" if u == "M" else "chapter", "unit": u, "name": None,
                            "sha256": None, "access": "not on record", "accepted": False, "required": True,
                            "unavailable": "no file for this part is on record"})
    return out


def signature(inputs) -> str:
    """What the inputs ARE (needs, parts, names, fingerprints), independent of record numbers."""
    rows = sorted([e["need"], e.get("unit") or "", e.get("name") or "", e.get("sha256") or "", bool(e.get("required"))]
                  for e in inputs)
    return _sha(json.dumps(rows))


def current_fingerprint(con, ref):
    """(sha256, state) of a source now: state is 'current', 'superseded' (an accepted version replaced) or 'gone'."""
    if not ref:
        return None, "gone"
    try:
        src = reading.resolve(con, ref)
    except (LookupError, ValueError):
        return None, "gone"
    if src["kind"] == "file":
        return src["sha256"], ("current" if src["row"]["present"] else "gone")
    return src["sha256"], ("superseded" if src.get("superseded") else "current")


# ---------------------------------------------------------------- assignments (Jason's)
def _scope(scope):
    from .logic import parse_parts
    if not scope:
        return None
    if isinstance(scope, str):
        scope = [s for s in re.split(r"[,\s]+", scope.upper()) if s]
    units = []
    for s in scope:
        s = s.strip().upper()
        units += ["M"] if s == "M" else parse_parts(s)
    return sorted(set(units), key=lambda u: (u != "M", u))


def create(con, code, task, ai, prompt, scope=None, purpose=None, round_id=None, repeat=False, workflow_rules=None,
           who="Jason", note=None) -> dict:
    """Records an assignment, unless it would be an accidental duplicate:
    - the same AI already has this task, scope, round, inputs, prompt, purpose and rules open: return it;
    - matching completed work can be reused only with retained output, current validation and no decline by Jason.
    A different AI, a different round, changed inputs, or `repeat` (a deliberate independent rerun) gives a new one."""
    code = (code or "").upper()
    if not con.execute("SELECT 1 FROM books WHERE code=?", (code,)).fetchone():
        raise ValueError(f"No book with code {code}")
    if task not in access.TASKS:
        raise ValueError(f"Unknown task '{task}'. Use one of: {', '.join(access.TASKS)}")
    ai = _ai(ai)
    if not ai:
        raise ValueError("Name the AI the work is assigned to")
    if not (prompt or "").strip():
        raise ValueError("Give the exact prompt the AI receives")
    units = _scope(scope)
    if round_id not in (None, ""):
        round_id = int(round_id)
        if not con.execute("SELECT 1 FROM rounds WHERE id=? AND code=?", (round_id, code)).fetchone():
            raise ValueError("That review round does not belong to this book")
    else:
        round_id = None
    inputs = task_inputs(con, code, task, units)
    sig, psha = signature(inputs), _sha(prompt)
    scope_json = json.dumps(units) if units else None
    same = con.execute("SELECT * FROM assignments WHERE code=? AND task=? AND scope IS ? AND lower(ai)=lower(?) AND round_id IS ? "
                       "AND input_signature=? AND state!='withdrawn' ORDER BY id DESC", (code, task, scope_json, ai, round_id, sig)).fetchall()
    if same and not repeat:
        exact = [a for a in same if a["prompt_sha"] == psha and a["rules_version"] == RULES_VERSION
                 and (a["workflow_rules"] or "") == (workflow_rules or "")
                 and (a["purpose"] or "") == (purpose or "")]
        op = next((a for a in exact if a["state"] == "open"), None)
        if op:
            return {"id": op["id"], "created": False, "outcome": "already assigned",
                    "why": f"{ai} already has this exact assignment open (A{op['id']}). Tick 'deliberate repeat' for an independent rerun."}
        for a in exact:
            r = con.execute("SELECT * FROM receipts WHERE assignment_id=? ORDER BY id DESC", (a["id"],)).fetchone()
            if not r or r["state"] != "validated" or r["jason_state"] == "declined" or not r["output_text"]:
                continue
            if json.loads(r["claims"] or "{}").get("complete") is not True:
                continue
            st, checked = status(con, r), validate(con, r)
            if st["state"] == "current" and not st["other_parts_changed"] and checked["ok"] and checked["coverage"]["complete"]:
                return {"id": a["id"], "created": False, "outcome": "reused", "receipt": r["id"],
                        "output": f"/api/receipt/{r['id']}/output",
                        "why": f"The same instructions, AI and inputs have a complete, current result (R{r['id']}); read its retained output."}
    token = secrets.token_hex(8)
    cur = con.execute("INSERT INTO assignments(code,task,scope,ai,purpose,round_id,prompt,prompt_sha,inputs,input_signature,"
                      "rules_version,workflow_rules,bcc_version,receipt_token,state,repeat_of,created,created_by,note) "
                      "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,'open',?,?,?,?)",
                      (code, task, scope_json, ai, purpose, round_id, prompt, psha, json.dumps(inputs), sig, RULES_VERSION,
                       workflow_rules, __version__, token, (same[0]["id"] if same else None), now(), who, note))
    aid = cur.lastrowid
    held = holds_for(con, code, units)
    log(con, who, "assigned work", code, after=f"A{aid}: {access.TASKS[task]}" + (f" ({', '.join(units)})" if units else "")
        + f" to {ai}" + (f", round {round_id}" if round_id else ""),
        note=("deliberate repeat of A" + str(same[0]["id"]) if same and repeat else None))
    con.commit()
    out = {"id": aid, "created": True, "outcome": "repeat" if same and repeat else "assigned"}
    if held:
        out["holds"] = held
        out["warning"] = "On hold in this scope: " + "; ".join(f"{h['unit']}: {h['text']}" for h in held)
    return out


def holds_for(con, code, units) -> list:
    """Jason's holds that apply to work on these parts (all of them for whole-book work)."""
    return [{"unit": h["unit"] or "whole book", "text": h["text"], "set_at": h["set_at"]} for h in access.holds(con, code)
            if not units or not h["unit"] or h["unit"] == "M" or h["unit"] in units or "M" in units]


def withdraw(con, aid, note, who="Jason", cfg=None):
    from .handoff import withdraw_assignment_packets
    a = con.execute("SELECT * FROM assignments WHERE id=?", (aid,)).fetchone()
    if not a:
        raise ValueError("No such assignment")
    con.execute("UPDATE assignments SET state='withdrawn', closed_at=? WHERE id=?", (now(), aid))
    log(con, who, "withdrew assignment", a["code"], after=f"A{aid}", note=note)
    withdraw_assignment_packets(con, cfg, aid)
    con.commit()


def card(con, aid, with_token=True) -> dict:
    """What the AI receives: the exact prompt, inputs and rules, and how to report back."""
    a = con.execute("SELECT * FROM assignments WHERE id=?", (int(aid),)).fetchone()
    if not a:
        raise LookupError(f"No assignment A{aid}")
    b = con.execute("SELECT title FROM books WHERE code=?", (a["code"],)).fetchone()
    inputs = json.loads(a["inputs"])
    c = {"assignment": a["id"], "book": a["code"], "title": b["title"] if b else None, "task": a["task"],
         "scope": json.loads(a["scope"]) if a["scope"] else "whole book", "ai": a["ai"], "purpose": a["purpose"],
         "round": a["round_id"], "state": a["state"], "created": a["created"], "prompt": a["prompt"], "prompt_sha256": a["prompt_sha"],
         "rules_version": a["rules_version"], "workflow_rules": a["workflow_rules"] or "not recorded in BCC", "rules": RULES,
         "holds": holds_for(con, a["code"], json.loads(a["scope"]) if a["scope"] else None),
         "inputs": [{k: v for k, v in e.items() if v not in (None, False) or k in ("required",)} for e in inputs],
         "receipt": {"how": "POST the receipt as JSON to http://127.0.0.1:8765/api/receipts (AIs on Jason's PC), or save it "
                            "as a .json file in the handoff folder's 'receipts' subfolder for Jason to import.",
                     "template": {"assignment": a["id"], "ai": a["ai"], "token": "(this assignment's token)",
                                  "rules_version": a["rules_version"],
                                  "output": {"name": "the file you produced", "sha256": "its SHA-256 (or give 'text' instead)"},
                                  "coverage": [{"ref": "A12", "start": 0, "end": 20000, "chunk_sha256": "from each /api/read page"},
                                               {"ref": "F34", "sha256": "the file's fingerprint (packet readers)", "whole": True}],
                                  "coverage_rule": "Every page read through /api/read, cited with its chunk_sha256, is a "
                                                   "check of extracted-text coverage, not proof of reading or understanding. "
                                                   "A whole-file citation is a declared read. Review omitted document content separately.",
                                  "claims": {"complete": False}, "notes": "Set complete to true only after completing the assigned work."}}}
    if with_token:
        c["receipt"]["token"] = a["receipt_token"]
        c["receipt"]["template"]["token"] = a["receipt_token"]
    return c


# ---------------------------------------------------------------- receipts (the AI's)
def submit(con, data: dict, via="api", token_required=True) -> dict:
    """Records a work receipt and validates it at once. Changes nothing but the receipt and its assignment's state."""
    if not isinstance(data, dict):
        raise ValueError("A receipt is a JSON object")
    from .security import receipt_admit
    receipt_admit(data)
    try:
        aid = int(data.get("assignment"))
    except (TypeError, ValueError):
        raise ValueError("The receipt must name its assignment number ('assignment')")
    a = con.execute("SELECT * FROM assignments WHERE id=?", (aid,)).fetchone()
    if not a:
        raise LookupError(f"No assignment A{aid}")
    if token_required and not secrets.compare_digest(str(data.get("token") or "").encode("utf-8"), str(a["receipt_token"] or "").encode("utf-8")):
        raise PermissionError("The receipt's token doesn't match its assignment. Use the token from the assignment card.")
    ai = _ai(data.get("ai"))
    if ai.casefold() != (a["ai"] or "").casefold():
        raise PermissionError(f"A{aid} is assigned to {a['ai']}; a receipt from '{ai or 'an unnamed AI'}' can't be recorded for it.")
    if a["state"] == "withdrawn":
        raise ValueError(f"A{aid} was withdrawn by Jason")
    out = data.get("output") or {}
    if not isinstance(out, dict):
        raise ValueError("'output' must be an object with 'name' and 'sha256' (or 'text')")
    text = out.get("text")
    osha = (out.get("sha256") or (_sha(text) if text else "")).lower()
    coverage = data.get("coverage") or []
    if not isinstance(coverage, list) or any(not isinstance(c, dict) for c in coverage):
        raise ValueError("'coverage' must be a list of objects")
    for c in coverage:
        if not isinstance(c.get("ref"), str) or any(c.get(k) is not None and not isinstance(c[k], str)
                                                    for k in ("sha256", "text_sha256", "chunk_sha256")):
            raise ValueError("Each coverage entry needs 'ref' as text (like \"A12\"), and its fingerprints as text")
    claims = data.get("claims") or {}
    if not isinstance(claims, dict):
        raise ValueError("'claims' must be an object")
    for k in ("notes", "rules_version", "receipt_key"):
        if data.get(k) is not None and not isinstance(data[k], str):
            raise ValueError(f"'{k}' must be text")
    if any(out.get(k) is not None and not isinstance(out[k], str) for k in ("name", "sha256", "text")):
        raise ValueError("'output' name, sha256 and text must be text")
    notes = (data.get("notes") or "")[:4000]
    body = _sha(json.dumps([aid, ai.casefold(), out.get("name"), osha, text, coverage, claims, notes,
                            data.get("rules_version") or ""], sort_keys=True))   # everything recorded, nothing ignored

    def identical(old):
        return (old["assignment_id"] == aid and (old["output_sha256"] or "") == osha
                and json.loads(old["coverage"] or "[]") == coverage and json.loads(old["claims"] or "{}") == claims
                and old["rules_version"] == data.get("rules_version") and old["output_name"] == out.get("name")
                and old["output_text"] == text and (old["notes"] or "") == notes)

    seen = lambda r: {"receipt": r["id"], "created": False, "state": r["state"], "validation": json.loads(r["validation"] or "{}")}
    given, tries = data.get("receipt_key"), []
    if given:                          # the AI's own key: the same key is the same receipt, and can't hide a change
        old = con.execute("SELECT * FROM receipts WHERE receipt_key=?", (given,)).fetchone()
        if old:
            if not identical(old):
                raise ValueError("A different receipt was already recorded under this receipt_key" + (
                    f" (R{old['id']}, which failed validation): send the corrected receipt with a new receipt_key, or none"
                    if old["state"] == "failed" else ""))
            return seen(old)           # the same receipt again: recorded once, whatever its state
        key = given
    else:                              # keyed by its content; a corrected receipt is new content, so a new record
        tries = con.execute("SELECT * FROM receipts WHERE receipt_key=? OR receipt_key LIKE ? ORDER BY id",
                            (body, body + ":%")).fetchall()
        # retries of receipts recorded under earlier default keys (0.4.0's, and GPT's 0.4.1 branch) are found too
        for legacy in (_sha(json.dumps([aid, osha, coverage, claims], sort_keys=True)),
                       _sha(json.dumps([aid, osha, coverage, claims, data.get("rules_version"), out.get("name"), notes],
                                       sort_keys=True))):
            row = con.execute("SELECT * FROM receipts WHERE receipt_key=?", (legacy,)).fetchone()
            if row and identical(row) and row["id"] not in {t["id"] for t in tries}:
                tries = sorted(list(tries) + [row], key=lambda t: t["id"])
        good = [t for t in tries if t["state"] != "failed"]
        if good:
            return seen(good[-1])      # the same receipt twice is recorded once
        n = con.execute("SELECT COUNT(*) FROM receipts WHERE receipt_key=? OR receipt_key LIKE ?", (body, body + ":%")).fetchone()[0]
        key = f"{body}:{n + 1}" if n else body
    if a['state'] != 'open':
        raise PermissionError('This assignment is closed. Jason must create a new assignment for further work.')
    count, used = con.execute("SELECT COUNT(*), COALESCE(SUM(COALESCE(length(CAST(output_text AS BLOB)),0)+COALESCE(length(CAST(coverage AS BLOB)),0)+COALESCE(length(CAST(claims AS BLOB)),0)+COALESCE(length(CAST(notes AS BLOB)),0)),0) FROM receipts WHERE assignment_id=?", (aid,)).fetchone()
    if count >= 20 or used + len(json.dumps(data)) > 20 * 1024 * 1024:
        raise ValueError('This assignment reached its receipt limit; ask Jason to start a new assignment.')
    v = validate(con, {"assignment_id": aid, "rules_version": data.get("rules_version"), "output_sha256": osha,
                       "output_text": text, "coverage": json.dumps(coverage), "claims": json.dumps(claims)})
    if tries and not v["ok"] and json.loads(tries[-1]["validation"] or "{}").get("problems") == v["problems"]:
        return seen(tries[-1])         # failed again for the same reasons: nothing new to record
    cur = con.execute("INSERT INTO receipts(receipt_key,assignment_id,code,ai,received_at,via,output_name,output_sha256,output_text,"
                      "coverage,claims,notes,rules_version,state) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,'received')",
                      (key, aid, a["code"], a["ai"], now(), via, out.get("name"), osha, text, json.dumps(coverage),
                       json.dumps(claims), notes, data.get("rules_version")))
    rid = cur.lastrowid
    log(con, f"{a['ai']} (receipt)", "work receipt received", a["code"], after=f"R{rid} for A{aid} via {via}")
    state = "validated" if v["ok"] else "failed"
    con.execute("UPDATE receipts SET state=?, validation=?, validated_at=?, input_fingerprints=? WHERE id=?",
                (state, json.dumps(v), now(), json.dumps(v["inputs"]), rid))
    if v["ok"]:
        con.execute("UPDATE assignments SET state='done', closed_at=? WHERE id=? AND state='open'", (now(), aid))
    log(con, "program", "validated work receipt" if v["ok"] else "work receipt failed validation", a["code"],
        after=f"R{rid} for A{aid}: {state}", note="; ".join(v["problems"])[:500] or None)
    con.commit()
    return {"receipt": rid, "created": True, "state": state, "validation": v}


def _merge(ranges):
    out = []
    for s, e in sorted(ranges):
        if out and s <= out[-1][1]:
            out[-1][1] = max(out[-1][1], e)
        else:
            out.append([s, e])
    return out


def _covers(ranges, s, e) -> bool:
    return any(a <= s and b >= e for a, b in _merge(ranges))


def _gaps(ranges, n):
    gaps, pos = [], 0
    for a, b in _merge(ranges):
        if a > pos:
            gaps.append((pos, a))
        pos = max(pos, b)
    if pos < n:
        gaps.append((pos, n))
    return gaps


def validate(con, r) -> dict:
    """Checks recorded identity, fingerprints and coverage. Reading and quality remain the AI's declarations."""
    a = con.execute("SELECT * FROM assignments WHERE id=?", (r["assignment_id"],)).fetchone()
    inputs = json.loads(a["inputs"])
    problems, notes = [], []
    # 1. the inputs are still the ones assigned
    fps = {}
    for e in inputs:
        if not e.get("ref"):
            continue
        sha, st = current_fingerprint(con, e["ref"])
        fps[e["ref"]] = {"sha256": sha, "state": st}
        if st != "current" or sha != e.get("sha256"):
            problems.append(f"{e['ref']} {e.get('name')}: {'changed' if st == 'current' else st} since the assignment")
    missing_required = [e for e in inputs if e.get("required") and not e.get("ref")]
    for e in missing_required:
        notes.append(f"{e.get('unit')}: assigned but unavailable ({e.get('unavailable')})")
    # 2. identity, rules, output
    if (r["rules_version"] or "") != (a["rules_version"] or ""):
        problems.append(f"the receipt cites rules '{r['rules_version'] or 'none'}'; the assignment uses '{a['rules_version']}'")
    if not SHA_RX.fullmatch(r["output_sha256"] or ""):
        problems.append("the output has no SHA-256 fingerprint (give output.sha256, or the output text itself)")
    if r["output_text"] is not None and _sha(r["output_text"]) != r["output_sha256"]:
        problems.append("the output text doesn't match the output fingerprint given")
    # 3. coverage: proven pages, proven whole texts, declared whole files
    refs = {e["ref"]: e for e in inputs if e.get("ref")}
    ms_refs = {v["manuscript"] for e in inputs if e.get("in_manuscript") for v in [e["in_manuscript"]]}
    ranges, whole_declared, totals = {}, set(), {}
    for c in json.loads(r["coverage"] or "[]"):
        ref = (c.get("ref") or "").upper()
        if ref not in refs and ref not in ms_refs:
            problems.append(f"coverage cites {ref or 'no source'}, which isn't one of this assignment's inputs")
            continue
        try:
            text, why = reading.text_of(con, reading.resolve(con, ref))
        except (LookupError, ValueError, OSError) as ex:
            problems.append(f"{ref}: {ex}")
            continue
        if c.get("whole") and c.get("sha256"):
            if c["sha256"].lower() == (refs.get(ref) or {}).get("sha256"):
                whole_declared.add(ref)
            else:
                problems.append(f"{ref}: the fingerprint cited for a whole-file read isn't the assigned file's")
            continue
        if text is None:
            problems.append(f"{ref}: no text to check against ({why})")
            continue
        totals[ref] = len(text)
        if c.get("text_sha256"):
            if c["text_sha256"].lower() == reading.digest(text):
                whole_declared.add(ref)                  # printed on every page, so it shows the text was identified, not read
            else:
                problems.append(f"{ref}: text_sha256 doesn't match the whole text BCC has for this source")
            continue
        try:
            s, e = int(c.get("start")), int(c.get("end"))
        except (TypeError, ValueError):
            problems.append(f"{ref}: a page needs start, end and chunk_sha256 (an excerpt without them counts for nothing)")
            continue
        if not (0 <= s <= e <= len(text)) or not c.get("chunk_sha256"):
            problems.append(f"{ref}: a page needs start, end and chunk_sha256 within the text (0 to {len(text)})")
            continue
        if str(c["chunk_sha256"]).lower() != reading.page_digest(s, e, text[s:e]):
            problems.append(f"{ref} {s}-{e}: chunk_sha256 doesn't match BCC's text for that page")
            continue
        ranges.setdefault(ref, []).append((s, e))
    # complete unless a required input is uncovered or missing. Work that requires no text (drafting or research on a
    # book with none yet) can be complete; a review always requires some (task_inputs), and without any it fails below.
    per, complete, declared = {}, True, False
    for e in inputs:
        if not e.get("required") or not e.get("ref"):
            continue
        ref = e["ref"]
        n = totals.get(ref)
        if n is None:
            try:
                t, _ = reading.text_of(con, reading.resolve(con, ref))
                n = len(t) if t is not None else None
            except (LookupError, ValueError, OSError):
                n = None
        if n and _covers(ranges.get(ref, []), 0, n):
            per[ref] = "complete (verified extracted-text coverage)"
        elif e.get("in_manuscript") and _covers(
                ranges.get(e["in_manuscript"]["manuscript"], []), e["in_manuscript"]["start"], e["in_manuscript"]["end"]):
            per[ref] = "complete (verified extracted-text coverage in the manuscript)"
        elif ref in whole_declared:
            per[ref] = "complete (declared whole-file read; not verified page by page)"
            declared = True
        else:
            complete = False
            got = sum(b - a for a, b in _merge(ranges.get(ref, [])))
            per[ref] = (f"partial: {got} of {n} extracted characters covered" if n else "no extracted-text coverage") + (
                "; unread: " + ", ".join(f"{a}-{b}" for a, b in _gaps(ranges.get(ref, []), n)[:5]) if n and got else "")
    for e in missing_required:
        per[e.get("unit") or e["need"]] = "not read: " + (e.get("unavailable") or "not on record")
        complete = False
    full_review = a["task"] == "review"
    if full_review and not any(e.get("required") for e in inputs):
        problems.append("no manuscript or chapter of this book is on record, so nothing can have been reviewed")
    claims = json.loads(r["claims"] or "{}")
    if full_review and claims.get("complete") is not True:
        problems.append("the reviewer has not declared the assigned review complete (claims.complete must be true)")
    if (claims.get("complete") or full_review) and not complete:
        problems.append(("a review must cover every assigned source completely" if full_review else
                         "the receipt claims complete work, but not every assigned source was covered")
                        + ": " + ("; ".join(f"{k} {v}" for k, v in per.items() if not v.startswith("complete"))
                                  or "required source material is missing"))
    return {"ok": not problems, "problems": problems, "notes": notes, "coverage": {"complete": complete and bool(per),
            "declared_only": declared, "per_input": per}, "inputs": fps, "revision": revision(con),
            "checked_at": now(), "checked_by": f"Book Command Center {__version__}"}


# ---------------------------------------------------------------- Jason's decision, and what has gone stale
def decide(con, rid, accept: bool, note, who="Jason"):
    """Jason accepts or declines a validated result. Only the dashboard and the command line call this."""
    r = con.execute("SELECT * FROM receipts WHERE id=?", (rid,)).fetchone()
    if not r:
        raise ValueError("No such receipt")
    if accept and r["state"] != "validated":
        raise ValueError("Only a validated receipt can be accepted. This one is " + r["state"] + ".")
    if accept:
        a = con.execute("SELECT state FROM assignments WHERE id=?", (r["assignment_id"],)).fetchone()
        if a["state"] == "withdrawn":
            raise ValueError("This assignment was withdrawn. Its result cannot be accepted.")
        checked = validate(con, r)
        if not checked["ok"]:
            raise ValueError("This result no longer passes validation: " + "; ".join(checked["problems"]))
    con.execute("UPDATE receipts SET jason_state=?, jason_at=?, jason_note=? WHERE id=?",
                ("accepted" if accept else "declined", now(), note, rid))
    log(con, who, "accepted work result" if accept else "declined work result", r["code"], after=f"R{rid} (A{r['assignment_id']})", note=note)
    con.commit()


def status(con, r) -> dict:
    """Is a receipt's result still about the current text? 'stale' when one of its own inputs changed; and, because a
    change in one chapter can affect conclusions elsewhere, the other parts of the book that changed since are named."""
    a = con.execute("SELECT * FROM assignments WHERE id=?", (r["assignment_id"],)).fetchone()
    v = json.loads(r["validation"] or "{}")
    stale = []
    for e in json.loads(a["inputs"]):
        if not e.get("ref"):
            continue
        sha, st = current_fingerprint(con, e["ref"])
        if st != "current" or sha != e.get("sha256"):
            stale.append(f"{e.get('unit') or e['need']} {e.get('name')}: {'changed' if st == 'current' else st}")
    since = v.get("revision") or 0
    mine = {e["ref"] for e in json.loads(a["inputs"]) if e.get("ref")}
    other = sorted({f"{x['unit']} {x['name']} ({x['change_kind']})" for x in con.execute(
        "SELECT id, unit, name, change_kind FROM files WHERE book=? AND changed_rev>? AND role IN ('chapter','manuscript')",
        (r["code"], since)) if f"F{x['id']}" not in mine})
    acc = [f"{x['unit']} newly accepted" for x in con.execute(
        "SELECT id, unit FROM accepted WHERE code=? AND accepted_at>?", (r["code"], r["validated_at"] or r["received_at"]))
        if f"A{x['id']}" not in mine]
    return {"state": "stale" if stale else "current", "changed_inputs": stale, "other_parts_changed": other + acc}


def affected(con, code) -> list:
    out = []
    for r in con.execute("SELECT * FROM receipts WHERE code=? AND state='validated' AND jason_state!='declined' ORDER BY id", (code,)):
        st = status(con, r)
        if st["state"] == "stale" or st["other_parts_changed"]:
            a = con.execute("SELECT task, scope, ai FROM assignments WHERE id=?", (r["assignment_id"],)).fetchone()
            out.append({"receipt": r["id"], "assignment": r["assignment_id"], "ai": a["ai"], "task": a["task"],
                        "scope": json.loads(a["scope"]) if a["scope"] else "whole book", "state": st["state"],
                        "changed_inputs": st["changed_inputs"], "other_parts_changed": st["other_parts_changed"]})
    return out


def receipt_view(con, rid) -> dict:
    r = con.execute("SELECT * FROM receipts WHERE id=?", (int(rid),)).fetchone()
    if not r:
        raise LookupError(f"No receipt R{rid}")
    return {"receipt": r["id"], "assignment": r["assignment_id"], "book": r["code"], "ai": r["ai"], "received_at": r["received_at"],
            "via": r["via"], "output": {"name": r["output_name"], "sha256": r["output_sha256"],
                "retained": r["output_text"] is not None,
                "read": f"/api/receipt/{r['id']}/output" if r["output_text"] is not None else None},
            "state": r["state"], "validation": json.loads(r["validation"] or "{}"),
            "jason": {"state": r["jason_state"], "at": r["jason_at"], "note": r["jason_note"]},
            "now": status(con, r)}


def output_page(con, rid, start=0, max_chars=reading.DEFAULT_CHARS) -> dict:
    """Read retained result text without resending it in every resume or receipt response."""
    r = con.execute("SELECT * FROM receipts WHERE id=?", (int(rid),)).fetchone()
    if not r:
        raise LookupError(f"No receipt R{rid}")
    text = r["output_text"]
    if text is None:
        raise LookupError("Only an output name and fingerprint were recorded; the result text is not retained in BCC.")
    if _sha(text) != r["output_sha256"]:
        raise ValueError("The retained output does not match its recorded fingerprint")
    start = int(start or 0)
    limit = max(reading.MIN_CHARS, min(reading.MAX_CHARS, int(max_chars or reading.DEFAULT_CHARS)))
    if not 0 <= start <= len(text):
        raise ValueError(f"start must be between 0 and {len(text)}")
    end = reading.page_end(text, start, limit)
    chunk = text[start:end]
    return {"receipt": r["id"], "name": r["output_name"], "sha256": r["output_sha256"], "total_chars": len(text),
            "start": start, "end": end, "chunk_sha256": _sha(chunk), "text": chunk,
            "next": f"/api/receipt/{r['id']}/output?start={end}&max_chars={limit}" if end < len(text) else None}


def assignments(con, code=None, open_only=False) -> list:
    q, args = "SELECT * FROM assignments WHERE 1=1", []
    if code:
        q += " AND code=?"
        args.append(code.upper())
    if open_only:
        q += " AND state='open'"
    out = []
    for a in con.execute(q + " ORDER BY id DESC", args).fetchall():
        rs = con.execute("SELECT id, state, jason_state FROM receipts WHERE assignment_id=? ORDER BY id", (a["id"],)).fetchall()
        out.append({"assignment": a["id"], "book": a["code"], "task": a["task"],
                    "scope": json.loads(a["scope"]) if a["scope"] else "whole book", "ai": a["ai"], "round": a["round_id"],
                    "purpose": a["purpose"], "state": a["state"], "created": a["created"],
                    "receipts": [{"receipt": x["id"], "state": x["state"], "jason": x["jason_state"]} for x in rs]})
    return out


def import_receipts(con, cfg, who="Jason") -> dict:
    """Jason's action: records the receipts cloud AIs saved in the handoff folder's 'receipts' subfolder. Each is
    checked like any other (its assignment's token is required). Files are then moved, inside the program's own
    handoff folder, to 'receipts/imported' or to 'receipts/not recorded' with the reason beside them."""
    import shutil
    from pathlib import Path
    from .handoff import handoff_root
    root = Path(handoff_root(cfg)) / "receipts"
    out = {"folder": str(root), "recorded": [], "not_recorded": []}
    if not root.is_dir():
        return out
    from .security import bounded_read, MAX_RECEIPT
    batch_bytes = 0
    import itertools
    for f in sorted(itertools.islice(root.glob("*.json"), 101))[:100]:
        try:
            raw = bounded_read(f, MAX_RECEIPT)
            batch_bytes += len(raw)
            if batch_bytes > 25 * 1024 * 1024:
                break  # Remaining files stay queued for a later explicit import.
            data = json.loads(raw.decode("utf-8-sig"))
            r = submit(con, data, via="handoff folder")
            out["recorded"].append({"file": f.name, "receipt": r["receipt"], "state": r["state"], "new": r["created"]})
            dest, why = root / "imported", None
        except Exception as ex:                          # a bad file is named and set aside, never half-recorded
            con.rollback()
            out["not_recorded"].append({"file": f.name, "why": str(ex)})
            dest, why = root / "not recorded", str(ex)
        dest.mkdir(exist_ok=True)
        target, k = dest / f.name, 2
        while target.exists():
            target, k = dest / f"{f.stem} ({k}){f.suffix}", k + 1
        shutil.move(str(f), str(target))
        if why:
            target.with_suffix(".why.txt").write_text(f"Not recorded on {now()}: {why}\n", encoding="utf-8")
    if out["recorded"] or out["not_recorded"]:
        log(con, who, "imported work receipts", "handoff folder",
            after=f"{len(out['recorded'])} recorded, {len(out['not_recorded'])} not recorded")
        con.commit()
    return out
