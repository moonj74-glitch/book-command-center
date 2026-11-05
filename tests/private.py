"""Some older tests need private material that is deliberately not in this repository
(the real Book Catalog seed, real pilot folder listings and old database schemas).
Without it those tests are reported as SKIPPED with the reason, never as passed."""
from __future__ import annotations

import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
APP = HERE.parent
PRIVATE = {
    "seed": APP / "seed" / "books.json",
    "listings": HERE / "pilot-listings",
    "schemas": HERE / "old-schemas",
}


def missing(*names: str) -> list[str]:
    return [str(PRIVATE[n].relative_to(APP)) for n in names if not PRIVATE[n].exists()]


def require(*names: str) -> None:
    """Skip the whole test module when private material it needs is absent."""
    gone = missing(*names)
    if gone:
        raise unittest.SkipTest("private test material not in this repository: " + ", ".join(gone))
