"""CISA Binding Operational Directives (BODs).

Source (surveyed 12.10.2026): CISA's list of active directives,
https://www.cisa.gov/news-events/directives/all (paged; the catalog names each page).
Revoked or expired directives move to CISA's archive list and are not collected:
RegRetriever keeps the directives in force, not their history.

Each directive is published as a web page, saved as .html. Implementation guidance,
supplemental direction and updated versions (V1, V2) are separate pages and are kept.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING, Optional
from urllib.parse import urlparse

from .base import DownloadResult
from .pages import run_page_capture

if TYPE_CHECKING:
    from regretriever.state import StateFile

CATALOG_KEY = "cisa-bod"
DIRECTIVE_PREFIX = "/news-events/directives/"
_THIS_TYPE = re.compile(r"^(bod-\d{2}-\d{2}|binding-operational-directive-\d{2}-\d{2})")


def keep(url: str, _text: str) -> bool:
    """A Binding Operational Directive page in CISA's active directives list."""
    parts = urlparse(url)
    if not parts.netloc.lower().endswith("cisa.gov"):
        return False
    path = parts.path.rstrip("/").lower()
    if not path.startswith(DIRECTIVE_PREFIX):
        return False
    slug = path[len(DIRECTIVE_PREFIX) :]
    return "/" not in slug and bool(_THIS_TYPE.search(slug))


def run(
    output_dir: Path,
    dry_run: bool = False,
    force: bool = False,
    state: Optional["StateFile"] = None,
) -> DownloadResult:
    return run_page_capture(
        CATALOG_KEY, output_dir, "cisa-bod", keep, dry_run=dry_run, force=force, state=state
    )
