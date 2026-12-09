"""CISA Known Exploited Vulnerabilities (KEV) downloader.

Downloads the CISA KEV catalog directly from cisa.gov. Both the JSON
feed and the CSV export are fetched. These files are small and updated
continuously — a natural candidate for quick-scan mode.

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
        "cisa-kev", output_dir, "cisa-kev", dry_run=dry_run, force=force, state=state
    )
