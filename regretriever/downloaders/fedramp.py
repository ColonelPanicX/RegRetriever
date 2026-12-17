"""FedRAMP: the 2026 Consolidated Rules (20x and Rev5) and the legacy Rev5 templates.

Source (surveyed 12.10.2026): fedramp.gov.

- Current rules: FedRAMP publishes the Consolidated Rules for 2026 (CR26) as a website,
  with the official machine-readable rules as JSON at fixed "latest" addresses (complete
  rules, definitions, and one file per 20x and Rev5 class), listed on the source-data
  page. The full narrative text of the site comes as one Markdown file, which the
  catalog lists under a readable name.
- Legacy Rev5 templates: fedramp.gov/legacy/, files labeled LEGACY. Kept on purpose:
  agencies and providers will reference them for at least another year (Nick,
  12.10.2026). The page also offers all of them as one ZIP, which is skipped.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Optional
from urllib.parse import urlparse

from .base import DownloadResult
from .pages import is_document_url, run_page_capture

if TYPE_CHECKING:
    from regretriever.state import StateFile

CATALOG_KEY = "fedramp"


def keep(url: str, _text: str) -> bool:
    """Legacy templates (not the bundle ZIP) and the full-size latest rules JSON."""
    parts = urlparse(url)
    path = parts.path.lower()
    if not parts.netloc.lower().endswith("fedramp.gov") or not is_document_url(url):
        return False
    if path.startswith("/legacy/assets/"):
        return not path.endswith(".zip")
    if path.startswith("/2026/sources/latest/"):
        return path.endswith(".json") and not path.endswith("-min.json")
    return False


def run(
    output_dir: Path,
    dry_run: bool = False,
    force: bool = False,
    state: Optional["StateFile"] = None,
) -> DownloadResult:
    return run_page_capture(
        CATALOG_KEY, output_dir, "fedramp", keep, dry_run=dry_run, force=force, state=state
    )
