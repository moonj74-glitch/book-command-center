"""The dashboard: a small web page that runs only on this computer (127.0.0.1)."""
from __future__ import annotations

import html
import json
import re
import os
import secrets
import sys
import time
import threading
import traceback
import urllib.parse
import webbrowser
from contextlib import contextmanager
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import (access, api, assign, checker_handoff, citations, clearance, compare, fidelity, handoff, logic, outputs, papers, production, repair, reports, research,
               resume, seed, sources, zotero)
from .db import STAGES, meta_get
from .scan import scan

TOKEN = secrets.token_hex(16)
SESSION = secrets.token_urlsafe(32)
BOOTSTRAP = secrets.token_urlsafe(32)
# The sign-in page. Its script (static/login.js; the page's security policy allows no script written into the page)
# hands over the one-time key that the launcher put after the # in the link, then takes it out of the address bar.
AUTH_PAGE = '''<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Open Book Command Center</title><link rel="stylesheet" href="/static/app.css"><script src="/static/login.js" defer></script></head>
<body><main><h1>Book Command Center</h1>
<p>This browser is not signed in to the dashboard. Double-click <b>Start Book Command Center</b>: it signs this browser in
and opens the dashboard (if it is already running, it does not start a second copy).</p>
<form id="login" class="card" method="post" action="/session"><label>Or paste a one-time key <input type="password" name="key" autocomplete="off"></label>
<button>Open dashboard</button></form></main></body></html>'''
LOGIN_KEY_FILE = "dashboard-login.key"      # a one-time key for a second launch, in the data folder
LOGIN_KEY_SECONDS = 600


def _same(a, b) -> bool:
    """Constant-time comparison that also copes with keys that are not plain ASCII (they are simply wrong)."""
    return bool(a) and bool(b) and secrets.compare_digest(str(a).encode("utf-8"), str(b).encode("utf-8"))


def issue_login_key(cfg) -> str:
    """Started again while the dashboard is running: a fresh one-time key that signs this browser in to the running
    dashboard. It is written to the data folder, readable only by this account, and accepted once, within ten minutes."""
    key = secrets.token_urlsafe(32)
    path = os.path.join(cfg["_data"], LOGIN_KEY_FILE)
    os.makedirs(cfg["_data"], exist_ok=True)
    tmp = path + ".new"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="ascii") as fh:
        fh.write(key)
    os.replace(tmp, path)
    return key


def _take_login_key(key) -> bool:
    """Whether key is the one-time key a second launch left for this dashboard; it is used up either way once it matches."""
    path = os.path.join(_cfg["_data"], LOGIN_KEY_FILE)
    try:
        if time.time() - os.stat(path).st_mtime > LOGIN_KEY_SECONDS:
            os.remove(path)
            return False
        with open(path, encoding="ascii", errors="replace") as fh:
            want = fh.read().strip()
    except OSError:
        return False
    if not _same(key, want):
        return False
    try:
        os.remove(path)
    except OSError:
        pass
    return True
SRC_OPTS = "".join(f"<option>{html.escape(x)}</option>" for x in logic.DECISION_SOURCES)
LOCK = threading.Lock()


# Enter in a text box presses a form's first button. Where the buttons decide something, that one does nothing.
NO_ENTER = "<button type='submit' disabled hidden aria-hidden='true' tabindex='-1'></button>"


@contextmanager
def _action():
    """One action at a time. If it fails part-way, what it had half done is undone before anyone else gets the lock:
    all requests share one connection, so the next one's save would otherwise record it."""
    with LOCK:
        try:
            yield
        except BaseException:
            _con.rollback()
            raise


STATIC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
STATIC_TYPES = {".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".svg": "image/svg+xml"}
STATIC_FILES = ("app.css", "app.js", "theme.js", "icon.svg", "login.js")       # served by exact name only
# The dashboard's own files only: no script written into a page can run, so text an AI sent can never act in it.
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
       "form-action 'self'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'")

e = lambda s: html.escape("" if s is None else str(s))


NAV = [("Overview", [("today", "/", "◎", "Today"), ("work", "/work", "✓", "Work and results")]),
       ("Books", [("decide", "/decide", "?", "Needs a decision"), ("flags", "/flags", "⚑", "Flags"),
                  ("search", "/search", "⌕", "Search"), ("papers", "/papers", "❡", "Papers"), ("compare", "/compare", "⇋", "Across books"),
                  ("physical", "/physical", "❏", "Physical lookups")]),
       ("Folders and AIs", [("folders", "/folders", "▤", "Folders"), ("handoffs", "/handoffs", "⇄", "Handoffs")]),
       ("Record", [("cleanup", "/cleanup", "☐", "Cleanup list"), ("log", "/log", "↺", "History"),
                   ("system", "/system", "⚙", "System"), ("help", "/help", "ⓘ", "Help")])]


def _nav_counts():
    """Small numbers beside the menu: what is waiting for Jason. Read-only, cheap queries."""
    one = lambda q: _con.execute(q).fetchone()[0]
    return {"work": one("SELECT COUNT(*) FROM receipts WHERE state='validated' AND COALESCE(jason_state,'pending')='pending'"),
            "decide": one("SELECT COUNT(*) FROM files WHERE present=1 AND role='needs-decision'"),
            "folders": len(access.open_proposals(_con))}


_answer = threading.local()        # the message in the address of the page being shown, for every page (see page)


