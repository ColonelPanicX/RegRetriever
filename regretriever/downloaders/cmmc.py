"""CMMC resources downloader.

Fetch strategy (in order):
1. Plain HTTP (shared fetch helper, with retries) on the resources page
2. Playwright headless browser — fallback if plain request is access-denied
3. Known URLs from the source catalog — used when the page itself cannot be scraped

Every document is then tried over HTTP, then in a headless browser if the site refuses
plain HTTP. Only documents that fail every attempt are marked manual.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Optional
from urllib.parse import urljoin, urlparse

import requests

from regretriever.catalog import CatalogError, load_catalog

if TYPE_CHECKING:
    from regretriever.catalog import FrameworkSource
    from regretriever.state import StateFile

from .base import (
    USER_AGENT,
    DownloadResult,
    FetchError,
    download_file,
    fetch_text,
    launch_browser,
    require_playwright,
    sanitize_filename,
)

CATALOG_KEY = "cmmc"


def _source() -> "FrameworkSource":
    """This framework's entry in the source catalog (source page + known URLs)."""
    return load_catalog().framework(CATALOG_KEY)


def _source_url() -> str:
    return _source().source_page


def _known_verified() -> str:
    return _source().verified or "unknown"


ALLOWED_EXTENSIONS = {".pdf", ".doc", ".docx"}

# DNN CMS module IDs for the two content sections on the CMMC resources page.
# These may need updating if the DoD site is redesigned.
SECTION_MODULES = {
    "internal": "dnn_ctr136430_ModuleContent",
    "external": "dnn_ctr136428_ModuleContent",
}

_ACCESS_DENIED_TITLE = "access denied"

# ---------------------------------------------------------------------------
# Curated fallback URL list
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Page fetching
# ---------------------------------------------------------------------------


def _fetch_html_plain() -> Optional[str]:
    """Fetch the resources page over plain HTTP (with retries). None if refused."""
    try:
        return fetch_text(None, _source_url())
    except FetchError:
        return None


def _fetch_html_playwright() -> str:
    """Fetch the resources page using a Playwright headless browser."""
    require_playwright()
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = launch_browser(p)
        page = browser.new_page(user_agent=USER_AGENT)
        page.goto(_source_url(), wait_until="networkidle")
        html = page.content()
        browser.close()
    return html


def _is_access_denied(html: str) -> bool:
    """Return True if the DoD portal returned an Access Denied page."""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    title = soup.find("title")
    return title is not None and _ACCESS_DENIED_TITLE in title.get_text().lower()


def _parse_links(html: str) -> list[tuple[str, str, str]]:
    """Return list of (section, filename, url) for all downloadable links."""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    links: list[tuple[str, str, str]] = []
    seen: set[str] = set()

    for section, module_id in SECTION_MODULES.items():
        container = soup.find(id=module_id)
        if not container:
            continue
        for anchor in container.find_all("a", href=True):
            raw_href = anchor["href"].strip()
            if not raw_href:
                continue
            url = urljoin(_source_url(), raw_href)
            if url in seen:
                continue
            ext = Path(urlparse(url).path).suffix.lower()
            if ext not in ALLOWED_EXTENSIONS:
                continue
            seen.add(url)
            filename = sanitize_filename(Path(urlparse(url).path).name)
            links.append((section, filename, url))

    return links


def _try_scrape() -> Optional[list[tuple[str, str, str]]]:
    """Attempt to scrape the resources page. Returns parsed links or None if blocked."""
    # Attempt 1: plain requests
    html = _fetch_html_plain()
    if html is not None and not _is_access_denied(html):
        links = _parse_links(html)
        if links:
            return links

    # Attempt 2: Playwright
    try:
        html = _fetch_html_playwright()
        if not _is_access_denied(html):
            links = _parse_links(html)
            if links:
                return links
    except Exception:  # noqa: BLE001
        pass

    return None


def _links_from_known_urls() -> list[tuple[str, str, str]]:
    """Convert the catalog's known URLs to the standard (section, filename, url) format."""
    return [(d.section or "internal", d.filename, d.url) for d in _source().documents]


# ---------------------------------------------------------------------------
# Known-URL file writer
# ---------------------------------------------------------------------------


def _write_known_urls_file(dest: Path) -> None:
    """Write a plain-text list of the catalog's known URLs to dest/_known-urls.txt."""
    lines = [
        f"# CMMC known fallback URLs — last verified {_known_verified()}",
        "# Used when the DoD portal blocks automated scraping of the resources page.",
        f"# Source page: {_source_url()}",
        "",
    ]
    for doc in _source().documents:
        lines.append(doc.url)
    (dest / "_known-urls.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


# ---------------------------------------------------------------------------
# Downloading
# ---------------------------------------------------------------------------


def _requests_download(
    links: list[tuple[str, str, str]],
    dest: Path,
    force: bool,
    state: Optional["StateFile"] = None,
) -> DownloadResult:
    """Download every link, falling back to a browser where plain HTTP is refused.

    Every link is tried. dodcio.defense.gov refuses many server and cloud networks,
    but usually answers an ordinary home or office connection, so nothing is marked
    manual until it has actually failed.
    """
    result = DownloadResult(framework="cmmc")
    session = requests.Session()

    reasons: list[str] = []
    for _section, filename, url in links:
        target = dest / filename
        ok, msg = download_file(
            session, url, target, force=force, referer=_source_url(), state=state
        )
        if msg == "skipped":
            result.skipped.append(filename)
        elif ok:
            result.downloaded.append(filename)
        else:
            result.manual_required.append((filename, url))
            reasons.append(msg)

    if result.manual_required:
        result.notices.append(
            f"{len(result.manual_required)} CMMC document(s) could not be downloaded from this "
            f"network. The DoD sites often refuse server and cloud connections; running from "
            f"an ordinary home or office connection usually works. Otherwise open the URLs in "
            f"a browser and save the files into the cmmc folder under the exact filenames "
            f"listed in source-content/cmmc/_known-urls.txt. "
            f"Last error: {reasons[-1]}"
        )
    return result


def _known_urls_notice() -> str:
    return (
        f"The CMMC resources page could not be read, so the document list came from the "
        f"source catalog (URLs last verified {_known_verified()}). Documents added to the "
        f"page since then are not included."
    )


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def run(
    output_dir: Path,
    dry_run: bool = False,
    force: bool = False,
    state: Optional["StateFile"] = None,
) -> DownloadResult:
    dest = output_dir / "cmmc"
    result = DownloadResult(framework="cmmc")
    try:
        _source()
    except CatalogError as exc:
        result.errors.append(("", str(exc)))
        return result

    links = _try_scrape()
    used_known_urls = links is None
    if links is None:
        links = _links_from_known_urls()

    if not links:
        result.manual_required.append(("CMMC Resources page (no links detected)", _source_url()))
        return result

    if dry_run:
        for _section, filename, _url in links:
            target = dest / filename
            if not force and target.exists() and target.stat().st_size > 0:
                result.skipped.append(filename)
            else:
                result.downloaded.append(filename)
        if used_known_urls:
            result.notices.append(_known_urls_notice())
        return result

    dest.mkdir(parents=True, exist_ok=True)
    _write_known_urls_file(dest)
    result = _requests_download(links, dest, force, state)
    if used_known_urls:
        result.notices.append(_known_urls_notice())
    return result
