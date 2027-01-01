"""HIPAA Security, Breach Notification and Privacy Rules.

The current text of 45 CFR Part 160 and Part 164 from the eCFR, with HHS's own summaries.
NIST's guide to the Security Rule (SP 800-66) is in the NIST Final Publications.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Optional

from .base import DownloadResult
from .ecfr import run_ecfr

if TYPE_CHECKING:
    from regretriever.state import StateFile

CATALOG_KEY = "hipaa"


def run(
    output_dir: Path,
    dry_run: bool = False,
    force: bool = False,
    state: Optional["StateFile"] = None,
) -> DownloadResult:
    return run_ecfr(CATALOG_KEY, output_dir, CATALOG_KEY, dry_run=dry_run, force=force, state=state)