def page(title, body, msg=None, err=None, active=None):
    """Every page shows the message it was opened with, whether or not its own function passes it on: a refused release
    approval, for example, came back to a page that said nothing."""
    from . import __version__
    msg, err = msg or getattr(_answer, "msg", None), err or getattr(_answer, "err", None)
    last = meta_get(_con, "last_scan", "never")
    counts = _nav_counts()
    nav = []
    for group, items in NAV:
        nav.append(f"<div class='navgroup'>{e(group)}</div>")
        for key, href, ico, label in items:
            n = counts.get(key)
            badge = (f"<span class='count{' zero' if not n else ''}' title='{n} waiting'>{n}</span>" if n is not None else "")
            cur = " aria-current='page'" if key == active else ""
            nav.append(f"<a class='navlink' href='{href}'{cur}><span class='ico' aria-hidden='true'>{ico}</span>{e(label)}{badge}</a>")
    flash = ((f'<div class="msg" role="status"><span>{e(msg)}</span><button class="x" type="button" aria-label="Dismiss">×</button></div>' if msg else "")
             + (f'<div class="msg err" role="alert"><span>{e(err)}</span><button class="x" type="button" aria-label="Dismiss">×</button></div>' if err else ""))
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{e(title)} · Book Command Center</title><link rel="icon" href="/static/icon.svg" type="image/svg+xml">
<script src="/static/theme.js?v={__version__}"></script><link rel="stylesheet" href="/static/app.css?v={__version__}">
<script src="/static/app.js?v={__version__}" defer></script><script src="/static/login.js?v={__version__}" defer></script></head><body>
<a class="skip" href="#content">Skip to the page</a>
<aside class="side"><a class="brand" href="/"><span class="brand-mark">BCC</span><span class="brand-name">Book Command Center<small>version {e(__version__)} · this PC only</small></span></a>
<nav aria-label="Main">{"".join(nav)}</nav>
<div class="side-foot">Runs only on this computer (127.0.0.1). Nothing here is online.<br><button type="button" class="light" id="theme-toggle">Theme</button></div></aside>
<div class="content"><div class="topbar"><div class="topbar-in">
<form class="searchbox" method="get" action="/search" role="search"><span aria-hidden="true">⌕</span><input id="q" name="q" placeholder="Search every draft, dossier and review" aria-label="Search"><kbd title="Press / to search">/</kbd></form>
<span class="lastscan">Last scan: {e(last)}</span>
<span class="top-actions">{form('scan', 'Scan folders now', light=True, busy='Scanning… (this can take a few minutes)')}{form('export', 'Export catalog', light=True, busy='Exporting…')}</span>
</div></div>
<main id="content">{flash}{body}</main></div></body></html>"""


def form(action, label, light=False, busy=None, confirm=None, danger=False, **fields):
    hidden = "".join(f'<input type="hidden" name="{e(k)}" value="{e(v)}">' for k, v in fields.items())
    cls = " ".join(c for c in ("light" if light else "", "danger" if danger else "") if c)
    attrs = (f' data-busy="{e(busy)}"' if busy else "") + (f' data-confirm="{e(confirm)}"' if confirm else "")
    return (f'<form class="inline" method="post" action="/act"{attrs}><input type="hidden" name="token" value="{TOKEN}">'
            f'<input type="hidden" name="action" value="{e(action)}">{hidden}<button class="{cls}">{e(label)}</button></form>')


def _tile(n, label, href, sub, kind="act"):
    cls = kind if n else "calm"
    return (f"<a class='tile {cls}' href='{href}'><div class='num'>{n}</div><div class='lbl'>{e(label)}</div>"
            f"<div class='sub'>{e(sub)}</div></a>")


def _waiting_receipts():
    return _con.execute("SELECT * FROM receipts WHERE state='validated' AND COALESCE(jason_state,'pending')='pending' "
                        "ORDER BY id").fetchall()


def _failed_open():
    """Failed receipts whose assignment is still open: the AI has to fix and resend them."""
    return _con.execute("SELECT r.* FROM receipts r JOIN assignments a ON a.id=r.assignment_id WHERE r.state='failed' "
                        "AND a.state='open' AND NOT EXISTS (SELECT 1 FROM receipts r2 WHERE r2.assignment_id=r.assignment_id "
                        "AND r2.id>r.id) ORDER BY r.id").fetchall()


def _stale_results():
    out = []
    for (code,) in _con.execute("SELECT DISTINCT code FROM receipts WHERE state='validated' AND "
                                "COALESCE(jason_state,'pending')!='declined'").fetchall():
        out += [dict(x, book=code) for x in assign.affected(_con, code) if x["state"] == "stale"]
    return out


def home(msg=None, err=None):
    allflags = logic.flags(_con)
    warn = sum(1 for f in allflags if f["level"] == "warn")
    waiting, failed, stale = _waiting_receipts(), _failed_open(), _stale_results()
    nd = _con.execute("SELECT COUNT(*) FROM files WHERE present=1 AND role='needs-decision'").fetchone()[0]
    props = len(access.open_proposals(_con))
    conflicts = _con.execute("SELECT COUNT(*) FROM import_conflicts WHERE status='open'").fetchone()[0]
    from . import __version__
    out = [f"<div class='note hidden' id='whatsnew' data-version='{e(__version__)}'>Book Command Center {e(__version__)} is running. "
           f"<a href='/help#new-{e(__version__.replace('.', '-'))}'>See what's new</a> "
           "<button type='button' class='light' data-dismiss>Got it</button></div>",
           "<h1>Today</h1><p class='lede'>What is waiting for you, what the AIs are working on, and every book. "
           "The program points things out; it never decides for you.</p>"]
    if not _con.execute("SELECT 1 FROM books LIMIT 1").fetchone() and seed.seed_missing():
        out.append("<div class='note warn'><b>No books yet.</b> " + e(seed.SEED_MISSING_NOTE.format(path=seed.seed_path())) + "</div>")
    elif meta_get(_con, "seed_problem"):
        out.append("<div class='note warn'><b>The catalog file was not read.</b> " + e(meta_get(_con, "seed_problem"))
                   + " Nothing in your record was changed. Fix the file and start the program again.</div>")
    tiles = [(len(waiting), "Results to accept or decline", "/work#waiting", "validated by BCC's check; only you accept"),
             (len(failed), "Receipts that failed the check", "/work#failed", "the AI has to fix and resend them", "alert"),
             (len(stale), "Results now out of date", "/work#stale", "an input changed after the work was done"),
             (nd, "Files to place", "/decide", "text files the scan could not identify"),
             (props, "Folder suggestions", "/folders", "folders the check thinks belong to a book"),
             (conflicts, "Import conflicts", "/work#conflicts", "findings that disagree with the record"),
             (warn, "Flags to look at", "/flags", "duplicates, copies, missing files")]
    if not any(t[0] for t in tiles):
        out.append("<div class='allclear'><span aria-hidden='true'>✓</span> Nothing is waiting for you.</div>")
    out.append("<div class='tiles'>" + "".join(_tile(*t) for t in tiles) + "</div>")
    # what the AIs are working on, and what happened lately
    work = api.work(_con)["books"]
    titles = {r["code"]: r["title"] for r in _con.execute("SELECT code, title FROM books")}
    rows = []
    for w in work:
        if not (w["next_authorized_action"] or w["holds"] or w["open_assignments"]):
            continue
        na = w["next_authorized_action"]
        rows.append(f"<li><a href='/book/{e(w['code'])}'><span class='code'>{e(w['code'])}</span>{e(titles.get(w['code'], ''))}</a>"
                    + (f"<div class='small'>Next: {e(na['text'])}{' <span class=badge>' + e(na['assigned_to']) + '</span>' if na['assigned_to'] else ''}</div>" if na else
                       "<div class='small muted'>No next action authorized</div>")
                    + "<div class='meta'>"
                    + "".join(f"<span class='badge accent'>A{a['id']} {e(a['ai'])} · {e(a['task'])}</span> " for a in w["open_assignments"][:4])
                    + (f"<span class='badge info'>{len(w['holds'])} on hold</span>" if w["holds"] else "") + "</div></li>")
    events = _con.execute("SELECT * FROM events ORDER BY id DESC LIMIT 8").fetchall()
    out.append("<div class='two'><div><h2>In progress</h2><div class='card'>"
               + ("<ul class='plain'>" + "".join(rows) + "</ul>" if rows else
                  "<div class='empty'>No book has a next action, a hold or an open assignment.</div>")
               + "</div></div><div><h2>Lately</h2><div class='card'><ul class='plain timeline'>"
               + "".join(f"<li><span class='muted'>{e(r['at'][5:16])}</span><span><b>{e(r['action'])}</b> · {e(r['target'] or '')}"
                         f"<span class='muted'> · {e(r['who'])}</span></span></li>" for r in events)
               + "</ul><a class='small' href='/log'>All history →</a></div></div></div>")
    out.append(_library(allflags))
    return page("Today", "".join(out), msg, err, active="today")


def _check_chip(code):
    """The book's latest Publishing Checker result, as a card badge: only a full pass on the whole chapter list is
    "certified"; a limited-coverage pass, a failed check and an out-of-date one each say so."""
    chk, st = logic.latest_check(_con, code)
    if not chk:
        return []
    cov = logic.check_coverage(chk)
    if st["state"] == "stale":
        return ["<span class='badge warn' title='An input changed after the check: run it again'>check out of date</span>"]
    if chk["certified"] and cov == "full":
        return ["<span class='badge ok' title='Full pass on every part of the chapter list (text comparison only)'>certified</span>"]
    if cov == "limited":
        return ["<span class='badge warn' title='The checked text matches, but some content was not checked'>limited check</span>"]
    return [f"<span class='badge bad' title='{e(chk['result'])}'>check not passed</span>"]


def _library(allflags):
    """Every book, grouped by stage, with a filter. Each card says how far along it is and what needs a look."""
    groups = {}
    books = _con.execute("SELECT * FROM books ORDER BY pilot DESC, COALESCE(catalog_no,999), title").fetchall()
    for b in books:
        groups.setdefault(b["stage"], []).append(b)
    nexts = {r["code"]: r for r in _con.execute("SELECT * FROM next_actions WHERE cleared_at IS NULL")}
    held = {r[0] for r in _con.execute("SELECT code FROM holds WHERE cleared_at IS NULL")}
    pilots = [b for b in books if b["pilot"]]
    stages = list(STAGES) + [st for st in groups if st not in STAGES]      # a stage nobody knows still shows its books
    order = [("Pilot books", pilots)] + [(st, [b for b in groups.get(st, []) if not b["pilot"]]) for st in stages]
    present = [st for st in stages if groups.get(st)]
    out = ["<section id='library'><h2>Books <span class='muted small' id='libcount'></span></h2>"
           "<div class='filterbar'><input type='search' id='libfilter' placeholder='Filter by code or title' aria-label='Filter books'>"
           "<button type='button' class='pill' data-stage='all' aria-pressed='true'>All</button>"
           "<button type='button' class='pill' data-stage='pilot' aria-pressed='false'>Pilot</button>"
           + "".join(f"<button type='button' class='pill' data-stage='{e(st)}' aria-pressed='false'>{e(st)}</button>" for st in present)
           + "</div><p class='tiny muted'>Stages marked <i>imported</i> come from the Oct 5 Book Catalog and wait for your confirmation.</p>"]
    for st, bs in order:
        if not bs:
            continue
        out.append(f"<div class='libgroup'><h3>{e(st)} <span class='muted small groupcount'>({len(bs)})</span></h3><div class='grid'>")
        for b in bs:
            units = logic.book_units(_con, b["code"]) if b["pilot"] or _scanned(b["code"]) else []
            acc = sum(1 for u in units if u["accepted"])
            fl = sum(1 for f in allflags if f["book"] == b["code"] and f["level"] == "warn")
            chips = [f"<span class='badge accent'>{e(b['stage'])}</span>"]
            if not (b["stage_source"] or "").startswith("confirmed"):
                chips.append("<span class='badge'>imported stage</span>")
            fst = access.folder_state(_con, b["code"])
            if not fst["ok"]:
                chips.append(f"<span class='badge warn'>{e(fst['state'])}</span>")
            if fl:
                chips.append(f"<span class='badge warn'>{fl} flag{'s' if fl != 1 else ''}</span>")
            if b["code"] in held:
                chips.append("<span class='badge info'>on hold</span>")
            if b["code"] in nexts:
                chips.append(f"<span class='badge ok'>next: {e((nexts[b['code']]['assigned_to'] or 'set'))}</span>")
            chips += _check_chip(b["code"])
            bar = ""
            if units:
                pct = round(100 * acc / len(units))
                bar = (f"<div class='progress-label'><span>{acc} of {len(units)} parts accepted</span><span>{pct}%</span></div>"
                       f"<div class='progress' role='img' aria-label='{pct}% accepted'><span style='width:{pct}%'></span></div>")
            elif fst["ok"]:
                bar = "<div class='tiny muted'>No parts found yet</div>"
            text = " ".join(x for x in (b["code"], b["title"], b["subtitle"] or "", b["stage"] or "") if x).lower()
            out.append(f"<a class='card book' href='/book/{e(b['code'])}' data-text='{e(text)}' data-stage='{e(b['stage'])}'"
                       f"{' data-pilot' if b['pilot'] else ''}><div><span class='code'>{e(b['code'])}</span>"
                       f"<span class='title'>{e(b['title'])}</span></div><div class='meta'>{''.join(chips)}</div>{bar}</a>")
        out.append("</div></div>")
    out.append("</section>")
    return "".join(out)


_help = {}


def help_page():
    """The README, inside the dashboard, with its contents beside it. Read again only when the file changes."""
    from .db import APP_DIR
    from . import helpdoc
    path = APP_DIR / "README.md"
    try:
        st = path.stat()
    except OSError:
        return page("Help", "<h1>Help</h1><div class='empty'>README.md is not in the program folder.</div>", active="help")
    if _help.get("key") != (st.st_mtime, st.st_size):
        _help.update(key=(st.st_mtime, st.st_size), data=helpdoc.render(path.read_text(encoding="utf-8", errors="replace")))
    toc, body = _help["data"]
    return page("Help", "<div class='helpgrid'><nav class='card toc' aria-label='Contents'><b>Contents</b><ul class='plain small'>"
                + "".join(f"<li><a href='#{e(s)}'>{e(t)}</a></li>" for s, t in toc)
                + "</ul><p class='tiny muted'>This is README.md from the program folder.</p></nav>"
                f"<article class='helpdoc'>{body}</article></div>", active="help")


def _scanned(code):
    return _con.execute("SELECT 1 FROM files WHERE book=? OR folder_book=? LIMIT 1", (code, code)).fetchone() is not None


def book_page(code, msg=None, err=None):
    b = _con.execute("SELECT * FROM books WHERE code=?", (code,)).fetchone()
    if not b:
        return page("Not found", "<div class='empty'>No such book. <a href='/'>Back to Today</a></div>")
    units = logic.book_units(_con, code)
    fl = logic.flags(_con, code)
    stage_opts = "".join(f"<option {'selected' if s == b['stage'] else ''}>{e(s)}</option>" for s in STAGES)
    sm0 = clearance.summary(_con, code)
    acc_n = sum(1 for u in units if u["accepted"])
    na0, holds0 = access.next_action(_con, code), access.holds(_con, code)
    open_a = _con.execute("SELECT COUNT(*) FROM assignments WHERE code=? AND state='open'", (code,)).fetchone()[0]
    wait_n = _con.execute("SELECT COUNT(*) FROM receipts WHERE code=? AND state='validated' AND COALESCE(jason_state,'pending')='pending'",
                          (code,)).fetchone()[0]
    warn_n = sum(1 for f in fl if f["level"] == "warn")
    glance = [("Stage", f"<span class='small'>{e(b['stage'])}</span>"
               + ("" if (b["stage_source"] or "").startswith("confirmed") else "<div class='tiny muted'>imported, unconfirmed</div>")),
              ("Parts accepted", f"{acc_n} / {len(units)}" if units else "<span class='small muted'>none found</span>"),
              ("Open issues", f"<a href='/book/{e(code)}/issues'>{sm0['open']}</a>"),
              ("Flags", f"<span class='{'warn' if warn_n else ''}'>{warn_n}</span>"),
              ("Holds", f"<span class='{'warn' if holds0 else ''}'>{len(holds0)}</span>"),
              ("Next action", f"<span class='small'>{e(na0['assigned_to'] or 'set')}</span>" if na0 else "<span class='small muted'>none</span>"),
              ("Open assignments", str(open_a)),
              ("Results for you", f"<a class='{'warn' if wait_n else ''}' href='/work?book={e(code)}#waiting'>{wait_n}</a>")]
    sections = [("parts", "Parts"), ("authority", "Folders and authority"), ("assignments", "Assignments"),
                ("chapters", "Chapter list"), ("checker", "Publishing Checker"), ("outputs", "Outputs"), ("research", "Research"), ("sources", "Sources"), ("citations", "Citations"), ("clearance", "Clearance"), ("flags", "Flags"),
                ("files", "All files")]
    out = [f"<p class='crumb'><a href='/'>Today</a> › {e(b['stage'])}</p>",
           f"<h1><span class='code'>{e(code)}</span>{e(b['title'])}</h1>",
           f"<p class='lede'>{e(b['subtitle'] or '')} <a class='btn' href='/book/{e(code)}/resume'>Resume this book</a></p>",
           "<div class='glance'>" + "".join(f"<div class='card'><div class='k'>{e(k)}</div><div class='v'>{v}</div></div>" for k, v in glance) + "</div>",
           "<nav class='sectnav' aria-label='On this page'>" + "".join(f"<a href='#{a}'>{e(t)}</a>" for a, t in sections) + "</nav>",
           f"<div class='card'><b>Stage:</b> {e(b['stage'])} <span class='muted'>({e(b['stage_source'])}, {e(b['stage_date'])})</span>"
           f"<form method='post' action='/act' style='margin-top:8px'><input type='hidden' name='token' value='{TOKEN}'>"
           f"<input type='hidden' name='action' value='stage'><input type='hidden' name='code' value='{e(code)}'>"
           f"<select name='stage'>{stage_opts}</select> <input name='note' placeholder='Note (optional)' size='30'> "
           f"<button>Confirm stage</button></form>"
           f"<p class='small muted'>Only your explicit instruction sets the stage. A finished draft, cover or review packet does not move a book.</p>"
           f"<b>Working folder (iCloud):</b> {e(b['working'] or '—')}<br><b>Dropbox Moon Book:</b> {e(b['dropbox'] or '—')}</div>"]
    access_html = _book_access_section(code)
    if not units:
        sb = _cfg.get("scan_books")
        why = (f"{code} is not in <code>scan_books</code> in config.json." if sb != "all" and code not in (sb or [])
               else e(access.folder_state(_con, code)["text"]) if not access.folder_state(_con, code)["ok"]
               else "Its folders were scanned, but no chapter or manuscript files were recognized. See <a href='/decide'>Needs a decision</a>.")
        out.append(f"<h2 id='parts'>Parts</h2><div class='empty'>No parts found for this book. {why}</div>")
    else:
        out.append("<h2 id='parts'>Parts</h2><div class='tablewrap'><table><tr><th>Part</th><th>Accepted file</th><th>Newest file found</th><th>Status</th><th></th></tr>")
        for u in units:
            a, n = u["accepted"], u["newest"]
            cls = {"accepted": "ok", "newer file than accepted": "warn"}.get(u["status"], "")
            out.append(f"<tr><td><b>{e(u['label'])}</b><br><span class='small muted'>{e(u['title'] or '')}</span></td>"
                       f"<td>{e(a['src_name']) + '<br><span class=small>accepted ' + e(a['accepted_at'][:16]) + '</span>' if a else '—'}</td>"
                       f"<td>{e(n['name']) + '<br><span class=small>' + e(logic.fmt_time(n['mtime'])) + ' · ' + e(n['root_kind']) + (' · ' + str(n['words']) + ' words' if n['words'] else '') + '</span>' if n else '<span class=muted>no draft file</span>'}</td>"
                       f"<td><span class='badge {cls}'>{e(u['status'])}</span><br><span class='tiny muted'>{len(u['candidates'])} candidate file(s)</span></td>"
                       f"<td><a class='btn light' href='/book/{e(code)}/{e(u['unit'])}'>Open</a></td></tr>")
        out.append("</table></div>")
    out.append(access_html)
    ls = _con.execute("SELECT * FROM listings WHERE code=?", (code,)).fetchall()
    if ls:
        out.append("<h2>Editions and stores</h2><table><tr><th>Format</th><th>Store</th><th>Status</th><th>ID / link</th><th>Next action</th><th>Evidence</th></tr>")
        for l in ls:
            out.append(f"<tr><td>{e(l['format'])}</td><td>{e(l['destination'])}</td><td><b>{e(l['status'])}</b></td>"
                       f"<td class='small'>{e(l['platform_id'])}</td><td class='small'>{e(l['next_action'])}</td>"
                       f"<td class='small muted'>{e(l['evidence_date'])} · {e(l['source'])}</td></tr>")
        out.append("</table>")
    exp = logic.expected_parts(_con, code)
    out.append("<h2 id='chapters'>Chapter list</h2><div class='card'><p class='small muted'>The parts this book must contain, in reading order. "
               "Without it, no check can be certified complete. Example: <code>FM, INT, C1-C15, IL1, CON</code></p>"
               f"<form method='post' action='/act'><input type='hidden' name='token' value='{TOKEN}'><input type='hidden' name='action' value='parts'>"
               f"<input type='hidden' name='code' value='{e(code)}'><input name='spec' size='60' value='{e(', '.join(exp))}' placeholder='INT, C1-C15, CON'> "
               f"<button>Save chapter list</button></form></div>")
    out.append("<h2 id='checker'>Publishing Checker</h2><div class='card'>"
               "<p class='small muted'>Builds the checker's manifest from the parts you have accepted, in chapter-list order. "
               "A result is <b>certified</b> only when the text matches <i>and</i> every part on the chapter list was included. "
               "Even then it is a text comparison, not publication approval.</p>"
               f"{form('manifest', 'Build manifest', code=code)} {form('check', 'Run Publishing Checker', light=True, code=code)}")
    try:
        checker_options = checker_handoff.book_options(_con, code)
        checker_warning = ""
    except ValueError as exc:
        checker_options = {}
        checker_warning = f"<p class='warn'>{e(exc)}</p>"
    option_fields = []
    for key, label in (("epub_leave_out", "EPUB page filenames approved to leave out"),
                       ("approved_headers_footers", "Approved header and footer wording")):
        checked = "checked" if key in checker_options else ""
        value = e("\n".join(checker_options.get(key, [])))
        option_fields.append(f"<p><label><input type='checkbox' name='{key}_enabled' value='1' {checked}> {label}</label><br>"
                             f"<textarea name='{key}' rows='3' cols='55'>{value}</textarea></p>")
    out.append("<h3>Checker options for this book</h3><p class='small muted'>Enter approved entries, one per line. "
               "Enable a list to require it in every check. An enabled blank header/footer list allows no wording. "
               "Checks with explicit options require the verified Checker package.</p>" + checker_warning
               + _post("checker_options", "".join(option_fields) + "<button class='light'>Save Checker options</button>", code=code))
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
                         + ("limited coverage, so this is NOT a full pass" if cov == "limited" else "no readable result line, so open the report to confirm"
                            if logic.report_present(c) else "nothing: the report is no longer there, so run the check again") + "</span>"), "warn"
        elif cov == "limited":
            cert, cls = " <span class='warn'>· limited coverage: NOT certified</span>", "warn"
        else:
            cert, cls = "", ("bad" if not str(c["result"]).startswith("NOT RUN") else "muted")
        probs = json.loads(c["problems"] or "[]")
        out.append(f"<div class='small'>{e(c['at'])}: <b class='{cls}'>{e(c['result'])}</b>{cert}{tag}"
                   + (f"<br><span class='muted'>Incomplete because: {e('; '.join(probs))}</span>" if probs else "")
                   + f"<br><span class='muted'>{e(c['report_path'])}</span></div>")
    out.append("</div>")
    out.append(_outputs_section(code))
    out.append(_research_section(code))
    out.append(_sources_section(code))
    st = _con.execute("SELECT citation_style FROM books WHERE code=?", (code,)).fetchone()["citation_style"]
    out.append("<h2 id='citations'>Citations</h2><div class='card'><p class='small muted'>Choose how this book cites its sources, "
               "and the accepted parts can be checked against it. Nothing is checked until you choose.</p>"
               + _post("citation_style", "<select name='style'><option value=''>Not checked</option>"
                       + "".join(f"<option value='{k}' {'selected' if k == st else ''}>{e(v)}</option>" for k, v in citations.STYLES.items())
                       + "</select> <button class='light'>Save</button>", code=code)
               + (f"<a class='btn light' href='/book/{e(code)}/citations'>Check the accepted parts</a>" if st == "chapter-notes" else "")
               + "</div>")
    sm = clearance.summary(_con, code)
    verdict = f"<b class='{_vclass(sm)}'>{e(clearance.STATE_TEXT[sm['state']])}</b>"
    out.append(f"<h2 id='clearance'>Finishing and source clearance</h2><div class='card'>{verdict} "
               f"<a href='/book/{e(code)}/issues'>Open the issue list ({sm['open']} open of {sm['total']})</a>"
               + _blocker_list(sm)
               + "<div class='small muted'>" + " · ".join(f"{e(k)}: {v}" for k, v in sm["by_category"].items()) + "</div></div>")
    warn = [f for f in fl if f["level"] == "warn"]
    info = [f for f in fl if f["level"] != "warn"]
    out.append(f"<h2 id='flags'>Flags ({len(warn)} to look at, {len(info)} for information)</h2>")
    out.append(flag_table(warn + info) if warn or info else "<div class='empty'>No flags for this book.</div>")
    files = _con.execute("SELECT * FROM files WHERE (book=? OR folder_book=?) AND present=1 ORDER BY role, rel", (code, code)).fetchall()
    out.append(f"<h2 id='files'>All files ({len(files)})</h2>")
    if files:
        out.append("<details><summary>Show every file the scan found, grouped by role</summary>")
        out.append(file_table(files))
        out.append("</details>")
    return page(b["title"], "".join(out), msg, err)


def _outputs_section(code):
    """Word count, building the manuscript and listening ZIP from accepted parts, and their history (0.4.9). Read-only."""
    r = outputs.readiness(_con, code)
    out = ["<h2 id='outputs'>Outputs from accepted parts</h2><div class='card'>"
           "<p class='small muted'>Built only from the parts you have accepted, in chapter-list order, and written to the program's own "
           "<code>data\\outputs</code> folder (never to your book folders). Each output records the exact accepted version of every part. "
           "When one of those parts changes, the output is marked <b>out of date</b> and any approval of it lapses. Building again "
           "from unchanged parts reuses the same output.</p>"]
    if r["parts"]:
        rows = "".join(f"<tr><td>{p['ord']}</td><td><b>{e(logic.unit_label(p['unit']))}</b></td><td class='small'>{e(p['accepted']['src_name'])}</td>"
                       f"<td class='num'>{'' if p['accepted']['words'] is None else format(p['accepted']['words'], ',')}</td></tr>"
                       for p in r["parts"])
        unknown = (f" <span class='warn small'>(not counted: {e(', '.join(r['words_unknown']))})</span>" if r["words_unknown"] else "")
        out.append("<details><summary>Word count: <b>" + format(r["words"], ",") + "</b> words in " + str(len(r["parts"]))
                   + f" accepted part(s){unknown}</summary><div class='tablewrap'><table><tr><th>#</th><th>Part</th><th>Accepted file</th>"
                   f"<th>Words</th></tr>{rows}</table></div><p class='tiny muted'>Words are counted as at acceptance: the text read "
                   "from the accepted file, split on spaces.</p></details>")
    if r["problems"]:
        out.append("<div class='small warn'><b>Not ready to build:</b><ul>" + "".join(f"<li>{e(x)}</li>" for x in r["problems"]) + "</ul></div>")
    else:
        out.append(f"{form('build_output', 'Build manuscript (.docx and .txt)', busy='Building…', code=code, kind='manuscript')} "
                   f"{form('build_output', 'Build listening ZIP', light=True, busy='Building…', code=code, kind='listening_zip')}")
    rows = outputs.listing(_con, code)
    if rows:
        out.append("<div class='tablewrap'><table><tr><th>Output</th><th>Built</th><th>File</th><th>State</th><th>Your approval</th></tr>")
        for o, st in rows:
            if st["current"]:
                state = "<span class='badge ok'>current</span>"
            else:
                state = f"<span class='badge warn'>out of date</span><br><span class='tiny muted'>{e(st['why'])}</span>"
            if st["approved"]:
                appr = (f"<span class='ok'>approved {e(o['approved_at'][:16])}</span><br><span class='tiny muted'>{e(o['approved_note'])}</span>"
                        + _post("withdraw_output", "<input name='note' placeholder='Why (optional)' size='16'> <button class='light'>Withdraw</button>",
                                output=o["id"], code=code))
            elif st["current"]:
                appr = _post("approve_output", "<input name='note' placeholder='Note (optional)' size='16'> <button>Approve this file</button>",
                             confirm=f"Approve O{o['id']}, this exact file (sha256 {o['file_sha256'][:12]})? It does not publish or send anything.",
                             output=o["id"], code=code)
            else:
                appr = "<span class='muted small'>can't be approved: out of date</span>"
            if o["lapsed"]:
                appr += f"<br><span class='tiny muted'>{e(o['lapsed'])}</span>"
            left = json.loads(o["left_out"] or "[]")
            if left:
                state += "<br><span class='tiny warn'>Not carried over: " + e(" ".join(left)) + "</span>"
            out.append(f"<tr><td><b>O{o['id']}</b> {e(outputs.KINDS.get(o['kind'], o['kind']))}</td><td class='small'>{e(o['created_at'][:16])}</td>"
                       f"<td class='small'>{e(os.path.basename(o['path']))}<br><span class='tiny muted'>sha256 {e(o['file_sha256'][:16])} · "
                       f"{_size(o['size'])} · {format(o['words'] or 0, ',')} words</span></td><td>{state}</td><td>{appr}</td></tr>")
        out.append("</table></div>")
    found = fidelity.candidates(_con, code)
    out.append("<h3>Production files found</h3><p class='small muted'>Whole-book files found in your folders (EPUBs, PDFs and "
               "manuscripts). Each has four separate results: <b>source fidelity</b> (its text matches your accepted parts), "
               "<b>EPUBCheck</b>, your <b>reading inspection</b>, and your <b>release approval</b> of that exact file.</p>")
    out.append("<ul class='small'>" + "".join(
        f"<li>{e(f['name'])} <span class='tiny muted'>{e(logic.fmt_time(f['mtime']))} · sha256 {e((f['sha256'] or '')[:12])}</span> "
        f"<a href='/book/{e(code)}/fidelity/{f['id']}'>Production results</a>{_release_badge(f)}</li>" for f in found) + "</ul>"
               if found else "<p class='small muted'>No EPUB, PDF or whole manuscript was found for this book at the last scan.</p>")
    out.append("</div>")
    return "".join(out)


def _release_badge(f):
    rel, lapsed = production.release(_con, f)
    if not rel:
        return ""
    return (" <span class='badge warn'>release approval lapsed</span>" if lapsed
            else " <span class='badge ok'>approved for release</span>")


def _production_sections(code, f, st):
    """Format validation, reading inspection and release approval for one exact file (0.4.13)."""
    sha = f"sha256 {e((f['sha256'] or '')[:12])}"
    out = ["<h2>Format validation (EPUBCheck)</h2><div class='card'>"]
    fmt = st["format"]
    if not st["format_applies"]:
        out.append("<p class='small muted'>EPUBCheck checks EPUB files only; it doesn't apply to this file.</p>")
    else:
        if fmt:
            d = json.loads(fmt["detail"])
            out.append(f"<p><span class='badge {'ok' if fmt['result'] == 'pass' else 'bad'}'>{'passed' if fmt['result'] == 'pass' else 'failed'}"
                       f"</span> <span class='small'>{d['fatals']} fatal, {d['errors']} errors, {d['warnings']} warnings · EPUBCheck "
                       f"{e(d['version'])} · {e(fmt['at'][:16])}</span></p>")
            if d["messages"]:
                out.append("<details><summary class='small'>Its messages</summary><ul class='tiny'>"
                           + "".join(f"<li>{e(m)}</li>" for m in d["messages"]) + "</ul></details>")
        else:
            out.append(f"<p class='small muted'>Not run on this exact file ({sha}).</p>")
        out.append(form("run_epubcheck", "Run EPUBCheck", light=bool(fmt), busy="Checking…", code=code, file=f["id"])
                   + "<p class='tiny muted'>It checks conformance with the EPUB standard only, not your text. It needs Java and "
                   "EPUBCheck on this PC, named in config.json as <code>epubcheck_jar</code>.</p>")
    out.append("</div><h2>Reading inspection</h2><div class='card'>")
    insp = st["inspection"]
    if insp:
        d = json.loads(insp["detail"])
        out.append(f"<p><span class='badge {'ok' if insp['result'] == 'fine' else 'bad'}'>{'all fine' if insp['result'] == 'fine' else 'problems found'}"
                   f"</span> <span class='small'>{e(insp['at'][:16])} by {e(insp['by'])}</span></p><ul class='small'>"
                   + "".join(f"<li>{e(label)}: <b>{e(production.ANSWERS[d[k]])}</b></li>" for k, label in production.INSPECTION)
                   + "</ul>" + (f"<p class='small'>Note: {e(insp['note'])}</p>" if insp["note"] else ""))
    rows = "".join(f"<tr><td>{e(label)}</td><td><select name='{k}' required><option value=''>choose</option>"
                   + "".join(f"<option value='{a}'>{e(t)}</option>" for a, t in production.ANSWERS.items())
                   + "</select></td></tr>" for k, label in production.INSPECTION)
    out.append("<details" + ("" if insp else " open") + "><summary class='small'>" + ("Record it again" if insp else "Record your inspection")
               + f" of this exact file ({sha})</summary>"
               + _post("record_inspection", f"<table>{rows}</table><input name='note' placeholder='Note (needed for a problem)' size='40'> "
                       "<button>Record inspection</button>", code=code, file=f["id"]) + "</details></div>")
    out.append("<h2>Release approval</h2><div class='card'>")
    rel = st["release"]
    if rel and st["release_current"]:
        out.append(f"<p><span class='badge ok'>approved for release</span> <span class='small'>PR{rel['id']} · {e(rel['at'][:16])} by "
                   f"{e(rel['by'])}{' · ' + e(rel['note']) if rel['note'] else ''}</span></p>"
                   + _post("withdraw_production", "<input name='note' placeholder='Why' size='24' required> <button class='light'>Withdraw "
                           "the approval</button>", code=code, file=f["id"], result=rel["id"]))
    else:
        if rel:
            out.append(f"<p class='small warn'>Approval PR{rel['id']} of {e(rel['at'][:16])} lapsed: {e(st['release_lapsed'])}.</p>")
        minor = st["fidelity"]["state"] == "minor"
        out.append(_post("approve_release", ("<label class='small'><input type='checkbox' name='accept_minor' value='1'> I have looked at "
                                             "the punctuation differences and accept them</label><br>" if minor else "")
                         + "<input name='note' placeholder='Note (optional)' size='30'> <button>Approve this file for release</button>",
                         confirm=f"Approve {f['name']} (sha256 {(f['sha256'] or '')[:12]}) for release? It publishes, uploads and sends nothing.",
                         code=code, file=f["id"])
                   + "<p class='tiny muted'>Needs, for this exact file: source fidelity matching (punctuation differences only if "
                   "you accept them), EPUBCheck passed (EPUBs), your reading inspection all fine, and no hold. If the file or one "
                   "of your accepted parts changes, the approval lapses by itself. Approving publishes nothing.</p>")
    out.append("</div>")
    hist = production.history(_con, f)
    if hist:
        out.append("<details><summary class='small'>History of this file's results</summary><ul class='tiny'>" + "".join(
            f"<li>PR{h['id']} {e(h['kind'])}: {e(h['result'])} · {e(h['at'][:16])} · sha256 {e((h['sha256'] or '')[:12])}"
            + (f" · withdrawn {e(h['withdrawn_at'][:16])}: {e(h['withdrawn_note'])}" if h["withdrawn_at"] else "") + "</li>"
            for h in hist) + "</ul></details>")
    return "".join(out)


def _conversation_html(text):
    """A recorded conversation: a link when it is a web address, otherwise plain text."""
    if not text:
        return "<span class='muted'>not recorded</span>"
    if re.match(r"https?://[^\s<>\"']+$", text):
        return f"<a href='{e(text)}' rel='noreferrer noopener' target='_blank'>{e(text)}</a>"
    return e(text)


def resume_page(code, msg=None, err=None):
    """§5.4 Resume this book: one screen with where the book stands and what's next. Read-only except its own forms."""
    try:
        s = resume.screen(_con, _cfg, code)
    except LookupError:
        return page("Not found", "<div class='empty'>No such book. <a href='/'>Back to Today</a></div>")
    b, r = s["book"], s["resume"]
    code, na = b["code"], r["authorization"]["next_action"]
    out = [f"<p class='crumb'><a href='/'>Today</a> › <a href='/book/{e(code)}'>{e(code)}</a> › Resume</p>",
           f"<h1><span class='code'>{e(code)}</span>Resume: {e(b['title'])}</h1>",
           "<p class='lede'>Where this book stands and what comes next, on one screen.</p>"]
    stage = e(b["stage"]) + ("" if r["book"]["stage_confirmed"] else " <span class='tiny muted'>(imported, unconfirmed)</span>")
    out.append(f"<div class='card'><b>Stage:</b> {stage}<br><b>Parts accepted:</b> {len(s['accepted'])} of {len(s['units'])}"
               + (f"<br><b>Last scan:</b> {e((r['last_scan'] or 'never')[:16])}" ) + "</div>")
    hl = r["holds"]
    out.append("<h2>Restrictions</h2><div class='card'>"
               + ("<span class='muted'>No holds. Nothing is protected from change.</span>" if not hl else
                  "<ul>" + "".join(f"<li><b class='warn'>{e(h['unit'])}</b>: {e(h['text'])} <span class='tiny muted'>({e(h['set_at'][:10])})</span></li>"
                                   for h in hl) + "</ul>")
               + f"<div class='tiny muted'>Holds are set and cleared on the <a href='/book/{e(code)}#authority'>book page</a>.</div></div>")
    out.append("<h2>Next authorized action</h2><div class='card'>"
               + (f"<b>{e(na['text'])}</b>{' · for ' + e(na['assigned_to']) if na['assigned_to'] else ''} "
                  f"<span class='tiny muted'>set by {e(na['set_by'])}, {e(na['set_at'][:16])}</span>" if na else
                  "<span class='warn'>None.</span> AIs are told to ask you first.")
               + f" <a href='/book/{e(code)}#authority'>Change it</a></div>")
    out.append("<h2>Waiting on you</h2><div class='card'>"
               + ("<ul>" + "".join(f"<li><a href='{e(link)}'>{n} {e(text)}</a></li>" if n > 1 or "no next action" not in text else
                                   f"<li><a href='{e(link)}'>{e(text)}</a></li>" for n, text, link in s["on_jason"]) + "</ul>"
                  if s["on_jason"] else "<span class='ok'>Nothing.</span>") + "</div>")
    out.append("<h2>Waiting on an AI</h2><div class='card'>"
               + ("<ul>" + "".join(f"<li><a href='/assignment/{a['id']}'>A{a['id']}</a> {e(a['ai'])} · {e(a['task'])} · "
                                   f"{e(', '.join(json.loads(a['scope'])) if a['scope'] else 'whole book')} "
                                   f"<span class='tiny muted'>assigned {e(a['created'][:16])}</span></li>" for a in s["on_ai"]) + "</ul>"
                  if s["on_ai"] else "<span class='muted'>No open assignments.</span>") + "</div>")
    out.append("<h2>Done last</h2><div class='card'>"
               + ("<ul>" + "".join(f"<li class='small'>{e(ev['at'][:16])} · {e(ev['who'])}: {e(ev['action'])} "
                                   f"<span class='muted'>{e(ev['target'])}{' · ' + e((ev['after'] or '')[:90]) if ev['after'] else ''}</span></li>"
                                   for ev in s["recent"]) + "</ul>" if s["recent"] else "<span class='muted'>Nothing recorded yet.</span>")
               + "</div>")
    out.append("<h2>Accepted parts and their evidence</h2><div class='card'>"
               + ("<table><tr><th>Part</th><th>Accepted file</th><th>When, by whom</th><th>Evidence</th></tr>"
                  + "".join(f"<tr><td>{e(u['label'])}</td><td class='small'>{e(u['accepted']['src_name'])}</td>"
                            f"<td class='small'>{e(u['accepted']['accepted_at'][:16])}, {e(u['accepted']['by'])}</td>"
                            f"<td class='small'>{e(u['accepted']['evidence'] or '')}"
                            + ("" if u["status"] == "accepted" else f" <span class='warn'>· {e(u['status'])}</span>") + "</td></tr>"
                            for u in s["accepted"]) + "</table>" if s["accepted"] else "<span class='muted'>No part accepted yet.</span>")
               + "</div>")
    fs = s["folder_state"]
    out.append("<h2>Conversation and folders</h2><div class='card'>"
               f"<b>Working conversation:</b> {_conversation_html(b['conversation'])}"
               + _post("conversation_set", f"<input name='text' size='60' value='{e(b['conversation'] or '')}' "
                       "placeholder='A link to the conversation, or its name'> <button class='light'>Save</button>", code=code)
               + f"<b>Folders:</b> <span class='{'ok' if fs['state'] == 'verified' else 'warn'}'>{e(fs['state'])}</span>"
               "<ul>" + "".join(f"<li class='small'>{e(f['root_kind'])}: {e(f['rel'])} · {e(f['state'])}</li>" for f in s["folders"]) + "</ul>"
               + f"<div class='small'>Working folder (iCloud): {e(b['working'] or '—')}<br>Dropbox Moon Book: {e(b['dropbox'] or '—')}</div></div>")
    pk = s["packets"]
    out.append("<h2>Resume handoff</h2><div class='card'><p class='small muted'>A packet with the files the work needs (their text "
               "and the originals), the rules, holds and the next action, for an AI that can't reach this PC. Every file in it "
               "is read first: one that can't be read is named as missing, never just listed.</p>"
               + ("<ul>" + "".join(f"<li class='small'><b>{e(h['packet_id'])}</b> {e(h['task'])} · {e(h['created'][:16])} · "
                                   + ("<span class='ok'>current</span>" if handoff.check(_con, h)["current"] else "<span class='warn'>out of date</span>")
                                   + f" <span class='muted'>{e(h['path'])}</span></li>" for h in pk) + "</ul>" if pk else "")
               + _post("handoff_make", "Make one for: <select name='task'>"
                       + "".join(f"<option value='{k}'>{e(v)}</option>" for k, v in access.TASKS.items())
                       + "</select> <input name='assigned_to' size='12' placeholder='For which AI'> <button>Make the handoff</button>", code=code)
               + f"<div class='tiny muted'>AIs on this PC can read the same in one answer: <a href='/api/resume/{e(code)}'>/api/resume/{e(code)}</a></div></div>")
    out.append("<h2>Word report</h2><div class='card'><p class='small muted'>Everything on this screen, plus the parts, review "
               "issues, production files and sources, as a Word file you can read, print or pass on. It goes to the export "
               f"folder ({e(str(Path(_cfg['_export']) / 'Reports'))}), under a new name each time.</p>"
               + form("book_report", "Make a Word report", code=code) + "</div>")
    return page(f"Resume {code}", "".join(out), msg, err)


