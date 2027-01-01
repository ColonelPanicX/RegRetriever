"""NIST Risk Management Framework (RMF): the publications it is built on and its guides.

The guides come from NIST's own RMF page, so a new one is picked up by itself. The core
publications (SP 800-37, 800-53, FIPS 199...) are also in the NIST Final Publications;
they are repeated here so this folder is a complete set. A test keeps both lists in step.

Left out: NIST's SP 800-53 catalog and 800-53A spreadsheets, still at release 5.1 on
01.01.2027 while 5.2.0 is current. The 800-53B baselines did not change in 5.2.0, so that
spreadsheet is included.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Optional
from urllib.parse import unquote, urlparse

from .base import DownloadResult
from .pages import run_page_capture

if TYPE_CHECKING:
    from regretriever.state import StateFile

CATALOG_KEY = "nist-rmf"


def keep(url: str, _text: str) -> bool:
    """The guides on the RMF page: not its logos, nor the ZIP that repeats the PDFs."""
    path = unquote(urlparse(url).path).lower()
    return "/projects/risk-management/documents/" in path and path.endswith((".pdf", ".xlsx"))


def run(
    output_dir: Path,
    dry_run: bool = False,
    force: bool = False,
    state: Optional["StateFile"] = None,
) -> DownloadResult:
    return run_page_capture(
        CATALOG_KEY, output_dir, CATALOG_KEY, keep, dry_run=dry_run, force=force, state=state
    )
