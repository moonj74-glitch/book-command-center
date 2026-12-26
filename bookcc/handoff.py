"""Cloud handoffs (0.3): packets written to a folder cloud AIs can read (Dropbox by default), and the
retrieval test that proves an AI can actually open that folder.

A packet carries what the assigned task needs: the text and the original files (DOCX/PDF keep notes,
tables and images that extracted text loses), plus the book's outline, decisions, holds and the next
authorized action. Every packet is traceable: an ID, the time it was made, and the version and
fingerprint of every file in it. When an accepted part, a hold or the next action changes, earlier
packets are marked OUTDATED, in the program and inside the packet folder itself.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import re
import secrets
import shutil
import zipfile
from pathlib import Path

from . import __version__, access, clearance
from .db import log, now
from .scan import long_path, read_text, text_from_bytes

WORDS = ["maple", "harbor", "copper", "lantern", "meadow", "falcon", "granite", "willow", "ember", "canyon",
         "orchard", "beacon", "juniper", "pebble", "thistle", "summit", "cedar", "ripple", "saffron", "quarry"]


def handoff_root(cfg) -> Path:
    return Path(cfg["_handoffs"])


def _ensure_root(cfg) -> Path:
    root = handoff_root(cfg)
    if not root.parent.is_dir():
        raise ValueError(f"The handoff folder's parent doesn't exist: {root.parent}. Check 'handoff_dir' in config.json.")
    root.mkdir(exist_ok=True)
    return root


def _safe(name: str) -> str:
    return re.sub(r'[<>:"/\\|?*]+', "_", name).strip(" .") or "file"


def _accepted_state(con, code) -> dict:
    return {r["unit"]: r["sha256"] for r in con.execute(
        "SELECT unit, sha256 FROM accepted WHERE code=? AND superseded_at IS NULL", (code,))}


def _authority_state(con, code) -> dict:
    na = access.next_action(con, code)
    return {"next_action": na["id"] if na else None, "holds": [h["id"] for h in access.holds(con, code)]}


def _read_bytes(f, con=None, limit=None):
    """limit: the most bytes to read (default the document limit, MAX_FILE); a packet passes its own size budget."""
    from .security import bounded_read, zip_admit, zip_read, MAX_FILE, MAX_ZIP_TOTAL, registered_path, connection_config
    if con is not None:
        registered_path(con, connection_config(con), f)
    limit = limit or MAX_FILE
    base, member = (f["path"].split("::", 1) + [None])[:2]
    data = bounded_read(base, limit)
    if member:
        import io
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            zip_admit(z, member=MAX_ZIP_TOTAL)       # archive limits; the member itself is bounded below
            return zip_read(z, member, limit)
    return data


MAX_PATH = 240          # Windows refuses paths over 260 characters unless long paths are switched on


def _fit_name(folder: Path, sub: str, name: str, used: set, tag: str) -> str:
    """A file name that is safe on Windows, unique inside the packet, and short enough for the full path."""
    stem, ext = os.path.splitext(_safe(name))
    room = MAX_PATH - len(str(folder)) - len(sub) - len(ext) - 12
    stem = stem[:max(20, room)].rstrip(" .")
    cand = stem + ext
    if cand.lower() in used or len(stem) < len(os.path.splitext(_safe(name))[0]):
        cand = f"{stem[:max(20, room - len(tag) - 3)].rstrip(' .')} ~{tag}{ext}"     # tag = BCC file ID: unique
    used.add(cand.lower())
    return cand


def _text_of(data: bytes, ext: str, tmpdir: Path):
    ext = (ext or "").lower()
    if ext == ".pdf":
        tmp = tmpdir / "_pdf_text.pdf"
        tmp.write_bytes(data)
        try:
            return read_text(str(tmp), ".pdf")
        finally:
            tmp.unlink(missing_ok=True)
    try:
        return text_from_bytes(data, ext)
    except Exception:
        return None


def _next_packet_id(con, root: Path, code: str) -> str:
    n = 0
    for r in con.execute("SELECT packet_id FROM handoffs WHERE code=?", (code,)):
        m = re.search(r"-H(\d+)$", r[0])
        n = max(n, int(m.group(1)) if m else 0)
    if (root / code).is_dir():                    # never reuse an ID that already has a folder
        for d in (root / code).iterdir():
            m = re.match(re.escape(code) + r"-H(\d+)\b", d.name)
            if m:
                n = max(n, int(m.group(1)))
    return f"{code}-H{n + 1:03d}"


def reusable(con, code, task, assigned_to=None, assignment_id=None):
    """A current packet that making a new one would only duplicate: same book, task, AI and assignment, made by this
    version of BCC under the same rules, complete (nothing left out after the fact, copies not cleared), and still
    current (same files, fingerprints, accepted parts, holds, next action and chapter list)."""
    from .assign import RULES_VERSION
    for h in con.execute("SELECT * FROM handoffs WHERE code=? AND task=? AND state='current' ORDER BY id DESC", (code, task)).fetchall():
        m = json.loads(h["manifest"])
        if (m.get("assignment") != assignment_id or (m.get("assigned_to") or None) != (assigned_to or None)
                or m.get("generated_by") != f"Book Command Center {__version__}" or m.get("rules_version") != RULES_VERSION
                or h["files_cleared"] or any(e.get("late") for e in m.get("files", []))
                or not Path(h["path"], "packet.json").is_file()):
            continue
        if check(con, h)["current"]:
            return h
    return None


def create(con, cfg, code, task, assigned_to=None, note=None, who="Jason", force=False, assignment_id=None) -> dict:
    b = con.execute("SELECT * FROM books WHERE code=?", (code,)).fetchone()
    if not b:
        raise ValueError("No such book")
    card = None
    if assignment_id:
        from . import assign
        card = assign.card(con, assignment_id)
        if card["book"] != code:
            raise ValueError(f"A{assignment_id} is for {card['book']}, not {code}")
        task, assigned_to = card["task"], card["ai"]
    if not force:
        h = reusable(con, code, task, assigned_to, assignment_id)
        if h:                                       # nothing has changed: the existing packet is the answer
            m = json.loads(h["manifest"])
            return {"packet_id": h["packet_id"], "path": h["path"], "summary": m["access_summary"], "files": m["files"],
                    "reused": True}
    tm = access.task_materials(con, code, task)
    root = _ensure_root(cfg)
    (root / code).mkdir(exist_ok=True)
    packet_id = _next_packet_id(con, root, code)
    stamp = _dt.datetime.now()
    folder = root / code / f"{packet_id} {task} {stamp.strftime('%Y-%m-%d %H%M')}"
    work = folder.with_name(folder.name + " (being written)")
    work.mkdir()
    try:
        entries = _fill(con, cfg, code, tm, folder, work)
        na = access.next_action(con, code)
        hl = access.holds(con, code)
        sm = clearance.summary(con, code)
        manifest = {
            "packet_id": packet_id, "book": code, "title": b["title"], "task": task, "task_label": access.TASKS[task],
            "generated_at": now(), "generated_by": f"Book Command Center {__version__}", "assigned_to": assigned_to,
            "note": note, "status_rule": "Work only against the files and fingerprints listed here. If this folder contains "
                                         "'OUTDATED - read this first.txt', stop and ask Jason for the current packet.",
            "next_authorized_action": ({"text": na["text"], "assigned_to": na["assigned_to"], "set_by": na["set_by"],
                                        "set_at": na["set_at"]} if na else None),
            "holds": [{"unit": h["unit"], "text": h["text"], "set_at": h["set_at"]} for h in hl],
            "outline": tm["outline"], "access_summary": _summary_after_copy(tm["summary"], entries),
            "accepted": _accepted_state(con, code), "authority": _authority_state(con, code),
            "signature": access.task_signature(tm), "files": entries,
            "rules_version": __import__("bookcc.assign", fromlist=["RULES_VERSION"]).RULES_VERSION,
            "assignment": assignment_id,
            "open_work": {"verdict": clearance.STATE_TEXT[sm["state"]], "review_gaps": sm["review_gaps"],
                          "open_items": [x for x in sm["blockers"] if x not in sm["review_gaps"]]},
        }
        (work / "packet.json").write_text(json.dumps(manifest, indent=1, ensure_ascii=False), encoding="utf-8")
        (work / "READ ME FIRST.md").write_text(_readme(manifest), encoding="utf-8")
        (work / "book-record.md").write_text(_book_record(con, code), encoding="utf-8")
        if card:
            (work / "ASSIGNMENT.json").write_text(json.dumps(card, indent=1, ensure_ascii=False), encoding="utf-8")
            (work / "ASSIGNMENT.md").write_text(_assignment_md(card), encoding="utf-8")
        work.rename(folder)                        # the packet appears complete, or not at all
    except BaseException:
        shutil.rmtree(work, ignore_errors=True)    # only the program's own half-written folder
        raise
    for old in con.execute("SELECT * FROM handoffs WHERE code=? AND task=? AND state='current'", (code, task)).fetchall():
        # Another AI's packet is left alone (parallel reviews), and so is the same AI's packet for another assignment
        # still open. Everything else of this AI's (or the general packet) is replaced.
        if (old["assigned_to"] or "").casefold() != (assigned_to or "").casefold():
            continue
        oa = json.loads(old["manifest"] or "{}").get("assignment")
        if oa and oa != assignment_id and con.execute("SELECT 1 FROM assignments WHERE id=? AND state='open'", (oa,)).fetchone():
            continue
        _mark(con, old, f"replaced by {packet_id}")
    con.execute("INSERT INTO handoffs(packet_id,code,task,created,path,manifest,assigned_to,note) VALUES(?,?,?,?,?,?,?,?)",
                (packet_id, code, task, manifest["generated_at"], str(folder), json.dumps(manifest), assigned_to, note))
    log(con, who, "made handoff packet", code, after=f"{packet_id} ({task})", note=manifest["access_summary"]["text"])
    con.commit()
    write_current(con, cfg, code)
    write_catalog(con, cfg)
    return {"packet_id": packet_id, "path": str(folder), "summary": manifest["access_summary"], "files": entries, "reused": False}


def _assignment_md(c) -> str:
    L = [f"# Assignment A{c['assignment']} · {c['book']} — {c['title']}", "",
         f"**For:** {c['ai']}  ", f"**Task:** {c['task']} ({c['scope'] if isinstance(c['scope'], str) else ', '.join(c['scope'])})  ",
         f"**Rules:** {c['rules_version']} · {c['workflow_rules']}", "", "## The prompt (exactly as assigned)", "", c["prompt"], "",
         "## Holds (Jason's: do not change these)", "",
         *([f"- **{h['unit']}**: {h['text']}" for h in c.get("holds") or []] or ["- none"]), "",
         "## When you finish: the work receipt", "",
         "Save a JSON file in the handoff folder's `receipts` subfolder (Jason imports it), shaped like the template in "
         "`ASSIGNMENT.json`. Give your output's SHA-256 (or the output text), and for each file you read in full, its `ref` "
         "and `sha256` from packet.json with `\"whole\": true`. That is recorded as a declared read. Only Jason accepts results.",
         "", f"Token for this assignment: `{c['receipt'].get('token', '')}`", ""]
    return "\n".join(L)


def _fill(con, cfg, code, tm, folder, work) -> list:
    """Copies each needed file into the packet. The fingerprint recorded is that of the bytes actually copied,
    and the text is extracted from those same bytes, so the manifest always describes the packet's contents."""
    limit = int(cfg.get("handoff_max_mb", 300)) * 1024 * 1024
    used_bytes, entries, names = 0, [], set()
    for it in tm["items"]:
        e = {k: it.get(k) for k in ("need", "label", "unit", "name", "sha256", "version", "accepted", "accepted_at",
                                    "reviewer", "manuscript_version", "file_id")}
        e["ref"] = (f"A{it['accepted_id']}" if it.get("accepted_id") else f"F{it['file_id']}" if it.get("file_id") else None)
        e["access"], e["original"], e["text"], e["required"] = it["access"], None, None, bool(it.get("required"))
        sub = {"manuscript": "manuscript", "chapter": "chapters"}.get(it["need"], it["need"] + "s")
        if it["access"] != "readable" or not it.get("name"):
            e["not_included"] = access.ACCESS_TEXT.get(it["access"], it["access"])
            entries.append(e)
            continue
        try:
            if it.get("accepted"):
                arow = con.execute("SELECT * FROM accepted WHERE code=? AND unit=? AND superseded_at IS NULL",
                                   (code, it.get("unit") or "M")).fetchone()
                from .security import accepted_bytes
                data, ext = accepted_bytes(con, arow, cfg, limit=limit), os.path.splitext(arow["src_name"])[1]
                if hashlib.sha256(data).hexdigest() != arow["sha256"]:
                    e["access"] = "unreadable"
                    e["not_included"] = "the vault copy no longer matches its accepted fingerprint: run Verify Record"
                    e["late"] = True
                    entries.append(e)
                    continue
                tag = f"A{arow['id']}"
            else:
                f = con.execute("SELECT * FROM files WHERE id=?", (it["file_id"],)).fetchone()
                state = access.file_access_now(f) if f else "not on record"
                if state != "readable":
                    e["access"], e["not_included"], e["late"] = state, access.ACCESS_TEXT.get(state, state), True
                    entries.append(e)
                    continue
                # an original is read up to the packet's size budget (handoff_max_mb), not the text limit
                data, ext, tag = _read_bytes(f, con=con, limit=limit), f["ext"], f"F{f['id']}"
        except Exception as ex:          # locked, gone, or a damaged/encrypted zip: named in the packet, not fatal
            e["access"], e["not_included"], e["late"] = "unreadable", f"could not be read ({ex.__class__.__name__})", True
            entries.append(e)
            continue
        if used_bytes + len(data) > limit:
            e["not_included"] = f"left out: packet size limit ({cfg.get('handoff_max_mb', 300)} MB) reached"
            e["late"] = True
            entries.append(e)
            continue
        used_bytes += len(data)
        actual = hashlib.sha256(data).hexdigest()
        if e["sha256"] and not str(e["sha256"]).startswith("size:") and e["sha256"] != actual:
            e["changed_since_scan"] = True         # the file was edited after the last scan; the packet has the newer one
        e["sha256"] = actual
        odir = work / "originals" / sub
        odir.mkdir(parents=True, exist_ok=True)
        oname = _fit_name(folder / "originals", sub, it["name"], names, tag)
        (odir / oname).write_bytes(data)
        e["original"] = f"originals/{sub}/{oname}"
        paras = _text_of(data, ext, work)
        if paras:
            tdir = work / "text" / sub
            tdir.mkdir(parents=True, exist_ok=True)
            tname = oname + ".md"            # "GPT review.docx.md": never the same as "GPT review.txt"'s text
            (tdir / tname).write_text("\n\n".join(paras), encoding="utf-8")
            e["text"] = f"text/{sub}/{tname}"
        entries.append(e)
    return entries