def citations_page(code):
    b = _con.execute("SELECT * FROM books WHERE code=?", (code,)).fetchone()
    if not b:
        return page("Not found", "<div class='empty'>No such book. <a href='/'>Back to Today</a></div>")
    r = citations.check_book(_con, b["code"])
    out = [f"<p class='crumb'><a href='/'>Today</a> › <a href='/book/{e(b['code'])}#citations'>{e(b['code'])}</a> › Citations</p>",
           f"<h1><span class='code'>{e(b['code'])}</span>Citations: {e(b['title'])}</h1>"]
    if r["style"] != "chapter-notes":
        out.append("<div class='empty'>This book's citation style isn't set to chapter notes, so there is nothing to check. "
                   f"Choose it on the <a href='/book/{e(b['code'])}#citations'>book page</a>.</div>")
    elif not r["parts"]:
        out.append("<div class='empty'>No part is accepted yet.</div>")
    else:
        bad = sum(1 for p in r["parts"] if p["problems"])
        out.append(f"<p class='lede'>{len(r['parts'])} accepted part(s) checked: "
                   + (f"<span class='warn'>{bad} with something to look at</span>" if bad else "<span class='ok'>all in order</span>")
                   + ". A check of the numbering and the register, not of whether each note supports its claim.</p>"
                   "<div class='tablewrap'><table><tr><th>Part</th><th>Note numbers</th><th>Notes</th><th>To look at</th></tr>"
                   + "".join(f"<tr><td>{e(logic.unit_label(p['unit']))}<div class='tiny muted'>{e(p['file'])}</div></td>"
                             f"<td>{e(p['markers'] if p['markers'] is not None else '—')}</td><td>{e(p['notes'] if p['notes'] is not None else '—')}</td>"
                             f"<td class='small'>{'<br>'.join(e(x) for x in p['problems']) or '<span class=ok>in order</span>'}</td></tr>"
                             for p in r["parts"]) + "</table></div>")
    return page(f"Citations {b['code']}", "".join(out))


