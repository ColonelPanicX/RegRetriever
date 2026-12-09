"""NIST Privacy Framework v1.0 downloader.

The NIST Privacy Framework: A Tool for Improving Privacy through Enterprise
Risk Management (Version 1.0) is published at nist.gov/privacy-framework.

It is a companion to the NIST Cybersecurity Framework and is not part of the
SP 800-series — it is a CSWP publication hosted outside the CSRC catalog, so
it is not captured by the NIST finals/drafts dynamic crawl.

Source: https://www.nist.gov/privacy-framework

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
