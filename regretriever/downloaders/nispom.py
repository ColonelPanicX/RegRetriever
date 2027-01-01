"""NISPOM, the National Industrial Security Program Operating Manual.

32 CFR Part 117 is the NISPOM itself, the rule cleared contractors follow. 32 CFR Part
2004 is its companion for the agencies that run the program. Both from the eCFR.
DCSA's own guidance pages need a login or refuse automated reading, so they are left out.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Optional

from .base import DownloadResult
from .ecfr import run_ecfr

if TYPE_CHECKING:
    from regretriever.state import StateFile

CATALOG_KEY = "nispom"


def run(
    output_dir: Path,
    dry_run: bool = False,
    force: bool = False,
    state: Optional["StateFile"] = None,
) -> DownloadResult:
    return run_ecfr(CATALOG_KEY, output_dir, CATALOG_KEY, dry_run=dry_run, force=force, state=state)