def compare_page(run=False):
    out = ["<h1>Across books</h1><p class='lede'>Passages that appear in more than one book, side by side: a case study or a "
           "paragraph you used in two books. It reads the accepted text of every book (this can take a minute) and changes nothing.</p>"
           f"<form method='get' action='/compare'><input type='hidden' name='run' value='1'><button>Compare the books now</button></form>"]
    if run:
        r = compare.repeats(_con)
        out.append(f"<p class='muted'>{r['read']} accepted part(s) read. {len(r['pairs'])} passage(s) found in two books. "
                   "Only near-word-for-word reuse is found (eight words in a row in common); a passage rewritten in other words isn't.</p>")
        if r["unreadable"]:
            out.append("<details><summary>Couldn't be read (" + str(len(r["unreadable"])) + ")</summary><ul>"
                       + "".join(f"<li class='small'>{e(x)}</li>" for x in r["unreadable"]) + "</ul></details>")
        for p in r["pairs"][:100]:
            side = lambda x: (f"<td style='width:50%;vertical-align:top'><b><a href='/book/{e(x['code'])}'>{e(x['code'])}</a> "
                              f"{e(logic.unit_label(x['unit']))}</b>, paragraph {x['n']}<div class='tiny muted'>{e(x['file'])}</div>"
                              f"<div class='small'>{e(x['text'])}</div></td>")
            out.append(f"<div class='card'><div class='small'>{int(p['share'] * 100)}% in common</div>"
                       f"<table><tr>{side(p['a'])}{side(p['b'])}</tr></table></div>")
        if len(r["pairs"]) > 100:
            out.append("<p class='muted'>The first 100 are shown, strongest first.</p>")
    return page("Across books", "".join(out), active="compare")


def fidelity_page(code, file_id):
    """Source fidelity of one whole-book file (0.4.12). Read-only."""
    f = _con.execute("SELECT * FROM files WHERE id=? AND book=?", (file_id, code)).fetchone()
    if not f:
        return page("Not found", f"<div class='empty'>No such file for this book. <a href='/book/{e(code)}#outputs'>Back to {e(code)}</a></div>")
    st = production.status(_con, f)
    c = st["fidelity"]
    cls = {"matches": "ok", "differs": "bad"}.get(c["state"], "warn")
    out = [f"<p class='crumb'><a href='/'>Today</a> › <a href='/book/{e(code)}#outputs'>{e(code)}</a> › Source fidelity</p>",
           f"<h1><span class='code'>{e(code)}</span>Production results</h1>",
           f"<div class='card'><b>{e(f['name'])}</b><br><span class='small muted'>{e(f['path'])}<br>sha256 {e(f['sha256'] or '')}</span>"
           f"<p><b>Source fidelity:</b> <span class='badge {cls}'>{e(fidelity.STATE_TEXT[c['state']])}</span></p>"
           + ("" if c["state"] in ("matches", "minor") else f"<p class='small'>{e(c['why'])}</p>")
           + f"<p class='tiny muted'>{e(c['limits'])} Check version {c['check_version']}.</p></div>"]
    if c["parts"]:
        out.append("<div class='tablewrap'><table><tr><th>#</th><th>Part</th><th>Accepted file</th><th>In this file</th></tr>")
        for p in c["parts"]:
            pc = {"matches": "ok", "differs": "bad"}.get(p["state"], "warn")
            det = ""
            if p["other_version"]:
                det += f"<br><span class='small bad'>Carries {e(p['other_version'])}, not the accepted version.</span>"
            if p["differences"]:
                det += (f"<details><summary class='tiny'>{len(p['differences'])} difference(s)</summary><ul class='tiny'>" + "".join(
                    f"<li>{e(d['kind'])}<br><span class='muted'>accepted: {e(d['accepted'] or '(nothing)')}<br>"
                    f"this file: {e(d['file'] or '(nothing)')}</span></li>" for d in p["differences"]) + "</ul></details>")
            out.append(f"<tr><td>{p['ord']}</td><td><b>{e(logic.unit_label(p['unit']))}</b></td><td class='small'>{e(p['accepted_name'])}</td>"
                       f"<td><span class='badge {pc}'>{e({'matches': 'same text', 'minor': 'punctuation differs', 'differs': 'differs'}[p['state']])}"
                       f"</span>{det}</td></tr>")
        out.append("</table></div>")
    if c["extra"]:
        out.append("<h2>Text in this file that is not in the accepted parts</h2><p class='small muted'>Usually the title page, contents, "
                   "copyright or notes. It doesn't fail the check, but look at it: nothing else should be here.</p><ul class='small'>"
                   + "".join(f"<li>{'before the first part' if x['after'] is None else 'after ' + e(logic.unit_label(x['after']))}: "
                             f"{x['paragraphs']} paragraph(s)<br><span class='tiny muted'>{e(x['file'])}</span></li>" for x in c["extra"])
                   + "</ul>")
    out.append(_production_sections(code, f, st))
    return page(f"{code} production results", "".join(out))


def _sources_section(code):
    """The source register (0.4.14, Plan v2 §5.10): import, waiting changes and proposals, and Jason's status decisions."""
    out = ["<h2 id='sources'>Sources</h2><div class='card'><p class='small muted'>The book's research sources, kept apart from your "
           "papers and the dossiers. The researching AI writes them to <code>" + e(code) + " SOURCES.json</code> in the book's folder "
           "(see <code>docs\\Sources-Import-Format.md</code>), and you import it here. An import only adds new sources: a changed "
           "entry, or an AI's suggestion to exclude a source, waits below for you. Excluded and disproven sources stay listed with "
           "your reason, so they aren't brought back; a dossier that cites one is flagged in Research.</p>"]
    fs = sources.files(_con, code)
    if fs:
        out.append("<ul class='small'>" + "".join(
            f"<li>{e(f['name'])} <span class='tiny muted'>{e(logic.fmt_time(f['mtime']))} · sha256 {e((f['sha256'] or '')[:12])}</span> "
            + _post("import_sources", "<button class='light'>Import</button>", code=code, file=f["id"]) + "</li>" for f in fs) + "</ul>")
    else:
        out.append(f"<p class='small muted'>No <code>{e(code)} SOURCES.json</code> was found at the last scan.</p>")
    for c in sources.pending(_con, code):
        p = json.loads(c["proposed"])
        if c["kind"] == "status":
            what = (f"<b>{e(c['key'])}</b> {e(c['title'])}: the AI suggests <b>{e(sources.STATUS[p[0]])}</b> because: {e(p[1])}")
        else:
            was = {"title": c["title"], "authors": ", ".join(json.loads(c["authors"] or "[]")), "year": c["year"], "doi": c["doi"],
                   "url": c["url"], "edition": c["edition"], "access": c["access"]}
            now_ = dict(p, authors=", ".join(p["authors"]))
            diff = [f"{k}: {e(str(was[k] or '—'))} → {e(str(now_[k] or '—'))}" for k in was if str(was[k] or "") != str(now_[k] or "")]
            if json.loads(c["supports"] or "[]") != p["supports"]:
                diff.append("the claims it supports changed")
            what = f"<b>{e(c['key'])}</b> changed in {e(c['from_file'])}:<br>" + "<br>".join(diff)
        out.append(f"<div class='small' style='margin:6px 0'>{what} "
                   + _post("source_change", "<input name='note' placeholder='Note' size='14'> <button>Apply</button>", code=code,
                           change=c["id"], accept="1")
                   + _post("source_change", "<button class='light'>Reject</button>", code=code, change=c["id"], accept="0") + "</div>")
    rows = sources.register(_con, code)
    if rows:
        out.append("<div class='tablewrap'><table><tr><th>Source</th><th>Access</th><th>Supports</th><th>Status</th></tr>")
        for s in rows:
            sup = json.loads(s["supports"] or "[]")
            only = json.loads(s["units"] or "[]")
            st = (f"<b class='{'ok' if s['status'] == 'in_use' else 'bad'}'>{e(sources.STATUS[s['status']])}</b>"
                  + (f" for {e(', '.join(only))}" if only else "") + (f"<br><span class='tiny muted'>{e(s['reason'])}</span>" if s["reason"] else ""))
            st += _post("source_status", "<select name='status'>" + "".join(f"<option value='{k}'{' selected' if k == s['status'] else ''}>{e(v)}</option>"
                                                                            for k, v in sources.STATUS.items())
                        + "</select> <input name='units' placeholder='only parts, e.g. C4 C6' size='12'> <input name='reason' placeholder='Reason' "
                        "size='16' required> <button class='light'>Set</button>", code=code, source=s["id"])
            ref = " · ".join(x for x in (", ".join(json.loads(s["authors"] or "[]")), str(s["year"] or ""), s["edition"] or "", s["doi"] or s["url"] or "") if x)
            out.append(f"<tr><td><b>{e(s['key'])}</b> {e(s['title'])}<br><span class='tiny muted'>{e(ref)}</span></td>"
                       f"<td class='small'>{e(sources.ACCESS.get(s['access'], s['access'] or ''))}</td>"
                       f"<td class='tiny'>{'<br>'.join(e((x['unit'] + ': ' if x['unit'] else '') + x['claim']) for x in sup) or '—'}</td><td>{st}</td></tr>")
        out.append("</table></div>")
    out.append(f"<p class='tiny'><a href='/api/sources/{e(code)}'>The register as the AIs see it (JSON)</a></p></div>")
    return "".join(out)


def _research_section(code):
    """Research dossiers (0.4.10): the structure check and Jason's readiness decision, side by side, never merged."""
    ds = research.dossiers(_con, code)
    out = ["<h2 id='research'>Research dossiers</h2><div class='card'><p class='small muted'>Files named <code>RES</code> "
           "(for example <code>TEM C4 RES - Meteorites.md</code>). The <b>structure check</b> only looks for the seven sections, each "
           "with a heading and something under it: " + e("; ".join(research.LABEL.values())) + ". It does not check the research "
           "itself, or whether its sources were really read. Whether a dossier is ready for drafting is <b>your decision</b>, kept "
           "for that exact file; if the file changes, the decision no longer counts. Each dossier is decided on its own: one ready "
           "dossier doesn't make a chapter's research ready.</p>"]
    if not ds:
        out.append("<div class='empty'>No research dossiers found for this book.</div></div>")
        return "".join(out)
    out.append("<div class='tablewrap'><table><tr><th>Part</th><th>Dossier</th><th>Structure check</th><th>Your decision</th></tr>")
    for x in ds:
        f, c, d = x["file"], x["check"], x["decision"]
        if c["state"] == "complete":
            chk = "<span class='badge ok'>all sections present</span>"
        elif c["state"] == "not_read":
            chk = f"<span class='badge warn'>not read</span><br><span class='tiny muted'>{e(c['why'])}</span>"
        else:
            chk = "<span class='badge warn'>incomplete</span>" + "".join(
                f"<br><span class='tiny warn'>{e(what)}: {e(', '.join(research.LABEL[k] for k in ks))}</span>"
                for what, ks in (("Missing", c["missing"]), ("Heading only, or only a placeholder under it", c["empty"])) if ks)
        dec = ""
        if d:
            r = d["row"]
            when = f"<span class='tiny muted'>{e(r['at'][:16])}{' · ' + e(r['note']) if r['note'] else ''}</span>"
            if d["current"]:
                dec = f"<b class='{'ok' if r['decision'] == 'ready' else 'warn'}'>{e(research.DECISIONS[r['decision']])}</b> {when}"
            else:
                dec = (f"<span class='warn small'><b>Decision for an older version</b>: it no longer counts.</span><br>"
                       f"<span class='muted small'>Then: {e(research.DECISIONS[r['decision']])}, structure {e(r['structure'])}.</span> {when}")
            dec += _post("withdraw_research", "<button class='light'>Withdraw</button>", file=f["id"], code=code)
        if f["sha256"]:
            dec += _post("decide_research", "<select name='decision'><option value='ready'>Ready for drafting</option>"
                         "<option value='not_ready'>Not ready</option></select> <input name='note' placeholder='Note' size='14'> "
                         "<button>Record</button>", file=f["id"], code=code)
        else:
            dec += "<span class='muted small'>not read, so nothing to decide on yet</span>"
        t = _con.execute("SELECT body FROM file_text WHERE path=?", (f["path"],)).fetchone()
        for h in sources.cited(_con, code, f["unit"], t[0] if t else None):
            s = h["source"]
            chk += (f"<br><span class='tiny bad'>Cites {e(s['key'])} ({e(s['title'])}), {e(sources.STATUS[s['status']])}"
                    f"{'' if s['code'] == code else ' in ' + e(s['code'])}: {e(s['reason'] or '')} (matched by {e(h['how'])}). Check whether the dossier relies on it or only discusses it.</span>")
        rev = (f" (revision {f['type_no']})" if (f["type_no"] or 1) > 1 else "") + (" · a newer revision exists" if x["newer_revision"] else "")
        out.append(f"<tr><td>{e(logic.unit_label(f['unit']) if f['unit'] else '(whole book)')}</td>"
                   f"<td class='small'>{e(f['name'])}{e(rev)}</td><td>{chk}</td><td>{dec}</td></tr>")
    out.append(f"</table></div><p class='tiny'><a href='/api/research/{e(code)}'>The same as the AIs see it (JSON)</a></p></div>")
    return "".join(out)


DECISIONS = {"approve_output", "approve_release", "source_change", "source_status", "decide_research"}


def _post(action, inner, confirm=None, **hidden):
    if action in DECISIONS:
        inner = NO_ENTER + inner
    h = "".join(f"<input type='hidden' name='{e(k)}' value='{e(v)}'>" for k, v in hidden.items())
    ask = f" data-confirm='{e(confirm)}'" if confirm else ""
    return (f"<form method='post' action='/act' class='small' style='margin:6px 0'{ask}><input type='hidden' name='token' value='{TOKEN}'>"
            f"<input type='hidden' name='action' value='{e(action)}'>{h}{inner}</form>")


ACC_CLASS = {"readable": "ok", "verified": "ok", "found": "ok", "ready": "ok"}


