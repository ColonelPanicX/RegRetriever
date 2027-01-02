"""GovRAMP (formerly StateRAMP) framework, control matrices, templates and guides.

Source (surveyed 01.01.2027): the table in GovRAMP's document library. Files are matched by
the table's title, because GovRAMP renames files as it updates them ("... (July 2026).pdf").
The organization's own paperwork (bylaws, committee charters, fees) is left out.
"""

from __future__ import annotations

import re
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Optional
from urllib.parse import urldefrag, urljoin, urlparse

from regretriever.catalog import DocumentEntry

from .base import DownloadResult, FetchError, sanitize_filename
from .pages import Listing, is_document_url, read_page, run_page_capture

if TYPE_CHECKING:
    from regretriever.state import StateFile

CATALOG_KEY = "govramp"
LIBRARY = "https://govramp.org/document-library"

_PAPERWORK = re.compile(r"\b(bylaws|charter|fee schedule)\b", re.IGNORECASE)


def keep(_url: str, _text: str) -> bool:
    """The library's links have no text; read_listing() takes titles from its table."""
    return False


def table_rows(html: str, page_url: str = LIBRARY) -> list[tuple[str, str]]:
    """``(title, url)`` of each document in the library's table, once each."""
    from bs4 import BeautifulSoup

    rows: dict[str, str] = {}
    for row in BeautifulSoup(html, "html.parser").find_all("tr"):
        cell = row.find("td", attrs={"data-column": "document_title"})
        link = row.find("a", href=True)
        if cell is None or link is None:
            continue
        title = " ".join(cell.get_text(" ").split())
        url = urldefrag(urljoin(page_url, str(link["href"])))[0].split("?")[0]
        if title and is_document_url(url) and not _PAPERWORK.search(title):
            rows.setdefault(title, url)
    return list(rows.items())


def file_name(title: str, url: str) -> str:
    stem = re.sub(r"[^A-Za-z0-9]+", "-", title).strip("-")
    return sanitize_filename(stem + Path(urlparse(url).path).suffix.lower())


def read_listing(catalog_docs: tuple[DocumentEntry, ...]) -> Listing:
    try:
        rows = table_rows(*read_page(LIBRARY))
    except FetchError:  # reported when the page itself is read
        rows = []
    else:
        if not rows:
            return Listing(
                documents=catalog_docs,
                names=frozenset(d.filename.lower() for d in catalog_docs),
                live=frozenset(),
                notice=(
                    f"The document table at {LIBRARY} could not be understood, so the source "
                    f"catalog's list was used. Newer documents may exist."
                ),
            )
    listed = {d.title.lower(): d for d in catalog_docs}
    documents = []
    for title, url in rows:
        known = listed.pop(title.lower(), None)
        if known:
            documents.append(replace(known, url=url))
        else:
            name = file_name(title, url)
            documents.append(
                DocumentEntry(
                    id=f"{CATALOG_KEY}/{Path(name).stem.lower()}",
                    title=title,
                    filename=name,
                    url=url,
                )
            )
    live = frozenset(d.filename.lower() for d in documents)
    return Listing(documents=(*documents, *listed.values()), names=live, live=live)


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
        read_listing=read_listing,
        dry_run=dry_run,
        force=force,
        state=state,
    )
