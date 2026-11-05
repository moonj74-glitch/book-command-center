"""Book Command Center tests (run: py -3 -m unittest discover -s tests -t .).

Most tests use synthetic data. Some need the private fixtures, which are personal and are not in the
source repository: the Book Catalog (seed/books.json) and the real file listings of the four pilot books
(tests/pilot-listings). Without them those tests are skipped, and say why, instead of failing to load."""
import unittest
from pathlib import Path

_HERE = Path(__file__).resolve().parent
PRIVATE_FIXTURES = (_HERE.parent / "seed" / "books.json").is_file() and (_HERE / "pilot-listings").is_dir()
PRIVATE_REASON = ("needs the private fixtures (seed/books.json and tests/pilot-listings), which are not in the "
                  "source repository; run these tests on the machine that has them")


def require_private():
    """Use as setUpModule (or setUpClass) in tests built on the private fixtures."""
    if not PRIVATE_FIXTURES:
        raise unittest.SkipTest(PRIVATE_REASON)
