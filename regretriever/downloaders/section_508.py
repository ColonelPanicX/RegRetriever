"""Section 508: accessible information and communication technology (ICT).

The standards (36 CFR Part 1194, which builds in WCAG 2.0 Level A and AA) from the eCFR;
the law and OMB M-24-08; GSA's guides on Section508.gov for buying, creating and testing;
the Access Board's ICT Testing Baselines; and the blank VPAT form vendors report with.
Left out: templates for Office versions before Microsoft 365, blogs and event pages.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Optional

from .base import DownloadResult
from .ecfr import run_ecfr

if TYPE_CHECKING:
    from regretriever.state import StateFile

CATALOG_KEY = "section-508"


def run(
    output_dir: Path,
    dry_run: bool = False,
    force: bool = False,
    state: Optional["StateFile"] = None,
) -> DownloadResult:
    return run_ecfr(CATALOG_KEY, output_dir, CATALOG_KEY, dry_run=dry_run, force=force, state=state)
