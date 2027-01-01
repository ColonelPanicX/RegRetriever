"""FTC Safeguards Rule (16 CFR Part 314).

The current rule from the eCFR and the FTC's plain-language guides to it. ftc.gov answers
plain HTTP with 404 but serves a browser, which is what saves its pages as PDF.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Optional

from .base import DownloadResult
from .ecfr import run_ecfr

if TYPE_CHECKING:
    from regretriever.state import StateFile

CATALOG_KEY = "ftc-safeguards"


def run(
    output_dir: Path,
    dry_run: bool = False,
    force: bool = False,
    state: Optional["StateFile"] = None,
) -> DownloadResult:
    return run_ecfr(CATALOG_KEY, output_dir, CATALOG_KEY, dry_run=dry_run, force=force, state=state)