def _summary_after_copy(summary, entries) -> dict:
    """The task summary, corrected for anything that was readable at the last scan but couldn't be copied now
    (evicted to the cloud, locked, edited away, or over the size limit)."""
    late = [x for x in entries if x.get("not_included") and x.get("late")]
    if not late:
        return summary
    s = dict(summary)
    s["unavailable"] = summary["unavailable"] + [f"{x.get('name') or x['label']}: {x['not_included']}" for x in late]
    parts = summary["text"].rstrip(".").split("; ")
    ms = [x for x in late if x.get("need") == "manuscript"]
    if ms and parts and parts[0].startswith("Manuscript accessible"):
        # found at the last scan, but not in this packet: never "accessible" here
        parts[0] = f"Manuscript not copied into the packet ({ms[0]['not_included']})"
    n_ch = sum(1 for x in late if x.get("need") == "chapter")
    for k, part in enumerate(parts):
        m = re.fullmatch(r"(\d+) of (\d+) chapter files accessible", part)
        if m and n_ch:
            parts[k] = f"{max(0, int(m.group(1)) - n_ch)} of {m.group(2)} chapter files in the packet"
    s["text"] = "; ".join(parts) + f"; {len(late)} more item(s) could not be copied into the packet."
    s["state"] = "blocked" if any(x["required"] for x in late) or summary["state"] == "blocked" else "usable with gaps"
    return s


