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
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Callable, Optional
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
)

if TYPE_CHECKING:
    from regretriever.state import StateFile

LinkFilter = Callable[[str, str], bool]
"""Decides whether a link is one of the framework's documents: ``keep(url, link_text)``."""

MirrorRule = Callable[[str], tuple[str, ...]]
"""Returns other addresses for the same file, e.g. the same path on a twin host."""

DOCUMENT_EXTENSIONS = frozenset(
    {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".pptx", ".zip", ".json", ".csv", ".xml"}
)
BROWSER_SETTLE_MS = 2000
_GONE = re.compile(r"\bHTTP 4(04|10)\b")


def is_document_url(url: str) -> bool:
    """True when the URL's path ends in a document file extension."""
    return Path(urlparse(url).path).suffix.lower() in DOCUMENT_EXTENSIONS


def browser_page(url: str) -> tuple[str, str]:
    """Open *url* in a headless browser and return ``(html, final_url)``."""
    with open_browser() as browser:
        page = browser.new_page(user_agent=USER_AGENT)
        try:
            page.goto(url, timeout=60_000, wait_until="domcontentloaded")
            page.wait_for_timeout(BROWSER_SETTLE_MS)
            return page.content(), page.url
        finally:
            page.close()


def read_page(url: str, session: Optional[requests.Session] = None) -> tuple[str, str]:
    """Return ``(html, final_url)`` for a web page: plain HTTP, then a browser.

    Raises FetchError naming both attempts if neither works.
    """
    try:
        return fetch_page(session, url)
    except FetchError as http_err:
        if not playwright_available():
            raise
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
    for page in pages:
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
    documents: list[DocumentEntry] = []
    for name, found in on_pages.items():
        listed = by_name.get(name)
        if listed is None:
            documents.append(found)
            continue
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
    listed_only = {name for name in by_name if name not in on_pages}
    documents.extend(by_name[name] for name in by_name if name in listed_only)
    return documents, listed_only, page_errors, pages_read


def run_page_capture(
    key: str,
    output_dir: Path,
    subdir: str,
    keep: LinkFilter,
    *,
    mirrors_for: Optional[MirrorRule] = None,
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
            dry_run=dry_run,
            force=force,
            state=state,
        )


def _capture(
    key: str,
    output_dir: Path,
    subdir: str,
    keep: LinkFilter,
    *,
    mirrors_for: Optional[MirrorRule] = None,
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
    progress.status(f"Reading {len(pages)} source page(s)")
    documents, listed_only, page_errors, pages_read = collect_documents(
        key, pages, source.documents, keep, mirrors_for, session
    )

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
        if dry_run:
            status = dry_run_status(dest, doc.url, force, state)
            (result.skipped if status == "skipped" else result.downloaded).append(doc.filename)
            continue
        ok, msg, url = download_document(
            session, doc, dest, force=force, referer=source.source_page, state=state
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
