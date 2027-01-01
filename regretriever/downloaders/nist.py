"""NIST publications downloader — final and draft series."""

from __future__ import annotations

import concurrent.futures
import re
import time
from pathlib import Path
from typing import TYPE_CHECKING, Optional
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

from regretriever import progress
from regretriever.catalog import CatalogError, load_catalog

if TYPE_CHECKING:
    from regretriever.state import StateFile

from .base import (
    DownloadResult,
    FetchError,
    _outcome,
    download_file,
    fetch_text,
    is_current,
    sanitize_filename,
)

# Per-series rate limiting constants (not in base since NIST-specific)
LISTING_RATE_DELAY = 0.8
DETAIL_RATE_DELAY = 0.5
DOWNLOAD_RATE_DELAY = 0.2
DETAIL_WORKERS = 6
DOWNLOAD_WORKERS = 4

# Listing URLs come from the source catalog (keys "nist-finals" / "nist-drafts").

HEADERS = {"User-Agent": "cwm-nist-dl (https://csrc.nist.gov/)"}


# ---------------------------------------------------------------------------
# Listing crawl
# ---------------------------------------------------------------------------


def _listing_urls(base: str) -> list[str]:
    """Yield paginated listing URLs until exhausted."""
    urls = []
    page = 0
    while True:
        urls.append(base if page == 0 else f"{base}?page={page}")
        page += 1
        if page > 500:  # safety cap
            break
    return urls


def _fetch(session: requests.Session, url: str, delay: float) -> Optional[str]:
    time.sleep(delay)
    try:
        return fetch_text(session, url, headers=HEADERS)
    except FetchError:
        return None


def _parse_listing(html: str, origin: str, series_type: str) -> list[str]:
    """Extract detail page URLs from a listing page."""
    soup = BeautifulSoup(html, "html.parser")
    links: list[str] = []
    seen: set[str] = set()
    for anchor in soup.find_all("a", href=True):
        href = anchor["href"]
        if not href:
            continue
        url = urljoin(origin, href)
        stage = _stage(url)
        if stage is None or (stage == "final") != (series_type == "finals"):
            continue
        if url not in seen:
            seen.add(url)
            links.append(url)
    return links


def _crawl_listings(session: requests.Session, base_url: str, series_type: str) -> list[str]:
    all_links: list[str] = []
    seen: set[str] = set()
    for url in _listing_urls(base_url):
        html = _fetch(session, url, LISTING_RATE_DELAY)
        if not html:
            break
        new = [link for link in _parse_listing(html, url, series_type) if link not in seen]
        if not new:
            break
        all_links.extend(new)
        seen.update(new)
    return all_links


# ---------------------------------------------------------------------------
# Detail page parsing
# ---------------------------------------------------------------------------


def _stage(url: str) -> Optional[str]:
    """A publication page's stage (``final``, ``ipd``, ``2pd``, ``iwd``...), or None.

    CSRC publication pages are /pubs/<series>/<number parts>/<stage>; NIST adds new
    draft stage codes from time to time, so anything that is not "final" is a draft.
    """
    parts = [p for p in urlparse(url).path.split("/") if p]
    if len(parts) < 4 or parts[0] != "pubs":
        return None
    return parts[-1].lower()


def _extract_series_number(url: str, series_type: str = "") -> tuple[str, str]:
    parts = [p for p in urlparse(url).path.split("/") if p]
    if len(parts) < 4 or parts[0] != "pubs":
        return "unknown", "unknown"
    return parts[1].lower(), "-".join(parts[2:-1]) or "unknown"


# Series names people know, for grouping publications in the library.
_SERIES_NAMES = {
    "fips": "FIPS",
    "ir": "NIST IR",
    "cswp": "CSWP",
    "ai": "NIST AI",
    "pd": "Project descriptions",
    "tn": "NIST TN",
    "gcr": "NIST GCR",
    "other": "Other",
}
_SP_GROUPS = ("800", "1800", "500")


def series_label(detail_url: str) -> str:
    """The series a publication belongs to, as people name it: "SP 800", "SP 1800",
    "FIPS", "NIST IR", "CSWP"... Special Publications are split by their number range."""
    series, number = _extract_series_number(detail_url)
    if series == "sp":
        head = number.split("-", 1)[0]
        return f"SP {head}" if head in _SP_GROUPS else "SP (other)"
    return _SERIES_NAMES.get(series, series.upper())


