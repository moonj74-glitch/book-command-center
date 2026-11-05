"""The dashboard: a small web page that runs only on this computer (127.0.0.1)."""
from __future__ import annotations

import html
import json
import os
import secrets
import socket
import threading
import traceback
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from http.cookies import SimpleCookie

from . import access, api, assign, clearance, handoff, logic, seed
from .db import STAGES, meta_get
from .scan import scan

TOKEN = secrets.token_hex(16)
SESSION = secrets.token_urlsafe(32)
BOOTSTRAP = secrets.token_urlsafe(32)
AUTH_PAGE = '''<!doctype html><html><head><meta charset="utf-8"><title>Open Book Command Center</title></head>
<body><h1>Book Command Center</h1><p>Open this dashboard using the link in the Book Command Center launcher window.</p>
<form method="post" action="/session"><label>Launcher access key <input type="password" name="key" autocomplete="off"></label><button>Open dashboard</button></form>
<script>const key=location.hash.slice(1); history.replaceState(null,'','/'); if(key){const f=document.querySelector('form');f.elements.key.value=key;f.submit();}</script></body></html>'''
SRC_OPTS = "".join(f"<option>{html.escape(x)}</option>" for x in logic.DECISION_SOURCES)
LOCK = threading.Lock()

CSS = """
:root{--bg:#f6f4ef;--card:#fff;--ink:#1f2a37;--muted:#64707d;--line:#e3ded3;--accent:#2f5d8a;--ok:#2e7d4f;--warn:#b26a00;--bad:#b3261e;--chip:#eef2f6}
@media (prefers-color-scheme:dark){:root{--bg:#15191e;--card:#1e242b;--ink:#e8ecf1;--muted:#9aa5b1;--line:#2d353e;--accent:#7fb0e0;--ok:#6cc18e;--warn:#f0b35a;--bad:#ff8a80;--chip:#28313b}
button,.btn{color:#0f1419!important}button.light{color:var(--ink)!important}.msg{background:#1d3326;border-color:#2e5a3e;color:#cfe9d8}.err{background:#3a1f1c;border-color:#6b2b25;color:#f6d0cb}}
a{color:var(--accent)}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 "Segoe UI",system-ui,sans-serif}
header{background:var(--card);border-bottom:1px solid var(--line);padding:12px 24px;display:flex;gap:18px;align-items:center;flex-wrap:wrap;position:sticky;top:0;z-index:2}
header b{font-size:17px}nav a{margin-right:14px;color:var(--accent);text-decoration:none;font-weight:600}
main{max-width:1250px;margin:0 auto;padding:20px 24px 60px}h1{font-size:24px;margin:8px 0 4px}h2{font-size:18px;margin:26px 0 8px}
.muted{color:var(--muted)}.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px 16px;margin:10px 0}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(270px,1fr));gap:10px}
.book{display:block;text-decoration:none;color:inherit}.book:hover{border-color:var(--accent)}
.code{font-weight:700;color:var(--accent);margin-right:6px}
.chip{display:inline-block;background:var(--chip);border-radius:20px;padding:1px 9px;font-size:12px;margin:2px 4px 2px 0;white-space:nowrap}
.ok{color:var(--ok)}.warn{color:var(--warn)}.bad{color:var(--bad)}
table{width:100%;border-collapse:collapse;background:var(--card);border:1px solid var(--line);border-radius:10px;overflow:hidden}
th,td{text-align:left;padding:7px 10px;border-bottom:1px solid var(--line);vertical-align:top;font-size:14px}th{background:var(--chip);font-weight:600}
td.path{font-size:12px;color:var(--muted);word-break:break-all}
button,.btn{background:var(--accent);color:#fff;border:0;border-radius:6px;padding:6px 12px;font:inherit;font-size:14px;cursor:pointer;text-decoration:none;display:inline-block}
button.light{background:var(--chip);color:var(--ink)}input,select,textarea{font:inherit;padding:5px 8px;border:1px solid var(--line);border-radius:6px;background:var(--card);color:var(--ink)}
form.inline{display:inline}.msg{background:#e7f3ec;border:1px solid #b9dcc6;color:#1d4d31;padding:10px 14px;border-radius:8px;margin:10px 0}
.err{background:#fbe9e7;border-color:#f3b8b2;color:#7a1a12}.snip{font-size:13px;color:var(--muted)}mark{background:#ffe9a8;color:#222}
.small{font-size:12px}details summary{cursor:pointer;color:var(--accent)}
"""

e = lambda s: html.escape("" if s is None else str(s))


def page(title, body, msg=None, err=None):
    last = meta_get(_con, "last_scan", "never")
    flash = (f'<div class="msg">{e(msg)}</div>' if msg else "") + (f'<div class="msg err">{e(err)}</div>' if err else "")
    return f"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{e(title)} · Book Command Center</title><style>{CSS}</style></head><body>