def _readme(m) -> str:
    L = [f"# {m['packet_id']} · {m['book']} — {m['title']}", "",
         f"**Task:** {m['task_label']}  ", f"**Made:** {m['generated_at']} (Arizona time) by {m['generated_by']}  ",
         f"**Assigned to:** {m['assigned_to'] or 'not named'}", ""]
    na = m["next_authorized_action"]
    L += ["## Next authorized action", "", (f"{na['text']}" + (f" (assigned to {na['assigned_to']})" if na["assigned_to"] else "")
                                            + f" — set by {na['set_by']} on {na['set_at'][:10]}") if na else access.NO_ACTION, ""]
    if m["holds"]:
        L += ["## Holds (do not change these)", ""] + [f"- {h['unit'] or 'Whole book'}: {h['text']}" for h in m["holds"]] + [""]
    s = m["access_summary"]
    L += ["## What is in this packet", "", f"**{s['text']}**", ""]
    if s["unavailable"]:
        L += ["Not included (each one named):", ""] + [f"- {u}" for u in s["unavailable"]] + [""]
    L += ["| Item | File | Version | Fingerprint (SHA-256) | Original | Text |", "|---|---|---|---|---|---|"]
    for f in m["files"]:
        L.append(f"| {f['label']} | {f['name'] or '—'} | {f.get('version') or ''} | {(f['sha256'] or '')[:16]} | "
                 f"{f['original'] or f.get('not_included') or ''} | {f['text'] or ''} |")
    L += ["", "## Rules", "",
          "- This packet is for reading. It does not authorize changes, acceptance or publishing.",
          "- Cite the packet ID and the fingerprints you worked from in anything you return.",
          "- The text files are extracts for convenience. The original DOCX/PDF files are authoritative: notes, tables and images can be lost in extraction.",
          f"- {m['status_rule']}", "", f"Open work: {m['open_work']['verdict']}"]
    L += [f"- {x}" for x in m["open_work"]["review_gaps"] + m["open_work"]["open_items"]]
    return "\n".join(L) + "\n"