def parse_title(html: str) -> Optional[str]:
    """The publication's full title from its CSRC page, e.g. "SP 800-53 Rev. 5, Security
    and Privacy Controls for Information Systems and Organizations"."""
    match = re.search(r"<title>\s*(.*?)\s*</title>", html, re.S | re.I)
    if not match:
        return None
    title = re.sub(r"\s+", " ", match.group(1))
    title = re.sub(r"\s*\|\s*CSRC\s*$", "", title)
    return BeautifulSoup(title, "html.parser").get_text() or None


def _parse_detail(html: str, detail_url: str) -> Optional[str]:
    """Return the document's download URL from a detail page, or None.

    A PDF link wins: some publications (SP 800-171r3) are published both as a web
    page on nvlpubs and as a PDF, and the web page link can come first.
    """
    soup = BeautifulSoup(html, "html.parser")
    anchors = [
        (str(a["href"]), a.get_text(strip=True).lower()) for a in soup.find_all("a", href=True)
    ]
    for href, _text in anchors:
        if href.lower().split("?", 1)[0].endswith(".pdf"):
            return urljoin(detail_url, href)
    for href, text in anchors:
        if "nvlpubs.nist.gov" in href.lower():
            return urljoin(detail_url, href)
        if "download" in text and href.startswith("http"):
            return urljoin(detail_url, href)
    return None


def _parse_doi(html: str) -> Optional[str]:
    """The publication's DOI link, which always resolves to the file's current home."""
    match = re.search(r'href="(https://doi\.org/10\.6028/[^"]+)"', html)
    return match.group(1) if match else None


def _legacy_guess(detail_url: str) -> Optional[str]:
    """Where NIST's legacy archive keeps an old IR whose page links no file."""
    series, number = _extract_series_number(detail_url)
    if series != "ir" or not number.isdigit():
        return None
    return f"https://nvlpubs.nist.gov/nistpubs/Legacy/IR/nistir{number}.pdf"


# ---------------------------------------------------------------------------
# Download
# ---------------------------------------------------------------------------


def _pub_filename(detail_url: str, download_url: str, series_type: str) -> str:
    """The file name a publication is saved under."""
    ser, _num = _extract_series_number(detail_url, series_type)
    return sanitize_filename(Path(urlparse(download_url).path).name or f"{ser}.pdf")


def _download_pub(
    session: requests.Session,
    detail_url: str,
    download_url: str,
    base_dir: Path,
    series: str,
    series_type: str,
    force: bool,
    state: Optional["StateFile"] = None,
    extra_mirrors: tuple[str, ...] = (),
) -> tuple[str, bool, str]:
    """Download one publication. Returns (filename, success, message)."""
    filename = _pub_filename(detail_url, download_url, series_type)
    target = base_dir / series / filename

    if is_current(target, download_url, force, state):
        return filename, True, "skipped"

    time.sleep(DOWNLOAD_RATE_DELAY)
    failures: list[str] = []
    for url in (download_url, *_mirrors(download_url), *extra_mirrors):
        ok, msg = download_file(session, url, target, force=True, state=state, headers=HEADERS)
        if ok:
            return filename, True, msg
        failures.append(msg)
    return filename, False, "; ".join(failures)


def _mirrors(url: str) -> tuple[str, ...]:
    """Other addresses for a NIST file. NCCoE's bare host refuses requests that its
    www host answers (and redirects to where the file lives now)."""
    parts = urlparse(url)
    if parts.netloc.lower() == "nccoe.nist.gov":
        return (parts._replace(netloc="www.nccoe.nist.gov").geturl(),)
    return ()


# ---------------------------------------------------------------------------
# Public interface
# ---------------------------------------------------------------------------


