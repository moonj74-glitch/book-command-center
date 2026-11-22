"""0.4.10: research dossiers (Plan v2 §5.10): a structure check, kept separate from Jason's readiness decision.
Synthetic dossiers only, so these run on a clean checkout too."""
import json
import sys
import unittest
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))

from bookcc import api, research, web                      # noqa: E402
from tests.fixture import make_docx                         # noqa: E402
from tests.test_release_048 import Library                  # noqa: E402

FULL = """# EXB C1 research dossier: Meteorites
## 1. Assignment and scope
Chapter 1's claims about meteorites.
## 2. Findings
Iron meteorites were worked before smelting.
## 3. Claim-to-source ledger
Claim 1 -> Smith 1990, p. 4.
## 4. Source custody
Smith 1990 read in full (library copy).
## 5. Quotations with locators
"Iron from the sky" (Smith 1990, p. 4).
## 6. Counterevidence and limits
One later study disputes the dating.
## 7. Readiness verdict
Ready, with the dating caveat. SECRET-BODY-PHRASE"""


def body(text):
    return "\n".join(ln for ln in text.splitlines() if ln.strip())


class TheCheck(unittest.TestCase):
    def test_a_full_dossier_is_complete(self):
        self.assertEqual(research.check_text(body(FULL))["state"], "complete")

    def test_missing_and_heading_only_sections_are_named(self):
        text = FULL.replace("## 4. Source custody\nSmith 1990 read in full (library copy).\n", "") \
                   .replace('"Iron from the sky" (Smith 1990, p. 4).\n', "")
        c = research.check_text(body(text))
        self.assertEqual((c["state"], c["missing"], c["empty"]), ("incomplete", ["custody"], ["quotations"]))

    def test_word_style_headings_without_markdown(self):
        paras = ["Section 1: Assignment and scope", "Some text.", "Findings.", "Some text.", "A. Claims and their sources",
                 "Some text.", "What was actually read", "Some text.", "Quotations", "Some text.", "IV) Limitations",
                 "Some text.", "Verdict:", "Some text."]
        self.assertEqual(research.check_text("\n".join(paras))["state"], "complete")

    # Vibe's code review, 0.4.10
    def test_a_short_line_for_something_else_is_not_the_sections_content(self):
        c = research.check_text(body(FULL.replace("## 2. Findings\nIron meteorites were worked before smelting.",
                                                  "## 2. Findings\nTimeline")))
        self.assertEqual(c["empty"], ["findings"])

    def test_a_sentence_is_not_a_heading(self):
        self.assertEqual(research.heading_sections("These findings are provisional."), [])
        self.assertEqual(research.heading_sections("The scope of the assignment was set by GPT in its prompt and covered "
                                                   "every claim in the chapter draft"), [])         # too long
        self.assertEqual(research.heading_sections("## Findings"), ["findings"])

    def test_no_text_is_not_read(self):
        self.assertEqual(research.check_text(None)["state"], "not_read")

    # GPT's plan review, 0.4.10
    def test_bold_headings_count_but_list_items_and_quotes_do_not(self):
        self.assertEqual(research.heading_sections("**Findings**"), ["findings"])
        self.assertEqual(research.heading_sections("- Findings"), [])
        self.assertEqual(research.heading_sections("* Limits"), [])
        self.assertEqual(research.heading_sections("“Readiness verdict”"), [])
        self.assertEqual(research.heading_sections("6. Counter–evidence and limits"), ["counter"])

    def test_a_placeholder_is_not_content(self):
        c = research.check_text(body(FULL.replace("One later study disputes the dating.", "TBD")))
        self.assertEqual((c["state"], c["empty"]), ("incomplete", ["counter"]))

    def test_another_heading_ends_the_section_above(self):
        c = research.check_text(body(FULL.replace('## 5. Quotations with locators\n"Iron from the sky" (Smith 1990, p. 4).',
                                                  "## 5. Quotations with locators\n## Appendix\nA table of dates.")))
        self.assertEqual(c["empty"], ["quotations"])

    def test_the_check_says_its_rule_version(self):
        self.assertEqual(research.check_text("x")["version"], research.CHECK_VERSION)


