"""NIST Privacy Framework, current version (1.1, CSWP 40).

Source (surveyed 12.10.2026): https://www.nist.gov/privacy-framework, which links both
1.1 and the superseded 1.0; only the current version is collected. Version 1.1 is
also in the CSRC final-publications list, so a NIST finals run collects it too; this
entry lets the Privacy Framework be chosen on its own.

URLs come from the source catalog (``regretriever/data/catalog.json``).
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    from regretriever.state import StateFile

from .base import DownloadResult, run_catalog_documents


def run(
    output_dir: Path,
    dry_run: bool = False,
    force: bool = False,
    state: Optional["StateFile"] = None,
) -> DownloadResult:
    return run_catalog_documents(
        "nist-privacy", output_dir, "nist-privacy", dry_run=dry_run, force=force, state=state
    )
