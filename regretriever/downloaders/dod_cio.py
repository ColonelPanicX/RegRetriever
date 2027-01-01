"""The DoD CIO library, https://dowcio.war.gov/Library/: shared by the DoD frameworks.

One page links about 130 documents on every DoD IT subject (surveyed 01.01.2027). Each
framework picks its own by file name. The CIO's own files are mirrored path for path on
dodcio.defense.gov; DoD issuances (DoDI, DoDD) are linked at the Directives Division,
esd.whs.mil.

Both hosts refuse plain HTTP and many server networks. An ordinary Windows PC gets the
files through its installed Edge (confirmed for esd.whs.mil, 01.01.2027).
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Callable, Optional
from urllib.parse import unquote, urlparse

from .base import DownloadResult
from .cmmc import TWIN_HOSTS, twin
from .pages import ListingReader, is_document_url, run_page_capture

if TYPE_CHECKING:
    from regretriever.state import StateFile

ISSUANCES_HOST = "www.esd.whs.mil"


def library_name(url: str) -> Optional[str]:
    """Lowercase file name of a document in the DoD CIO's own library, else None."""
    parts = urlparse(url)
    if parts.netloc.lower() not in TWIN_HOSTS or not is_document_url(url):
        return None
    path = unquote(parts.path).lower()
    return Path(path).name if "/documents/" in path else None


def issuance_name(url: str) -> Optional[str]:
    """Lowercase file name of a DoD issuance (``851001p.pdf`` is DoDI 8510.01), else None."""
    parts = urlparse(url)
    if parts.netloc.lower() != ISSUANCES_HOST or not is_document_url(url):
        return None
    return Path(unquote(parts.path)).name.lower()


def capture(
    key: str,
    keep: Callable[[str, str], bool],
    output_dir: Path,
    *,
    read_listing: Optional[ListingReader] = None,
    dry_run: bool = False,
    force: bool = False,
    state: Optional["StateFile"] = None,
) -> DownloadResult:
    """Run a framework whose documents are linked from the DoD CIO library."""
    return run_page_capture(
        key,
        output_dir,
        key,  # each of these frameworks saves in a folder named for its key
        keep,
        mirrors_for=twin,
        read_listing=read_listing,
        dry_run=dry_run,
        force=force,
        state=state,
    )
