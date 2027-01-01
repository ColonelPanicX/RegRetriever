"""Page capture: read a publisher's pages, find the document links, download them.

The shared routine for frameworks whose documents are linked from one or more web pages
(catalog discovery ``scrape``). Each framework supplies only a link filter, so a site
redesign breaks one small function, not a whole downloader.

How a run works:

1. Read every page the catalog names (``source_page`` plus ``extra_pages``): plain HTTP
   first, then a headless browser if the site refuses.
2. Keep the links the framework's filter accepts. A document found on several pages, or
   on two hosts, is fetched once.
3. Merge with the catalog's list. The catalog supplies titles and mirrors for documents
   the pages show, and it is the whole list when no page could be read.
4. Download each document (retries, mirrors, browser fallback, file check).

A catalog document that a readable page no longer links, and that now answers 404 or
410, has been withdrawn by its publisher: it is reported as withdrawn, not as an error.
RegRetriever keeps current documents; it does not archive withdrawn ones.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Optional, cast
from urllib.parse import unquote, urldefrag, urljoin, urlparse

import requests

from regretriever import progress
from regretriever.catalog import CatalogError, DocumentEntry, load_catalog

from .base import (
    USER_AGENT,
    DownloadResult,
    FetchError,
    _outcome,
    browser_session,
    destination,
    download_document,
    dry_run_status,
    fetch_page,
    open_browser,
    playwright_available,
    sanitize_filename,
    session_pages,
)

if TYPE_CHECKING:
    from regretriever.state import StateFile

LinkFilter = Callable[[str, str], bool]
"""Decides whether a link is one of the framework's documents: ``keep(url, link_text)``."""

MirrorRule = Callable[[str], tuple[str, ...]]
"""Returns other addresses for the same file, e.g. the same path on a twin host."""


@dataclass(frozen=True)
class Listing:
    """A publisher's own document table, for documents no page links directly."""

    documents: tuple[DocumentEntry, ...]  # every document to get: the table's, then the rest
    names: frozenset[str]  # file names (lowercase) the table is responsible for
    live: frozenset[str]  # the names read from it just now; the rest fell back to the catalog
    notice: str = ""


ListingReader = Callable[[tuple[DocumentEntry, ...]], Listing]
"""Reads the table and merges it with the catalog's documents, which it is given."""

DOCUMENT_EXTENSIONS = frozenset(
    {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".pptx", ".zip", ".json", ".csv", ".xml"}
)
BROWSER_SETTLE_MS = 2000
PAGE_DATA_WAIT_MS = 20_000
_GONE = re.compile(r"\bHTTP 4(04|10)\b")


def is_document_url(url: str) -> bool:
    """True when the URL's path ends in a document file extension."""
    return Path(urlparse(url).path).suffix.lower() in DOCUMENT_EXTENSIONS


def browser_page(url: str) -> tuple[str, str]:
    """Open *url* in a headless browser and return ``(html, final_url)``.

    Raises FetchError if the page shown in the end is an error ("Access Denied", not
    found). The last answer counts, because a site's browser check may refuse at first
    and then load the real page.
    """
    with open_browser() as browser:
        progress.activity(f"Opening {urlparse(url).netloc} in the browser")
        page = browser.new_page(user_agent=USER_AGENT)
        statuses: list[int] = []

        def on_response(resp: Any) -> None:
            if resp.request.is_navigation_request() and resp.frame == page.main_frame:
                statuses.append(resp.status)

        try:
            page.on("response", on_response)
            page.goto(url, timeout=60_000, wait_until="domcontentloaded")
            page.wait_for_timeout(BROWSER_SETTLE_MS)
            if statuses and statuses[-1] >= 400:
                raise FetchError(url, f"HTTP {statuses[-1]}", statuses[-1])
            return page.content(), page.url
        finally:
            page.close()


def page_data(url: str, find: Callable[[str], list[Any]]) -> list[Any]:
    """What *find* picks out of the JSON a script-driven page loads in the background.

    For sites (DoD Cyber Exchange) whose tables are not in the page itself. Each JSON reply
    is passed to *find*; waits until it returns something. Empty if nothing was found or
    the page could not be opened.
    """
    if not playwright_available():
        return []
    found: list[Any] = []

    def on_response(resp: Any) -> None:
        try:
            if "json" in resp.headers.get("content-type", ""):
                found.extend(find(resp.text()))
        except Exception:  # noqa: BLE001 - a response we cannot read is not the one
            pass

    try:
        with open_browser() as browser:
            progress.activity(f"Waiting for the document table from {urlparse(url).netloc}")
            page = browser.new_page(user_agent=USER_AGENT)
            try:
                page.on("response", on_response)
                page.goto(url, timeout=60_000, wait_until="domcontentloaded")
                deadline = time.monotonic() + PAGE_DATA_WAIT_MS / 1000
                while not found and time.monotonic() < deadline:
                    page.wait_for_timeout(500)
            finally:
                page.close()
    except Exception:  # noqa: BLE001 - no browser, or the page failed: report nothing found
        return []
    return found