def _book_access_section(code):
    out = ["<h2 id='authority'>Folders, access and authority</h2><div class='card'>"]
    fs = access.folder_state(_con, code)
    out.append(f"<b>Folders:</b> <span class='{'ok' if fs['state'] == 'verified' else 'warn'}'>{e(fs['state'])}</span> "
               f"<span class='small muted'>{e(fs['text'])}</span><ul>")
    for f in access.folders(_con, code):
        out.append(f"<li class='small'>{e(f['root_kind'])}: {e(f['rel'])} · <span class='{ACC_CLASS.get(f['state'], 'warn')}'>{e(f['state'])}</span>"
                   f" <span class='muted'>({e(f['origin'])}{', checked ' + e(f['checked_at'][:16]) if f['checked_at'] else ''})</span> "
                   + _post("folder_retire", "<button class='light danger'>Remove from register</button>", folder=f["id"],
                           confirm="Take this folder out of the book's register? Its files stop counting as the book's; nothing on disk changes.")
                   .replace("<form", "<form style='display:inline'") + "</li>")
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
               + (_post("next_clear", "<input name='note' size='30' placeholder='Note'> <button class='light danger'>Clear</button>", code=code,
                        confirm="Clear the next authorized action? AIs will be told to ask you first.") if na else "")
               + "</div>")
    hl = access.holds(_con, code)
    out.append("<div style='margin-top:10px'><b>Holds:</b> " + ("<span class='muted'>none</span>" if not hl else "")
               + "<ul>" + "".join(f"<li class='small'>{e(h['unit'] or 'Whole book')}: {e(h['text'])} <span class='muted'>({e(h['set_at'][:10])})</span>"
                                  + _post("hold_clear", "<input name='note' size='20' placeholder='Why cleared'> <button class='light danger'>Clear hold</button>",
                                          hold=h["id"], confirm="Clear this hold? AIs may then change that part.")
                                  .replace("<form", "<form style='display:inline'") + "</li>" for h in hl) + "</ul>"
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
    out = ["<h2 id='assignments'>Assignments and work receipts</h2><div class='card'><p class='small muted'>An assignment records the exact prompt, "
           "inputs and rules given to one AI. Its work receipt is <b>received</b>, then <b>validated</b> by BCC's own check "
           "(inputs unchanged, every page proven read for a review), and only you <b>accept</b> the result.</p>"]
    for a in rows[:12]:
        scope = a["scope"] if isinstance(a["scope"], str) else ", ".join(a["scope"])
        out.append(f"<div class='small' style='margin:8px 0'><a href='/assignment/{a['assignment']}'><b>A{a['assignment']}</b></a> {e(a['ai'])} · {e(a['task'])} · {e(scope)}"
                   f"{' · round ' + str(a['round']) if a['round'] else ''} · <b>{e(a['state'])}</b> · {e(a['created'][:16])} "
                   f"<a href='/assignment/{a['assignment']}'>open</a>"
                   + (_post("handoff_make", "<button class='light'>Packet for this assignment</button>", code=code,
                            assignment=a["assignment"]).replace("<form", "<form style='display:inline'") if a["state"] == "open" else "")
                   + (_post("assign_withdraw", "<button class='light danger'>Withdraw</button>", assignment=a["assignment"],
                            confirm=f"Withdraw assignment A{a['assignment']}? Its packets are marked out of date and no receipt can be recorded for it.")
                      .replace("<form", "<form style='display:inline'") if a["state"] == "open" else ""))
        for rr in a["receipts"]:
            v = assign.receipt_view(_con, rr["receipt"])
            probs = v["validation"].get("problems") or []
            cov = v["validation"].get("coverage") or {}
            now_st = v["now"]["state"]
            out.append(f"<div style='margin-left:18px'><a href='/receipt/{rr['receipt']}'>R{rr['receipt']}</a> · <span class='{'ok' if v['state'] == 'validated' else 'bad'}'>{e(v['state'])}</span>"
                       + (f" · coverage {'complete' if cov.get('complete') else 'partial'}{' (declared)' if cov.get('declared_only') else ''}" if cov else "")
                       + (f" · <span class='warn'>{e(now_st)}: {e('; '.join(v['now']['changed_inputs'])[:200])}</span>" if now_st == "stale" else "")
                       + (f"<br><span class='warn'>{e('; '.join(probs)[:400])}</span>" if probs else "")
                       + f" · your decision: <b>{e(v['jason']['state'])}</b>"
                       + (f" <a class='btn' href='/receipt/{rr['receipt']}'>Read it and decide</a>"
                          if v["state"] == "validated" and v["jason"]["state"] == "pending" else "")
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


TASK_LABEL = access.TASKS


def _scope_text(scope):
    return scope if isinstance(scope, str) else ", ".join(scope or []) or "whole book"


def work_page(q, msg=None, err=None):
    """Every assignment and work receipt across the books: what waits for Jason, what failed, what is out of date."""
    book = ((q.get("book") or [""])[0] or "").upper()
    ai = ((q.get("ai") or [""])[0] or "").strip()
    keep = lambda code, name: (not book or code == book) and (not ai or (name or "").casefold() == ai.casefold())
    assignments = {a["assignment"]: a for a in assign.assignments(_con) if keep(a["book"], a["ai"])}
    codes = [r[0] for r in _con.execute("SELECT code FROM books ORDER BY code")]
    ais = sorted({r[0] for r in _con.execute("SELECT DISTINCT ai FROM assignments")}, key=str.casefold)
    out = ["<h1>Work and results</h1><p class='lede'>Each assignment records the exact prompt, inputs and rules you gave one AI. "
           "Its work receipt is <b>received</b>, then <b>validated</b> by BCC's own check, and only you <b>accept</b> it. "
           "A check of page fingerprints shows which extracted text was delivered; it is not proof that an AI read or understood it.</p>",
           "<form method='get' action='/work' class='filterbar'><select name='book' aria-label='Book'><option value=''>All books</option>"
           + "".join(f"<option {'selected' if c == book else ''}>{e(c)}</option>" for c in codes)
           + "</select><select name='ai' aria-label='AI'><option value=''>All AIs</option>"
           + "".join(f"<option {'selected' if a.casefold() == ai.casefold() else ''}>{e(a)}</option>" for a in ais)
           + "</select><button class='light'>Show</button>" + ("<a class='small' href='/work'>Clear</a>" if book or ai else "") + "</form>"]

    def rrow(r, extra=""):
        a = assignments.get(r["assignment_id"])
        if not a:
            return ""
        v = json.loads(r["validation"] or "{}")
        cov = v.get("coverage") or {}
        covtxt = ("complete" + (" (declared)" if cov.get("declared_only") else "")) if cov.get("complete") else "incomplete"
        return (f"<tr><td><a href='/receipt/{r['id']}'><b>R{r['id']}</b></a></td><td><a href='/book/{e(a['book'])}'>{e(a['book'])}</a></td>"
                f"<td>{e(a['ai'])}</td><td>{e(TASK_LABEL.get(a['task'], a['task']))}<div class='tiny muted'>{e(_scope_text(a['scope']))}</div></td>"
                f"<td class='small'>{e((r['received_at'] or '')[:16])}</td><td class='small'>{e(covtxt)}</td>{extra}</tr>")

    waiting = [r for r in _waiting_receipts() if r["assignment_id"] in assignments]
    out.append(f"<section id='waiting'><h2>Waiting for your decision <span class='muted small'>({len(waiting)})</span></h2>")
    out.append("<div class='tablewrap'><table><tr><th>Result</th><th>Book</th><th>AI</th><th>Task</th><th>Received</th><th>Coverage</th><th></th></tr>"
               + "".join(rrow(r, f"<td><a class='btn' href='/receipt/{r['id']}'>Review and decide</a></td>") for r in waiting)
               + "</table></div>" if waiting else "<div class='empty'>No result is waiting for you.</div>")
    out.append("</section>")
    failed = [r for r in _failed_open() if r["assignment_id"] in assignments]
    out.append(f"<section id='failed'><h2>Failed BCC's check <span class='muted small'>({len(failed)})</span></h2>")
    if failed:
        out.append("<p class='small muted'>The AI can fix the problems and send the receipt again; the failed one stays in the history.</p>"
                   "<div class='tablewrap'><table><tr><th>Result</th><th>Book</th><th>AI</th><th>Task</th><th>Received</th><th>Coverage</th><th>Problems</th></tr>"
                   + "".join(rrow(r, "<td class='small bad'>" + e("; ".join(json.loads(r["validation"] or "{}").get("problems") or [])[:260]) + "</td>")
                             for r in failed) + "</table></div>")
    else:
        out.append("<div class='empty'>No failed receipt is waiting to be resent.</div>")
    out.append("</section>")
    stale = [x for x in _stale_results() if x["assignment"] in assignments]
    out.append(f"<section id='stale'><h2>Out of date <span class='muted small'>({len(stale)})</span></h2>")
    if stale:
        out.append("<div class='tablewrap'><table><tr><th>Result</th><th>Book</th><th>AI</th><th>Task</th><th>What changed</th></tr>"
                   + "".join(f"<tr><td><a href='/receipt/{x['receipt']}'><b>R{x['receipt']}</b></a></td><td>{e(x['book'])}</td><td>{e(x['ai'])}</td>"
                             f"<td>{e(TASK_LABEL.get(x['task'], x['task']))}</td><td class='small warn'>{e('; '.join(x['changed_inputs'])[:300])}</td></tr>"
                             for x in stale) + "</table></div>")
    else:
        out.append("<div class='empty'>No validated result has had its inputs change.</div>")
    out.append("</section>")
    open_a = [a for a in assignments.values() if a["state"] == "open"]
    out.append(f"<section id='open'><h2>Open assignments <span class='muted small'>({len(open_a)})</span></h2>")
    if open_a:
        out.append("<div class='tablewrap'><table><tr><th>Assignment</th><th>Book</th><th>AI</th><th>Task</th><th>Made</th><th>Receipts so far</th><th></th></tr>"
                   + "".join(f"<tr><td><b>A{a['assignment']}</b>{'<div class=tiny>round ' + str(a['round']) + '</div>' if a['round'] else ''}</td>"
                             f"<td><a href='/book/{e(a['book'])}'>{e(a['book'])}</a></td><td>{e(a['ai'])}</td>"
                             f"<td>{e(TASK_LABEL.get(a['task'], a['task']))}<div class='tiny muted'>{e(_scope_text(a['scope']))}</div></td>"
                             f"<td class='small'>{e(a['created'][:16])}</td><td class='small'>"
                             + (", ".join(f"<a href='/receipt/{x['receipt']}'>R{x['receipt']}</a> {e(x['state'])}" for x in a["receipts"]) or "none yet")
                             + f"</td><td class='small'><a class='btn light' href='/assignment/{a['assignment']}'>Open</a></td></tr>" for a in open_a)
                   + "</table></div>")
    else:
        out.append("<div class='empty'>No open assignment. Assign work from a book's page.</div>")
    out.append("</section>")
    conflicts = _con.execute("SELECT * FROM import_conflicts WHERE status='open' ORDER BY code, id").fetchall()
    conflicts = [c for c in conflicts if not book or c["code"] == book]
    out.append(f"<section id='conflicts'><h2>Import conflicts <span class='muted small'>({len(conflicts)})</span></h2>")
    if conflicts:
        out.append("<p class='small muted'>A findings import disagreed with what was recorded. Nothing was overwritten; decide each on the book's issue list.</p>"
                   "<div class='tablewrap'><table><tr><th>Book</th><th>What</th><th>Recorded</th><th>Incoming</th></tr>"
                   + "".join(f"<tr><td><a href='/book/{e(c['code'])}/issues'>{e(c['code'])}</a></td><td class='small'>{e(c['kind'])} {e(c['target'])} · {e(c['field'])}</td>"
                             f"<td class='small'>{e((c['existing'] or '')[:160])}</td><td class='small'>{e((c['incoming'] or '')[:160])}</td></tr>" for c in conflicts)
                   + "</table></div>")
    else:
        out.append("<div class='empty'>No import conflicts.</div>")
    out.append("</section>")
    done = _con.execute("SELECT r.* FROM receipts r JOIN assignments a ON a.id=r.assignment_id "
                        "WHERE r.jason_state IN ('accepted','declined') AND (?='' OR a.code=?) AND (?='' OR lower(a.ai)=lower(?)) "
                        "ORDER BY r.jason_at DESC LIMIT 40", (book, book, ai, ai)).fetchall()
    if done:
        out.append("<section id='decided'><h2>Decided</h2><div class='tablewrap'><table><tr><th>Result</th><th>Book</th><th>AI</th><th>Task</th>"
                   "<th>Received</th><th>Coverage</th><th>Your decision</th></tr>"
                   + "".join(rrow(r, f"<td><span class='badge {'ok' if r['jason_state'] == 'accepted' else 'bad'}'>{e(r['jason_state'])}</span>"
                                     f"<div class='tiny muted'>{e((r['jason_at'] or '')[:16])}</div></td>") for r in done)
                   + "</table></div></section>")
    return page("Work and results", "".join(out), msg, err, active="work")


def assignment_page(aid, msg=None, err=None):
    """One assignment: the exact prompt and what an AI needs to start, ready to copy; its inputs, holds and receipts."""
    a = _con.execute("SELECT * FROM assignments WHERE id=?", (aid,)).fetchone()
    if not a:
        return page("Not found", "<div class='empty'>No such assignment.</div>", active="work")
    b = _con.execute("SELECT title FROM books WHERE code=?", (a["code"],)).fetchone()
    scope_l = json.loads(a["scope"]) if a["scope"] else None
    task, scope = TASK_LABEL.get(a["task"], a["task"]), _scope_text(scope_l)
    port = _cfg.get("port", 8765)
    state_badge = {"open": "accent", "done": "ok", "withdrawn": "bad"}.get(a["state"], "")
    out = [f"<p class='crumb'><a href='/work'>Work and results</a> › <a href='/book/{e(a['code'])}'>{e(a['code'])}</a> › A{a['id']}</p>",
           f"<h1>Assignment A{a['id']} · {e(a['ai'])} <span class='badge {state_badge}'>{e(a['state'])}</span></h1>"
           f"<p class='lede'>{e(task)} · {e(scope)} · <a href='/book/{e(a['code'])}'>{e(b['title'] if b else a['code'])}</a>"
           + (f" · round {a['round_id']}" if a["round_id"] else "") + (f" · {e(a['purpose'])}" if a["purpose"] else "") + "</p>"]
    if a["state"] == "open":
        local = (f"Book Command Center assignment A{a['id']} for {a['ai']}: {task} of {a['code']} ({scope}).\n"
                 f"1. Your assignment card (prompt, inputs, rules, receipt template): http://127.0.0.1:{port}/api/assignment/{a['id']}\n"
                 f"2. Resume the task in one answer: http://127.0.0.1:{port}/api/resume/{a['code']}?assignment={a['id']}&ai={urllib.parse.quote(a['ai'])}\n"
                 f"3. Read each input page by page with http://127.0.0.1:{port}/api/read/REF and keep every page's chunk_sha256.\n"
                 f"4. When you finish, POST your work receipt as JSON to http://127.0.0.1:{port}/api/receipts with the token "
                 f"{a['receipt_token']}.\nBCC checks it; only Jason accepts it. Guide: docs\\BCC-AI-Access-Guide.md in the program folder.")
        mine = [h for h in handoff.handoffs(_con, a["code"]) if json.loads(h["manifest"] or "{}").get("assignment") == a["id"]
                and h["state"] == "current"]
        checks = [(h, handoff.check(_con, h)) for h in mine]
        hs = [h for h, ck in checks if ck["current"]]
        stale_pk = [(h, ck) for h, ck in checks if not ck["current"]]
        out.append("<div class='card decide'><h3>Give this to the AI</h3><div class='two'><div>"
                   f"<label class='small muted' for='prompt'>The exact prompt</label><textarea id='prompt' rows='8' readonly>{e(a['prompt'])}</textarea>"
                   "<div class='formrow'><button type='button' data-copy='#prompt'>Copy the prompt</button></div></div><div>"
                   f"<label class='small muted' for='local'>For an AI on this PC (Claude Code, Codex)</label><textarea id='local' rows='8' readonly>{e(local)}</textarea>"
                   "<div class='formrow'><button type='button' class='light' data-copy='#local'>Copy the instructions</button></div></div></div>"
                   "<h3>For a cloud AI</h3><p class='small'>It reads a packet in the Dropbox handoff folder: the exact files, their fingerprints, "
                   "this assignment and how to report back.</p>"
                   + (f"<p class='small'>Current packet: <b>{e(hs[0]['packet_id'])}</b></p><input id='packet' class='path' value='{e(hs[0]['path'])}' readonly size='70'> "
                      "<button type='button' class='light' data-copy='#packet'>Copy the folder</button>" if hs else "")
                   + "".join(f"<p class='small warn'>Packet {e(h['packet_id'])} is out of date: {e(ck['why'])}. Make a fresh one.</p>"
                             for h, ck in stale_pk)
                   + _post("handoff_make", "<button" + (" class='light'" if hs else "") + " data-busy='Making the packet…'>"
                           + ("Make a fresh packet" if hs else "Make a packet for this assignment") + "</button>", code=a["code"], assignment=a["id"])
                   + "</div>")
    held = assign.holds_for(_con, a["code"], scope_l)
    if held:
        out.append("<div class='note warn'><b>On hold (Jason's; must not change):</b> "
                   + "; ".join(f"{e(h['unit'])}: {e(h['text'])}" for h in held) + "</div>")
    rs = _con.execute("SELECT * FROM receipts WHERE assignment_id=? ORDER BY id", (aid,)).fetchall()
    out.append("<h2>Work receipts</h2>" + ("<ul class='plain'>" + "".join(
        f"<li><a href='/receipt/{r['id']}'><b>R{r['id']}</b></a> · {e((r['received_at'] or '')[:16])} · "
        f"<span class='badge {'ok' if r['state'] == 'validated' else 'bad'}'>{e(r['state'])}</span> · your decision: {e(r['jason_state'])}</li>"
        for r in rs) + "</ul>" if rs else "<div class='empty'>No receipt yet.</div>"))
    inputs = json.loads(a["inputs"])
    out.append("<h2>Inputs</h2><div class='tablewrap'><table><tr><th>Ref</th><th>Part</th><th>File</th><th>Required</th><th>Fingerprint</th></tr>"
               + "".join(f"<tr><td class='mono'>{e(i.get('ref') or '—')}</td><td>{e(i.get('unit') or i.get('need'))}</td>"
                         f"<td class='small'>{e(i.get('name') or i.get('unavailable') or '')}</td><td>{'yes' if i.get('required') else ''}</td>"
                         f"<td class='mono tiny'>{e((i.get('sha256') or '')[:16])}</td></tr>" for i in inputs) + "</table></div>")
    out.append(f"<h2>Record</h2><div class='card'><dl class='kv'><dt>Assigned</dt><dd>{e(a['created'][:16])} by {e(a['created_by'])}</dd>"
               f"<dt>Rules</dt><dd>{e(a['rules_version'])} <span class='tiny muted'>{e(a['workflow_rules'] or '')}</span></dd>"
               f"<dt>Program</dt><dd>Book Command Center {e(a['bcc_version'])}</dd>"
               + (f"<dt>Repeat of</dt><dd><a href='/assignment/{a['repeat_of']}'>A{a['repeat_of']}</a></dd>" if a["repeat_of"] else "")
               + (f"<dt>Closed</dt><dd>{e(a['closed_at'][:16])}</dd>" if a["closed_at"] else "")
               + f"</dl><p class='tiny'><a href='/api/assignment/{a['id']}'>The card as the AIs see it (JSON)</a></p>"
               + (_post("assign_withdraw", "<button class='light danger'>Withdraw this assignment</button>", assignment=a["id"],
                        confirm=f"Withdraw assignment A{a['id']}? Its packets are marked out of date and no receipt can be recorded for it.")
                  if a["state"] == "open" else "") + "</div>")
    return page(f"Assignment A{aid}", "".join(out), msg, err, active="work")


def receipt_page(rid, q, msg=None, err=None):
    """One AI's result: what was asked, what BCC's check found, the result itself, and Jason's decision."""
    try:
        v = assign.receipt_view(_con, rid)
    except LookupError:
        return page("Not found", "<div class='empty'>No such result.</div>", active="work")
    a = _con.execute("SELECT * FROM assignments WHERE id=?", (v["assignment"],)).fetchone()
    b = _con.execute("SELECT title FROM books WHERE code=?", (v["book"],)).fetchone()
    val, jason, now_st = v["validation"], v["jason"], v["now"]
    probs, notes = val.get("problems") or [], val.get("notes") or []
    task = TASK_LABEL.get(a["task"], a["task"])
    scope = _scope_text(json.loads(a["scope"]) if a["scope"] else None)
    out = [f"<p class='crumb'><a href='/work'>Work and results</a> › <a href='/book/{e(v['book'])}'>{e(v['book'])}</a> › R{v['receipt']}</p>",
           f"<h1>Result R{v['receipt']} · {e(v['ai'])}</h1><p class='lede'>{e(task)} · {e(scope)} · "
           f"<a href='/book/{e(v['book'])}'>{e(b['title'] if b else v['book'])}</a></p>"]
    checked = {"validated": "done", "failed": "fail"}.get(v["state"], "wait")
    decided = {"accepted": "done", "declined": "fail"}.get(jason["state"], "wait")
    out.append("<div class='state-row'><span class='step done'>✓ Received " + e((v["received_at"] or "")[:16]) + "</span><span class='arrow'>→</span>"
               f"<span class='step {checked}'>{'✓' if checked == 'done' else '✗' if checked == 'fail' else '…'} BCC's check: {e(v['state'])}</span>"
               + (f"<span class='arrow'>→</span><span class='step {decided}'>Your decision: {e(jason['state'])}"
                  + (f" {e((jason['at'] or '')[:16])}" if jason["at"] else "") + "</span>" if v["state"] != "failed" or jason["at"] else
                  "<span class='arrow'>→</span><span class='step'>Nothing for you to decide: the AI fixes it and sends it again</span>")
               + "</div>")
    if now_st["state"] == "stale":
        out.append("<div class='note warn'><b>Out of date:</b> " + e("; ".join(now_st["changed_inputs"])) + "</div>")
    if now_st.get("other_parts_changed"):
        out.append("<div class='note'>Other parts of the book changed after this check: " + e("; ".join(now_st["other_parts_changed"][:10])) + "</div>")
    if v["state"] == "validated" and jason["state"] == "pending":
        out.append(f"<div class='card decide'><h3>Your decision</h3><p class='small'>Accepting records that you accept this result. BCC checks it "
                   "again first and refuses if an input changed or the assignment was withdrawn. It changes nothing else: no manuscript "
                   "is accepted and no stage moves.</p>"
                   + _post("receipt_decide", NO_ENTER +
                           "<div class='formrow'><input name='note' size='40' placeholder='Note (optional)'> "
                           "<button class='good' name='choice' value='accept' data-busy='Accepting…'>Accept this result</button> "
                           "<button class='light danger' name='choice' value='decline' data-confirm='Decline this result? It will not be offered for reuse.'>"
                           "Decline</button></div>", receipt=v["receipt"]) + "</div>")
    elif jason["note"]:
        out.append(f"<div class='note'>Your note: {e(jason['note'])}</div>")
    out.append("<div class='two'><div>")
    out.append("<h2>BCC's check</h2><div class='card'>"
               + ("<ul>" + "".join(f"<li class='bad'>{e(p)}</li>" for p in probs) + "</ul>" if probs else "<p class='ok'><b>No problems found.</b></p>")
               + ("<p class='small muted'>" + "<br>".join(e(n) for n in notes) + "</p>" if notes else ""))
    per = (val.get("coverage") or {}).get("per_input") or {}
    if per:
        out.append("<table><tr><th>Input</th><th>Coverage of its extracted text</th></tr>"
                   + "".join(f"<tr><td class='mono'>{e(k)}</td><td class='{'ok' if str(x).startswith('complete') else 'warn'} small'>{e(x)}</td></tr>"
                             for k, x in per.items()) + "</table>")
    out.append(f"<p class='tiny muted'>Checked {e(val.get('checked_at', ''))} by {e(val.get('checked_by', ''))}. "
               "Fingerprints show which extracted text was delivered, not that it was read or understood; notes, images and layout "
               "that extraction leaves out still need the original.</p></div>")
    out.append("<h2>The result</h2>")
    o = v["output"]
    out.append(f"<div class='card'><dl class='kv'><dt>File</dt><dd>{e(o['name'] or '(no name given)')}</dd>"
               f"<dt>Fingerprint</dt><dd class='mono tiny'>{e(o['sha256'])}</dd></dl>")
    if o.get("retained"):
        try:
            pg = assign.output_page(_con, rid, (q.get("start") or ["0"])[0], 20000)
            nav = []
            if pg["start"] > 0:
                nav.append(f"<a href='/receipt/{rid}?start={max(0, pg['start'] - 20000)}'>← Earlier</a>")
            if pg["next"]:
                nav.append(f"<a href='/receipt/{rid}?start={pg['end']}'>Continue →</a>")
            out.append(f"<p class='tiny muted'>Characters {pg['start']:,}–{pg['end']:,} of {pg['total_chars']:,}</p>"
                       f"<div class='output prose'>{e(pg['text'])}</div><p class='small'>{' · '.join(nav)}</p>")
        except (LookupError, ValueError) as ex:
            out.append(f"<p class='bad small'>{e(ex)}</p>")
    else:
        out.append("<p class='small muted'>Only the file's name and fingerprint were recorded; the result itself is wherever the AI saved it.</p>")
    r = _con.execute("SELECT notes, coverage FROM receipts WHERE id=?", (rid,)).fetchone()
    if r["notes"]:
        out.append(f"<h3>The AI's notes</h3><div class='output'>{e(r['notes'])}</div>")
    out.append("</div></div><div>")
    out.append(f"<h2>What was asked</h2><div class='card'><dl class='kv'><dt>Assignment</dt><dd><a href='/assignment/{a['id']}'>A{a['id']}</a> · {e(a['state'])}</dd>"
               f"<dt>AI</dt><dd>{e(a['ai'])}</dd><dt>Task</dt><dd>{e(task)}</dd><dt>Parts</dt><dd>{e(scope)}</dd>"
               + (f"<dt>Round</dt><dd>{a['round_id']}</dd>" if a["round_id"] else "")
               + (f"<dt>Purpose</dt><dd>{e(a['purpose'])}</dd>" if a["purpose"] else "")
               + f"<dt>Assigned</dt><dd>{e(a['created'][:16])} by {e(a['created_by'])}</dd><dt>Rules</dt><dd>{e(a['rules_version'])}"
               f"<div class='tiny muted'>{e(a['workflow_rules'] or '')}</div></dd><dt>Via</dt><dd>{e(v['via'])}</dd></dl>"
               f"<details><summary>The exact prompt</summary><div class='output'>{e(a['prompt'])}</div></details>"
               f"<details><summary>Inputs and their fingerprints</summary><table><tr><th>Input</th><th>Part</th><th>Required</th></tr>"
               + "".join(f"<tr><td class='small'>{e(i.get('ref') or '—')} {e(i.get('name') or i.get('unavailable') or '')}</td>"
                         f"<td>{e(i.get('unit') or i.get('need'))}</td><td>{'yes' if i.get('required') else ''}</td></tr>"
                         for i in json.loads(a["inputs"]))
               + "</table></details>"
               f"<p class='tiny'><a href='/api/receipt/{rid}'>This receipt as the AIs see it (JSON)</a></p></div>")
    others = _con.execute("SELECT id, state, jason_state FROM receipts WHERE assignment_id=? AND id!=? ORDER BY id", (a["id"], rid)).fetchall()
    if others:
        out.append("<h3>Other receipts for this assignment</h3><ul class='plain small'>"
                   + "".join(f"<li><a href='/receipt/{x['id']}'>R{x['id']}</a> · {e(x['state'])} · your decision: {e(x['jason_state'])}</li>" for x in others)
                   + "</ul>")
    out.append("</div></div>")
    return page(f"Result R{rid}", "".join(out), msg, err, active="work")


def _size(n):
    for unit in ("bytes", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:,.0f} {unit}" if unit == "bytes" else f"{n:,.1f} {unit}"
        n /= 1024


def _age(ts):
    import time
    d = max(0, time.time() - ts)
    return ("just now" if d < 90 else f"{d / 60:.0f} minutes ago" if d < 5400 else f"{d / 3600:.0f} hours ago" if d < 129600
            else f"{d / 86400:.0f} days ago")


def system_page(msg=None, err=None, check=False):
    """This install, for checking it: version, database health, backups, the last update, folders and settings."""
    import platform
    from pathlib import Path
    from . import __version__
    from .db import APP_DIR, revision
    data = Path(_cfg["_data"])
    db = data / "bookcc.db"
    one = lambda q: _con.execute(q).fetchone()[0]
    health = _con.execute("PRAGMA quick_check").fetchone()[0] if check else None
    out = ["<h1>System</h1><p class='lede'>This install, so you can check it: which version is running, whether the record is healthy, "
           "when it was last backed up, and where everything is.</p>"]
    out.append("<div class='glance'>"
               f"<div class='card'><div class='k'>Version</div><div class='v'>{e(__version__)}</div></div>"
               + (f"<div class='card'><div class='k'>Database</div><div class='v {'ok' if health == 'ok' else 'bad'}'>{'healthy' if health == 'ok' else 'PROBLEM'}</div></div>"
                  if check else "<div class='card'><div class='k'>Database</div><div class='v small'><a href='/system?check=1'>Check it now</a></div>"
                                "<div class='tiny muted'>reads the whole record; a few seconds</div></div>")
               + f"<div class='card'><div class='k'>Books</div><div class='v'>{one('SELECT COUNT(*) FROM books')}</div></div>"
               f"<div class='card'><div class='k'>Files on record</div><div class='v'>{one('SELECT COUNT(*) FROM files WHERE present=1'):,}</div></div>"
               f"<div class='card'><div class='k'>Accepted versions</div><div class='v'>{one('SELECT COUNT(*) FROM accepted WHERE superseded_at IS NULL')}</div></div>"
               f"<div class='card'><div class='k'>Record revision</div><div class='v'>{revision(_con):,}</div></div></div>")
    if check and health != "ok":
        out.append(f"<div class='msg err'>The database check reported: {e(health)}. Restore the newest backup (README, Install or update).</div>")
    backups = sorted((p for p in (data / "backups").glob("*") if p.is_file()), key=lambda p: p.stat().st_mtime, reverse=True) \
        if (data / "backups").is_dir() else []
    newest = backups[0].stat().st_mtime if backups else None
    import time
    old = newest is None or time.time() - newest > 7 * 86400
    out.append("<div class='two'><div><h2>Backups</h2><div class='card'>"
               + (f"<p class='{'warn' if old else 'ok'}'><b>Newest backup: {e(_age(newest))}</b></p>" if newest else "<p class='warn'><b>No backup yet.</b></p>")
               + ("<p class='small warn'>It is more than a week old. Back up now, or scan (a scan backs up first).</p>" if newest and old else "")
               + (lambda pl: f"<p class='small muted'>{pl['files']} backup file(s), {e(_size(pl['bytes']))}. Kept: every backup you made, "
                  "the newest 20 automatic ones (one is made before each scan) and one for each of the last 26 weeks, the newest 10 "
                  "copies made before a restore, and every update backup.</p>")(logic.backup_plan(_cfg))
               + "<ul class='plain small'>" + "".join(f"<li>{e(p.name)} <span class='muted'>· {e(_size(p.stat().st_size))} · {e(_age(p.stat().st_mtime))}</span></li>"
                                                      for p in backups[:6]) + "</ul>"
               + f"<div class='formrow'>{form('backup', 'Back up now', busy='Backing up…')} "
                 f"{form('verify', 'Verify the record', light=True, busy='Verifying…')}</div>"
               + "<p class='tiny muted'>Verify checks every accepted file in the vault against its fingerprint and puts back missing ones from the backup mirror.</p></div>")
    log = data / "install-log.txt"
    last = None
    if log.is_file():
        for line in reversed(log.read_text(encoding="utf-8", errors="replace").splitlines()):
            try:
                last = (line[:19], json.loads(line[20:]))
                break
            except ValueError:
                continue
    out.append("<h2>Last install or update</h2><div class='card'>")
    if last:
        at, r = last
        state = ("<span class='badge ok'>installed and checked</span>" if r.get("ok") else
                 "<span class='badge bad'>failed; the previous version was put back</span>" if r.get("rolled_back") else
                 "<span class='badge warn'>stopped before changing anything</span>" if r.get("stopped") else "<span class='badge bad'>failed</span>")
        out.append(f"<dl class='kv'><dt>When</dt><dd>{e(at)}</dd><dt>From → to</dt><dd>{e(r.get('from'))} → {e(r.get('to'))}</dd>"
                   f"<dt>Result</dt><dd>{state}</dd>"
                   + (f"<dt>Tests on this PC</dt><dd>{e(r.get('tests'))}</dd>" if r.get("tests") else "")
                   + (f"<dt>Why</dt><dd class='small'>{e(r.get('stopped') or r.get('failed'))}</dd>" if r.get("stopped") or r.get("failed") else "")
                   + (f"<dt>Backup</dt><dd class='path'>{e(r.get('backup'))}</dd>" if r.get("backup") else "") + "</dl>")
    else:
        out.append("<p class='small muted'>No record of an install here (data\\install-log.txt). Versions installed by copying files by hand leave none.</p>")
    out.append("</div></div><div><h2>Where everything is</h2><div class='card'><dl class='kv'>"
               f"<dt>Program</dt><dd class='path'>{e(APP_DIR)}</dd><dt>Data</dt><dd class='path'>{e(data)}</dd>"
               f"<dt>Database</dt><dd>{e(_size(db.stat().st_size)) if db.is_file() else '—'}</dd>"
               f"<dt>Handoff folder</dt><dd class='path'>{e(_cfg.get('_handoffs'))} "
               + ("<span class='badge ok'>found</span>" if Path(_cfg.get("_handoffs") or "").is_dir() else "<span class='badge warn'>not found</span>") + "</dd>")
    for kind, root in (_cfg.get("roots") or {}).items():
        out.append(f"<dt>{e(kind)}</dt><dd class='path'>{e(root)} "
                   + ("<span class='badge ok'>found</span>" if root and Path(root).is_dir() else "<span class='badge warn'>not found</span>") + "</dd>")
    vault = data / "vault"
    vfiles = [p for p in vault.rglob("*") if p.is_file()] if vault.is_dir() else []
    sb = _cfg.get("scan_books")
    out.append(f"<dt>Vault</dt><dd>{len(vfiles)} accepted file(s), {e(_size(sum(p.stat().st_size for p in vfiles)))}</dd>"
               f"<dt>Books scanned</dt><dd>{'all registered books' if sb == 'all' else e(', '.join(sb or [])) or 'none'}</dd>"
               f"<dt>Last scan</dt><dd>{e(meta_get(_con, 'last_scan', 'never'))}</dd>"
               f"<dt>Python</dt><dd>{e(platform.python_version())} ({e(platform.system())})<div class='path'>{e(sys.executable)}</div>"
               "<div class='tiny muted'>Where a guide says <code>py -3</code>, this full path works too.</div></dd>"
               f"<dt>Dashboard</dt><dd>http://127.0.0.1:{e(_cfg.get('port', 8765))}, this computer only</dd></dl>"
               "<p class='tiny muted'>Settings are in config.json in the program folder (README, Settings). Updates never change it.</p></div>"
               "<h2>For AIs on this PC</h2><div class='card small'>The read-only interface starts at <a href='/api'>/api</a>; "
               "the guide is docs\\BCC-AI-Access-Guide.md. The one thing an AI may send is a work receipt for its own assignment.</div>"
               "</div></div>")
    return page("System", "".join(out), msg, err, active="system")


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
        out.append("<div class='card'>" + _post("proposal", NO_ENTER + f"<b>{e(p['code'])}</b> {e(b['title'])} ← {e(p['root_kind'])}: <b>{e(p['rel'])}</b> "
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
    return page("Folders", "".join(out), msg, err, active="folders")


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
    out.append(f"<h2>Packets ({len(hs)})</h2><div class='tablewrap'><table><tr><th>Packet</th><th>Book</th><th>Task</th><th>For</th>"
               "<th>Made</th><th>State</th><th>Folder</th></tr>")
    for h in hs:
        ck = handoff.check(_con, h)
        aid = json.loads(h["manifest"] or "{}").get("assignment")
        out.append(f"<tr><td style='white-space:nowrap'><b>{e(h['packet_id'])}</b></td><td><a href='/book/{e(h['code'])}'>{e(h['code'])}</a></td>"
                   f"<td>{e(h['task'])}</td><td class='small'>{e(h['assigned_to'] or 'any AI')}"
                   + (f"<div><a href='/assignment/{aid}'>A{aid}</a></div>" if aid else "")
                   + f"</td><td class='small'>{e(h['created'][:16])}</td><td>"
                   + ("<span class='badge ok'>current</span>" if ck["current"] else f"<span class='badge warn'>out of date</span><div class='tiny muted'>{e(ck['why'])}</div>")
                   + (f"<div class='muted tiny'>copied files cleared {e(h['files_cleared'][:16])}</div>" if h["files_cleared"] else "")
                   + f"</td><td class='path'>{e(h['path'])}"
                   + (f"<input type='hidden' id='pk{h['id']}' value='{e(h['path'])}'><div><button type='button' class='light' "
                      f"data-copy='#pk{h['id']}'>Copy folder</button></div>" if ck["current"] else "") + "</td></tr>")
    out.append("</table></div>")
    return page("Handoffs", "".join(out), msg, err, active="handoffs")


def unit_page(code, unit, msg=None, err=None):
    units = {u["unit"]: u for u in logic.book_units(_con, code)}
    u = units.get(unit)
    if not u:
        return page("Not found", f"<div class='empty'>No such part. <a href='/book/{e(code)}'>Back to {e(code)}</a></div>")
    a = u["accepted"]
    out = [f"<p class='crumb'><a href='/'>Today</a> › <a href='/book/{e(code)}'>{e(code)}</a> › {e(u['label'])}</p>"
           f"<h1><span class='code'>{e(code)}</span>{e(u['label'])}</h1>"
           + (f"<p class='lede'>{e(u['title'])}</p>" if u.get("title") else "")]
    held = [h for h in access.holds(_con, code) if not h["unit"] or h["unit"] == unit or unit == "M"]
    if held:
        out.append("<div class='card'><b class='warn'>On hold:</b> " + "; ".join(e(h["text"]) for h in held)
                   + " <span class='small muted'>Accepting a new version needs the 'accept despite the hold' box.</span></div>")
    if a:
        out.append(f"<div class='card'><b class='ok'>Accepted:</b> {e(a['src_name'])} · {e(a['accepted_at'])} by {e(a['by'])}<br>"
                   f"<span class='small'>Decision: {e(a['decision_source'] or '')} · Scope: {e(a['scope'] or '')} · Note: {e(a['evidence'])}</span><br>"
                   f"<span class='small muted'>Fingerprint (sha256): {e(a['sha256'])}</span><br><span class='small muted'>Vault copy: {e(a['vault_path'])}</span><br>"
                   f"<span class='small muted'>First line (used as the checker heading): {e(a['first_line'])}</span><br>"
                   f"{form('unaccept', 'Withdraw acceptance', light=True, danger=True, code=code, unit=unit, confirm='Withdraw the acceptance of this part? The vault copy and the history are kept.')}</div>")
    else:
        out.append("<div class='card'>No version of this part has been accepted yet. Accepting copies that exact file into the program's vault, so the accepted text is kept even if the original changes.</div>")
    order = repair.open_order(_con, code, unit)
    out.append(_repair_section(code, unit, a, order))
    out.append("<h2>Candidate files</h2><p class='small muted'>Newest first. The program never decides which one is final: you do.</p><table>"
               "<tr><th>File</th><th>Where</th><th>Modified</th><th>Words</th><th>Version / tags</th><th>Accept</th></tr>")
    for f in sorted(u["candidates"], key=lambda f: -(f["mtime"] or 0)):
        same = a and f["sha256"] == a["sha256"]
        tags = ", ".join(json.loads(f["tags"] or "[]"))
        tag = " <span class='badge ok'>the accepted one</span>" if same else ""
        if order and not same:
            tag += _scope_badge(repair.check(_con, order, f))
        out.append(f"<tr><td><b>{e(f['name'])}</b>{tag}"
                   f"<div class='snip'>{e((f['first_line'] or '')[:160]) if f['first_line'] else ('online-only: listed, not read' if (f['fp_method'] or '').startswith('cloud') else '')}</div></td>"
                   f"<td class='path'>{e(f['root_kind'])}<br>{e(f['rel'])}</td><td class='small'>{e(logic.fmt_time(f['mtime']))}</td>"
                   f"<td>{e(f['words'] or '')}</td><td class='small'>{e(f['version_label'] or '')} {e(tags)}"
                   f"{'<br>copy (' + str(f['copy_no']) + ')' if f['copy_no'] else ''}</td><td>"
                   f"<form method='post' action='/act'><input type='hidden' name='token' value='{TOKEN}'>"
                   f"<input type='hidden' name='action' value='accept'>{NO_ENTER}<input type='hidden' name='file_id' value='{f['id']}'>"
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


def _repair_section(code, unit, a, order):
    """Surgical repair orders for one part (0.4.11, Plan v2 §5.7)."""
    out = ["<h2 id='repair'>Surgical repair</h2><div class='card'>"]
    if order:
        out.append(f"<b>Repair order RP{order['id']} is open</b> <span class='small muted'>({e(order['created'][:16])})</span><br>"
                   f"<span class='small'>Base: {e(order['base_name'])} (sha256 {e(order['base_sha256'][:12])}) · "
                   f"may change paragraphs <b>{e(repair._spec(json.loads(order['allowed'])))}</b> · protected "
                   f"<b>{e(repair._spec(json.loads(order['protected'])))}</b></span>"
                   + (f"<br><span class='small'>Your acceptance checks (yours to make; BCC doesn't check them): {e(order['checks'])}</span>"
                      if order["checks"] else "")
                   + f"<br><span class='small muted'>While it is open, a new version of this part can be accepted only if every change "
                   f"is inside the authorized paragraphs. Each candidate below shows its check. Give the repairing AI "
                   f"<a href='/api/repair/{order['id']}'>/api/repair/{order['id']}</a> (the order, the rules and the base paragraphs numbered).</span>"
                   + _post("cancel_repair", "<input name='note' placeholder='Why (needed)' size='18'> <button class='light'>Cancel the order</button>",
                           repair=order["id"], code=code, unit=unit))
    elif a:
        paras, why = repair._paras(_con, f"A{a['id']}")
        if paras:
            rows = "".join(f"<tr><td class='num'>{i + 1}</td><td class='small'>{e(p[:140])}{'…' if len(p) > 140 else ''}</td></tr>"
                           for i, p in enumerate(paras))
            out.append("<p class='small muted'>Order a repair of the accepted version: name the paragraphs that may change and "
                       "those that must not. While the order is open, only a version whose changes stay inside the authorized "
                       "paragraphs can be accepted. The check compares text only (not formatting, notes or pictures).</p>"
                       f"<details><summary>Paragraph numbers of the accepted text ({len(paras)})</summary><div class='tablewrap'>"
                       f"<table>{rows}</table></div></details>"
                       + _post("order_repair", "<input name='allowed' placeholder='May change, e.g. 12-14, 30' size='22'> "
                               "<input name='protected' placeholder='Protected, e.g. 1-5' size='18'><br>"
                               "<input name='checks' placeholder='Your acceptance checks' size='44'> "
                               "<input name='note' placeholder='Note' size='14'> <button>Order the repair</button>",
                               code=code, unit=unit))
        else:
            out.append(f"<span class='small muted'>The accepted text can't be read ({e(why)}), so a repair can't be ordered.</span>")
    else:
        out.append("<span class='small muted'>Accept a version first: a repair works from an exact accepted base.</span>")
    past = _con.execute("SELECT * FROM repairs WHERE code=? AND unit=? AND state!='open' ORDER BY id DESC LIMIT 10", (code, unit)).fetchall()
    if past:
        out.append("<details><summary class='small'>Earlier repair orders</summary><ul class='small'>" + "".join(
            f"<li>RP{r['id']} ({e(r['created'][:10])}): {e(r['state'])} {e((r['closed_at'] or '')[:16])}: {e(r['closed_note'] or '')}</li>"
            for r in past) + "</ul></details>")
    out.append("</div>")
    return "".join(out)


def _scope_badge(c):
    cls = {"in_scope": "ok", "out_of_scope": "bad"}.get(c["state"], "warn")
    out = f"<br><span class='badge {cls}'>repair check: {e(repair.STATE_TEXT[c['state']])}</span>"
    if c["state"] in ("cannot_check", "unchanged"):
        out += f" <span class='tiny muted'>{e(c['why'])}</span>"
    if c["changes"]:
        out += "<details><summary class='tiny'>" + f"{len(c['changes'])} change(s)</summary><ul class='tiny'>" + "".join(
            f"<li class='{'' if x['in_scope'] else 'bad'}'>{e(x['kind'])}: {e(x['where'])}{'' if x['in_scope'] else ' (outside the order)'}"
            f"<br><span class='muted'>before: {e(x['before'] or '(nothing)')}<br>after: {e(x['after'] or '(nothing)')}</span></li>"
            for x in c["changes"]) + "</ul></details>"
    out += ("<br><span class='tiny muted'>CHANGES record: " + (e(", ".join(c["changes_record"])) if c["changes_record"] else "none found")
            + "</span>")
    return out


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
        return page("Not found", "<div class='empty'>No such book. <a href='/'>Back to Today</a></div>")
    cat, stat = (q.get("cat") or [""])[0], (q.get("status") or ["open-only"])[0]
    sm = clearance.summary(_con, code)
    out = [f"<p class='crumb'><a href='/'>Today</a> › <a href='/book/{e(code)}'>{e(code)}</a> › Finishing and source clearance</p>"
           f"<h1><span class='code'>{e(code)}</span>Finishing and source clearance</h1>"]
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
                       f"<input type='hidden' name='action' value='conflict'><input type='hidden' name='conflict' value='{c['id']}'>{NO_ENTER}"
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
    return page("Physical lookups", "".join(out), active="physical")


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
                         f"<h2>For information ({len(info)})</h2>{flag_table(info) if info else '<p>None.</p>'}", active="flags")


def decide_page(msg=None, err=None):
    files = _con.execute("SELECT * FROM files WHERE present=1 AND role='needs-decision' ORDER BY folder_book, name").fetchall()
    codes = [r["code"] for r in _con.execute("SELECT code FROM books ORDER BY code")]
    out = [f"<h1>Needs a decision ({len(files)})</h1><p class='muted'>Text files the program could not place. Tell it what each one is; "
           "your answer is remembered and the file itself is not touched. Choose \"not a book part\" for notes, prompts and other material.</p>"]
    for f in files:
        opts = "".join(f"<option {'selected' if c == (f['book'] or f['folder_book']) else ''}>{e(c)}</option>" for c in codes)
        out.append(f"<div class='card' id='f{f['id']}'><b>{e(f['name'])}</b> <span class='muted small'>{e(f['rel'])} · {e(logic.fmt_time(f['mtime']))} · {e(f['words'] or '?')} words</span>"
                   f"<div class='snip'>First line: {e((f['first_line'] or '')[:200])}</div>"
                   f"<form method='post' action='/act'><input type='hidden' name='token' value='{TOKEN}'><input type='hidden' name='action' value='identify'>{NO_ENTER}"
                   f"<input type='hidden' name='path' value='{e(f['path'])}'>Book <select name='book'>{opts}</select> "
                   f"Part <input name='unit' size='7' placeholder='C4, M, INT'> Version <input name='version' size='3'> "
                   f"<input name='note' placeholder='Note' size='20'> <button>Save</button> "
                   f"<button class='light' name='unit' value=''>Not a book part</button></form></div>")
    return page("Needs a decision", "".join(out), msg, err, active="decide")


def search_page(q, book=""):
    book = (book or "").upper()
    codes = [r[0] for r in _con.execute("SELECT code FROM books ORDER BY code")]
    out = ["<h1>Search</h1><p class='lede'>Every word of every document the scan could read: drafts, dossiers, reviews, notes.</p>"
           f"<form method='get' action='/search' class='filterbar'><input type='search' name='q' value='{e(q)}' size='50' autofocus "
           "placeholder='Words or a phrase from any draft, dossier or review'><select name='book' aria-label='Book'><option value=''>All books</option>"
           + "".join(f"<option {'selected' if c == book else ''}>{e(c)}</option>" for c in codes)
           + "</select><button>Search</button></form>"]
    if q:
        rows = logic.search(_con, q, book=book or None)
        out.append(f"<p class='muted'>{len(rows)} result(s){' (the first 60)' if len(rows) >= 60 else ''}</p>"
                   "<div class='tablewrap'><table><tr><th>File</th><th>Book and part</th><th>Match</th></tr>")
        for r in rows:
            snip = e(r["snip"] or "").replace("[[", "<mark>").replace("]]", "</mark>")
            where = ""
            if r["book"]:
                where = f"<a href='/book/{e(r['book'])}'>{e(r['book'])}</a>"
                if r["unit"] and r["role"] in ("chapter", "manuscript"):
                    where += f" <a href='/book/{e(r['book'])}/{e(r['unit'])}'>{e(r['unit'])}</a>"
                elif r["unit"]:
                    where += f" {e(r['unit'])}"
            out.append(f"<tr><td><b>{e(r['name'])}</b><div class='path'>{e(r['path'])}</div></td>"
                       f"<td class='small' data-book='{e(r['book'] or '')}'>{where}<div class='tiny muted'>{e(r['role'] or '')}</div></td>"
                       f"<td class='snip'>{snip}</td></tr>")
        out.append("</table></div>")
    return page("Search", "".join(out), active="search")


def papers_page(q="", msg=None, err=None):
    """Phase 3: Jason's own papers (full-text, read-only) and his Zotero library (read-only), searched together."""
    sm = papers.summary(_con)
    fl = papers.folders(_cfg)
    out = ["<h1>Papers</h1><p class='lede'>Your own papers and your Zotero library, kept apart from the books, the dossiers and "
           "the source registers. Type a phrase you remember.</p>"
           f"<form method='get' action='/papers' class='filterbar'><input type='search' name='q' value='{e(q)}' size='50' autofocus "
           "placeholder='A phrase from the paper, a title, an author'><button>Search</button></form>"]
    if q:
        rows = papers.search(_con, q)
        out.append(f"<h2>Your papers</h2><p class='muted'>{len(rows)} found</p>")
        if rows:
            out.append("<div class='tablewrap'><table><tr><th>Paper</th><th>Match</th></tr>" + "".join(
                f"<tr><td><b>{e(r['title'] or r['name'])}</b><div class='path'>{e(r['path'])}</div>"
                f"<div class='tiny muted'>{e(logic.fmt_time(r['mtime']))}{' · ' + str(r['words']) + ' words' if r['words'] else ''}</div></td>"
                f"<td class='snip'>{e(r['snip'] or '').replace('[[', '<mark>').replace(']]', '</mark>')}</td></tr>" for r in rows)
                + "</table></div>")
        out.append("<h2>Zotero</h2>")
        try:
            zs = zotero.search(_cfg, q)
            out.append(f"<p class='muted'>{len(zs)} found{' (the first 40)' if len(zs) >= 40 else ''}</p>")
            if zs:
                out.append("<div class='tablewrap'><table><tr><th>Item</th><th>Details</th></tr>" + "".join(
                    f"<tr><td><b>{e(z['title'])}</b><div class='small'>{e(', '.join(z['authors'][:4]))}{' et al.' if len(z['authors']) > 4 else ''}"
                    f"{' (' + e(z['year']) + ')' if z['year'] else ''}</div></td><td class='small'>{e(z['in'] or '')}"
                    f"{'<br>DOI ' + e(z['doi']) if z['doi'] else ''}{'<br>' + e(z['url']) if z['url'] else ''}"
                    f"{'<br><span class=muted>In: ' + e(', '.join(z['collections'])) + '</span>' if z['collections'] else ''}"
                    f"<br><a href='{e(z['zotero_link'])}'>Show in Zotero</a></td></tr>" for z in zs) + "</table></div>")
        except ValueError as ex:
            out.append(f"<p class='muted'>{e(ex)}</p>")
    out.append("<h2>Your paper folders</h2><div class='card'>"
               + ("<ul>" + "".join(f"<li class='small'>{e(f)}</li>" for f in fl) + "</ul>" if fl else
                  "<p class='small'>None set. Put the folders that hold your papers in config.json as <code>papers_folders</code>.</p>")
               + f"<p class='small'>{sm['papers']} paper(s) read"
               + (f", {sm['unreadable']} whose text couldn't be read" if sm["unreadable"] else "")
               + (f", {sm['not_read_yet']} not read yet (only in the cloud, or in use)" if sm["not_read_yet"] else "")
               + f". Last read: {e((sm['indexed'] or 'never')[:16])}.</p>"
               + (form("papers_index", "Read the paper folders now", busy="Reading your papers… (the first time can take a while)")
                  if fl else "")
               + "<p class='tiny muted'>Read-only: nothing in these folders is changed, moved or sent anywhere. Only changed papers are read again.</p></div>")
    return page("Papers", "".join(out), msg, err, active="papers")


def cleanup_page(msg=None):
    out = ["<h1>Cleanup list</h1><p class='muted'>Things you said should happen. The program does none of them by itself; "
           "it records your decision so nothing is forgotten.</p>"]
    for c in _con.execute("SELECT * FROM cleanup"):
        out.append(f"<div class='card'>{e(c['text'])}<br><span class='small muted'>Status: {e(c['status'])} {e(c['decided_at'] or '')} {e(c['note'] or '')}</span><br>"
                   f"{form('cleanup', 'Mark done', light=True, item=c['id'], status='done by Jason')} "
                   f"{form('cleanup', 'Not needed', light=True, item=c['id'], status='not needed')}</div>")
    return page("Cleanup list", "".join(out), msg, active="cleanup")


def log_page(q=None):
    q = q or {}
    words = ((q.get("q") or [""])[0] or "").strip()
    book = ((q.get("book") or [""])[0] or "").upper()
    sql, args = "SELECT * FROM events WHERE 1=1", []
    if book:
        sql += (" AND (target=? OR substr(target, 1, ?) IN (?, ?)"
                " OR target IN (SELECT 'round ' || id FROM rounds WHERE code=?)"
                " OR target IN (SELECT kind || ' ' || target || ' · ' || field FROM import_conflicts WHERE code=?)"
                " OR target IN (SELECT name FROM files WHERE book=? OR folder_book=?))")
        args += [book, len(book) + 1, book + " ", book + "-", book, book, book, book]
    for w in words.split():
        sql += " AND instr(pylower(COALESCE(action,'') || ' ' || COALESCE(target,'') || ' ' || COALESCE(who,'') || ' ' || " \
               "COALESCE(before,'') || ' ' || COALESCE(after,'') || ' ' || COALESCE(note,'')), ?) > 0"
        args.append(w.lower())
    rows = _con.execute(sql + " ORDER BY id DESC LIMIT 300", args).fetchall()
    codes = [r[0] for r in _con.execute("SELECT code FROM books ORDER BY code")]
    out = ["<h1>History</h1><p class='lede'>Every recorded action, newest first: yours, the program's and the AIs' receipts. "
           "Nothing is ever removed from it.</p>"
           f"<form method='get' action='/log' class='filterbar'><input type='search' name='q' value='{e(words)}' placeholder='Words, e.g. accepted, hold, Claude' aria-label='Filter history'>"
           "<select name='book' aria-label='Book'><option value=''>All books</option>"
           + "".join(f"<option {'selected' if c == book else ''}>{e(c)}</option>" for c in codes)
           + "</select><button class='light'>Filter</button>" + ("<a class='small' href='/log'>Clear</a>" if words or book else "")
           + f"<span class='small muted'>{len(rows)}{'+' if len(rows) == 300 else ''} shown</span></form><p>" + form("verify", "Verify the record (vault + database)", light=True, busy="Verifying…") +
           " <span class='small muted'>Checks every accepted file against its recorded fingerprint and restores missing ones from the backup mirror.</span></p><div class='tablewrap'><table><tr><th>When</th><th>Who</th><th>What</th><th>Target</th><th>Before → After</th><th>Note</th></tr>"]
    for r in rows:
        out.append(f"<tr><td class='small'>{e(r['at'])}</td><td>{e(r['who'])}</td><td>{e(r['action'])}</td><td>{e(r['target'])}</td>"
                   f"<td class='small'>{e(r['before'] or '')}{' → ' if r['before'] or r['after'] else ''}{e(r['after'] or '')}</td><td class='small'>{e(r['note'] or '')}</td></tr>")
    out.append("</table></div>" if rows else "</table></div><div class='empty'>Nothing matches.</div>")
    return page("History", "".join(out), active="log")


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(10)

    def _session_ok(self):
        """Whether the browser holds this dashboard's session cookie. The Cookie header is split by hand: browsers send
        every cookie set for 127.0.0.1, whatever the port, and Python's cookie parser stops at the first one it cannot
        read (another local program's "theme=dark mode" or JSON value), which would hide ours and lock Jason out."""
        for part in ";".join(self.headers.get_all("Cookie", []) or []).split(";"):
            name, sep, value = part.strip().partition("=")
            if sep and name == "bcc_session" and _same(value.strip().strip('"'), SESSION):
                return True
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

    def handle(self):
        try:
            super().handle()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass                       # the browser stopped waiting (or closed the tab): nothing to report

    def send(self, body, code=200, ctype="text/html; charset=utf-8", extra=None):
        data = body if isinstance(body, bytes) else body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("X-Content-Type-Options", "nosniff")
        # Suppress cross-site referrers while retaining the origin on our own
        # form submissions. no-referrer makes browser POST Origin be "null".
        self.send_header("Referrer-Policy", "same-origin")
        if ctype.startswith("text/html"):
            self.send_header("Content-Security-Policy", CSP)
        extra = dict(extra or {})
        self.send_header("Cache-Control", extra.pop("Cache-Control", "no-store"))   # nothing is kept, except static files
        for k, v in extra.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def send_static(self, name):
        """The dashboard's own stylesheet, scripts and icon, from bookcc/static. Nothing else is served from disk."""
        if name not in STATIC_FILES:                  # no path of any kind (Windows drive letters included) gets through
            return self.send("Not found", 404, "text/plain")
        ext, path = os.path.splitext(name)[1], os.path.join(STATIC, name)
        with open(path, "rb") as fh:
            return self.send(fh.read(), 200, STATIC_TYPES[ext], {"Cache-Control": "no-cache"})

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
            self.send_header("Cache-Control", "no-store")           # an original manuscript is never kept by the browser
            self.send_header("X-Content-Type-Options", "nosniff")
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
        if u.path.startswith("/static/"):
            return self.send_static(urllib.parse.unquote(u.path[len("/static/"):]))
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
        _answer.msg, _answer.err = msg, err
        parts = [urllib.parse.unquote(p) for p in u.path.strip("/").split("/") if p]
        try:
            with LOCK:
                if not parts:
                    return self.send(home(msg, err))
                if parts[0] == "book" and len(parts) == 2:
                    return self.send(book_page(parts[1], msg, err))
                if parts[0] == "book" and len(parts) == 3 and parts[2] == "citations":
                    return self.send(citations_page(parts[1]))
                if parts[0] == "compare" and len(parts) == 1:
                    return self.send(compare_page((q.get("run") or [""])[0] == "1"))
                if parts[0] == "book" and len(parts) == 3 and parts[2] == "resume":
                    return self.send(resume_page(parts[1], msg, err))
                if parts[0] == "book" and len(parts) == 3 and parts[2] == "issues":
                    return self.send(issues_page(parts[1], q, msg, err))
                if parts[0] == "physical":
                    return self.send(physical_page((q.get("code") or [""])[0]))
                if parts[0] == "book" and len(parts) == 3:
                    return self.send(unit_page(parts[1], parts[2], msg, err))
                if parts[0] == "book" and len(parts) == 4 and parts[2] == "fidelity" and parts[3].isdigit():
                    return self.send(fidelity_page(parts[1], int(parts[3])))
                if parts[0] == "work" and len(parts) == 1:
                    return self.send(work_page(q, msg, err))
                if parts[0] == "assignment" and len(parts) == 2 and parts[1].isdigit():
                    return self.send(assignment_page(int(parts[1]), msg, err))
                if parts[0] == "receipt" and len(parts) == 2 and parts[1].isdigit():
                    return self.send(receipt_page(int(parts[1]), q, msg, err))
                if parts[0] == "help" and len(parts) == 1:
                    return self.send(help_page())
                if parts[0] == "system" and len(parts) == 1:
                    return self.send(system_page(msg, err, check=(q.get("check") or [""])[0] == "1"))
                if parts[0] == "flags":
                    return self.send(flags_page())
                if parts[0] == "folders":
                    return self.send(folders_page(msg, err))
                if parts[0] == "handoffs":
                    return self.send(handoffs_page(msg, err))
                if parts[0] == "decide":
                    return self.send(decide_page(msg, err))
                if parts[0] == "search":
                    return self.send(search_page((q.get("q") or [""])[0], (q.get("book") or [""])[0]))
                if parts[0] == "papers" and len(parts) == 1:
                    return self.send(papers_page((q.get("q") or [""])[0], msg, err))
                if parts[0] == "cleanup":
                    return self.send(cleanup_page(msg))
                if parts[0] == "log":
                    return self.send(log_page(q))
        except Exception:
            return self.send(page("Something went wrong",
                                  "<h1>Something went wrong</h1><div class='msg err'>This page could not be shown. Nothing was changed.</div>"
                                  "<p>Try again, or go back to <a href='/'>Today</a>. If it keeps happening, the details below are what "
                                  "Claude or GPT need to fix it.</p>"
                                  f"<details><summary>Details for a fix</summary><pre>{e(traceback.format_exc())}</pre></details>"), 500)
        self.send(page("Not found", "<h1>Not found</h1><div class='empty'>There is no page at this address. "
                                    "<a href='/'>Back to Today</a></div>"), 404)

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
                if _same(key, BOOTSTRAP):
                    BOOTSTRAP = ''                      # the launcher's own link signs in once
                elif not _take_login_key(key):
                    return self.send('This sign-in link was already used or has expired. Double-click Start Book Command Center '
                                     'again: it signs this browser in to the dashboard that is running.', 403, 'text/plain')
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
        back = urllib.parse.urlparse(back)
        # Back to the page as it was, its filter or search included; not an earlier message, and not a page that starts work.
        keep = [(k, v) for k, v in urllib.parse.parse_qsl(back.query) if k not in ("msg", "err", "run", "check")]
        back = (back.path or "/") + ("?" + urllib.parse.urlencode(keep) if keep else "")
        act = f.get("action")
        try:
            with _action():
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
                if act == "order_repair":
                    rid = repair.create(_con, f["code"], f["unit"], f.get("allowed"), f.get("protected"), f.get("checks"), f.get("note"))
                    return self.redirect(_with(back, msg=f"Repair order RP{rid} made. Nothing was sent to any AI.") + "#repair")
                if act == "cancel_repair":
                    repair.cancel(_con, int(f["repair"]), f.get("note"))
                    return self.redirect(_with(back, msg="Repair order cancelled.") + "#repair")
                if act == "unaccept":
                    logic.unaccept(_con, f["code"], f["unit"], "withdrawn in dashboard", cfg=_cfg)
                    return self.redirect(_with(back, msg="Acceptance withdrawn (history kept)."))
                if act == "stage":
                    logic.set_stage(_con, f["code"], f["stage"], f.get("note"))
                    return self.redirect(_with(back, msg=f"Stage confirmed: {f['stage']}"))
                if act == "identify":
                    typed = f.get("version", "").strip()
                    ver = re.fullmatch(r"[vV]?(\d+)", typed)
                    if typed and not ver:
                        raise ValueError("The version must be a whole number, such as 2.")
                    ver = int(ver.group(1)) if ver else None
                    unit = logic.part_code(f.get("unit")) or None
                    logic.set_override(_con, f["path"], f.get("book"), unit, ver, f.get("note"))
                    return self.redirect(_with(back, msg="Saved."))
                if act == "checker_options":
                    logic.set_checker_options(_con, f["code"], checker_handoff.form_options(f))
                    return self.redirect(_with(back, msg="Checker options saved.") + "#checker")
                if act == "manifest":
                    r = logic.build_manifest(_con, _cfg, f["code"])
                    m = f"Manifest with {r['chapters']} parts written to {r['path']}."
                    return self.redirect(_with(back, msg=m, err="; ".join(r["problems"]) or None))
                if act == "check":
                    r = logic.run_check(_con, _cfg, f["code"])
                    m = f"Publishing Checker: {r['result']}" + (f" (report: {r.get('report')})" if r.get("report") else "")
                    return self.redirect(_with(back, msg=m, err=r.get("message") or ("; ".join(r["problems"]) or None)))
                if act == "build_output":
                    kinds = ["manuscript_docx", "manuscript_txt"] if f.get("kind") == "manuscript" else [f.get("kind")]
                    said = []
                    for k in kinds:
                        r = outputs.build(_con, _cfg, f["code"], k)
                        said.append(f"{outputs.KINDS[k]}: " + {"built": "built", "reused": "unchanged, the existing one is reused",
                                                                "restored": "its missing file was rebuilt, identical"}[r["state"]]
                                    + f" (O{r['output']['id']}, {r['output']['path']})")
                    return self.redirect(_with(back, msg=". ".join(said)))
                if act == "approve_output":
                    outputs.approve(_con, _cfg, int(f["output"]), f.get("note"))
                    return self.redirect(_with(back, msg=f"O{int(f['output'])} approved. Nothing was published or sent."))
                if act == "withdraw_output":
                    outputs.withdraw(_con, int(f["output"]), f.get("note"))
                    return self.redirect(_with(back, msg=f"Approval of O{int(f['output'])} withdrawn."))
                if act in ("run_epubcheck", "record_inspection", "approve_release", "withdraw_production"):
                    pf = _con.execute("SELECT * FROM files WHERE id=? AND book=?", (int(f["file"]), f.get("code"))).fetchone()
                    if not pf:
                        raise ValueError("No such file for this book.")
                    if act == "run_epubcheck":
                        d = production.run_epubcheck(_con, _cfg, pf)
                        m = f"EPUBCheck {d['version']}: {'passed' if d['result'] == 'pass' else 'failed'} ({d['errors']} errors, {d['warnings']} warnings)."
                    elif act == "record_inspection":
                        production.record_inspection(_con, _cfg, pf, {k: f.get(k) for k, _ in production.INSPECTION}, f.get("note"))
                        m = "Reading inspection recorded for that exact file."
                    elif act == "approve_release":
                        rid = production.approve(_con, _cfg, pf, f.get("note"), accept_minor=f.get("accept_minor") == "1")
                        m = f"PR{rid}: approved for release. Nothing was published, uploaded or sent."
                    else:
                        production.withdraw(_con, int(f["result"]), f.get("note"))
                        m = "Withdrawn."
                    return self.redirect(_with(f"/book/{pf['book']}/fidelity/{pf['id']}", msg=m))
                if act == "book_report":
                    p = reports.book_report(_con, _cfg, f["code"])
                    return self.redirect(_with(back, msg=f"Word report written: {p}"))
                if act == "papers_index":
                    r = papers.index(_con, _cfg)
                    m = (f"Papers read: {r['added']} new, {r['changed']} changed, {r['unchanged']} unchanged"
                         + (f", {r['gone']} no longer there" if r["gone"] else "") + (f", {r['unreadable']} unreadable" if r["unreadable"] else "")
                         + (f", {r['not_here']} only in the cloud (not downloaded)" if r["not_here"] else "")
                         + (f", {r['not_opened']} couldn't be opened (in use?), to be tried again next time" if r["not_opened"] else "")
                         + ". Nothing was changed in the folders.")
                    return self.redirect(_with("/papers", msg=m, err=("Not reachable: " + "; ".join(r["missing"])) if r["missing"] else None))
                if act == "import_sources":
                    sf = _con.execute("SELECT * FROM files WHERE id=? AND book=?", (int(f["file"]), f.get("code"))).fetchone()
                    if not sf:
                        raise ValueError("No such file for this book.")
                    r = sources.import_file(_con, _cfg, sf)
                    return self.redirect(_with(back, msg=f"{sf['name']}: {r['added']} new source(s), {r['unchanged']} unchanged; "
                                               f"{r['changed']} changed and {r['proposed']} status suggestion(s) wait for you below.") + "#sources")
                if act == "source_status":
                    sources.set_status(_con, int(f["source"]), f.get("status"), f.get("reason"), f.get("units"))
                    return self.redirect(_with(back, msg="Source status recorded.") + "#sources")
                if act == "source_change":
                    sources.decide_change(_con, int(f["change"]), f.get("accept") == "1", f.get("note"))
                    return self.redirect(_with(back, msg="Applied." if f.get("accept") == "1" else "Rejected; the record is unchanged.") + "#sources")
                if act == "decide_research":
                    research.decide(_con, int(f["file"]), f.get("decision"), f.get("note"))
                    return self.redirect(_with(back, msg="Research decision recorded for that exact file.") + "#research")
                if act == "withdraw_research":
                    research.withdraw(_con, int(f["file"]), f.get("note"))
                    return self.redirect(_with(back, msg="Research decision withdrawn.") + "#research")
                if act == "backup":
                    path = logic.backup(_con, _cfg, "manual")
                    return self.redirect(_with(back, msg=f"Backed up: {path}"))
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
                if act == "citation_style":
                    citations.set_style(_con, f["code"], f.get("style") or "")
                    return self.redirect(_with(back, msg="Citation style saved."))
                if act == "conversation_set":
                    access.set_conversation(_con, f["code"], f.get("text"))
                    return self.redirect(_with(back, msg="Working conversation saved."))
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
                    if m:                                     # straight to it: the prompt is ready to copy there
                        return self.redirect(_with(f"/assignment/{r['id']}", msg=m))
                    if r["outcome"] == "reused":              # the earlier, complete result is the answer
                        return self.redirect(_with(f"/receipt/{r['receipt']}", msg=r["why"]))
                    return self.redirect(_with(f"/assignment/{r['id']}", err=r["why"]))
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
                    return self.redirect(_with(back, msg=f"Cleared {r['packets']} out-of-date packet(s), {r['freed_mb']} MB. Their records are kept.",
                                               err=f"{r['in_use']} packet(s) have a file open in another program. Close it and clear again."
                                               if r["in_use"] else None))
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
            return self.redirect(_with(back, err=str(ex)))
        self.send("Unknown action", 400, "text/plain")


def _with(path, msg=None, err=None):
    q = {k: _short(v) for k, v in (("msg", msg), ("err", err)) if v}
    return path + (("&" if "?" in path else "?") + urllib.parse.urlencode(q) if q else "")


def _short(text, limit=2500):
    """A message travels in the page's address, and an address over 64 KB is refused: the action was done, but all Jason
    saw was "414 Request-URI Too Long" (a Verify that names hundreds of files, for example)."""
    text = str(text)
    return text if len(text) <= limit else text[:limit].rstrip() + f" … (cut short: {len(text) - limit:,} more characters)"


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
    class Server(BoundedHTTPServer):
        # On Windows, address reuse would let a second program listen on a port already in use; refuse instead
        allow_reuse_address = os.name != "nt"

    try:
        httpd = Server(("127.0.0.1", port), Handler)
    except OSError as ex:
        print(f"The dashboard could not start on port {port} ({ex}).")
        print('Another program may be using it. Close it, or set "port" in config.json to another number (for example 8766).')
        return 1
    _cfg = dict(cfg, port=httpd.server_port)
    api.CFG = _cfg
    url = f"http://127.0.0.1:{httpd.server_port}/#{BOOTSTRAP}"
    print(f"Book Command Center is running at {url}")
    print("Leave this window open while you use it. Close it to stop.")
    print("That link signs a browser in once. If you close the browser, double-click Start Book Command Center again:")
    print("it opens the dashboard in your browser without starting a second copy.")
    if open_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return 0
