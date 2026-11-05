"""0.4.3: the dashboard. Every page answers and changes nothing; it uses only the program's own files (nothing from the
internet); text an AI sent is shown, never run; and Jason can read a result in full before accepting or declining it."""
import re
import sys
import unittest
import urllib.parse
import urllib.request
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))

from bookcc import __version__, access, assign, web                         # noqa: E402
from tests.test_release_040 import Env, assign_card, coverage, pages, receipt  # noqa: E402
from tests._private import needs_private                     # noqa: E402

EVIL = "<script>alert('from an AI')</script><img src=x onerror=alert(1)>"


@needs_private
class Dashboard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.env = env = Env()
        access.set_hold(env.con, "MOC", "C14", "Keep the case studies")
        access.set_next_action(env.con, "MOC", "Content review", "Claude")
        cls.card = assign_card(env, "Claude")
        ms = next(i for i in cls.card["inputs"] if i["need"] == "manuscript")
        cls.cov = coverage(pages(env, ms["ref"], 5000))
        long_text = ("A long review paragraph. " * 40 + "\n") * 40 + EVIL         # more than one 20,000-character page
        st, cls.good = env.post_json("/api/receipts", receipt(cls.card, cls.cov, text=long_text, notes=EVIL))
        g = assign_card(env, "ChatGPT")
        st, cls.bad = env.post_json("/api/receipts", receipt(g, cls.cov[:-1], text="partial"))
        assert (cls.good["state"], cls.bad["state"]) == ("validated", "failed"), (cls.good, cls.bad)

    @classmethod
    def tearDownClass(cls):
        cls.env.close()

    def html(self, path, status=200):
        st, body = self.env.get(path)
        self.assertEqual(st, status, path)
        return body.decode("utf-8")

    def post(self, referer, **fields):
        body = urllib.parse.urlencode(dict(fields, token=web.TOKEN)).encode()
        req = urllib.request.Request(f"http://127.0.0.1:{self.env.port}/act", data=body,
                                     headers={"Host": f"127.0.0.1:{self.env.port}", "Referer": referer})
        r = self.env.http.open(req)
        q = urllib.parse.parse_qs(urllib.parse.urlparse(r.geturl()).query)
        return (q.get("msg") or [""])[0], (q.get("err") or [""])[0]

    PAGES = ["/", "/work", "/work?book=MOC&ai=Claude", "/system", "/assignment/1", "/log?book=MOC&q=assigned", "/book/MOC", "/book/MOC/issues", "/book/MOC/C1", "/flags",
             "/decide", "/search?q=chapter", "/folders", "/handoffs", "/physical", "/cleanup", "/log"]

    def test_every_page_answers_and_changes_nothing(self):
        env = self.env
        env.con.commit()
        before, rev = env.con.total_changes, env.jget("/api")[1]["revision"]
        for p in self.PAGES + [f"/receipt/{self.good['receipt']}", f"/receipt/{self.bad['receipt']}"]:
            self.html(p)
        self.assertEqual(env.con.total_changes, before)
        self.assertEqual(env.jget("/api")[1]["revision"], rev)
        self.html("/no/such/page", 404)
        self.html("/receipt/99999")                                               # a friendly "no such result"

    def test_pages_use_only_the_programs_own_files(self):
        for p in self.PAGES:
            body = self.html(p)
            for tag in re.findall(r"<(?:script|link|img)\b[^>]*>", body):
                self.assertNotRegex(tag, r"(?:src|href)=[\"']?(?:https?:)?//", f"{p}: {tag}")
            self.assertNotIn("<script>", body)                                     # no inline script: the policy forbids it
            self.assertIn(f"/static/app.css?v={__version__}", body)
        st, css = self.env.get("/static/app.css")
        self.assertEqual(st, 200)
        self.assertIn(b"--accent", css)
        for bad in ("/static/..%2Fweb.py", "/static/web.py", "/static/.hidden.css", "/static/nothing.js", "/static/C:app.css",
                    "/static/..%5Capp.css", "/static/%2Fetc%2Fpasswd"):
            self.assertEqual(self.env.get(bad)[0], 404, bad)

    def test_pages_carry_a_policy_that_forbids_injected_scripts(self):
        r = self.env.http.open(urllib.request.Request(f"http://127.0.0.1:{self.env.port}/",
                                                      headers={"Host": f"127.0.0.1:{self.env.port}"}))
        csp = r.headers.get("Content-Security-Policy") or ""
        self.assertIn("script-src 'self'", csp)
        self.assertNotIn("unsafe-inline' ; script", csp)
        self.assertNotRegex(csp.split("script-src", 1)[1].split(";", 1)[0], "unsafe")
        self.assertEqual(r.headers.get("X-Content-Type-Options"), "nosniff")

    def test_text_an_ai_sent_is_shown_not_run(self):
        rid = self.good["receipt"]
        for path in (f"/receipt/{rid}", f"/receipt/{rid}?start=999999", "/work"):
            body = self.html(path)
            self.assertNotIn("<script>alert", body)
            self.assertNotIn("<img src=x", body)
        body = self.html(f"/receipt/{rid}")
        self.assertIn("&lt;script&gt;alert(&#x27;from an AI&#x27;)&lt;/script&gt;", body)    # the AI's notes, escaped

    def test_a_long_result_is_read_in_pages(self):
        rid = self.good["receipt"]
        body = self.html(f"/receipt/{rid}")
        self.assertIn(f"/receipt/{rid}?start=", body)                             # "Continue →"
        nxt = re.search(rf"/receipt/{rid}\?start=(\d+)'>Continue", body).group(1)
        second = self.html(f"/receipt/{rid}?start={nxt}")
        self.assertIn("&lt;script&gt;", second)                                  # the end of the text, escaped
        self.assertIn("Earlier", second)

    def test_today_and_work_say_what_waits_and_jason_decides_on_the_result_page(self):
        env = self.env
        a = assign_card(env, "Gemini")
        st, r = env.post_json("/api/receipts", receipt(a, self.cov, text="Gemini's review."))
        rid = r["receipt"]
        today = self.html("/")
        waiting = int(re.search(r"<div class='num'>(\d+)</div><div class='lbl'>Results to accept or decline", today).group(1))
        self.assertGreaterEqual(waiting, 1)
        self.assertIn(f"/receipt/{rid}'>Review and decide", self.html("/work"))
        page = self.html(f"/receipt/{rid}")
        self.assertIn("Accept this result", page)
        self.assertIn("data-confirm=", page)                                       # declining asks first
        msg, err = self.post(f"/receipt/{rid}", action="receipt_decide", receipt=rid, choice="accept", note="Good work")
        self.assertEqual((msg, err), ("Result accepted.", ""))
        self.assertEqual(assign.receipt_view(env.con, rid)["jason"]["state"], "accepted")
        after = self.html(f"/receipt/{rid}")
        self.assertNotIn("Accept this result", after)                              # decided: no second decision
        self.assertIn("Your note: Good work", after)
        today2 = self.html("/")
        self.assertEqual(int(re.search(r"<div class='num'>(\d+)</div><div class='lbl'>Results to accept or decline", today2).group(1)),
                         waiting - 1)
        self.assertIn(f"/receipt/{self.bad['receipt']}", self.html("/work"))       # the failed one is listed to resend

    def test_a_failed_result_cannot_be_accepted_from_its_page(self):
        body = self.html(f"/receipt/{self.bad['receipt']}")
        self.assertNotIn("Accept this result", body)
        self.assertIn("BCC's check: failed", body)
        self.assertIn("Nothing for you to decide", body)

    def test_menu_marks_the_page_and_counts_what_waits(self):
        body = self.html("/work")
        self.assertRegex(body, r"<a class='navlink' href='/work' aria-current='page'>")
        self.assertRegex(body, r"href='/work'[^>]*>.*?Work and results<span class='count'")

    def test_book_page_summary_section_menu_and_confirmations(self):
        body = self.html("/book/MOC")
        for label in ("Parts accepted", "Open issues", "Holds", "Next action", "Results for you"):
            self.assertIn(f"<div class='k'>{label}</div>", body)
        for anchor in ("parts", "authority", "assignments", "chapters", "checker", "clearance", "flags", "files"):
            self.assertIn(f"href='#{anchor}'", body)
            self.assertRegex(body, rf"<h2 id='{anchor}'")
        self.assertIn("data-confirm='Clear this hold?", body)
        self.assertIn("data-confirm='Clear the next authorized action?", body)

    def test_system_page_shows_the_install_and_backs_up(self):
        env = self.env
        body = self.html("/system")
        self.assertIn(f"<div class='v'>{__version__}</div>", body)
        self.assertIn("href='/system?check=1'>Check it now", body)            # the slow check runs only when asked
        self.assertNotIn("<div class='v ok'>healthy</div>", body)
        self.assertIn("<div class='v ok'>healthy</div>", self.html("/system?check=1"))
        backups = Path(env.cfg["_data"]) / "backups"
        n = len([p for p in backups.glob("*.db")]) if backups.is_dir() else 0
        msg, err = self.post("/system", action="backup")
        self.assertTrue(msg.startswith("Backed up:"), (msg, err))
        self.assertEqual(len(list(backups.glob("*.db"))), n + 1)
        self.assertIn("Newest backup: just now", self.html("/system"))

    def post_to(self, referer, **fields):
        """Like post(), but also returns where the browser ended up."""
        body = urllib.parse.urlencode(dict(fields, token=web.TOKEN)).encode()
        req = urllib.request.Request(f"http://127.0.0.1:{self.env.port}/act", data=body,
                                     headers={"Host": f"127.0.0.1:{self.env.port}", "Referer": referer})
        r = self.env.http.open(req)
        u = urllib.parse.urlparse(r.geturl())
        q = urllib.parse.parse_qs(u.query)
        return u.path, (q.get("msg") or [""])[0], (q.get("err") or [""])[0]

    def test_assigning_opens_the_assignment_ready_to_copy(self):
        prompt = "Check every date in chapter 4 & say <which> source."
        path, msg, err = self.post_to("/book/MOC", action="assign_make", code="MOC", ai="Mistral", task="research", scope="C4",
                                      prompt=prompt)
        self.assertRegex(path, r"^/assignment/\d+$")
        self.assertTrue(msg.endswith("assigned."), (msg, err))
        aid = int(path.rsplit("/", 1)[1])
        body = self.html(path)
        self.assertIn("<textarea id='prompt' rows='8' readonly>Check every date in chapter 4 &amp; say &lt;which&gt; source.</textarea>", body)
        token = assign.card(self.env.con, aid)["receipt"]["token"]
        local = re.search(r"<textarea id='local'[^>]*>(.*?)</textarea>", body, re.S).group(1)
        for part in (f"/api/assignment/{aid}", "/api/resume/MOC?assignment=", "/api/receipts", token, f"127.0.0.1:{self.env.port}"):
            self.assertIn(part, local)
        self.assertIn("data-copy='#prompt'", body)
        self.assertIn("data-confirm='Withdraw assignment", body)
        again, msg2, err2 = self.post_to("/book/MOC", action="assign_make", code="MOC", ai="Mistral", task="research", scope="C4",
                                         prompt=prompt)
        self.assertEqual((again, msg2), (path, ""))                               # the same request: the open one, explained
        self.assertIn("already has this exact assignment open", err2)

    def test_search_and_history_can_be_narrowed_to_a_book(self):
        body = self.html("/search?q=chapter&book=MOC")
        rows = re.findall(r"<td class='small' data-book='([A-Z0-9]*)'>", body)
        self.assertTrue(rows and set(rows) <= {"MOC"}, rows[:5])
        hist = self.html("/log?book=MOC&q=assigned")
        rows = re.findall(r"<tr><td class='small'>.*?</tr>", hist, re.S)
        self.assertTrue(rows)
        for row in rows:                                                       # every row is MOC's and mentions the word
            self.assertRegex(row, r"</td><td>MOC( [^<]*)?</td>")
            self.assertIn("assigned", row.lower())
        self.assertIn("Nothing matches", self.html("/log?q=zzzz-no-such-thing"))

    def test_an_out_of_date_packet_is_not_offered_as_current(self):
        from bookcc import handoff
        env = self.env
        a = assign.create(env.con, "MOC", "review", "Qwen", "Review MOC (Qwen).")
        p = handoff.create(env.con, env.cfg, "MOC", "review", assignment_id=a["id"])
        self.assertIn("Copy the folder", self.html(f"/assignment/{a['id']}"))
        mid = next(i["file_id"] for i in access.task_materials(env.con, "MOC", "review")["items"] if i["need"] == "manuscript")
        ms = env.con.execute("SELECT * FROM files WHERE id=?", (mid,)).fetchone()
        try:                                                     # the manuscript changed, but nothing marked the packet yet
            env.con.execute("UPDATE files SET sha256=? WHERE id=?", ("0" * 64, ms["id"]))
            env.con.commit()
            row = env.con.execute("SELECT * FROM handoffs WHERE packet_id=?", (p["packet_id"],)).fetchone()
            self.assertEqual(row["state"], "current")                           # the stored flag still says current
            self.assertFalse(handoff.check(env.con, row)["current"])
            body = self.html(f"/assignment/{a['id']}")
            self.assertNotIn("Copy the folder", body)
            self.assertIn(f"Packet {p['packet_id']} is out of date", body)
        finally:
            env.con.execute("UPDATE files SET sha256=? WHERE id=?", (ms["sha256"], ms["id"]))
            env.con.commit()

    def test_enter_in_the_decision_note_accepts_nothing(self):
        a = assign_card(self.env, "Llama")
        st, r = self.env.post_json("/api/receipts", receipt(a, self.cov, text="Llama's review."))
        body = self.html(f"/receipt/{r['receipt']}")
        form = re.search(r"<form[^>]*>(?:(?!</form>).)*?name='action' value='receipt_decide'.*?</form>", body, re.S).group(0)
        first = re.search(r"<button[^>]*>", form).group(0)                       # Enter uses the form's first submit button
        self.assertIn("disabled", first)

    def test_history_for_a_book_includes_its_issues_rounds_and_files(self):
        from bookcc import clearance
        env = self.env
        rid = clearance.create_round(env.con, "MOC", "first content review", "history test", ["Claude"])
        clearance.record_review(env.con, rid, "Claude", file_name="MOC Mv1 REV Claude.docx", coverage="complete")
        iid, _ = clearance.add_issue(env.con, "MOC", {"key": "H-1", "unit": "C2", "finding": "A date is wrong.", "category": "mechanical"}, rid)
        clearance.update_issue(env.con, iid, {"severity": "high"})
        body = self.html("/log?book=MOC")
        for action in ("recorded review", "updated issue"):
            self.assertIn(f"<td>{action}</td>", body)

    def test_decided_results_of_the_chosen_book_are_listed_even_after_many_others(self):
        env = self.env
        a = assign_card(env, "Phi")
        st, r = env.post_json("/api/receipts", receipt(a, self.cov, text="Phi's review."))
        assign.decide(env.con, r["receipt"], True, "fine")
        other = assign.create(env.con, "HIM", "research", "Phi", "Research HIM.")
        for i in range(41):                                                      # 41 later decisions on another book
            env.con.execute("INSERT INTO receipts(receipt_key,assignment_id,code,ai,received_at,state,jason_state,jason_at) "
                            "VALUES(?,?,?,?,?,?,?,?)", (f"bulk{i}", other["id"], "HIM", "Phi", "2099-01-01", "validated",
                                                        "declined", f"2099-01-01 00:00:{i:02d}"))
        env.con.commit()
        self.assertIn(f"/receipt/{r['receipt']}'", self.html("/work?book=MOC"))

    def test_an_error_page_says_nothing_changed(self):
        orig = web.system_page
        web.system_page = lambda *a, **k: 1 / 0
        try:
            body = self.html("/system", 500)
        finally:
            web.system_page = orig
        self.assertIn("Nothing was changed", body)
        self.assertIn("ZeroDivisionError", body)                                   # the details, folded away


if __name__ == "__main__":
    unittest.main()
