"""CISA Zero Trust Maturity Model (ZTMM).

Source (surveyed 12.10.2026): https://www.cisa.gov/zero-trust-maturity-model, which links
the current downloadable version (v2.0, April 2023).
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Optional
from urllib.parse import urlparse

from .base import DownloadResult
from .pages import is_document_url, run_page_capture

if TYPE_CHECKING:
    from regretriever.state import StateFile

CATALOG_KEY = "cisa-zt"


def keep(url: str, _text: str) -> bool:
    """The downloadable Zero Trust Maturity Model."""
    parts = urlparse(url)
    if not parts.netloc.lower().endswith("cisa.gov") or not is_document_url(url):
        return False
    return "zero_trust_maturity_model" in Path(parts.path).name.lower()


def run(
    output_dir: Path,
    dry_run: bool = False,
    force: bool = False,
    state: Optional["StateFile"] = None,
) -> DownloadResult:
    return run_page_capture(
        CATALOG_KEY, output_dir, "cisa-zt", keep, dry_run=dry_run, force=force, state=state
    )
