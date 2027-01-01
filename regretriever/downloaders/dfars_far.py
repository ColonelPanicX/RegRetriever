"""DFARS / FAR cybersecurity clauses.

The cybersecurity, CUI, cloud and supply-chain sections of the FAR and DFARS (48 CFR),
from the eCFR (see ecfr.py). The list of sections is in the source catalog.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Optional

from .base import DownloadResult
from .ecfr import run_ecfr

if TYPE_CHECKING:
    from regretriever.state import StateFile

CATALOG_KEY = "dfars-far"


def run(
    output_dir: Path,
    dry_run: bool = False,
    force: bool = False,
    state: Optional["StateFile"] = None,
) -> DownloadResult:
    return run_ecfr(CATALOG_KEY, output_dir, CATALOG_KEY, dry_run=dry_run, force=force, state=state)
