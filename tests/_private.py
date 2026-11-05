"""Some older tests were written against files that are deliberately NOT in the repository because they hold the author's real
catalog: seed/books.json (the starting catalog), tests/pilot-listings (real file listings of four pilot books) and
tests/old-schemas (a 0.3.1 database dump). On a clean checkout those tests are SKIPPED with this reason, never silently passed.
The tests that do not need them (restore security, checker coverage, clean start) run everywhere."""
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
APP = HERE.parent
SEED_FILE = APP / "seed" / "books.json"
HAVE_SEED = SEED_FILE.is_file()
HAVE_PILOT = (HERE / "pilot-listings").is_dir()
HAVE_OLD_SCHEMA = (HERE / "old-schemas" / "0.3.1.sql").is_file()
REASON = "needs the private catalog files (seed/books.json, tests/pilot-listings), which are not in the repository"
needs_private = unittest.skipUnless(HAVE_SEED and HAVE_PILOT, REASON)
needs_old_schema = unittest.skipUnless(HAVE_OLD_SCHEMA, "needs tests/old-schemas/0.3.1.sql, which is not in the repository")