class Dossiers(Library):
    def setUp(self):
        super().setUp()
        (self.book / "EXB C1 RES - Meteorites.md").write_text(FULL, encoding="utf-8")
        make_docx(self.book / "EXB C2 RES - Rivers.docx", ["Assignment and scope", "Rivers.", "Findings", "Two rivers."])
        (self.book / "Research").mkdir()
        (self.book / "Research" / "Smith 1990 - Iron from the sky.txt").write_text("An original source.", encoding="utf-8")
        self.scan()
        self.by = {x["file"]["name"]: x for x in research.dossiers(self.con, "EXB")}

    def fid(self, name):
        return self.row(name)["id"]

    def test_only_dossiers_are_listed_and_checked(self):
        self.assertEqual(sorted(self.by), ["EXB C1 RES - Meteorites.md", "EXB C2 RES - Rivers.docx"])   # not the source
        self.assertEqual(self.by["EXB C1 RES - Meteorites.md"]["check"]["state"], "complete")
        c2 = self.by["EXB C2 RES - Rivers.docx"]["check"]
        self.assertEqual((c2["state"], c2["present"]), ("incomplete", ["scope", "findings"]))

    def test_ready_needs_a_reason_when_the_structure_is_incomplete(self):
        f = self.fid("EXB C2 RES - Rivers.docx")
        with self.assertRaises(ValueError):
            research.decide(self.con, f, "ready", "")
        research.decide(self.con, f, "not_ready", "")                      # not ready needs no reason
        research.decide(self.con, f, "ready", "the short form was agreed for this chapter")
        d = research.decision(self.con, self.row("EXB C2 RES - Rivers.docx"))
        self.assertEqual((d["row"]["decision"], d["row"]["structure"], d["current"]), ("ready", "incomplete", True))

    def test_the_decision_is_for_that_exact_file(self):
        name = "EXB C1 RES - Meteorites.md"
        research.decide(self.con, self.fid(name), "ready", "")
        self.assertTrue(research.decision(self.con, self.row(name))["current"])
        (self.book / name).write_text(FULL.replace("One later study", "Two later studies"), encoding="utf-8")
        self.scan()
        d = research.decision(self.con, self.row(name))
        self.assertFalse(d["current"])                                     # the file changed: it no longer counts
        research.withdraw(self.con, self.fid(name), "")
        self.assertIsNone(research.decision(self.con, self.row(name)))
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM events WHERE action LIKE '%research decision'").fetchone()[0], 2)

    def test_an_unread_dossier_cannot_be_decided(self):
        name = "EXB C1 RES - Meteorites.md"
        self.con.execute("UPDATE files SET sha256=NULL WHERE name=?", (name,))   # as for an online-only file
        with self.assertRaises(ValueError):
            research.decide(self.con, self.fid(name), "not_ready", "")
        with self.assertRaises(ValueError):
            research.decide(self.con, self.fid(name), "verified", "")

    def test_revisions_are_shown_apart_and_the_older_one_is_marked(self):
        (self.book / "EXB C1 RES2 - Meteorites.md").write_text(FULL, encoding="utf-8")
        self.scan()
        by = {x["file"]["name"]: x for x in research.dossiers(self.con, "EXB")}
        self.assertTrue(by["EXB C1 RES - Meteorites.md"]["newer_revision"])
        self.assertFalse(by["EXB C1 RES2 - Meteorites.md"]["newer_revision"])
        self.assertFalse(by["EXB C2 RES - Rivers.docx"]["newer_revision"])

    def test_the_decision_keeps_the_check_and_its_version(self):
        research.decide(self.con, self.fid("EXB C2 RES - Rivers.docx"), "not_ready", "")
        d = self.con.execute("SELECT structure, check_version FROM research_decisions").fetchone()
        self.assertEqual(tuple(d), ("incomplete", research.CHECK_VERSION))

    def test_a_stale_decision_is_not_shown_as_current(self):
        web._con, web._cfg = self.con, self.cfg
        self.addCleanup(setattr, web, "_con", None)
        name = "EXB C1 RES - Meteorites.md"
        research.decide(self.con, self.fid(name), "ready", "")
        (self.book / name).write_text(FULL + "\nMore.", encoding="utf-8")
        self.scan()
        html = web.book_page("EXB")
        self.assertIn("Decision for an older version", html)
        self.assertNotIn("<b class='ok'>ready for drafting</b>", html)
        payload = api.route(self.con, "/api/research/EXB", {})[1]
        d = next(x for x in payload["dossiers"] if x["name"] == name)["decision"]
        self.assertEqual((d["for_this_version"], d["structure_then"]), (False, "complete"))

    def test_an_unread_dossier_says_why(self):
        self.con.execute("UPDATE files SET sha256=NULL WHERE name='EXB C1 RES - Meteorites.md'")
        self.con.execute("DELETE FROM file_text WHERE name='EXB C1 RES - Meteorites.md'")
        x = next(x for x in research.dossiers(self.con, "EXB") if x["file"]["name"] == "EXB C1 RES - Meteorites.md")
        self.assertEqual((x["check"]["state"], x["check"]["why"]), ("not_read", research.NOT_READ["no_file"]))

    def test_api_gives_results_never_text(self):
        status, payload = api.route(self.con, "/api/research/EXB", {})
        self.assertEqual(status, 200)
        s = json.dumps(payload)
        self.assertNotIn("SECRET-BODY-PHRASE", s)
        self.assertEqual({d["name"]: d["structure"] for d in payload["dossiers"]},
                         {"EXB C1 RES - Meteorites.md": "complete", "EXB C2 RES - Rivers.docx": "incomplete"})
        self.assertNotIn("verified", s.replace("not a verification", ""))
        self.assertEqual(api.route(self.con, "/api/research/NOPE", {})[0], 404)

    def test_book_page_shows_both_and_changes_nothing(self):
        web._con, web._cfg = self.con, self.cfg
        self.addCleanup(setattr, web, "_con", None)
        research.decide(self.con, self.fid("EXB C1 RES - Meteorites.md"), "ready", "")
        before = self.con.total_changes
        html = web.book_page("EXB")
        self.assertEqual(self.con.total_changes, before)
        self.assertIn("Research dossiers", html)
        self.assertIn("all sections present", html)
        self.assertIn("Missing", html)
        self.assertIn("ready for drafting", html)


if __name__ == "__main__":
    unittest.main()