def _book_record(con, code) -> str:
    from .logic import unit_label
    b = con.execute("SELECT * FROM books WHERE code=?", (code,)).fetchone()
    L = [f"# Book record: {code} — {b['title']}", "", f"Stage: {b['stage']} ({b['stage_source']}, {b['stage_date']})", ""]
    ev = access.decisions(con, code, 60)
    L += ["## Decisions on record (newest first)", ""]
    L += [f"- {r['at'][:16]} · {r['who']} · {r['action']} · {r['target']}" + (f" · {r['after']}" if r["after"] else "")
          + (f" · {r['note']}" if r["note"] else "") for r in ev] or ["- none recorded"]
    issues = con.execute("SELECT * FROM issues WHERE code=? AND status NOT IN ('resolved-verified','rejected-with-reason') "
                         "ORDER BY id", (code,)).fetchall()
    L += ["", f"## Open issues ({len(issues)})", ""]
    for i in issues:
        L.append(f"- **{i['issue_id']}** ({unit_label(i['unit']) if i['unit'] else 'whole book'}, {i['category']}, {i['status']}): {i['finding']}")
    return "\n".join(L) + "\n"


def _mark(con, h, reason):
    con.execute("UPDATE handoffs SET state='outdated', outdated_at=?, outdated_reason=? WHERE id=?", (now(), reason, h["id"]))
    try:
        Path(h["path"], "OUTDATED - read this first.txt").write_text(
            f"This packet ({h['packet_id']}) is OUT OF DATE as of {now()}.\nReason: {reason}\n\n"
            "Do not continue work from it. Ask Jason for the current packet; results based on this one must say "
            f"they were made from {h['packet_id']}.\n", encoding="utf-8")
    except OSError:
        pass                                # the record in the program is what counts; the notice is a courtesy