def _run(
    output_dir: Path,
    series_type: str,
    dry_run: bool,
    force: bool,
    state: Optional["StateFile"] = None,
) -> DownloadResult:
    result = DownloadResult(framework=f"nist-{series_type}")
    try:
        base_url = load_catalog().framework(f"nist-{series_type}").source_page
    except CatalogError as exc:
        result.errors.append(("", str(exc)))
        return result
    subdir = "final-pubs" if series_type == "finals" else "draft-pubs"
    base_dir = output_dir / "nist" / subdir

    session = requests.Session()

    progress.status(f"Reading the NIST {series_type} publication list")
    detail_urls = _crawl_listings(session, base_url, series_type)
    if not detail_urls:
        result.errors.append(("", "No publication pages found — CSRC listing may have changed"))
        return result

    # Fetch detail pages concurrently to extract download URLs
    pub_map: dict[str, Optional[str]] = {}
    unreadable: set[str] = set()
    guessed: set[str] = set()  # old IRs: legacy-archive address tried, page linked nothing
    dois: dict[str, str] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=DETAIL_WORKERS) as ex:
        progress.status(f"Reading {len(detail_urls)} NIST publication pages")
        futures = {ex.submit(_fetch, session, url, DETAIL_RATE_DELAY): url for url in detail_urls}
        for number, future in enumerate(concurrent.futures.as_completed(futures), 1):
            progress.reading(number, len(detail_urls))
            if progress.is_cancelled():
                for pending in futures:
                    pending.cancel()
                progress.check_cancel()
            url = futures[future]
            html = future.result()
            if html is None:
                unreadable.add(url)
                pub_map[url] = None
                continue
            pdf = _parse_detail(html, url)
            doi = _parse_doi(html)
            if pdf is None and doi is None and _legacy_guess(url):
                pdf = _legacy_guess(url)
                guessed.add(url)
            pub_map[url] = pdf
            if doi and pdf:
                dois[url] = doi

    # A page that failed under load usually loads on a second, unhurried try.
    for url in sorted(unreadable):
        html = _fetch(session, url, DETAIL_RATE_DELAY * 4)
        if html is None:
            continue
        unreadable.discard(url)
        pub_map[url] = _parse_detail(html, url)
        doi = _parse_doi(html)
        if doi and pub_map[url]:
            dois[url] = doi

    downloadable = [
        (durl, purl)
        for durl, purl in pub_map.items()
        if purl and progress.wanted(_pub_filename(durl, purl, series_type))
    ]
    progress.set_total(len(downloadable))
    for durl, purl in pub_map.items():
        if purl is None and durl in unreadable:
            result.errors.append((durl.split("/pubs/", 1)[-1], "publication page unreadable", durl))
    no_file = sorted(
        durl.split("/pubs/", 1)[-1]
        for durl, purl in pub_map.items()
        if purl is None and durl not in unreadable
    )
    if no_file:
        result.notices.append(
            f"{len(no_file)} NIST publication page(s) link no document file (working drafts "
            f"kept on GitHub, calls for comments, NCCoE project pages): {', '.join(no_file)}"
        )

    if dry_run:
        for detail_url, download_url in downloadable:
            ser, _num = _extract_series_number(detail_url, series_type)
            filename = sanitize_filename(Path(urlparse(download_url).path).name or f"{ser}.pdf")
            target = base_dir / ser / filename
            if not force and target.exists() and target.stat().st_size > 0:
                result.skipped.append(filename)
            else:
                result.downloaded.append(filename)
        return result

    base_dir.mkdir(parents=True, exist_ok=True)

    def _dl(item: tuple[str, str]) -> tuple[str, bool, str, str]:
        detail_url, download_url = item
        progress.check_cancel()
        ser, _num = _extract_series_number(detail_url, series_type)
        filename, ok, msg = _download_pub(
            session,
            detail_url,
            download_url,
            base_dir,
            ser,
            series_type,
            force,
            state,
            extra_mirrors=(dois[detail_url],) if detail_url in dois else (),
        )
        progress.file_done(filename, _outcome(ok, msg))
        return filename, ok, msg, detail_url

    not_archived: list[str] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=DOWNLOAD_WORKERS) as ex:
        for filename, ok, msg, detail_url in ex.map(_dl, downloadable):
            if msg == "skipped":
                result.skipped.append(filename)
            elif ok:
                result.downloaded.append(filename)
            elif detail_url in guessed:
                not_archived.append(detail_url.split("/pubs/", 1)[-1])
            else:
                result.errors.append((filename, msg, pub_map[detail_url] or detail_url))
    if not_archived:
        result.notices.append(
            f"{len(not_archived)} older NIST publication(s) are listed by CSRC with no "
            f"document, and NIST's legacy archive does not have them either: "
            f"{', '.join(sorted(not_archived))}"
        )

    return result


def run_finals(
    output_dir: Path,
    dry_run: bool = False,
    force: bool = False,
    state: Optional["StateFile"] = None,
) -> DownloadResult:
    """Download NIST final publications."""
    return _run(output_dir, "finals", dry_run, force, state)


def run_drafts(
    output_dir: Path,
    dry_run: bool = False,
    force: bool = False,
    state: Optional["StateFile"] = None,
) -> DownloadResult:
    """Download NIST draft publications."""
    return _run(output_dir, "drafts", dry_run, force, state)
