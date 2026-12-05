"""0.4.14: source records (Plan v2 §5.10). An import only adds; changes and an AI's exclusion suggestions wait for Jason;
excluded and disproven sources stay with the reason, are listed for AIs, and a dossier citing one is flagged. Synthetic only."""
import json
import sys
import unittest
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))

from bookcc import api, sources, web                        # noqa: E402
from tests.test_release_048 import Library                  # noqa: E402

S1 = {"key": "EXB-S001", "title": "Meteorites and the Early Solar System", "authors": ["Lauretta, D."], "year": 2006,
      "doi": "10.1000/meteor.2006", "access": "abstract", "supports": [{"unit": "C4", "claim": "Chondrules formed quickly."}]}
S2 = {"key": "EXB-S002", "title": "A Paper Later Retracted By Its Authors", "year": 2011, "url": "https://www.example.org/retracted/",
      "access": "full_text"}


class Sources(Library):
    def write(self, entries, name="EXB SOURCES.json", book="EXB", **extra):
        (self.book / name).write_text(json.dumps(dict({"format": "bcc-sources", "version": 1, "book": book, "sources": entries},
                                                      **extra)), encoding="utf-8")
        self.scan()
        return self.row(name)

    def imp(self, entries, **kw):
        return sources.import_file(self.con, self.cfg, self.write(entries, **kw))

    def src(self, key):
        return self.con.execute("SELECT * FROM sources WHERE key=?", (key,)).fetchone()

    def test_an_import_adds_and_a_repeat_changes_nothing(self):
        self.assertEqual(self.imp([S1, S2]), {"added": 2, "changed": 0, "proposed": 0, "unchanged": 0})
        self.assertEqual(sources.import_file(self.con, self.cfg, self.row("EXB SOURCES.json")),
                         {"added": 0, "changed": 0, "proposed": 0, "unchanged": 2})
        self.assertEqual(self.src("EXB-S001")["status"], "in_use")

    def test_a_changed_entry_waits_for_jason(self):
        self.imp([S1])
        self.assertEqual(self.imp([dict(S1, year=2007, edition="2nd")])["changed"], 1)
        self.assertEqual(self.src("EXB-S001")["year"], 2006)                          # not overwritten
        self.assertEqual(self.imp([dict(S1, year=2007, edition="2nd")])["changed"], 0)               # the same change isn't queued twice
        [c] = sources.pending(self.con, "EXB")
        sources.decide_change(self.con, c["id"], True)
        self.assertEqual(self.src("EXB-S001")["year"], 2007)
        self.assertEqual(sources.pending(self.con, "EXB"), [])

    def test_an_ai_can_only_suggest_a_status(self):
        r = self.imp([S1, dict(S2, proposed_status="disproven", proposed_reason="Retracted in 2014.")])
        self.assertEqual(r["proposed"], 1)
        self.assertEqual(self.src("EXB-S002")["status"], "in_use")
        [c] = sources.pending(self.con, "EXB")
        sources.decide_change(self.con, c["id"], False, "not convinced")
        self.assertEqual(self.src("EXB-S002")["status"], "in_use")
        self.imp([S1, dict(S2, proposed_status="disproven", proposed_reason="Retracted in 2014.")])
        [c] = sources.pending(self.con, "EXB")
        sources.decide_change(self.con, c["id"], True)
        s = self.src("EXB-S002")
        self.assertEqual(s["status"], "disproven")
        self.assertIn("Retracted in 2014.", s["reason"])

    def test_jasons_status_needs_a_reason_and_can_be_limited_to_parts(self):
        self.imp([S1])
        sid = self.src("EXB-S001")["id"]
        with self.assertRaises(ValueError):
            sources.set_status(self.con, sid, "excluded", " ")
        sources.set_status(self.con, sid, "excluded", "only the abstract was read", "c4, C6")
        self.assertEqual(json.loads(self.src("EXB-S001")["units"]), ["C4", "C6"])

    def test_a_dossier_citing_a_barred_source_is_named(self):
        self.imp([S1, S2])
        sources.set_status(self.con, self.src("EXB-S001")["id"], "excluded", "abstract only", "C4")
        sources.set_status(self.con, self.src("EXB-S002")["id"], "disproven", "retracted")
        text = "Ledger: see https://doi.org/10.1000/METEOR.2006 and example.org/retracted"
        hits = {h["source"]["key"]: h["how"] for h in sources.cited(self.con, "EXB", "C4", text)}
        self.assertEqual(hits, {"EXB-S001": "DOI", "EXB-S002": "web address"})
        self.assertEqual([h["source"]["key"] for h in sources.cited(self.con, "EXB", "C5", text)], ["EXB-S002"])   # excluded for C4 only
        self.assertEqual([h["source"]["key"] for h in sources.cited(self.con, "EXB", "C5",
                          "As shown in a paper later retracted by its authors (2011).")], ["EXB-S002"])
        self.assertEqual(sources.cited(self.con, "EXB", "C5", "A paper, later retracted."), [])    # a title needs all its words

    def test_disproven_in_one_book_is_flagged_in_another(self):
        self.imp([S2])
        sources.set_status(self.con, self.src("EXB-S002")["id"], "disproven", "retracted")
        self.assertEqual([h["source"]["key"] for h in sources.cited(self.con, "OTHER", "C1", "www.example.org/retracted")], ["EXB-S002"])
        self.assertEqual([s["key"] for s in sources.api(self.con, "OTHER")["disproven_in_other_books"]], ["EXB-S002"])

    def test_a_claim_keeps_its_relation_locator_and_dossier(self):
        link = {"unit": "c4", "claim": "Chondrules formed quickly.", "relation": "challenges", "locator": "p. 54", "res": "EXB C4 RESv2.md"}
        self.imp([dict(S1, supports=[link])])
        self.assertEqual(json.loads(self.src("EXB-S001")["supports"]), [dict(link, unit="C4")])
        with self.assertRaisesRegex(ValueError, "relation"):
            self.imp([dict(S1, supports=[dict(link, relation="proves")])])

    def test_a_bad_file_is_refused_whole(self):
        for bad, why in (([S1, S1], "once"), ([{"key": "X"}], "key and a title"), ([dict(S1, access="skimmed")], "access"),
                         ([dict(S1, proposed_status="excluded")], "proposed_reason")):
            with self.assertRaisesRegex(ValueError, why):
                self.imp(bad)
        with self.assertRaisesRegex(ValueError, "not EXB"):
            self.imp([S1], book="TEM")
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM sources").fetchone()[0], 0)

    def test_a_file_changed_since_the_scan_is_refused(self):
        f = self.write([S1])
        (self.book / "EXB SOURCES.json").write_text("{}", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "changed since the last scan"):
            sources.import_file(self.con, self.cfg, f)

    def test_the_api_and_the_book_page(self):
        self.imp([S1])
        sources.set_status(self.con, self.src("EXB-S001")["id"], "excluded", "abstract only")
        status, body = api.route(self.con, "/api/sources/EXB", {})
        self.assertEqual(status, 200)
        self.assertEqual((body["sources"][0]["status"], body["sources"][0]["excluded_for"]), ("excluded", "the whole book"))
        web._con, web._cfg = self.con, self.cfg
        self.addCleanup(setattr, web, "_con", None)
        self.con.commit()
        before = self.con.total_changes
        html = web.book_page("EXB")
        self.assertIn("EXB-S001", html)
        self.assertIn("abstract only", html)
        self.assertEqual(self.con.total_changes, before)


if __name__ == "__main__":
    unittest.main()