def withdraw_assignment_packets(con, cfg, aid):
    """An assignment Jason withdrew: its packets say so, so no AI keeps working from the withdrawn brief."""
    rows = [h for h in con.execute("SELECT * FROM handoffs WHERE state='current'").fetchall()
            if json.loads(h["manifest"] or "{}").get("assignment") == aid]
    for h in rows:
        _mark(con, h, f"assignment A{aid} was withdrawn by Jason")
    if cfg is not None:
        for code in {h["code"] for h in rows}:
            try:
                write_current(con, cfg, code)
            except (OSError, ValueError):
                pass                        # the folder is unreachable now; the record is what counts
    return len(rows)


def mark_outdated(con, cfg, code, reason):
    """Called when an accepted part, a hold, the next action or the chapter list changes."""
    rows = con.execute("SELECT * FROM handoffs WHERE code=? AND state='current'", (code,)).fetchall()
    for h in rows:
        _mark(con, h, reason)
    # Saved at once: left open, the marks would be lost if the program closed, and the open change would keep
    # the database locked against Scan Folders Only, Verify Record and the other launchers.
    con.commit()
    if rows and cfg:
        try:
            write_current(con, cfg, code)
        except (OSError, ValueError):
            pass
    return len(rows)


def check(con, h) -> dict:
    """Is a packet still current? It is, only if making it again now would carry the same content under the same
    authority: same accepted parts, same holds and next action, and the same task files (names and fingerprints:
    a newer draft, a new or edited review, or a file that is gone all make it out of date)."""
    if h["state"] != "current":
        return {"current": False, "why": h["outdated_reason"]}
    m = json.loads(h["manifest"])
    if m.get("accepted") != _accepted_state(con, h["code"]):
        return {"current": False, "why": "an accepted part changed after this packet was made"}
    if m.get("authority") != _authority_state(con, h["code"]):
        return {"current": False, "why": "a hold or the next action changed after this packet was made"}
    if "outline" in m:
        from .logic import expected_parts
        if m["outline"] != expected_parts(con, h["code"]):
            return {"current": False, "why": "the book's chapter list changed after this packet was made"}
    if "signature" in m:
        try:
            now_sig = access.task_signature(access.task_materials(con, h["code"], h["task"]))
        except ValueError:
            return {"current": True, "why": None}
        old, new = {}, {}
        for rows, by_name in ((m["signature"], old), (now_sig, new)):
            for x in rows:                       # two files can have one name: every fingerprint counts
                by_name.setdefault(tuple(x[:3]), []).append(x[3])
        for by_name in (old, new):
            for prints in by_name.values():
                prints.sort()
        changed = [k[2] for k in old if k in new and old[k] != new[k]]
        added = [k[2] for k in new if k not in old]
        gone = [k[2] for k in old if k not in new]
        if changed or added or gone:
            bits = []
            for label, names in (("changed", changed), ("new", added), ("no longer current", gone)):
                if names:
                    bits.append(f"{label}: " + ", ".join(names[:4]) + (f" and {len(names) - 4} more" if len(names) > 4 else ""))
            return {"current": False, "why": "files for this task changed after the packet was made (" + "; ".join(bits) + ")"}
    return {"current": True, "why": None}


