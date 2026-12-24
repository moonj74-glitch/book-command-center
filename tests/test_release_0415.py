"""0.4.15: the Resume screen (Pitch and Plan v2 §5.4): one screen per book with where it stands, what was done last, the
next authorized action, what waits on an AI and on Jason, the conversation and folders, and every hold. Synthetic only."""
import sys
import unittest
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))

from bookcc import access, assign, logic, resume, web     # noqa: E402
from tests.fixture import make_docx                         # noqa: E402
from tests.test_release_048 import Library                  # noqa: E402


class Resume(Library):
    def setUp(self):
        super().setUp()
        make_docx(self.book / "EXB C1v1 - Beginnings.docx", ["Chapter 1: Beginnings", "The first chapter's text. " * 30])
        self.scan()
        logic.accept(self.con, self.cfg, self.row("EXB C1v1 - Beginnings.docx")["id"], "read it through, final")
        web._con, web._cfg = self.con, self.cfg
        self.addCleanup(setattr, web, "_con", None)

    def test_the_screen_shows_where_the_book_stands_and_changes_nothing(self):
        access.set_hold(self.con, "EXB", "C1", "Keep the opening exactly as it is")
        access.set_next_action(self.con, "EXB", "Review chapter 1 for clarity", "GPT")
        assign.create(self.con, "EXB", "review", "Vibe", "Review C1, please.")
        self.con.commit()
        before = self.con.total_changes
        html = web.resume_page("EXB")
        self.assertEqual(self.con.total_changes, before)
        for text in ("Resume: ", "Keep the opening exactly as it is", "Review chapter 1 for clarity", "for GPT",
                     "Vibe · review", "read it through, final", "EXB C1v1 - Beginnings.docx", "Make the handoff",
                     "Accepted parts and their evidence"):
            self.assertIn(text, html)
        self.assertIn("/book/EXB/resume", web.book_page("EXB"))

    def test_with_no_next_action_the_screen_says_ais_will_ask_first(self):
        s = resume.screen(self.con, self.cfg, "EXB")
        self.assertEqual(s["on_jason"][0][1], "no next action is authorized, so AIs will ask you first")
        self.assertEqual([e["action"] for e in s["recent"]][:1], ["accepted version"])

    def test_the_working_conversation_is_jasons_to_record(self):
        access.set_conversation(self.con, "EXB", "https://chatgpt.com/c/example")
        self.assertIn("<a href='https://chatgpt.com/c/example'", web.resume_page("EXB"))
        access.set_conversation(self.con, "EXB", "javascript:alert(1)")
        html = web.resume_page("EXB")
        self.assertNotIn("href='javascript", html)
        access.set_conversation(self.con, "EXB", "")
        self.assertIn("not recorded", web.resume_page("EXB"))
        with self.assertRaises(ValueError):
            access.set_conversation(self.con, "NOPE", "x")

    def test_an_unknown_book(self):
        self.assertIn("No such book", web.resume_page("NOPE"))


if __name__ == "__main__":
    unittest.main()
