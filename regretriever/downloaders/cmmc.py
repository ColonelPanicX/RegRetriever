"""CMMC: the DoD CIO's CMMC program documents and the CMMC rule (32 CFR Part 170).

Source (surveyed 12.10.2026): the CMMC pages on dowcio.war.gov, mirrored path for path
on dodcio.defense.gov. The resources page links the program guides; the CMMC home page
links the FAQ and the current policy memos. Both hosts refuse many server and cloud
networks over plain HTTP but serve a browser, so the browser fallback matters here.

Also captured: the CMMC Assessment Process (CAP) from The Cyber AB, the program's
accreditation body, read from its downloads page; and the CMMC rule itself (32 CFR Part
170, govinfo.gov's most recent annual edition; Part 170 last amended 12.16.2024).

The catalog lists the pages to read and the documents last seen, with each file's twin
on the other host as a mirror.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Optional
from urllib.parse import unquote, urlparse

from .base import DownloadResult
from .pages import is_document_url, run_page_capture

if TYPE_CHECKING:
    from regretriever.state import StateFile

CATALOG_KEY = "cmmc"
TWIN_HOSTS = ("dowcio.war.gov", "dodcio.defense.gov")
CYBER_AB = "cyberab.org"


def keep(url: str, _text: str) -> bool:
    """CMMC program files: the DoD CIO CMMC folder and CMMC memos, and Cyber AB's CAP."""
    parts = urlparse(url)
    host, path = parts.netloc.lower(), unquote(parts.path).lower()
    if not is_document_url(url):
        return False
    if host.endswith(CYBER_AB):
        return "cmmc assessment process" in path
    if host not in TWIN_HOSTS:
        return False
    if "/documents/cmmc/" in path:
        return True
    return "/documents/library/" in path and "cmmc" in Path(path).name


def twin(url: str) -> tuple[str, ...]:
    """The same file on the other DoD CIO host."""
    host = urlparse(url).netloc.lower()
    for a, b in (TWIN_HOSTS, TWIN_HOSTS[::-1]):
        if host == a:
            return (url.replace(f"//{urlparse(url).netloc}", f"//{b}", 1),)
    return ()


def run(
    output_dir: Path,
    dry_run: bool = False,
    force: bool = False,
    state: Optional["StateFile"] = None,
) -> DownloadResult:
    return run_page_capture(
        CATALOG_KEY,
        output_dir,
        "cmmc",
        keep,
        mirrors_for=twin,
        dry_run=dry_run,
        force=force,
        state=state,
    )