def sweep(con, cfg) -> int:
    """After a scan: any packet that is no longer current gets marked, in the program and in its folder."""
    n, codes = 0, set()
    for h in con.execute("SELECT * FROM handoffs WHERE state='current'").fetchall():
        ck = check(con, h)
        if not ck["current"]:
            _mark(con, h, ck["why"])
            codes.add(h["code"])
            n += 1
    con.commit()
    for c in codes:
        try:
            write_current(con, cfg, c)
        except (OSError, ValueError):
            pass
    return n


def handoffs(con, code=None):
    q, args = "SELECT * FROM handoffs", []
    if code:
        q += " WHERE code=?"
        args.append(code)
    return con.execute(q + " ORDER BY id DESC", args).fetchall()


def write_current(con, cfg, code):
    root = _ensure_root(cfg)
    rows = handoffs(con, code)
    L = [f"# {code}: handoff packets", "", f"_Updated {now()}._", ""]
    cur = [h for h in rows if h["state"] == "current"]
    L += ["## Current", ""] + ([f"- **{h['packet_id']}** ({h['task']}{', for ' + h['assigned_to'] if h['assigned_to'] else ''}, "
                                f"{h['created'][:16]}): folder `{Path(h['path']).name}`" for h in cur] or ["- none"])
    old = [h for h in rows if h["state"] != "current"]
    if old:
        L += ["", "## Out of date (do not use)", ""] + [f"- {h['packet_id']} ({h['task']}, {h['created'][:16]}): {h['outdated_reason']}" for h in old]
    (root / code).mkdir(exist_ok=True)
    (root / code / "CURRENT.md").write_text("\n".join(L) + "\n", encoding="utf-8")


def write_catalog(con, cfg):
    root = _ensure_root(cfg)
    books = []
    for b in con.execute("SELECT * FROM books ORDER BY code"):
        ba = access.book_access(con, b["code"])
        cur = [h["packet_id"] for h in handoffs(con, b["code"]) if h["state"] == "current"]
        books.append({"code": b["code"], "title": b["title"], "stage": b["stage"], "stage_source": b["stage_source"],
                      "folders": ba["folders"]["state"], "access": ba["review_task"]["text"], "current_packets": cur})
    data = {"generated_at": now(), "generated_by": f"Book Command Center {__version__}",
            "rule": "This catalog lists books. A listing is not access: only a packet's files are supplied.", "books": books}
    (root / "catalog.json").write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    L = ["# BCC catalog for cloud AIs", "", f"_Generated {data['generated_at']}. {data['rule']}_", "",
         "| Code | Book | Stage | Folders | Access | Current packets |", "|---|---|---|---|---|---|"]
    for x in books:
        stage = x["stage"] + ("" if (x["stage_source"] or "").startswith("confirmed") else " (unconfirmed)")
        L.append(f"| {x['code']} | {x['title']} | {stage} | {x['folders']} | {x['access']} | {', '.join(x['current_packets']) or '—'} |")
    (root / "BCC CATALOG.md").write_text("\n".join(L) + "\n", encoding="utf-8")


