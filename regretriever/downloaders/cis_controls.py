"""CIS Critical Security Controls v8: the Controls Assessment Specification.

Source (surveyed 01.01.2027): the Center for Internet Security's documentation site, one
page per Control with its Safeguards and how to measure them, saved as PDFs. Published under
CC BY-NC-ND 4.0. CIS archived the GitHub repository that held it before. The formatted
Controls v8.1 document is behind a sign-up form, so it is not fetched.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Optional
from urllib.parse import urlparse

from .base import DownloadResult
from .pages import run_page_capture

if TYPE_CHECKING:
    from regretriever.state import StateFile

CATALOG_KEY = "cis-controls"
SITE = "cas8.docs.cisecurity.org"


def keep(url: str, _text: str) -> bool:
    parts = urlparse(url)
    return (
        parts.netloc == SITE
        and "/latest/source/" in parts.path
        and "contributing" not in parts.path.lower()
    )


def run(
    output_dir: Path,
    dry_run: bool = False,
    force: bool = False,
    state: Optional["StateFile"] = None,
) -> DownloadResult:
    return run_page_capture(
        CATALOG_KEY,
        output_dir,
        CATALOG_KEY,
        keep,
        dry_run=dry_run,
        force=force,
        state=state,
    )
