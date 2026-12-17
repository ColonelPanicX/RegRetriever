"""DISA: the quarterly SRG/STIG Library Compilation and its READ ME.

Source (surveyed 12.10.2026): DoD Cyber Exchange, https://www.cyber.mil/stigs/compilations/.
The compilation is one ZIP holding every published SRG and STIG, updated quarterly and
named for its month (U_SRG-STIG_Library_October_2026.zip, uploaded 10.26.2026).

Finding the current file, in order:

1. Probe: try the expected name for each recent month in the download folder the
   catalog names (probe_base), newest first. Plain HTTP, no browser needed.
2. The page: Cyber Exchange is a script-driven site whose document table loads from a
   background data call, so plain HTTP sees an empty page. A browser renders it, and
   the library's address is read from that data call.

The READ ME and any other fixed documents come from the catalog list.
"""

from __future__ import annotations

import calendar
import re
import time
from pathlib import Path
from typing import TYPE_CHECKING, Optional

import requests

from regretriever import progress
from regretriever.catalog import CatalogError, DocumentEntry, load_catalog

from .base import (
    USER_AGENT,
    DownloadResult,
    FetchError,
    _outcome,
    download_document,
    dry_run_status,
    fetch,
    open_browser,
    playwright_available,
)

if TYPE_CHECKING:
    from regretriever.state import StateFile

CATALOG_KEY = "disa"
SUBDIR = "disa-stigs"
PROBE_MONTHS_BACK = 15  # a quarterly release is never more than a few months old
LIBRARY_NAME = "U_SRG-STIG_Library_{month}_{year}.zip"
_LIBRARY_URL = re.compile(r"https://[^\s\"'<>\\]+/U_SRG-STIG_Library_[A-Za-z]+_\d{4}\.zip")
PAGE_WAIT_MS = 20_000


def _probe_url(library_base: str, session: Optional[requests.Session] = None) -> Optional[str]:
    """The newest library ZIP found by trying each recent month's name, or None."""
    now = time.gmtime()
    year, month = now.tm_year, now.tm_mon
    for _ in range(PROBE_MONTHS_BACK):
        candidate = library_base + LIBRARY_NAME.format(month=calendar.month_name[month], year=year)
        try:
            fetch(session, candidate, method="HEAD").close()
            return candidate
        except FetchError:
            pass
        month, year = (month - 1, year) if month > 1 else (12, year - 1)
    return None


def _page_url(source_page: str) -> Optional[str]:
    """The library ZIP's address as the Cyber Exchange page loads it, or None."""
    if not playwright_available():
        return None
    found: list[str] = []

    def on_response(resp: object) -> None:
        try:
            if "json" in resp.headers.get("content-type", ""):  # type: ignore[attr-defined]
                found.extend(_LIBRARY_URL.findall(resp.text()))  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001 - a response we cannot read is not the one
            pass

    try:
        with open_browser() as browser:
            page = browser.new_page(user_agent=USER_AGENT)
            try:
                page.on("response", on_response)
                page.goto(source_page, timeout=60_000, wait_until="domcontentloaded")
                deadline = time.monotonic() + PAGE_WAIT_MS / 1000
                while not found and time.monotonic() < deadline:
                    page.wait_for_timeout(500)
            finally:
                page.close()
    except Exception:  # noqa: BLE001 - no browser, or the page failed: report not found
        return None
    return _newest(found)


def _newest(urls: list[str]) -> Optional[str]:
    """The URL whose month and year are latest."""
    months = {name: i for i, name in enumerate(calendar.month_name) if name}

    def when(url: str) -> tuple[int, int]:
        m = re.search(r"_([A-Za-z]+)_(\d{4})\.zip$", url)
        return (int(m.group(2)), months.get(m.group(1).capitalize(), 0)) if m else (0, 0)

    return max(urls, key=when) if urls else None


def run(
    output_dir: Path,
    dry_run: bool = False,
    force: bool = False,
    state: Optional["StateFile"] = None,
) -> DownloadResult:
    result = DownloadResult(framework=CATALOG_KEY)
    try:
        source = load_catalog().framework(CATALOG_KEY)
    except CatalogError as exc:
        result.errors.append(("", str(exc)))
        return result

    session = requests.Session()
    progress.status("Finding the current STIG library")
    url = _probe_url(source.probe_base or "", session) or _page_url(source.source_page)
    documents = list(source.documents)
    if url:
        name = url.rsplit("/", 1)[-1]
        documents.insert(
            0,
            DocumentEntry(
                id=f"{CATALOG_KEY}/srg-stig-library",
                title=f"DISA SRG/STIG Library Compilation ({name[19:-4].replace('_', ' ')})",
                filename=name,
                url=url,
            ),
        )
    else:
        result.errors.append(
            (
                "SRG-STIG Library",
                f"current library not found: no {LIBRARY_NAME} in the last "
                f"{PROBE_MONTHS_BACK} months at {source.probe_base}, and the page "
                f"{source.source_page} did not name one",
            )
        )

    dest_dir = output_dir / SUBDIR
    documents = [d for d in documents if progress.wanted(d.filename)]
    progress.set_total(len(documents))
    for doc in documents:
        progress.check_cancel()
        dest = dest_dir / doc.filename
        if dry_run:
            status = dry_run_status(dest, doc.url, force, state)
            (result.skipped if status == "skipped" else result.downloaded).append(doc.filename)
            continue
        progress.status(f"Downloading {doc.filename}")
        ok, msg, used = download_document(
            session, doc, dest, force=force, referer=source.source_page, state=state
        )
        progress.file_done(doc.filename, _outcome(ok, msg))
        if ok:
            (result.skipped if msg == "skipped" else result.downloaded).append(doc.filename)
        else:
            result.errors.append((doc.filename, msg, used))
    return result