# ---------------------------------------------------------------- space
def folder_size(cfg) -> int:
    root = handoff_root(cfg)
    if not root.is_dir():
        return 0
    return sum(p.stat().st_size for p in root.rglob("*") if p.is_file())


def clear_outdated_files(con, cfg, who="Jason") -> dict:
    """Jason's choice, to save Dropbox space: removes the copied files (originals and text) from packets that are out
    of date. Each packet keeps its READ ME, packet.json (every fingerprint) and book record, so work done from it
    can still be traced. Only the program's own copies inside the handoff folder are touched."""
    root = handoff_root(cfg).resolve()
    n, freed, stuck = 0, 0, 0
    for h in con.execute("SELECT * FROM handoffs WHERE state='outdated' AND files_cleared IS NULL").fetchall():
        folder = Path(h["path"]).resolve()
        if root not in folder.parents:
            continue
        left = False
        for sub in ("originals", "text"):
            d = folder / sub
            if d.is_dir():
                size = lambda: sum(p.stat().st_size for p in d.rglob("*") if p.is_file())
                freed += size()
                shutil.rmtree(d, ignore_errors=True)
                if d.exists():                   # a file open in Word, for example: tried again next time
                    left, freed = True, freed - size()
        if left:
            stuck += 1
            continue
        try:
            (folder / "FILES REMOVED.txt").write_text(
                f"The copied files of {h['packet_id']} were removed on {now()} to save space, because the packet is out of "
                "date. packet.json still lists every file and fingerprint it carried.\n", encoding="utf-8")
        except OSError:
            pass
        con.execute("UPDATE handoffs SET files_cleared=? WHERE id=?", (now(), h["id"]))
        n += 1
    log(con, who, "cleared out-of-date packet files", str(root), after=f"{n} packet(s), {freed // (1024 * 1024)} MB",
        note="packet records and fingerprints kept")
    con.commit()
    return {"packets": n, "freed_mb": round(freed / (1024 * 1024), 1), "in_use": stuck}


# ---------------------------------------------------------------- retrieval tests
def create_retrieval_test(con, cfg, ais, who="Jason") -> dict:
    ais = [a.strip() for a in ais if a.strip()]
    if not ais:
        raise ValueError("Name at least one AI to test")
    root = _ensure_root(cfg)
    token = f"BCC-{secrets.token_hex(2).upper()}-{secrets.choice(WORDS).upper()}"
    (root / "RETRIEVAL TEST.txt").write_text(
        f"Book Command Center retrieval test, made {now()}.\n\nIf you are an AI reading this file, report this code "
        f"exactly:\n\n    {token}\n\nThis proves you can open files in this folder. Nothing else is needed.\n", encoding="utf-8")
    # an older test still waiting for an answer can't be answered any more: its code is no longer in the file
    con.execute("UPDATE access_tests SET result='replaced', checked_at=? WHERE result IS NULL", (now(),))
    for a in ais:
        con.execute("INSERT INTO access_tests(ai,folder,token,created) VALUES(?,?,?,?)", (a, str(root), token, now()))
    log(con, who, "made retrieval test", str(root), after=", ".join(ais))
    con.commit()
    return {"token_file": str(root / "RETRIEVAL TEST.txt"), "ais": ais}


def record_retrieval(con, test_id, reported, who="Jason"):
    t = con.execute("SELECT * FROM access_tests WHERE id=?", (test_id,)).fetchone()
    if not t:
        raise ValueError("No such test")
    ok = t["token"].lower() in (reported or "").lower()
    con.execute("UPDATE access_tests SET reported=?, result=?, checked_at=? WHERE id=?",
                (reported, "passed" if ok else "failed", now(), test_id))
    log(con, who, "retrieval test " + ("passed" if ok else "failed"), t["ai"], after=reported)
    con.commit()
    return ok


def retrieval_tests(con):
    return con.execute("SELECT * FROM access_tests ORDER BY id DESC").fetchall()