<header><b>📚 Book Command Center</b><nav><a href="/">Books</a><a href="/flags">Flags</a><a href="/decide">Needs a decision</a>
<a href="/search">Search</a><a href="/folders">Folders</a><a href="/handoffs">Handoffs</a><a href="/physical">Physical lookups</a><a href="/cleanup">Cleanup list</a><a href="/log">History</a></nav>
<span class="muted small">Last scan: {e(last)}</span>
{form('scan', 'Scan folders now', light=True)}{form('export', 'Export catalog', light=True)}</header>
<main>{flash}{body}</main></body></html>"""


def form(action, label, light=False, **fields):
    hidden = "".join(f'<input type="hidden" name="{e(k)}" value="{e(v)}">' for k, v in fields.items())
    return (f'<form class="inline" method="post" action="/act"><input type="hidden" name="token" value="{TOKEN}">'
            f'<input type="hidden" name="action" value="{e(action)}">{hidden}<button class="{"light" if light else ""}">{e(label)}</button></form>')


def home(msg=None, err=None):
    allflags = logic.flags(_con)
    groups = {}
    for b in _con.execute("SELECT * FROM books ORDER BY pilot DESC, COALESCE(catalog_no,999), title"):
        groups.setdefault(b["stage"], []).append(b)
    nd = sum(1 for f in allflags if f["kind"] == "needs-decision")
    warn = sum(1 for f in allflags if f["level"] == "warn")
    out = []
    if not groups and seed.seed_missing():
        out.append("<div class='card warn'><b>No books yet.</b> " + e(seed.SEED_MISSING_NOTE.format(path=seed.seed_path())) + "</div>")
    out += [f"<h1>Books</h1><p class='muted'>{warn} open flags · {nd} files need a decision. "
           "Stages marked <i>imported</i> come from the Oct 5 Book Catalog and wait for your confirmation. "
           "</p>"]
    pilots = [b for bs in groups.values() for b in bs if b["pilot"]]
    order = [("Pilot books", pilots)] + [(st, [b for b in groups.get(st, []) if not b["pilot"]]) for st in STAGES]
    for st, bs in order:
        if not bs:
            continue
        out.append(f"<h2>{e(st)} <span class='muted small'>({len(bs)})</span></h2><div class='grid'>")
        if st.startswith("Pilot"):
            pass
        for b in bs:
            units = logic.book_units(_con, b["code"]) if b["pilot"] or _scanned(b["code"]) else []
            acc = sum(1 for u in units if u["accepted"])
            fl = sum(1 for f in allflags if f["book"] == b["code"] and f["level"] == "warn")
            chips = []
            if b["pilot"]:
                chips.append(f"<span class='chip'>{e(b['stage'])}</span>")
            if not b["stage_source"].startswith("confirmed"):
                chips.append("<span class='chip'>imported stage</span>")
            if units:
                chips.append(f"<span class='chip'>{acc}/{len(units)} parts accepted</span>")
            fst = access.folder_state(_con, b["code"])
            if not fst["ok"]:
                chips.append(f"<span class='chip warn'>{e(fst['state'])}</span>")
            elif not units:
                chips.append("<span class='chip'>no parts found yet</span>")
            if fl:
                chips.append(f"<span class='chip warn'>{fl} flags</span>")
            out.append(f"<a class='card book' href='/book/{e(b['code'])}'><span class='code'>{e(b['code'])}</span>"
                       f"<b>{e(b['title'])}</b><div>{''.join(chips)}</div></a>")
        out.append("</div>")
    return page("Books", "".join(out), msg, err)


def _scanned(code):
    return _con.execute("SELECT 1 FROM files WHERE book=? OR folder_book=? LIMIT 1", (code, code)).fetchone() is not None


def book_page(code, msg=None, err=None):
    b = _con.execute("SELECT * FROM books WHERE code=?", (code,)).fetchone()
    if not b:
        return page("Not found", "<p>No such book.</p>")
    units = logic.book_units(_con, code)
    fl = logic.flags(_con, code)
    stage_opts = "".join(f"<option {'selected' if s == b['stage'] else ''}>{e(s)}</option>" for s in STAGES)
    out = [f"<h1><span class='code'>{e(code)}</span>{e(b['title'])}</h1>",
           f"<p class='muted'>{e(b['subtitle'] or '')}</p>",
           f"<div class='card'><b>Stage:</b> {e(b['stage'])} <span class='muted'>({e(b['stage_source'])}, {e(b['stage_date'])})</span>"
           f"<form method='post' action='/act' style='margin-top:8px'><input type='hidden' name='token' value='{TOKEN}'>"
           f"<input type='hidden' name='action' value='stage'><input type='hidden' name='code' value='{e(code)}'>"
           f"<select name='stage'>{stage_opts}</select> <input name='note' placeholder='Note (optional)' size='30'> "
           f"<button>Confirm stage</button></form>"
           f"<p class='small muted'>Only your explicit instruction sets the stage. A finished draft, cover or review packet does not move a book.</p>"
           f"<b>Working folder (iCloud):</b> {e(b['working'] or '—')}<br><b>Dropbox Moon Book:</b> {e(b['dropbox'] or '—')}</div>"]
    out.append(_book_access_section(code))
    if not units:
        sb = _cfg.get("scan_books")
        why = (f"{code} is not in <code>scan_books</code> in config.json." if sb != "all" and code not in (sb or [])
               else e(access.folder_state(_con, code)["text"]) if not access.folder_state(_con, code)["ok"]
               else "Its folders were scanned, but no chapter or manuscript files were recognized. See <a href='/decide'>Needs a decision</a>.")
        out.append(f"<p class='muted'>No parts found for this book. {why}</p>")
    else:
        out.append("<h2>Parts</h2><table><tr><th>Part</th><th>Accepted file</th><th>Newest file found</th><th>Status</th><th></th></tr>")
        for u in units:
            a, n = u["accepted"], u["newest"]
            cls = {"accepted": "ok", "newer file than accepted": "warn"}.get(u["status"], "muted")
            out.append(f"<tr><td><b>{e(u['label'])}</b><br><span class='small muted'>{e(u['title'] or '')}</span></td>"
                       f"<td>{e(a['src_name']) + '<br><span class=small>accepted ' + e(a['accepted_at'][:16]) + '</span>' if a else '—'}</td>"
                       f"<td>{e(n['name']) + '<br><span class=small>' + e(logic.fmt_time(n['mtime'])) + ' · ' + e(n['root_kind']) + (' · ' + str(n['words']) + ' words' if n['words'] else '') + '</span>' if n else '<span class=muted>no draft file</span>'}</td>"
                       f"<td class='{cls}'>{e(u['status'])}<br><span class='small muted'>{len(u['candidates'])} candidate file(s)</span></td>"
                       f"<td><a class='btn' href='/book/{e(code)}/{e(u['unit'])}'>Open</a></td></tr>")
        out.append("</table>")
    ls = _con.execute("SELECT * FROM listings WHERE code=?", (code,)).fetchall()
    if ls:
        out.append("<h2>Editions and stores</h2><table><tr><th>Format</th><th>Store</th><th>Status</th><th>ID / link</th><th>Next action</th><th>Evidence</th></tr>")
        for l in ls:
            out.append(f"<tr><td>{e(l['format'])}</td><td>{e(l['destination'])}</td><td><b>{e(l['status'])}</b></td>"
                       f"<td class='small'>{e(l['platform_id'])}</td><td class='small'>{e(l['next_action'])}</td>"
                       f"<td class='small muted'>{e(l['evidence_date'])} · {e(l['source'])}</td></tr>")
        out.append("</table>")
    exp = logic.expected_parts(_con, code)
    out.append("<h2>Chapter list</h2><div class='card'><p class='small muted'>The parts this book must contain, in reading order. "
               "Without it, no check can be certified complete. Example: <code>FM, INT, C1-C15, IL1, CON</code></p>"
               f"<form method='post' action='/act'><input type='hidden' name='token' value='{TOKEN}'><input type='hidden' name='action' value='parts'>"
               f"<input type='hidden' name='code' value='{e(code)}'><input name='spec' size='60' value='{e(', '.join(exp))}' placeholder='INT, C1-C15, CON'> "
               f"<button>Save chapter list</button></form></div>")
    out.append("<h2>Publishing Checker</h2><div class='card'>"
               "<p class='small muted'>Builds the checker's manifest from the parts you have accepted, in chapter-list order. "
               "A result is <b>certified</b> only when the text matches <i>and</i> every part on the chapter list was included. "
               "Even then it is a text comparison, not publication approval.</p>"
               f"{form('manifest', 'Build manifest', code=code)} {form('check', 'Run Publishing Checker', light=True, code=code)}")
    chk, st = logic.latest_check(_con, code)
    for c in _con.execute("SELECT * FROM checks WHERE code=? ORDER BY id DESC LIMIT 5", (code,)):
        tag = ""
        if c["stale_at"]:
            tag = f" <span class='warn'>· out of date ({e(c['stale_reason'])})</span>"
        elif chk and c["id"] == chk["id"] and st["state"] == "stale":
            tag = f" <span class='warn'>· out of date ({e(st['why'])})</span>"
        cov = logic.check_coverage(c)
        if c["certified"] and cov == "full":
            cert, cls = " <span class='ok'>· certified complete (full pass)</span>", "ok"
        elif c["certified"]:
            cert, cls = (" <span class='warn'>· marked certified before coverage was recorded; the report shows "
                         + ("limited coverage, so this is NOT a full pass" if cov == "limited" else "no readable result line, so open the report to confirm") + "</span>"), "warn"
        elif cov == "limited":
            cert, cls = " <span class='warn'>· limited coverage: NOT certified</span>", "warn"
        else:
            cert, cls = "", ("bad" if not str(c["result"]).startswith("NOT RUN") else "muted")
        probs = json.loads(c["problems"] or "[]")
        out.append(f"<div class='small'>{e(c['at'])}: <b class='{cls}'>{e(c['result'])}</b>{cert}{tag}"
                   + (f"<br><span class='muted'>Incomplete because: {e('; '.join(probs))}</span>" if probs else "")
                   + f"<br><span class='muted'>{e(c['report_path'])}</span></div>")
    out.append("</div>")
    sm = clearance.summary(_con, code)
    verdict = f"<b class='{_vclass(sm)}'>{e(clearance.STATE_TEXT[sm['state']])}</b>"
    out.append(f"<h2>Finishing and source clearance</h2><div class='card'>{verdict} "
               f"<a href='/book/{e(code)}/issues'>Open the issue list ({sm['open']} open of {sm['total']})</a>"
               + _blocker_list(sm)
               + "<div class='small muted'>" + " · ".join(f"{e(k)}: {v}" for k, v in sm["by_category"].items()) + "</div></div>")
    warn = [f for f in fl if f["level"] == "warn"]
    info = [f for f in fl if f["level"] != "warn"]
    if warn or info:
        out.append(f"<h2>Flags ({len(warn)} to look at, {len(info)} for information)</h2>")
        out.append(flag_table(warn + info))
    files = _con.execute("SELECT * FROM files WHERE (book=? OR folder_book=?) AND present=1 ORDER BY role, rel", (code, code)).fetchall()
    if files:
        out.append(f"<h2>All files ({len(files)})</h2><details><summary>Show every file the scan found, grouped by role</summary>")
        out.append(file_table(files))
        out.append("</details>")
    return page(b["title"], "".join(out), msg, err)


def _post(action, inner, **hidden):
    h = "".join(f"<input type='hidden' name='{e(k)}' value='{e(v)}'>" for k, v in hidden.items())
    return (f"<form method='post' action='/act' class='small' style='margin:6px 0'><input type='hidden' name='token' value='{TOKEN}'>"
            f"<input type='hidden' name='action' value='{e(action)}'>{h}{inner}</form>")


ACC_CLASS = {"readable": "ok", "verified": "ok", "found": "ok", "ready": "ok"}


def _book_access_section(code):
    out = ["<h2>Folders, access and authority</h2><div class='card'>"]
    fs = access.folder_state(_con, code)
    out.append(f"<b>Folders:</b> <span class='{'ok' if fs['state'] == 'verified' else 'warn'}'>{e(fs['state'])}</span> "
               f"<span class='small muted'>{e(fs['text'])}</span><ul>")
    for f in access.folders(_con, code):
        out.append(f"<li class='small'>{e(f['root_kind'])}: {e(f['rel'])} · <span class='{ACC_CLASS.get(f['state'], 'warn')}'>{e(f['state'])}</span>"
                   f" <span class='muted'>({e(f['origin'])}{', checked ' + e(f['checked_at'][:16]) if f['checked_at'] else ''})</span> "
                   + _post("folder_retire", "<button class='light'>Remove from register</button>", folder=f["id"]).replace("<form", "<form style='display:inline'") + "</li>")
    out.append("</ul>")
    for p in access.open_proposals(_con, code):
        out.append(_post("proposal", f"<span class='warn'>Folder check suggests:</span> {e(p['root_kind'])}: <b>{e(p['rel'])}</b> "
                         f"<span class='muted'>({e(p['strength'])}: {e(p['reason'])})</span> "
                         "<button name='choice' value='add'>Add to this book</button> <button class='light' name='choice' value='reject'>Not this book</button>",
                         proposal=p["id"]))
    out.append(_post("folder_add", "Add a folder: <select name='root'><option value='icloud'>iCloud Drive</option>"
                     "<option value='dropbox'>Dropbox Moon Book</option></select> <input name='rel' size='45' placeholder='Folder path inside it'> "
                     "<input name='note' size='20' placeholder='Note'> <button class='light'>Add</button>", code=code))
    out.append("<div style='margin-top:10px'><b>Access by task</b> <span class='small muted'>(what each kind of work needs, "
               "and whether it can actually be read)</span>")
    for task, label in access.TASKS.items():
        smy = access.task_materials(_con, code, task)["summary"]
        out.append(f"<div class='small'>{e(label)}: <span class='{ACC_CLASS.get(smy['state'], 'warn')}'>{e(smy['state'])}</span> · {e(smy['text'])}"
                   + ("<details><summary>Unavailable items (" + str(len(smy["unavailable"])) + ")</summary><ul>"
                      + "".join(f"<li>{e(x)}</li>" for x in smy["unavailable"]) + "</ul></details>" if smy["unavailable"] else "")
                   + "</div>")
    out.append("</div>")
    na = access.next_action(_con, code)
    out.append(f"<div style='margin-top:10px'><b>Next authorized action:</b> "
               + (f"{e(na['text'])}{' (assigned to ' + e(na['assigned_to']) + ')' if na['assigned_to'] else ''} "
                  f"<span class='small muted'>set {e(na['set_at'][:16])}</span>" if na else "<span class='muted'>none: AIs are told to ask you first</span>")
               + _post("next_set", "<input name='text' size='55' placeholder='What the AIs are authorized to do next'> "
                       "<input name='assigned_to' size='12' placeholder='Assigned to'> <button>Authorize</button>", code=code)
               + (_post("next_clear", "<input name='note' size='30' placeholder='Note'> <button class='light'>Clear</button>", code=code) if na else "")
               + "</div>")
    hl = access.holds(_con, code)
    out.append("<div style='margin-top:10px'><b>Holds:</b> " + ("<span class='muted'>none</span>" if not hl else "")
               + "<ul>" + "".join(f"<li class='small'>{e(h['unit'] or 'Whole book')}: {e(h['text'])} <span class='muted'>({e(h['set_at'][:10])})</span>"
                                  + _post("hold_clear", "<input name='note' size='20' placeholder='Why cleared'> <button class='light'>Clear hold</button>",
                                          hold=h["id"]).replace("<form", "<form style='display:inline'") + "</li>" for h in hl) + "</ul>"
               + _post("hold_set", "<input name='unit' size='6' placeholder='Part'> <input name='text' size='50' placeholder='What must not change'> "
                       "<button class='light'>Add hold</button>", code=code) + "</div>")
    hs = handoff.handoffs(_con, code)
    out.append("<div style='margin-top:10px'><b>Handoff packets for cloud AIs:</b><ul>")
    for h in hs[:8]:
        ck = handoff.check(_con, h)
        out.append(f"<li class='small'><b>{e(h['packet_id'])}</b> {e(h['task'])} · {e(h['created'][:16])} · "
                   + ("<span class='ok'>current</span>" if ck["current"] else f"<span class='warn'>OUTDATED: {e(ck['why'])}</span>")
                   + f" <span class='muted'>{e(h['path'])}</span></li>")
    out.append("</ul>" + _post("handoff_make", "Make a packet for: <select name='task'>"
                               + "".join(f"<option value='{k}'>{e(v)}</option>" for k, v in access.TASKS.items())
                               + "</select> <input name='assigned_to' size='12' placeholder='For which AI'> <input name='note' size='25' placeholder='Note'> "
                               "<label class='small'><input type='checkbox' name='force' value='1'> new one even if nothing changed</label> "
                               "<button>Make packet</button>", code=code)
               + f"<div class='small muted'>Packets go to {e(_cfg['_handoffs'])}. AIs on this PC can also read the book at "
                 f"<a href='/api/book/{e(code)}'>/api/book/{e(code)}</a>.</div></div></div>")
    out.append(_assignments_section(code))
    return "".join(out)


def _assignments_section(code):
    """Assignments (Jason's) and work receipts (the AIs'), with BCC's check and Jason's decision kept apart."""
    rows = assign.assignments(_con, code)
    out = ["<h2>Assignments and work receipts</h2><div class='card'><p class='small muted'>An assignment records the exact prompt, "
           "inputs and rules given to one AI. Its work receipt is <b>received</b>, then <b>validated</b> by BCC's own check "
           "(inputs unchanged, every page proven read for a review), and only you <b>accept</b> the result.</p>"]
    for a in rows[:12]:
        scope = a["scope"] if isinstance(a["scope"], str) else ", ".join(a["scope"])
        out.append(f"<div class='small' style='margin:8px 0'><b>A{a['assignment']}</b> {e(a['ai'])} · {e(a['task'])} · {e(scope)}"
                   f"{' · round ' + str(a['round']) if a['round'] else ''} · <b>{e(a['state'])}</b> · {e(a['created'][:16])} "
                   f"<a href='/api/assignment/{a['assignment']}'>card</a>"
                   + (_post("handoff_make", "<button class='light'>Packet for this assignment</button>", code=code,
                            assignment=a["assignment"]).replace("<form", "<form style='display:inline'") if a["state"] == "open" else "")
                   + (_post("assign_withdraw", "<button class='light'>Withdraw</button>", assignment=a["assignment"])
                      .replace("<form", "<form style='display:inline'") if a["state"] == "open" else ""))
        for rr in a["receipts"]:
            v = assign.receipt_view(_con, rr["receipt"])
            probs = v["validation"].get("problems") or []
            cov = v["validation"].get("coverage") or {}
            now_st = v["now"]["state"]
            out.append(f"<div style='margin-left:18px'>R{rr['receipt']} · <span class='{'ok' if v['state'] == 'validated' else 'bad'}'>{e(v['state'])}</span>"
                       + (f" · coverage {'complete' if cov.get('complete') else 'partial'}{' (declared)' if cov.get('declared_only') else ''}" if cov else "")
                       + (f" · <span class='warn'>{e(now_st)}: {e('; '.join(v['now']['changed_inputs'])[:200])}</span>" if now_st == "stale" else "")
                       + (f"<br><span class='warn'>{e('; '.join(probs)[:400])}</span>" if probs else "")
                       + f" · your decision: <b>{e(v['jason']['state'])}</b>"
                       + (_post("receipt_decide", "<input name='note' size='22' placeholder='Note'> <button name='choice' value='accept'>Accept result</button> "
                                "<button class='light' name='choice' value='decline'>Decline</button>", receipt=rr["receipt"])
                          .replace("<form", "<form style='display:inline'") if v["state"] == "validated" and v["jason"]["state"] == "pending" else "")
                       + "</div>")
        out.append("</div>")
    rounds = _con.execute("SELECT id, kind FROM rounds WHERE code=? ORDER BY id", (code,)).fetchall()
    out.append(_post("assign_make", "<b>Assign work:</b> AI <input name='ai' size='12' required> Task <select name='task'>"
                     + "".join(f"<option value='{k}'>{e(v)}</option>" for k, v in access.TASKS.items()) + "</select> "
                     "Parts <input name='scope' size='12' placeholder='blank = whole book'> Round <select name='round'><option value=''>none</option>"
                     + "".join(f"<option value='{r['id']}'>{r['id']}: {e(r['kind'])}</option>" for r in rounds) + "</select> "
                     "<input name='purpose' size='20' placeholder='Purpose'><br><textarea name='prompt' rows='4' style='width:100%' "
                     "placeholder='The exact prompt the AI receives' required></textarea><br>"
                     "<label class='small'><input type='checkbox' name='repeat' value='1'> deliberate repeat (an independent rerun of the same work)</label> "
                     "<button>Assign</button>", code=code))
    out.append("</div>")
    return "".join(out)


def folders_page(msg=None, err=None):
    out = ["<h1>Folders</h1><p class='muted'>The register of each book's folders. The folder check only lists folder names "
           "(it downloads nothing and changes nothing) and suggests folders for you to confirm.</p>",
           "<div class='card'>" + form("folder_check", "Run the folder check") + "</div>"]
    lc = access.last_folder_check(_con)
    if lc:
        out.append(f"<p class='small muted'>Last check: {e(lc['at'])}. Roots found: "
                   + ", ".join(f"{e(k)} {'yes' if v else '<b class=warn>NO</b>'}" for k, v in lc["roots"].items()) + "</p>")
    props = access.open_proposals(_con)
    out.append(f"<h2>Suggestions waiting for you ({len(props)})</h2>")
    for p in props:
        b = _con.execute("SELECT title FROM books WHERE code=?", (p["code"],)).fetchone()
        out.append("<div class='card'>" + _post("proposal", f"<b>{e(p['code'])}</b> {e(b['title'])} ← {e(p['root_kind'])}: <b>{e(p['rel'])}</b> "
                   f"<span class='muted'>({e(p['strength'])}: {e(p['reason'])})</span><br><input name='note' size='30' placeholder='Note'> "
                   "<button name='choice' value='add'>Add to this book</button> <button class='light' name='choice' value='reject'>Not this book</button>",
                   proposal=p["id"]) + "</div>")
    rows = []
    for b in _con.execute("SELECT * FROM books ORDER BY code"):
        fs = access.folder_state(_con, b["code"])
        rows.append(f"<tr><td><a href='/book/{e(b['code'])}'>{e(b['code'])}</a></td><td>{e(b['title'])}</td>"
                    f"<td class='{'ok' if fs['state'] == 'verified' else 'warn'}'>{e(fs['state'])}</td><td class='small'>{e(fs['text'])}</td></tr>")
    out.append("<h2>Every book</h2><table><tr><th>Code</th><th>Book</th><th>Folders</th><th>Detail</th></tr>" + "".join(rows) + "</table>")
    if lc and lc.get("unmatched_icloud"):
        out.append(f"<h2>iCloud folders not matched to any book ({len(lc['unmatched_icloud'])})</h2><p class='small muted'>"
                   "Some may be books that aren't registered yet; others aren't books at all.</p><ul>"
                   + "".join(f"<li class='small'>{e(d)}</li>" for d in lc["unmatched_icloud"]) + "</ul>")
    return page("Folders", "".join(out), msg, err)


def handoffs_page(msg=None, err=None):
    out = [f"<h1>Handoffs for cloud AIs</h1><p class='muted'>Packets are written to <b>{e(_cfg['_handoffs'])}</b>. "
           "A connection being available doesn't prove an AI can open that folder, so test each AI first.</p>"]
    out.append("<h2>Retrieval test</h2><div class='card'>" + _post(
        "rtest_make", "AIs to test: <input name='ais' size='50' value='ChatGPT, Perplexity, Claude'> <button>Write the test file</button>")
        + "<div class='small muted'>This writes <i>RETRIEVAL TEST.txt</i> into the handoff folder. Ask each AI to open it and report the code, "
          "then paste exactly what it said below.</div></div>")
    for t in handoff.retrieval_tests(_con)[:20]:
        res = t["result"]
        out.append(f"<div class='card small'><b>{e(t['ai'])}</b> · test made {e(t['created'][:16])} · "
                   + ("<span class='muted'>replaced by a newer test before it was answered</span>" if res == "replaced" else
                      f"<b class='{'ok' if res == 'passed' else 'bad'}'>{e(res)}</b> ({e(t['checked_at'][:16])}): “{e(t['reported'])}”" if res
                      else _post("rtest_record", "What it reported: <input name='reported' size='40'> <button>Record</button>", test=t["id"])
                      .replace("<form", "<form style='display:inline'")) + "</div>")
    out.append("<h2>Work receipts from cloud AIs</h2><div class='card'>" + _post(
        "receipts_import", "<button>Import work receipts</button> <span class='muted'>from the <i>receipts</i> subfolder of the handoff "
        "folder. Each is checked against its assignment; files are then moved to <i>imported</i> or <i>not recorded</i>.</span>") + "</div>")
    hs = handoff.handoffs(_con)
    n_old = sum(1 for h in hs if h["state"] != "current" and not h["files_cleared"])
    out.append(f"<p class='small muted'>The handoff folder holds {handoff.folder_size(_cfg) / (1024 * 1024):.0f} MB.</p>"
               + (_post("handoff_clear", f"<button class='light'>Clear the copied files of {n_old} out-of-date packet(s)</button> "
                        "<span class='muted'>Keeps each packet's READ ME and fingerprints, so earlier work stays traceable.</span>")
                  if n_old else ""))
    out.append(f"<h2>Packets ({len(hs)})</h2><table><tr><th>Packet</th><th>Book</th><th>Task</th><th>Made</th><th>State</th><th>Folder</th></tr>")
    for h in hs:
        ck = handoff.check(_con, h)
        out.append(f"<tr><td><b>{e(h['packet_id'])}</b></td><td><a href='/book/{e(h['code'])}'>{e(h['code'])}</a></td><td>{e(h['task'])}</td>"
                   f"<td class='small'>{e(h['created'][:16])}</td><td class='{'ok' if ck['current'] else 'warn'}'>"
                   f"{'current' if ck['current'] else 'OUTDATED: ' + e(ck['why'])}"
                   + (f"<br><span class='muted small'>copied files cleared {e(h['files_cleared'][:16])}</span>" if h["files_cleared"] else "")
                   + f"</td><td class='path'>{e(h['path'])}</td></tr>")
    out.append("</table>")
    return page("Handoffs", "".join(out), msg, err)


def unit_page(code, unit, msg=None, err=None):
    units = {u["unit"]: u for u in logic.book_units(_con, code)}
    u = units.get(unit)
    if not u:
        return page("Not found", "<p>No such part.</p>")
    a = u["accepted"]
    out = [f"<p><a href='/book/{e(code)}'>← {e(code)}</a></p><h1>{e(code)} · {e(u['label'])}</h1>"]
    held = [h for h in access.holds(_con, code) if not h["unit"] or h["unit"] == unit or unit == "M"]
    if held:
        out.append("<div class='card'><b class='warn'>On hold:</b> " + "; ".join(e(h["text"]) for h in held)
                   + " <span class='small muted'>Accepting a new version needs the 'accept despite the hold' box.</span></div>")
    if a:
        out.append(f"<div class='card'><b class='ok'>Accepted:</b> {e(a['src_name'])} · {e(a['accepted_at'])} by {e(a['by'])}<br>"
                   f"<span class='small'>Decision: {e(a['decision_source'] or '')} · Scope: {e(a['scope'] or '')} · Note: {e(a['evidence'])}</span><br>"
                   f"<span class='small muted'>Fingerprint (sha256): {e(a['sha256'])}</span><br><span class='small muted'>Vault copy: {e(a['vault_path'])}</span><br>"
                   f"<span class='small muted'>First line (used as the checker heading): {e(a['first_line'])}</span><br>"
                   f"{form('unaccept', 'Withdraw acceptance', light=True, code=code, unit=unit)}</div>")
    else:
        out.append("<div class='card'>No version of this part has been accepted yet. Accepting copies that exact file into the program's vault, so the accepted text is kept even if the original changes.</div>")
    out.append("<h2>Candidate files</h2><p class='small muted'>Newest first. The program never decides which one is final: you do.</p><table>"
               "<tr><th>File</th><th>Where</th><th>Modified</th><th>Words</th><th>Version / tags</th><th>Accept</th></tr>")
    for f in sorted(u["candidates"], key=lambda f: -(f["mtime"] or 0)):
        same = a and f["sha256"] == a["sha256"]
        tags = ", ".join(json.loads(f["tags"] or "[]"))
        out.append(f"<tr><td><b>{e(f['name'])}</b>{' <span class=ok>(this is the accepted one)</span>' if same else ''}"
                   f"<div class='snip'>{e((f['first_line'] or '')[:160]) if f['first_line'] else ('online-only: listed, not read' if (f['fp_method'] or '').startswith('cloud') else '')}</div></td>"
                   f"<td class='path'>{e(f['root_kind'])}<br>{e(f['rel'])}</td><td class='small'>{e(logic.fmt_time(f['mtime']))}</td>"
                   f"<td>{e(f['words'] or '')}</td><td class='small'>{e(f['version_label'] or '')} {e(tags)}"
                   f"{'<br>copy (' + str(f['copy_no']) + ')' if f['copy_no'] else ''}</td><td>"
                   f"<form method='post' action='/act'><input type='hidden' name='token' value='{TOKEN}'>"
                   f"<input type='hidden' name='action' value='accept'><input type='hidden' name='file_id' value='{f['id']}'>"
                   f"<select name='decision_source' class='small'>{SRC_OPTS}</select><br>"
                   f"<input name='scope' value='Full text of this part' size='22' title='What this acceptance covers'><br>"
                   f"<input name='evidence' placeholder='Note: why / which chat or round' size='22'> "
                   + (f"<br><label class='small warn'><input type='checkbox' name='despite_hold' value='1'> accept despite the hold</label><br>" if held else "")
                   + "<button>Accept</button></form></td></tr>")
    out.append("</table>")
    others = [f for f in u["files"] if f not in u["candidates"]]
    if others:
        out.append("<h2>Related files</h2><p class='small muted'>Research, reviews, audio packs, archives and copies for this part.</p>")
        out.append(file_table(others))
    hist = _con.execute("SELECT * FROM accepted WHERE code=? AND unit=? ORDER BY id DESC", (code, unit)).fetchall()
    if hist:
        out.append("<h2>Acceptance history</h2><table><tr><th>File</th><th>Accepted</th><th>By</th><th>Evidence</th><th>Replaced</th></tr>")
        for h in hist:
            out.append(f"<tr><td>{e(h['src_name'])}</td><td>{e(h['accepted_at'])}</td><td>{e(h['by'])}</td><td>{e(h['evidence'])}</td><td>{e(h['superseded_at'] or '')}</td></tr>")
        out.append("</table>")
    return page(f"{code} {unit}", "".join(out), msg, err)


def _vclass(sm):
    return "ok" if sm["state"] in ("only-physical", "nothing-open") else "warn"


def _blocker_list(sm):
    out = ""
    if sm["review_gaps"]:
        out += ("<div class='small'><b>Review not complete:</b></div><ul>"
                + "".join(f"<li class='small'>{e(x)}</li>" for x in sm["review_gaps"]) + "</ul>")
    work = [x for x in sm["blockers"] if x not in sm["review_gaps"]]
    if work:
        out += ("<div class='small'><b>Still open:</b></div><ul>" + "".join(f"<li class='small'>{e(x)}</li>" for x in work) + "</ul>")
    return out


def issues_page(code, q, msg=None, err=None):
    b = _con.execute("SELECT * FROM books WHERE code=?", (code,)).fetchone()
    if not b:
        return page("Not found", "<p>No such book.</p>")
    cat, stat = (q.get("cat") or [""])[0], (q.get("status") or ["open-only"])[0]
    sm = clearance.summary(_con, code)
    out = [f"<p><a href='/book/{e(code)}'>← {e(code)}</a></p><h1>{e(code)} · Finishing and source clearance</h1>"]
    out.append(f"<div class='card'><b class='{_vclass(sm)}'>{e(clearance.STATE_TEXT[sm['state']])}</b>"
               + _blocker_list(sm)
               + (f"<div class='warn small'>{len(sm['downgraded'])} imported physical request(s) were incomplete and are kept as online checks (marked below).</div>" if sm["downgraded"] else "")
               + f" <a href='/physical?code={e(code)}'>Physical lookups requested ({len(sm['physical'])})</a>"
               + "<div class='small muted'>Importing findings records evidence only. It accepts no chapter, authorizes no repair and changes no stage.</div></div>")
    # import conflicts
    if sm["conflicts"]:
        out.append(f"<h2 class='warn'>Import conflicts ({len(sm['conflicts'])})</h2><p class='small muted'>A later findings file "
                   "gave different content for something already recorded. The existing record is kept until you decide. "
                   "<b>Keep</b> leaves it as it is; <b>Use the new value</b> applies the correction. Both values and your reason stay in the history.</p>")
        for c in sm["conflicts"]:
            out.append(f"<div class='card small'><b>#{c['id']}</b> · {e(c['kind'])} <b>{e(c['target'])}</b> · field <i>{e(c['field'])}</i> · found {e(c['found_at'])}"
                       f"<div>Recorded: <span class='snip'>{e(c['existing'] or '(empty)')}</span></div>"
                       f"<div>New file says: <span class='snip'>{e(c['incoming'] or '(empty)')}</span></div>"
                       f"<form method='post' action='/act'><input type='hidden' name='token' value='{TOKEN}'>"
                       f"<input type='hidden' name='action' value='conflict'><input type='hidden' name='conflict' value='{c['id']}'>"
                       f"Reason <input name='reason' size='50' required> "
                       f"<button name='choice' value='keep' class='light'>Keep recorded</button> "
                       f"<button name='choice' value='correct'>Use the new value</button></form></div>")
    # rounds
    out.append("<h2>Review rounds</h2>")
    for r in sm["rounds"]:
        st = clearance.round_status(_con, r)
        rv = ""
        for n, lst in st["reviews"].items():
            for v in lst:
                pc = ", ".join(json.loads(v["parts_covered"] or "[]"))
                rv += (f"<li class='small'>{e(n)}: {e(v['coverage'] or 'coverage not stated')}{' (' + e(pc) + ')' if pc else ''} · "
                       f"{e(v['file_name'] or '')}{' · sha ' + e(v['file_sha'][:12]) if v['file_sha'] else ''} · {e(v['received'])}</li>")
        status_bits = []
        if st["missing"]:
            status_bits.append(f"<span class='warn'>not received: {e(', '.join(st['missing']))}</span>")
        if st["partial"]:
            status_bits.append("<span class='warn'>partial: " + e("; ".join(f"{k}" + (f" (missing {', '.join(v)})" if v else "") for k, v in st["partial"].items())) + "</span>")
        if st["complete"]:
            status_bits.append(f"<span class='ok'>complete: {e(', '.join(st['complete']))}</span>")
        out.append(f"<div class='card'><b>Round {r['id']}: {e(r['kind'])}</b> <span class='muted small'>{e(r['purpose'] or '')} · opened {e(r['created'])}"
                   f"{' · intake closed ' + e(r['closed']) if r['closed'] else ''}</span>"
                   f"<div class='small'>Manuscript: {e(r['manuscript_name'] or 'not recorded')} {e(r['manuscript_version'] or '')} · "
                   + (f"sha {e(r['manuscript_sha'][:12])} · "
                      + (f"<span class='ok'>{e(clearance.MANUSCRIPT_LINK_TEXT.get(r['manuscript_link']) or '')}</span>"
                         if r["manuscript_link"] in ("stated", "frozen", "confirmed")
                         else f"<span class='warn'>{e(clearance.MANUSCRIPT_LINK_TEXT['matched-unverified'])}</span>")
                      if r["manuscript_sha"] else "<span class='warn'>no fingerprint</span>")
                   + f" · parts: {e(', '.join(st['parts']) or 'not listed')}</div>"
                   + (f"<form method='post' action='/act' class='small'><input type='hidden' name='token' value='{TOKEN}'>"
                      f"<input type='hidden' name='action' value='confirm_ms'><input type='hidden' name='round' value='{r['id']}'>"
                      f"This is the exact file the reviewers received. How you know: <input name='note' size='40' required> "
                      f"<button>Confirm</button></form>"
                      if r["manuscript_sha"] and r["manuscript_link"] not in ("stated", "frozen", "confirmed") else "")
                   + f"<div class='small'>Expected reviewers: {e(', '.join(st['expected']))} · " + " · ".join(status_bits) + "</div>"
                   f"<ul>{rv}</ul>"
                   f"<form method='post' action='/act' class='small'><input type='hidden' name='token' value='{TOKEN}'><input type='hidden' name='action' value='review'>"
                   f"<input type='hidden' name='round' value='{r['id']}'>Record a review: <input name='reviewer' size='10' placeholder='Reviewer'> "
                   f"<input name='file' size='26' placeholder='File name'> <select name='coverage'><option>complete</option><option>partial</option></select> "
                   f"<input name='parts' size='14' placeholder='Parts if partial: C1-C6'> <input name='scope' size='18' placeholder='What was checked'> <button>Save</button></form>"
                   + ("" if r["closed"] else form("close_round", "Close intake (approves nothing)", light=True, round=r["id"])) + "</div>")
    kinds = "".join(f"<option>{e(k)}</option>" for k in clearance.ROUND_KINDS)
    out.append(f"<details><summary>Open a new review round</summary><form method='post' action='/act' class='card'>"
               f"<input type='hidden' name='token' value='{TOKEN}'><input type='hidden' name='action' value='new_round'><input type='hidden' name='code' value='{e(code)}'>"
               f"<select name='kind'>{kinds}</select> <input name='purpose' size='30' placeholder='Purpose'> "
               f"<input name='reviewers' size='40' placeholder='Reviewers, comma separated'> <button>Open round</button>"
               f"<div class='small muted'>The accepted full manuscript (part M) is frozen into the round by its fingerprint.</div></form></details>")
    # import
    out.append(f"<details><summary>Import findings (JSON or CSV from Claude/GPT)</summary><form method='post' action='/act' class='card'>"
               f"<input type='hidden' name='token' value='{TOKEN}'><input type='hidden' name='action' value='import'><input type='hidden' name='code' value='{e(code)}'>"
               f"File on this PC: <input name='path' size='60' placeholder='C:\\Users\\jason\\Downloads\\{e(code)} Mv1 FINDINGS.json'><br>"
               f"or paste: <textarea name='text' rows='5' style='width:100%'></textarea>"
               f"Round (required for CSV): <select name='round'><option value=''>from the file</option>"
               + "".join(f"<option value='{r['id']}'>Round {r['id']}: {e(r['kind'])}</option>" for r in sm["rounds"]) + "</select> "
               f"<button>Import</button>"
               f"<div class='small muted'>Format: docs/Findings-Import-Format.md. Importing the same findings again never duplicates them.</div></form></details>")
    # issues
    cats = "".join(f"<option value='{e(k)}' {'selected' if k == cat else ''}>{e(v)}</option>" for k, v in clearance.CATEGORIES.items())
    out.append(f"<h2>Issues</h2><form method='get'>Category <select name='cat'><option value=''>all</option>{cats}</select> "
               f"Status <select name='status'>" + "".join(f"<option {'selected' if x == stat else ''}>{e(x)}</option>" for x in ["open-only", "all"] + clearance.STATUSES)
               + "</select> <button class='light'>Filter</button></form>")
    sql, args = "SELECT * FROM issues WHERE code=?", [code]
    if cat:
        sql += " AND category=?"
        args.append(cat)
    if stat == "open-only":
        sql += " AND status NOT IN ('resolved-verified','rejected-with-reason')"
    elif stat != "all":
        sql += " AND status=?"
        args.append(stat)
    rows = _con.execute(sql + " ORDER BY id", args).fetchall()
    out.append(f"<p class='small muted'>{len(rows)} shown</p>")
    for i in rows:
        copts = "".join(f"<option value='{e(k)}' {'selected' if k == i['category'] else ''}>{e(k)}</option>" for k in clearance.CATEGORIES)
        sopts = "".join(f"<option {'selected' if x == i['status'] else ''}>{e(x)}</option>" for x in clearance.STATUSES)
        rec = f" <span class='warn'>· recheck: {e(i['recheck_reason'] or 'the accepted part changed')}</span>" if i["needs_recheck"] else ""
        if i["downgraded"]:
            rec += f" <span class='warn'>· downgraded on import: {e(i['downgrade_reason'])}</span>"
        obs = "".join(f"<li class='small'><b>{e(o['reviewer'])}</b>: {e(o['observation'])}"
                      + (f" <span class='muted'>[{e(o['review_locator'])}]</span>" if o["review_locator"] else "")
                      + (f" <span class='muted'>· review {e(o['review_key'])}</span>" if o["review_key"]
                         else " <span class='warn'>· not linked to a review</span>")
                      + (f" · remedy: {e(o['remedy'])}" if o["remedy"] else "") + "</li>"
                      for o in clearance.observations(_con, i["issue_id"]))
        ver = (f"<div class='small ok'>Verified: {e(i['verified_file'])} · checked: {e(i['what_checked'])} · by {e(i['checked_by'])} · {e(i['checked_at'])}</div>"
               if i["status"] == "resolved-verified" else "")
        out.append(f"<div class='card' id='{e(i['issue_id'])}'><b>{e(i['issue_id'])}</b> · {e(logic.unit_label(i['unit']) if i['unit'] else 'whole book')} · "
                   f"{e(i['severity'])} · <i>{e(i['category'])}</i> · <b>{e(i['status'])}</b>{rec}"
                   f"<div class='small muted'>From: {e(', '.join(json.loads(i['reviewers'] or '[]')))} · at: {e(i['locator'] or '')}</div>"
                   f"<div>{e(i['finding'])}</div>" + (f"<div class='snip'>Passage: {e(i['passage'])}</div>" if i["passage"] else "")
                   + (f"<ul>{obs}</ul>" if obs else "") + ver
                   + f"<details><summary>Update</summary><form method='post' action='/act'><input type='hidden' name='token' value='{TOKEN}'>"
                   f"<input type='hidden' name='action' value='issue'><input type='hidden' name='issue' value='{e(i['issue_id'])}'>"
                   f"Category <select name='category'>{copts}</select> Status <select name='status'>{sopts}</select><br>"
                   f"Resolution / reason <input name='disposition' size='70' value='{e(i['disposition'] or '')}'><br>"
                   f"Source title <input name='src_title' size='40' value='{e(i['src_title'] or '')}'> Author <input name='src_author' size='20' value='{e(i['src_author'] or '')}'> "
                   f"Edition <input name='src_edition' size='20' value='{e(i['src_edition'] or '')}'> Page/locator <input name='src_locator' size='15' value='{e(i['src_locator'] or '')}'><br>"
                   f"Question to answer <input name='question' size='70' value='{e(i['question'] or '')}'><br>"
                   f"Digital routes already tried <input name='digital_routes' size='70' value='{e(i['digital_routes'] or '')}'><br>"
                   f"Evidence <input name='evidence' size='70' value='{e(i['evidence'] or '')}'><br>"
                   f"<span class='small muted'>For verified or recheck:</span> Repaired file/version <input name='verified_file' size='28' value='{e(i['verified_file'] or '')}'> "
                   f"What was checked <input name='what_checked' size='30' value='{e(i['what_checked'] or '')}'> "
                   f"Checked by <input name='checked_by' size='10' value='{e(i['checked_by'] or '')}'> "
                   + ("<label class='small'><input type='checkbox' name='rechecked' value='1'> rechecked against the new text</label> " if i["needs_recheck"] else "")
                   + "<button>Save</button></form></details></div>")
    return page(f"{code} clearance", "".join(out), msg, err)


def physical_page(code):
    md = clearance.physical_list_markdown(_con, code or None)
    rows = clearance.physical_list(_con, code or None)
    out = [f"<h1>Physical lookups requested{(' · ' + e(code)) if code else ''}</h1><p class='muted'>Only requests that name the book, "
           "the question and the digital routes already tried appear here. A request means the online routes tried did not settle "
           "the question; it does not prove a physical copy is the only way. "
           + form("physical_export", "Save this list as a file", light=True, code=code or "") + "</p>"]
    out.append("<table><tr><th>Issue</th><th>Book to look in</th><th>Where</th><th>Question</th><th>Manuscript passage</th><th>Tried online</th></tr>")
    for r in rows:
        out.append(f"<tr><td><a href='/book/{e(r['code'])}/issues#{e(r['issue_id'])}'>{e(r['issue_id'])}</a></td>"
                   f"<td><b>{e(r['src_title'])}</b><br><span class='small'>{e(r['src_author'] or '')} · {e(r['src_edition'] or 'edition not stated')}</span></td>"
                   f"<td class='small'>{e(r['src_locator'] or '')}</td><td>{e(r['question'])}</td><td class='snip'>{e((r['passage'] or '')[:200])}</td>"
                   f"<td class='small'>{e(r['digital_routes'])}</td></tr>")
    out.append("</table>")
    return page("Physical lookups", "".join(out))


def file_table(files):
    rows = ["<table><tr><th>Role</th><th>File</th><th>Read as</th><th>Modified</th><th>Fingerprint</th></tr>"]
    for f in files:
        ident = " ".join(x for x in [f["book"], (f["unit"] or "") + (f"v{f['version']}" if f["version"] is not None else ""),
                                     f["doc_type"] or "", f["reviewer"] or ""] if x)
        rows.append(f"<tr><td class='small'>{e(f['role'])}</td><td>{e(f['name'])}<div class='path'>{e(f['rel'])}</div></td>"
                    f"<td class='small'>{e(ident)}<br><span class='muted'>{e(f['confidence'])}</span></td>"
                    f"<td class='small'>{e(logic.fmt_time(f['mtime']))}</td><td class='small muted'>{e(f['fp_method'])}</td></tr>")
    rows.append("</table>")
    return "".join(rows)


def flag_table(fl):
    rows = ["<table><tr><th>Book</th><th>What</th><th>Files</th></tr>"]
    for f in fl:
        cls = "warn" if f["level"] == "warn" else "muted"
        paths = "<br>".join(e(p) for p in f["paths"][:6]) + (f"<br>… and {len(f['paths']) - 6} more" if len(f["paths"]) > 6 else "")
        extra = f" <a href='/decide#f{f['file_id']}'>decide</a>" if f.get("file_id") else ""
        rows.append(f"<tr><td><b>{e(f['book'] or '?')}</b></td><td class='{cls}'>{e(f['text'])}{extra}</td><td class='path'>{paths}</td></tr>")
    rows.append("</table>")
    return "".join(rows)


def flags_page():
    fl = logic.flags(_con)
    warn = [f for f in fl if f["level"] == "warn"]
    info = [f for f in fl if f["level"] != "warn"]
    return page("Flags", f"<h1>Flags</h1><p class='muted'>Things to look at. The program only points them out; it changes nothing.</p>"
                         f"<h2>To look at ({len(warn)})</h2>{flag_table(warn) if warn else '<p>None.</p>'}"
                         f"<h2>For information ({len(info)})</h2>{flag_table(info) if info else '<p>None.</p>'}")


def decide_page(msg=None, err=None):
    files = _con.execute("SELECT * FROM files WHERE present=1 AND role='needs-decision' ORDER BY folder_book, name").fetchall()
    codes = [r["code"] for r in _con.execute("SELECT code FROM books ORDER BY code")]
    out = [f"<h1>Needs a decision ({len(files)})</h1><p class='muted'>Text files the program could not place. Tell it what each one is; "
           "your answer is remembered and the file itself is not touched. Choose \"not a book part\" for notes, prompts and other material.</p>"]
    for f in files:
        opts = "".join(f"<option {'selected' if c == (f['book'] or f['folder_book']) else ''}>{e(c)}</option>" for c in codes)
        out.append(f"<div class='card' id='f{f['id']}'><b>{e(f['name'])}</b> <span class='muted small'>{e(f['rel'])} · {e(logic.fmt_time(f['mtime']))} · {e(f['words'] or '?')} words</span>"
                   f"<div class='snip'>First line: {e((f['first_line'] or '')[:200])}</div>"
                   f"<form method='post' action='/act'><input type='hidden' name='token' value='{TOKEN}'><input type='hidden' name='action' value='identify'>"
                   f"<input type='hidden' name='path' value='{e(f['path'])}'>Book <select name='book'>{opts}</select> "
                   f"Part <input name='unit' size='7' placeholder='C4, M, INT'> Version <input name='version' size='3'> "
                   f"<input name='note' placeholder='Note' size='20'> <button>Save</button> "
                   f"<button class='light' name='unit' value=''>Not a book part</button></form></div>")
    return page("Needs a decision", "".join(out), msg, err)


def search_page(q):
    out = [f"<h1>Search</h1><form method='get' action='/search'><input name='q' value='{e(q)}' size='50' autofocus placeholder='Words or a phrase from any draft, dossier or review'> <button>Search</button></form>"]
    if q:
        rows = logic.search(_con, q)
        out.append(f"<p class='muted'>{len(rows)} result(s)</p><table><tr><th>File</th><th>Read as</th><th>Match</th></tr>")
        for r in rows:
            snip = e(r["snip"] or "").replace("[[", "<mark>").replace("]]", "</mark>")
            out.append(f"<tr><td><b>{e(r['name'])}</b><div class='path'>{e(r['path'])}</div></td><td class='small'>{e(r['book'] or '')} {e(r['unit'] or '')}</td><td class='snip'>{snip}</td></tr>")
        out.append("</table>")
    return page("Search", "".join(out))


def cleanup_page(msg=None):
    out = ["<h1>Cleanup list</h1><p class='muted'>Things you said should happen. The program does none of them by itself; "
           "it records your decision so nothing is forgotten.</p>"]
    for c in _con.execute("SELECT * FROM cleanup"):
        out.append(f"<div class='card'>{e(c['text'])}<br><span class='small muted'>Status: {e(c['status'])} {e(c['decided_at'] or '')} {e(c['note'] or '')}</span><br>"
                   f"{form('cleanup', 'Mark done', light=True, item=c['id'], status='done by Jason')} "
                   f"{form('cleanup', 'Not needed', light=True, item=c['id'], status='not needed')}</div>")
    return page("Cleanup list", "".join(out), msg)


def log_page():
    rows = _con.execute("SELECT * FROM events ORDER BY id DESC LIMIT 300").fetchall()
    out = ["<h1>History</h1><p>" + form("verify", "Verify the record (vault + database)") +
           " <span class='small muted'>Checks every accepted file against its recorded fingerprint and restores missing ones from the backup mirror.</span></p><table><tr><th>When</th><th>Who</th><th>What</th><th>Target</th><th>Before → After</th><th>Note</th></tr>"]
    for r in rows:
        out.append(f"<tr><td class='small'>{e(r['at'])}</td><td>{e(r['who'])}</td><td>{e(r['action'])}</td><td>{e(r['target'])}</td>"
                   f"<td class='small'>{e(r['before'] or '')}{' → ' if r['before'] or r['after'] else ''}{e(r['after'] or '')}</td><td class='small'>{e(r['note'] or '')}</td></tr>")
    out.append("</table>")
    return page("History", "".join(out))


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(10)

    def _session_ok(self):
        cookie = SimpleCookie()
        try:
            cookie.load(self.headers.get('Cookie', ''))
            value = cookie.get('bcc_session')
            return bool(value and secrets.compare_digest(value.value, SESSION))
        except (ValueError, TypeError):
            return False

    def _body(self, limit):
        lengths = self.headers.get_all('Content-Length', [])
        if self.headers.get('Transfer-Encoding') or len(lengths) != 1 or not lengths[0].isascii() or not lengths[0].isdigit():
            raise ValueError('One non-negative Content-Length is required.')
        if len(lengths[0]) > 10 or int(lengths[0]) > limit:
            raise ValueError('Request exceeds the supported size limit.')
        n = int(lengths[0])
        data = self.rfile.read(n)
        if len(data) != n:
            raise ValueError('Incomplete request body.')
        return data

    def log_message(self, *a):
        pass

    def send(self, body, code=200, ctype="text/html; charset=utf-8"):
        data = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Cache-Control", "no-store")
        # Suppress cross-site referrers while retaining the origin on our own
        # form submissions. no-referrer makes browser POST Origin be "null".
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def redirect(self, to):
        self.send_response(303)
        self.send_header("Location", to)
        self.end_headers()

    def _host_ok(self):
        host = (self.headers.get("Host") or "").lower()
        port = str(_cfg.get("port", 8765))
        return host in (f"127.0.0.1:{port}", f"localhost:{port}", "127.0.0.1", "localhost")

    def send_json(self, status, payload):
        if isinstance(payload, tuple):
            data, name = payload
            self.send_response(status)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Disposition", "attachment; filename*=UTF-8''" + urllib.parse.quote(name))
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        self.send(json.dumps(payload, ensure_ascii=False, indent=1, default=str), status, "application/json; charset=utf-8")

    def receive_receipt(self):
        """A work receipt from an AI for its own assignment (the token from the assignment card is required). It is
        recorded and checked; it changes nothing else, and only Jason can accept the result."""
        try:
            data = json.loads(self._body(5 * 1024 * 1024).decode("utf-8-sig"))
        except (ValueError, UnicodeDecodeError, OSError):
            return self.send_json(400, {"error": "The receipt must be JSON."})
        with LOCK:
            try:
                r = assign.submit(_con, data, via="api")
            except PermissionError as ex:
                _con.rollback()
                return self.send_json(403, {"error": str(ex)})
            except LookupError as ex:
                _con.rollback()
                return self.send_json(404, {"error": str(ex)})
            except ValueError as ex:
                _con.rollback()
                return self.send_json(400, {"error": str(ex)})
            except Exception:
                _con.rollback()
                return self.send_json(500, {"error": traceback.format_exc()[-1500:]})
        return self.send_json(201 if r["created"] else 200, r)

    def do_GET(self):
        if not self._host_ok():
            return self.send("Refused: the Book Command Center answers only at 127.0.0.1.", 403, "text/plain")
        u = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(u.query)
        if u.path == "/api" or u.path.startswith("/api/"):
            with LOCK:
                try:
                    status, payload = api.handle(_con, self.path)
                except Exception:
                    status, payload = 500, {"error": traceback.format_exc()[-1500:]}
            return self.send_json(status, payload)
        if not self._session_ok():
            return self.send(AUTH_PAGE, 401)
        msg, err = (q.get("msg") or [None])[0], (q.get("err") or [None])[0]
        parts = [urllib.parse.unquote(p) for p in u.path.strip("/").split("/") if p]
        try:
            with LOCK:
                if not parts:
                    return self.send(home(msg, err))
                if parts[0] == "book" and len(parts) == 2:
                    return self.send(book_page(parts[1], msg, err))
                if parts[0] == "book" and len(parts) == 3 and parts[2] == "issues":
                    return self.send(issues_page(parts[1], q, msg, err))
                if parts[0] == "physical":
                    return self.send(physical_page((q.get("code") or [""])[0]))
                if parts[0] == "book" and len(parts) == 3:
                    return self.send(unit_page(parts[1], parts[2], msg, err))
                if parts[0] == "flags":
                    return self.send(flags_page())
                if parts[0] == "folders":
                    return self.send(folders_page(msg, err))
                if parts[0] == "handoffs":
                    return self.send(handoffs_page(msg, err))
                if parts[0] == "decide":
                    return self.send(decide_page(msg, err))
                if parts[0] == "search":
                    return self.send(search_page((q.get("q") or [""])[0]))
                if parts[0] == "cleanup":
                    return self.send(cleanup_page(msg))
                if parts[0] == "log":
                    return self.send(log_page())
        except Exception:
            return self.send(page("Error", f"<pre>{e(traceback.format_exc())}</pre>"), 500)
        self.send(page("Not found", "<p>Not found.</p>"), 404)

    def do_POST(self):
        global BOOTSTRAP
        if not self._host_ok():
            return self.send("Refused: the Book Command Center answers only at 127.0.0.1.", 403, "text/plain")
        origin = self.headers.get('Origin')
        if origin and origin not in (f"http://127.0.0.1:{_cfg.get('port',8765)}", f"http://localhost:{_cfg.get('port',8765)}"):
            return self.send('Request origin refused.', 403, 'text/plain')
        if self.path == '/session':
            try:
                form = urllib.parse.parse_qs(self._body(4096).decode('utf-8'), max_num_fields=5)
                key = (form.get('key') or [''])[0]
            except (ValueError, OSError):
                return self.send('Invalid login request.', 400, 'text/plain')
            with LOCK:
                if not BOOTSTRAP or not secrets.compare_digest(key, BOOTSTRAP):
                    return self.send('Use the current link from the launcher window.', 403, 'text/plain')
                BOOTSTRAP = ''
            self.send_response(303)
            self.send_header('Set-Cookie', f'bcc_session={SESSION}; HttpOnly; SameSite=Strict; Path=/')
            self.send_header('Location', '/')
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            return
        if self.path.split("?", 1)[0] == "/api/receipts":
            return self.receive_receipt()
        if self.path.startswith("/api"):
            return self.send_json(405, {"error": "The AI interface is read-only. Changes are made by Jason in the dashboard. "
                                                 "The one exception is POST /api/receipts: a work receipt for your own assignment."})
        if not self._session_ok():
            return self.send('Open the dashboard using the launcher link first.', 403, 'text/plain')
        try:
            f = {k: v[-1] for k, v in urllib.parse.parse_qs(self._body(5 * 1024 * 1024).decode('utf-8'), keep_blank_values=True, max_num_fields=200).items()}
        except (ValueError, UnicodeDecodeError, OSError):
            return self.send('Invalid or oversized request.', 400, 'text/plain')
        if f.get("token") != TOKEN:
            return self.send("Refused: this form did not come from the Book Command Center page.", 403, "text/plain")
        back = self.headers.get("Referer") or "/"
        back = urllib.parse.urlparse(back).path or "/"
        act = f.get("action")
        try:
            with LOCK:
                if act == "scan":
                    access.folder_check(_con, _cfg, who="Jason (dashboard)")
                    logic.backup(_con, _cfg, "before-scan")
                    s = scan(_con, _cfg, who="Jason (dashboard)")
                    n_out = 0 if s["roots_missing"] else handoff.sweep(_con, _cfg)
                    m = (f"Scan finished: {s['seen']} files, {s['new']} new, {s['changed']} changed, {s['missing']} gone."
                         + (f" {len(s['folders_missing'])} registered folder(s) not found (see Folders)." if s["folders_missing"] else "")
                         + (f" {len(s['unreadable'])} file(s) could not be read and were skipped (named in History)." if s["unreadable"] else "")
                         + (f" {n_out} handoff packet(s) are now out of date." if n_out else ""))
                    err = ("Not found on this PC: " + ", ".join(s["roots_missing"]) + " (is iCloud Drive / Dropbox running?)."
                           if s["roots_missing"] else None)
                    return self.redirect(_with(back, msg=m, err=err))
                if act == "export":
                    r = logic.export(_con, _cfg)
                    return self.redirect(_with(back, msg=f"Catalog exported (revision {r['revision']}) to {r['dir']}"))
                if act == "accept":
                    r = logic.accept(_con, _cfg, int(f["file_id"]), f.get("evidence", ""),
                                     decision_source=f.get("decision_source") or logic.DECISION_SOURCES[0],
                                     scope=f.get("scope") or "Full text of this part",
                                     despite_hold=f.get("despite_hold") == "1")
                    return self.redirect(_with(back, msg=f"Accepted. Vault copy: {r['vault']}"))
                if act == "unaccept":
                    logic.unaccept(_con, f["code"], f["unit"], "withdrawn in dashboard", cfg=_cfg)
                    return self.redirect(_with(back, msg="Acceptance withdrawn (history kept)."))
                if act == "stage":
                    logic.set_stage(_con, f["code"], f["stage"], f.get("note"))
                    return self.redirect(_with(back, msg=f"Stage confirmed: {f['stage']}"))
                if act == "identify":
                    ver = int(f["version"]) if f.get("version", "").strip().isdigit() else None
                    unit = (f.get("unit") or "").strip().upper() or None
                    logic.set_override(_con, f["path"], f.get("book"), unit, ver, f.get("note"))
                    return self.redirect(_with(back, msg="Saved."))
                if act == "manifest":
                    r = logic.build_manifest(_con, _cfg, f["code"])
                    m = f"Manifest with {r['chapters']} parts written to {r['path']}."
                    return self.redirect(_with(back, msg=m, err="; ".join(r["problems"]) or None))
                if act == "check":
                    r = logic.run_check(_con, _cfg, f["code"])
                    m = f"Publishing Checker: {r['result']}" + (f" (report: {r.get('report')})" if r.get("report") else "")
                    return self.redirect(_with(back, msg=m, err=r.get("message") or ("; ".join(r["problems"]) or None)))
                if act == "verify":
                    r = logic.verify(_con, _cfg)
                    m = (f"Verified {r['ok']} of {r['accepted']} accepted files; database {r['database']}."
                         + (f" Restored {len(r['restored_from_mirror'])} from the backup mirror." if r["restored_from_mirror"] else ""))
                    return self.redirect(_with(back, msg=m, err="; ".join(r["problems"]) or None))
                if act == "parts":
                    ps = logic.set_expected_parts(_con, f["code"], f.get("spec", ""), cfg=_cfg)
                    return self.redirect(_with(back, msg=f"Chapter list saved: {len(ps)} parts."))
                if act == "new_round":
                    revs = [x.strip() for x in (f.get("reviewers") or "").split(",") if x.strip()]
                    rid = clearance.create_round(_con, f["code"], f.get("kind"), f.get("purpose"), revs)
                    return self.redirect(_with(back, msg=f"Round {rid} opened."))
                if act == "review":
                    parts = logic.parse_parts(f.get("parts") or "") if (f.get("parts") or "").strip() else None
                    clearance.record_review(_con, int(f["round"]), f.get("reviewer", "").strip(), f.get("file"), None,
                                            f.get("scope"), f.get("coverage"), parts_covered=parts)
                    return self.redirect(_with(back, msg="Review recorded."))
                if act == "close_round":
                    clearance.close_round(_con, int(f["round"]))
                    return self.redirect(_with(back, msg="Intake closed. Nothing was approved by closing it."))
                if act == "import":
                    data = f.get("text") or ""
                    if (f.get("path") or "").strip():
                        with open(f["path"].strip().strip('"'), "rb") as fh:
                            data = fh.read()
                    r = clearance.import_findings(_con, f["code"], data, round_id=int(f["round"]) if f.get("round") else None,
                                                  who="Jason (import)")
                    already = len(set(r["already"]) | set(r["observations_added"]) | set(r["conflicted"]))
                    m = (f"Imported: {len(r['created'])} new issue(s), {already} already recorded"
                         + (f" ({len(r['observations_added'])} gained new reviewer observations)" if r["observations_added"] else "") + ".")
                    errs = []
                    if r["conflicts"]:
                        errs.append(f"{r['conflicts']} import conflict(s): the file differs from what is recorded. "
                                    "Nothing was overwritten; decide each one under Import conflicts.")
                    if r["downgraded"]:
                        errs.append(f"{len(r['downgraded'])} incomplete physical request(s) kept as online checks: " + ", ".join(r["downgraded"]))
                    if r["unlinked"]:
                        errs.append(f"{r['unlinked']} reviewer observation(s) are not linked to a recorded review.")
                    return self.redirect(_with(back, msg=m, err=" ".join(errs) or None))
                if act == "conflict":
                    clearance.resolve_conflict(_con, int(f["conflict"]), f.get("choice"), f.get("reason"))
                    return self.redirect(_with(back, msg=f"Conflict #{f['conflict']} decided and recorded in the history."))
                if act == "confirm_ms":
                    clearance.confirm_manuscript(_con, int(f["round"]), f.get("note"))
                    return self.redirect(_with(back, msg="Manuscript confirmed for this round."))
                if act == "issue":
                    ch = {k: f.get(k) for k in ("category", "status", "disposition", "src_title", "src_author", "src_edition",
                                                "src_locator", "question", "digital_routes", "evidence", "verified_file",
                                                "what_checked", "checked_by")}
                    ch["rechecked"] = f.get("rechecked") == "1"
                    clearance.update_issue(_con, f["issue"], ch)
                    return self.redirect(_with(back, msg=f"{f['issue']} saved.") + f"#{f['issue']}")
                if act == "physical_export":
                    out_dir = os.path.join(_cfg["_export"])
                    os.makedirs(out_dir, exist_ok=True)
                    name = f"Physical lookups{(' ' + f['code']) if f.get('code') else ''}.md"
                    path = os.path.join(out_dir, name)
                    with open(path, "w", encoding="utf-8") as fh:
                        fh.write(clearance.physical_list_markdown(_con, f.get("code") or None))
                    return self.redirect(_with(back, msg=f"Saved: {path}"))
                if act == "folder_check":
                    r = access.folder_check(_con, _cfg, who="Jason")
                    return self.redirect(_with(back, msg=f"Folder check: {r['found']} registered folders found, {len(r['not_found'])} not found, "
                                                         f"{r['proposals']} new suggestion(s). Nothing was changed."))
                if act == "folder_add":
                    access.add_folder(_con, f["code"], f.get("root"), f.get("rel") or "", f.get("note"), cfg=_cfg)
                    return self.redirect(_with(back, msg="Folder added to the register. Click 'Scan folders now' to read it."))
                if act == "folder_retire":
                    access.retire_folder(_con, int(f["folder"]), f.get("note") or "removed in dashboard", cfg=_cfg)
                    return self.redirect(_with(back, msg="Removed from the register. The folder itself was not touched."))
                if act == "proposal":
                    added = f.get("choice") == "add"
                    access.decide_proposal(_con, int(f["proposal"]), added, f.get("note"), cfg=_cfg)
                    return self.redirect(_with(back, msg="Added to the book. Click 'Scan folders now' to read it." if added
                                               else "Recorded: that folder won't be suggested for this book again."))
                if act == "hold_set":
                    access.set_hold(_con, f["code"], f.get("unit"), f.get("text"))
                    n_out = handoff.mark_outdated(_con, _cfg, f["code"], "a hold was added")
                    return self.redirect(_with(back, msg="Hold set." + (f" {n_out} packet(s) marked out of date." if n_out else "")))
                if act == "hold_clear":
                    h = _con.execute("SELECT code FROM holds WHERE id=?", (int(f["hold"]),)).fetchone()
                    access.clear_hold(_con, int(f["hold"]), f.get("note"))
                    handoff.mark_outdated(_con, _cfg, h["code"], "a hold was cleared")
                    return self.redirect(_with(back, msg="Hold cleared."))
                if act == "next_set":
                    access.set_next_action(_con, f["code"], f.get("text"), f.get("assigned_to"))
                    n_out = handoff.mark_outdated(_con, _cfg, f["code"], "the next authorized action changed")
                    return self.redirect(_with(back, msg="Next action authorized." + (f" {n_out} packet(s) marked out of date." if n_out else "")))
                if act == "next_clear":
                    access.clear_next_action(_con, f["code"], f.get("note"))
                    handoff.mark_outdated(_con, _cfg, f["code"], "the next authorized action was cleared")
                    return self.redirect(_with(back, msg="Next action cleared."))
                if act == "handoff_make":
                    r = handoff.create(_con, _cfg, f["code"], f.get("task") or "review", f.get("assigned_to") or None, f.get("note"),
                                       force=f.get("force") == "1", assignment_id=int(f["assignment"]) if f.get("assignment") else None)
                    return self.redirect(_with(back, msg=(f"Nothing has changed, so the current packet {r['packet_id']} is reused: {r['path']}."
                                                          if r.get("reused") else f"{r['packet_id']} written to {r['path']}.")
                                               + f" {r['summary']['text']}"))
                if act == "assign_make":
                    r = assign.create(_con, f["code"], f.get("task") or "review", f.get("ai"), f.get("prompt"), scope=f.get("scope"),
                                      purpose=f.get("purpose") or None, round_id=f.get("round") or None, repeat=f.get("repeat") == "1",
                                      workflow_rules=_cfg.get("workflow_rules"), who="Jason (dashboard)")
                    m = {"assigned": f"A{r['id']} assigned.", "repeat": f"A{r['id']} assigned as a deliberate repeat."}.get(r["outcome"])
                    if m and r.get("warning"):
                        m += " " + r["warning"] + " (the assignment card shows it)."
                    return self.redirect(_with(back, msg=m, err=None if m else r["why"]))
                if act == "assign_withdraw":
                    assign.withdraw(_con, int(f["assignment"]), "withdrawn in the dashboard", who="Jason (dashboard)", cfg=_cfg)
                    return self.redirect(_with(back, msg="Assignment withdrawn."))
                if act == "receipt_decide":
                    ok = f.get("choice") == "accept"
                    assign.decide(_con, int(f["receipt"]), ok, f.get("note"), who="Jason (dashboard)")
                    return self.redirect(_with(back, msg="Result accepted." if ok else "Result declined."))
                if act == "receipts_import":
                    r = assign.import_receipts(_con, _cfg, who="Jason (dashboard)")
                    return self.redirect(_with(back, msg=f"{len(r['recorded'])} work receipt(s) recorded from {r['folder']}.",
                                               err=("Not recorded: " + "; ".join(f"{x['file']}: {x['why']}" for x in r["not_recorded"]))
                                               if r["not_recorded"] else None))
                if act == "handoff_clear":
                    r = handoff.clear_outdated_files(_con, _cfg)
                    return self.redirect(_with(back, msg=f"Cleared {r['packets']} out-of-date packet(s), {r['freed_mb']} MB. Their records are kept."))
                if act == "rtest_make":
                    r = handoff.create_retrieval_test(_con, _cfg, (f.get("ais") or "").split(","))
                    return self.redirect(_with(back, msg=f"Test file written: {r['token_file']}"))
                if act == "rtest_record":
                    ok = handoff.record_retrieval(_con, int(f["test"]), f.get("reported"))
                    return self.redirect(_with(back, msg="Passed: that AI can open the handoff folder." if ok else None,
                                               err=None if ok else "Failed: what it reported doesn't match the test file."))
                if act == "cleanup":
                    logic.cleanup_decide(_con, int(f["item"]), f["status"], f.get("note"))
                    return self.redirect(_with(back, msg="Recorded."))
        except Exception as ex:
            # An action that fails part-way leaves nothing behind: otherwise the next action's save would quietly
            # record the half-done change (for example the first findings of an import that was refused).
            with LOCK:
                _con.rollback()
            return self.redirect(_with(back, err=str(ex)))
        self.send("Unknown action", 400, "text/plain")


def _with(path, msg=None, err=None):
    q = {k: v for k, v in (("msg", msg), ("err", err)) if v}
    return path + ("?" + urllib.parse.urlencode(q) if q else "")


_con = None
_cfg = None


class BoundedHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 16

    def __init__(self, *args, **kwargs):
        self.slots = threading.BoundedSemaphore(8)
        super().__init__(*args, **kwargs)

    def process_request(self, request, address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, address)
        except Exception:
            self.slots.release()
            raise

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            self.slots.release()


def serve(con, cfg, open_browser=True):
    global _con, _cfg, BOOTSTRAP, SESSION, TOKEN
    BOOTSTRAP, SESSION, TOKEN = secrets.token_urlsafe(32), secrets.token_urlsafe(32), secrets.token_hex(16)
    _con, _cfg = con, cfg
    api.CFG = cfg
    port = int(cfg.get("port", 8765))
    httpd = BoundedHTTPServer(("127.0.0.1", port), Handler)
    _cfg = dict(cfg, port=httpd.server_port)
    api.CFG = _cfg
    url = f"http://127.0.0.1:{httpd.server_port}/#{BOOTSTRAP}"
    print(f"Book Command Center is running at {url}")
    print("Leave this window open while you use it. Close it to stop.")
    if open_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
