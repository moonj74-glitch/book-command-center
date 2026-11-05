"""Book records, backup, restore and error handling on a clean checkout, using only synthetic data (the example catalog).
These run everywhere; the older tests that need the author's private files are skipped with a reason (see tests/_private.py)."""
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bookcc import db, logic, seed


class Roundtrip(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cfg = {"_data": str(Path(self.tmp.name) / "data")}
        self.con = db.connect(self.cfg)
        self.addCleanup(self.con.close)
        with patch.dict(os.environ, {"BCC_SEED": str(seed.EXAMPLE)}):
            self.imported = seed.seed(self.con)

    def books(self):
        return [(r["code"], r["title"], r["stage"]) for r in self.con.execute("SELECT code,title,stage FROM books ORDER BY code")]

    def test_the_example_catalog_imports_with_unconfirmed_stages(self):
        self.assertEqual(self.imported, 2)
        self.assertEqual([b[0] for b in self.books()], ["EXB", "EXC"])
        self.assertEqual(self.con.execute("SELECT DISTINCT stage_source FROM books").fetchone()[0], "imported, unconfirmed")

    def test_importing_again_changes_nothing(self):
        with patch.dict(os.environ, {"BCC_SEED": str(seed.EXAMPLE)}):
            self.assertEqual(seed.seed(self.con), 0)
        self.assertEqual(len(self.books()), 2)

    def test_backup_then_restore_brings_back_a_changed_record(self):
        before = self.books()
        path = logic.backup(self.con, self.cfg, "test")
        self.assertTrue(Path(path).is_file())
        self.con.execute("UPDATE books SET title='Changed after the backup' WHERE code='EXB'")
        self.con.execute("DELETE FROM books WHERE code='EXC'")
        self.con.commit()
        self.assertNotEqual(self.books(), before)
        self.con.close()
        kept = logic.restore(self.cfg, path)
        self.assertTrue(Path(kept).is_file(), "the database you had before the restore is kept")
        con2 = db.connect(self.cfg)
        self.addCleanup(con2.close)
        self.assertEqual([(r["code"], r["title"], r["stage"]) for r in con2.execute("SELECT code,title,stage FROM books ORDER BY code")], before)

    def test_restore_rejects_the_live_database_missing_files_and_garbage(self):
        with self.assertRaises(ValueError):
            logic.restore(self.cfg, str(Path(self.tmp.name) / "no such backup.db"))
        with self.assertRaises(ValueError):
            logic.restore(self.cfg, str(Path(self.cfg["_data"]) / "bookcc.db"))
        junk = Path(self.tmp.name) / "junk.db"
        junk.write_bytes(b"this is not a database")
        before = self.books()
        with self.assertRaises(Exception):
            logic.restore(self.cfg, str(junk))
        self.assertEqual(self.books(), before, "a refused restore leaves the live records alone")

    def test_a_backup_of_a_database_without_the_books_table_is_refused(self):
        other = Path(self.tmp.name) / "other.db"
        c = sqlite3.connect(other)
        c.execute("CREATE TABLE unrelated(x)")
        c.commit()
        c.close()
        before = self.books()
        with self.assertRaises(Exception):
            logic.restore(self.cfg, str(other))
        self.assertEqual(self.books(), before)


if __name__ == "__main__":
    unittest.main()
