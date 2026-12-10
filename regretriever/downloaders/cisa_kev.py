"""CISA Known Exploited Vulnerabilities (KEV) catalog: the JSON and CSV feeds and the
JSON schema.

Source (surveyed 12.10.2026): https://www.cisa.gov/known-exploited-vulnerabilities-catalog,
which links the feeds. CISA updates them as vulnerabilities are added, often daily.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Optional
from urllib.parse import urlparse

from .base import DownloadResult
from .pages import is_document_url, run_page_capture

if TYPE_CHECKING:
    from regretriever.state import StateFile

CATALOG_KEY = "cisa-kev"


def keep(url: str, _text: str) -> bool:
    """A KEV feed or its schema."""
    parts = urlparse(url)
    if not parts.netloc.lower().endswith("cisa.gov") or not is_document_url(url):
        return False
    return "known_exploited_vulnerabilities" in Path(parts.path).name.lower()


def run(
    output_dir: Path,
    dry_run: bool = False,
    force: bool = False,
    state: Optional["StateFile"] = None,
) -> DownloadResult:
    return run_page_capture(
        CATALOG_KEY, output_dir, "cisa-kev", keep, dry_run=dry_run, force=force, state=state
    )
