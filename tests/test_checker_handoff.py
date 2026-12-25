"""Checker handoff regression tests. All catalogs and documents are fictional."""
from contextlib import closing
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock
import zipfile

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))
from bookcc import checker_handoff, db, logic

CHECKER = os.environ.get("BCC_TEST_CHECKER")
OLD_ZIP = os.environ.get("BCC_TEST_CHECKER_ZIP")
TEST_ROOT = os.environ.get("BCC_TEST_ROOT")
OPTIONS = {"epub_leave_out":["cover.xhtml"], "approved_headers_footers":["Synthetic Book"]}
HEADING = "Chapter 1: Morning"
BODY = ["A fictional child opened the shutter and watched the sunrise.",
        "The toy boat rested beside the window."]

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def builder(path):
    spec=importlib.util.spec_from_file_location("fixture_"+path.stem,path)
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

class Handoff(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix="bcc-checker-",dir=TEST_ROOT)
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.cfg={"_data":str(self.root/"data"), "publishing_checker_dir":CHECKER}
        self.con=db.connect(self.cfg)
        self.addCleanup(self.con.close)
        self.con.execute("INSERT INTO books(code,title) VALUES('TST','Fictional test book')")
        self.con.execute("INSERT INTO expected_parts(code,unit,ord) VALUES('TST','C1',0)")
        self.vault=Path(self.cfg["_data"])/"vault"/"TST"
        self.vault.mkdir(parents=True)
        self.chapter=self.vault/"chapter.txt"
        self.chapter.write_text(HEADING+"\n\n"+"\n\n".join(BODY)+"\n",encoding="utf8")
        self.accept("C1",self.chapter)
        self.con.commit()

    def accept(self,unit,path):
        self.con.execute("DELETE FROM accepted WHERE code='TST' AND unit=?",(unit,))
        self.con.execute("INSERT INTO accepted(code,unit,sha256,vault_path,first_line,accepted_at) VALUES('TST',?,?,?,?,?)",
                         (unit,sha(path),str(path),HEADING,"2026-12-18"))
        self.con.commit()

    def enter_options(self):
        form={"epub_leave_out_enabled":"1","epub_leave_out":"cover.xhtml",
              "approved_headers_footers_enabled":"1","approved_headers_footers":"Synthetic Book"}
        logic.set_checker_options(self.con,"TST",checker_handoff.form_options(form))

    def evidence(self,result,options):
        row=self.con.execute("SELECT * FROM checks ORDER BY id DESC LIMIT 1").fetchone()
        self.assertIsNotNone(row,result)
        inputs=json.loads(row["inputs"])
        receipt=inputs["checker_handoff"]
        self.assertEqual(receipt["options"],options)
        self.assertIn(receipt["checker_sha256"],checker_handoff.VERIFIED_CHECKERS)
        self.assertEqual(receipt["version"],checker_handoff.VERIFIED_CHECKERS[receipt["checker_sha256"]].split()[0])
        self.assertEqual(receipt["manifest_sha256"],sha(Path(inputs["manifest"])))
        frozen=json.loads(Path(inputs["manifest"]).read_text("utf8"))
        self.assertEqual({k:frozen[k] for k in options},options)
        self.assertNotEqual(Path(inputs["manifest"]).name,"publishing-checker-manifest.json")
        return row,Path(result["report"]).read_text("utf8")

    def test_form_and_migration_preserve_unset_vs_empty(self):
        # A catalog from before the new column must retain its existing row.
        db_path=self.root/"old"/"bookcc.db"
        db_path.parent.mkdir()
        old=sqlite3.connect(db_path)
        old.executescript(db.SCHEMA.replace(", checker_options TEXT",""))
        old.execute("INSERT INTO books(code,title) VALUES('OLD','Existing fictional record')")
        old.commit(); old.close()
        with closing(db.connect({"_data":str(db_path.parent)})) as con:
            self.assertEqual(con.execute("SELECT title FROM books WHERE code='OLD'").fetchone()[0],"Existing fictional record")
            self.assertEqual(checker_handoff.book_options(con,"OLD"),{})
        self.assertEqual(checker_handoff.form_options({"approved_headers_footers_enabled":"1","approved_headers_footers":""}),
                         {"approved_headers_footers":[]})
        self.assertEqual(checker_handoff.form_options({"approved_headers_footers":"ignored unless enabled"}),{})
        logic.set_checker_options(self.con,"TST",{"approved_headers_footers":[]})
        man=logic.build_manifest(self.con,self.cfg,"TST")
        data=json.loads(Path(man["path"]).read_text("utf8"))
        self.assertEqual(data["approved_headers_footers"],[])
        self.assertNotIn("epub_leave_out",data)
        with self.assertRaises(ValueError):
            logic.set_checker_options(self.con,"TST",{"epub_leave_out":["x","x"]})
        self.assertEqual(checker_handoff.book_options(self.con,"TST"),{"approved_headers_footers":[]})

    def test_dashboard_controls_and_receipt_currentness(self):
        from bookcc import web
        self.enter_options()
        man=logic.build_manifest(self.con,self.cfg,"TST")
        path=Path(man["path"])
        frozen, manifest_hash=checker_handoff.freeze_manifest(self.cfg,path,OPTIONS)
        evidence={"options":OPTIONS,"checker_sha256":next(iter(checker_handoff.VERIFIED_CHECKERS)),
                  "manifest_sha256":manifest_hash,"version":"1.8.0"}
        inputs={"manifest":str(frozen),"parts":[{"unit":"C1","sha256":sha(self.chapter)}],
                "coverage":"full","checker_handoff":evidence}
        self.con.execute("INSERT INTO checks(code,kind,at,result,exit_code,inputs,certified,problems) VALUES('TST','Publishing Checker','2026-12-18','PASS',0,?,1,'[]')",
                         (json.dumps(inputs),))
        self.con.commit()
        row=self.con.execute("SELECT * FROM checks WHERE code='TST'").fetchone()
        self.assertEqual(logic.check_state(self.con,row)["state"],"current")
        frozen.write_bytes(frozen.read_bytes()+b"\n")
        self.assertEqual(logic.check_state(self.con,row)["state"],"stale")
        config=dict(db.DEFAULT_CONFIG,**self.cfg)
        config.update(roots={k:str(self.root/k) for k in ["icloud","moonbook","downloads"]},
                      _export=str(self.root/"export"),_handoffs=str(self.root/"handoffs"),
                      _app_dir=str(APP),scan_books=[])
        for folder in config["roots"].values():
            Path(folder).mkdir(exist_ok=True)
        with mock.patch.object(web,"_con",self.con), mock.patch.object(web,"_cfg",config):
            html=web.book_page("TST")
        self.assertIn("Checker options for this book",html)
        self.assertIn("name='epub_leave_out_enabled' value='1' checked",html)
        self.assertIn("name='approved_headers_footers_enabled' value='1' checked",html)
        self.assertIn("cover.xhtml",html)
        self.assertIn("Synthetic Book",html)

    @unittest.skipUnless(CHECKER,"Set BCC_TEST_CHECKER to the verified development source")
    def test_word_header_choices_and_preserved_manifest(self):
        doc=builder(Path(CHECKER)/"tests/docx_builder.py")
        manuscript=self.vault/"manuscript.docx"
        rels=doc.DOC_RELS.replace("</Relationships>",
            '<Relationship Id="rId8" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/header" Target="header1.xml"/></Relationships>')
        header=f'<w:hdr xmlns:w="{doc.W_NS}">{doc.para("Synthetic Book")}</w:hdr>'
        doc.make_docx(manuscript,[HEADING,*BODY],doc_rels=rels,extra_parts={"word/header1.xml":header})
        original=sha(manuscript); self.accept("M",manuscript)
        self.enter_options()
        result=logic.run_check(self.con,self.cfg,"TST")
        self.assertEqual((result["result"],result.get("certified")),("PASS",True),result)
        row,report=self.evidence(result,OPTIONS)
        self.assertIn("header/footer paragraph",report)
        self.assertEqual(logic.check_state(self.con,row)["state"],"current")
        old_manifest=Path(json.loads(row["inputs"])["manifest"]); old_sha=sha(old_manifest)
        logic.set_checker_options(self.con,"TST",{**OPTIONS,"approved_headers_footers":["Wrong header"]})
        self.assertEqual(logic.check_state(self.con,row)["state"],"stale")
        bad=logic.run_check(self.con,self.cfg,"TST")
        self.assertEqual((bad["result"],bad.get("certified")),("DIFFERENCES",False),bad)
        _,report=self.evidence(bad,{**OPTIONS,"approved_headers_footers":["Wrong header"]})
        self.assertIn("Header/footer not approved",report)
        self.assertEqual(sha(old_manifest),old_sha)
        self.assertEqual(sha(manuscript),original)

    @unittest.skipUnless(CHECKER,"Set BCC_TEST_CHECKER to the verified development source")
    def test_epub_exclusion_remains_limited(self):
        epub=builder(Path(CHECKER)/"tests/epub_builder.py")
        manuscript=self.vault/"manuscript.epub"
        epub.make_epub(manuscript,[("cover.xhtml",epub.xhtml("<p>Fictional cover text</p>")),
                                  ("chapter.xhtml",epub.xhtml(epub.paras([HEADING,*BODY],headings=[HEADING])))])
        self.accept("M",manuscript); self.enter_options()
        result=logic.run_check(self.con,self.cfg,"TST")
        self.assertEqual(result.get("coverage"),"limited",result)
        self.assertFalse(result["certified"])
        _,report=self.evidence(result,OPTIONS)
        self.assertIn("cover.xhtml",report)
        self.assertIn("left out",report)

    @unittest.skipUnless(OLD_ZIP and CHECKER,"Set exact old Checker ZIP and verified source")
    def test_same_version_archive_and_extracted_package_blocked(self):
        manuscript=self.vault/"manuscript.txt"
        manuscript.write_bytes(self.chapter.read_bytes()); self.accept("M",manuscript)
        self.enter_options()
        archive=Path(OLD_ZIP)
        self.assertEqual(sha(archive),"1dbe64b21fb9d325c01b4f2d07272cd801cd9ca1abbe08e45e7859b83514babf")
        old=self.root/"untrusted_checker"
        with zipfile.ZipFile(archive) as zf:
            for name in zf.namelist():
                prefix="publishing-checker-v1.8.0/publishing_checker/"
                if name.startswith(prefix) and name.endswith(".py"):
                    relative=Path(name.removeprefix("publishing-checker-v1.8.0/"))
                    self.assertNotIn("..",relative.parts)
                    target=old/relative;target.parent.mkdir(parents=True,exist_ok=True)
                    target.write_bytes(zf.read(name))
        for package in [archive,old]:
            self.cfg["publishing_checker_dir"]=str(package)
            with mock.patch.object(checker_handoff.subprocess,"run") as call:
                r=logic.run_check(self.con,self.cfg,"TST")
                self.assertEqual(r["result"],"NOT RUN",r)
                call.assert_not_called()
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM checks").fetchone()[0],0)
        # Even a mistakenly configured pin for the old package cannot override the real parser refusal.
        inventory={p.relative_to(old).as_posix():sha(p) for p in (old/"publishing_checker").rglob("*.py")}
        self.cfg["publishing_checker_sha256"]=hashlib.sha256(json.dumps(inventory,sort_keys=True).encode()).hexdigest()
        result=logic.run_check(self.con,self.cfg,"TST")
        self.assertEqual(result["result"],"NOT CERTIFIED",result)
        self.assertFalse(result["certified"])
        self.assertIn("unknown setting",result["message"])
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM checks").fetchone()[0],0)

    @unittest.skipUnless(CHECKER,"Set BCC_TEST_CHECKER to the verified development source")
    def test_missing_option_and_tampered_receipt_refuse(self):
        manuscript=self.vault/"manuscript.txt"
        manuscript.write_bytes(self.chapter.read_bytes()); self.accept("M",manuscript)
        self.enter_options()
        man=logic.build_manifest(self.con,self.cfg,"TST")
        path=Path(man["path"]); raw=json.loads(path.read_text("utf8"))
        del raw["approved_headers_footers"]; path.write_text(json.dumps(raw),encoding="utf8")
        with mock.patch.object(logic,"build_manifest",return_value=man):
            with mock.patch.object(checker_handoff.subprocess,"run") as call:
                result=logic.run_check(self.con,self.cfg,"TST")
                self.assertEqual(result["result"],"NOT RUN",result)
                call.assert_not_called()
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM checks").fetchone()[0],0)

if __name__=="__main__":
    unittest.main(verbosity=2)