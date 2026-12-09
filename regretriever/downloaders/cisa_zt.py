"""CISA Zero Trust Maturity Model downloader.

Downloads the CISA Zero Trust Maturity Model (ZTMM) from cisa.gov.
The site uses a WAF that blocks plain HTTP requests — documents are
served via browser attachment download and require Playwright.

Requires the ``playwright`` extra: pip install playwright && playwright install chromium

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
        "cisa-zt", output_dir, "cisa-zt", dry_run=dry_run, force=force, state=state
    )