def read_page(url: str, session: Optional[requests.Session] = None) -> tuple[str, str]:
    """Return ``(html, final_url)`` for a web page: plain HTTP, then a browser.

    Within a browser session each page is read once; later calls get the same answer,
    a refusal included. Raises FetchError naming both attempts if neither works.
    """
    seen = session_pages()
    if seen is None:
        return _read_page(url, session)
    if url not in seen:
        try:
            seen[url] = _read_page(url, session)
        except FetchError as exc:
            seen[url] = exc
    answer = seen[url]
    if isinstance(answer, FetchError):
        raise answer
    return cast("tuple[str, str]", answer)


def _read_page(url: str, session: Optional[requests.Session]) -> tuple[str, str]:
    try:
        return fetch_page(session, url)
    except FetchError as http_err:
        if not playwright_available():
            raise
        host = urlparse(url).netloc
        progress.activity(
            f"{host} refused the direct request. Opening the page in your browser", notable=True
        )
        try:
            return browser_page(url)
        except Exception as exc:  # noqa: BLE001 - report both attempts
            raise FetchError(url, f"{http_err}; browser: {exc}", http_err.status) from exc


def find_links(html: str, page_url: str, keep: LinkFilter) -> list[tuple[str, str]]:
    """Return ``(url, link_text)`` for each link on the page that *keep* accepts, in order."""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    found: list[tuple[str, str]] = []
    seen: set[str] = set()
    for anchor in soup.find_all("a", href=True):
        href = str(anchor["href"]).strip()
        if not href or href.startswith(("mailto:", "javascript:", "#")):
            continue
        url = urldefrag(urljoin(page_url, href))[0]
        text = anchor.get_text(" ", strip=True)
        if url in seen or not keep(url, text):
            continue
        seen.add(url)
        found.append((url, text))
    return found


def filename_for(url: str) -> str:
    """The local file name for a document URL: its last path segment, made safe.

    A web page (a directive published as a page, no document extension) is saved as a
    PDF, so it gets ``.pdf``.
    """
    name = sanitize_filename(unquote(Path(urlparse(url).path.rstrip("/")).name))
    return name if is_document_url(url) else f"{name}.pdf"


def _address(url: str) -> str:
    """*url* without its query, for comparing: some sites add a version stamp (?ver=)."""
    parts = urlparse(url)
    return f"{parts.netloc}{unquote(parts.path)}".lower()


def _doc_from_link(key: str, url: str, text: str, mirrors: tuple[str, ...]) -> DocumentEntry:
    filename = filename_for(url)
    return DocumentEntry(
        id=f"{key}/{Path(filename).stem.lower()}",
        title=text or Path(filename).stem,
        filename=filename,
        url=url,
        mirrors=tuple(m for m in mirrors if m != url),
        fetch="http" if is_document_url(url) else "page-pdf",
    )


def collect_documents(
    key: str,
    pages: tuple[str, ...],
    catalog_docs: tuple[DocumentEntry, ...],
    keep: LinkFilter,
    mirrors_for: Optional[MirrorRule] = None,
    session: Optional[requests.Session] = None,
) -> tuple[list[DocumentEntry], set[str], list[str], int]:
    """Read *pages* and merge what they link with the catalog's documents.

    Returns ``(documents, listed_only, page_errors, pages_read)``: *listed_only* holds the
    file names (lowercase) the catalog lists but no readable page linked.
    """
    on_pages: dict[str, DocumentEntry] = {}
    page_errors: list[str] = []
    pages_read = 0
    for number, page in enumerate(pages):
        progress.reading(number, len(pages))
        try:
            html, final_url = read_page(page, session)
        except FetchError as exc:
            page_errors.append(f"{page}: {exc}")
            continue
        pages_read += 1
        for url, text in find_links(html, final_url, keep):
            name = filename_for(url).lower()
            if name not in on_pages:
                extra = mirrors_for(url) if mirrors_for else ()
                doc = _doc_from_link(key, url, text, extra)
                if any(d.id == doc.id for d in on_pages.values()):  # report.csv + report.json
                    doc = replace(doc, id=f"{doc.id}-{Path(doc.filename).suffix.lstrip('.')}")
                on_pages[name] = doc

    by_name = {d.filename.lower(): d for d in catalog_docs}
    by_url = {_address(u): d for d in catalog_docs for u in d.urls}
    matched: set[str] = set()
    documents: list[DocumentEntry] = []
    for name, found in on_pages.items():
        # By name, or by address when the catalog gives the file a more readable name.
        listed = by_name.get(name) or by_url.get(_address(found.url))
        if listed is None:
            documents.append(found)
            continue
        if listed.filename.lower() in matched:
            continue
        matched.add(listed.filename.lower())
        # The page has the current address; the catalog adds its title and mirrors.
        mirrors = tuple(dict.fromkeys((*found.mirrors, listed.url, *listed.mirrors)))
        documents.append(
            DocumentEntry(
                id=listed.id,
                title=listed.title,
                filename=listed.filename,
                url=found.url,
                mirrors=tuple(m for m in mirrors if m != found.url),
                fetch=listed.fetch,
                keywords=listed.keywords,
                verified=listed.verified,
            )
        )
    listed_only = {name for name in by_name if name not in matched}
    documents.extend(by_name[name] for name in by_name if name in listed_only)
    return documents, listed_only, page_errors, pages_read


def run_page_capture(
    key: str,
    output_dir: Path,
    subdir: str,
    keep: LinkFilter,
    *,
    mirrors_for: Optional[MirrorRule] = None,
    read_listing: Optional[ListingReader] = None,
    dry_run: bool = False,
    force: bool = False,
    state: Optional["StateFile"] = None,
) -> DownloadResult:
    """Capture framework *key*: read its pages, merge with the catalog, download all.

    Runs in one browser session, so every page or file that needs the browser shares one.
    """
    with browser_session():
        return _capture(
            key,
            output_dir,
            subdir,
            keep,
            mirrors_for=mirrors_for,
            read_listing=read_listing,
            dry_run=dry_run,
            force=force,
            state=state,
        )


def _saved_from_elsewhere(dest: Path, doc: DocumentEntry, state: Optional["StateFile"]) -> bool:
    """True when the copy at *dest* is recorded as coming from an address *doc* no longer has."""
    entry = state.entry(dest) if state is not None else None
    return bool(entry and entry.get("url") and entry["url"] not in doc.urls)


def _capture(
    key: str,
    output_dir: Path,
    subdir: str,
    keep: LinkFilter,
    *,
    mirrors_for: Optional[MirrorRule] = None,
    read_listing: Optional[ListingReader] = None,
    dry_run: bool = False,
    force: bool = False,
    state: Optional["StateFile"] = None,
) -> DownloadResult:
    result = DownloadResult(framework=key)
    try:
        source = load_catalog().framework(key)
    except CatalogError as exc:
        result.errors.append(("", str(exc)))
        return result

    session = requests.Session()
    pages = (source.source_page, *source.extra_pages)
    which = "page" if len(pages) == 1 else f"{len(pages)} pages"
    progress.status(f"Reading the publisher's {which} to find the documents")
    listing = read_listing(source.documents) if read_listing else None
    documents, listed_only, page_errors, pages_read = collect_documents(
        key,
        pages,
        listing.documents if listing else source.documents,
        keep,
        mirrors_for,
        session,
    )
    if listing:
        listed_only -= listing.names  # not expected on the pages
        if listing.notice:
            result.notices.append(listing.notice)

    if pages_read == 0:
        result.notices.append(
            f"Could not read the {key} source pages, so the document list came from the "
            f"source catalog (last verified {source.verified or 'unknown'}). New documents "
            f"on the site will be missed until a page can be read. ({'; '.join(page_errors)})"
        )
    elif page_errors:
        result.notices.append(f"Some {key} pages could not be read: {'; '.join(page_errors)}")
    if not documents:
        result.errors.append(("", f"No documents found for {key}"))
        return result

    documents = [d for d in documents if progress.wanted(d.filename)]
    progress.set_total(len(documents))
    dest_dir = output_dir / subdir
    withdrawn: list[str] = []
    watched: list[str] = []
    blocked: list[str] = []
    for doc in documents:
        progress.check_cancel()
        dest = destination(dest_dir, doc.filename, state, move=not dry_run)
        # A new release keeps our file name but has a new address. Only a live table can
        # say so: the catalog may be older than the copy on disk.
        renewed = bool(
            listing
            and doc.filename.lower() in listing.live
            and _saved_from_elsewhere(dest, doc, state)
        )
        if dry_run:
            status = dry_run_status(dest, doc.url, force or renewed, state)
            (result.skipped if status == "skipped" else result.downloaded).append(doc.filename)
            continue
        ok, msg, url = download_document(
            session, doc, dest, force=force or renewed, referer=source.source_page, state=state
        )
        progress.file_done(doc.filename, "watched" if doc.watch and not ok else _outcome(ok, msg))
        if ok:
            (result.skipped if msg == "skipped" else result.downloaded).append(doc.filename)
        elif doc.watch:
            watched.append(f"{doc.filename} ({doc.watch})")
            result.watched.append(f"{doc.filename}: {doc.watch}")
        elif pages_read and doc.filename.lower() in listed_only and _GONE.search(msg):
            withdrawn.append(doc.filename)
        elif _GONE.search(msg):
            result.errors.append((doc.filename, msg, url))
        else:
            result.manual_required.append((doc.filename, url))
            blocked.append(f"{doc.filename}: {msg}")

    if blocked:
        result.notices.append(
            f"{len(blocked)} {key} document(s) were refused by the site on every attempt. "
            f"Some sites refuse server and cloud networks; an ordinary home or office "
            f"connection usually works. Otherwise open each URL in a browser and save the "
            f"file into the {subdir} folder under the name shown. Reasons: {'; '.join(blocked)}"
        )
    if watched:
        result.notices.append(
            f"Still not published, checked again this run: {'; '.join(watched)}. "
            f"They download automatically once the publisher puts them back."
        )
    if withdrawn:
        result.notices.append(
            f"No longer published by the source (removed from its pages, address now "
            f"answers 404): {', '.join(withdrawn)}. Remove them from the catalog."
        )
    return result
