"""DoD 8140: the cyber workforce policies, qualification matrix, guides and memos.

Sources (surveyed 01.01.2027):

1. The DoD CIO library (see dod_cio.py): DoDD 8140.01, DoDI 8140.02, DoDM 8140.03, and the
   Cyber Workforce Strategy and its implementation plan.
2. cyberworkforce.mil, the program's own site: the DoD 8140 document library (the
   qualification matrix, guides, memos) and the DoD Cyber Workforce Framework (DCWF) one.

cyberworkforce.mil puts a date and version in most file names and labels every link
"Download". So a document is recognized by its file name with those parts removed, and
saved under the catalog's fixed name: a new version replaces the old one.

Left out: briefings and town halls, blank experience forms, training playlists, second
copies of the policies, and superseded qualification matrices.
"""

from __future__ import annotations

import re
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Optional
from urllib.parse import quote, unquote, urlparse

from regretriever.catalog import DocumentEntry

from .base import DownloadResult, FetchError
from .dod_cio import capture, library_name
from .pages import Listing, filename_for, find_links, is_document_url, read_page

if TYPE_CHECKING:
    from regretriever.state import StateFile

CATALOG_KEY = "dod-8140"
WORKFORCE_HOST = "www.cyberworkforce.mil"
DCWF_PAGE = f"https://{WORKFORCE_HOST}/Department-Cyber-Workforce-Framework/Document-Library/"
LIBRARY_PAGES = (f"https://{WORKFORCE_HOST}/DoD-8140/Document-Library/", DCWF_PAGE)

_SKIP_FOLDERS = ("/stratcom/",)  # briefings, seminars, town halls
_SKIP_NAMES = (
    "brief",
    "overview",
    "playlist",
    "expevalwksht",  # blank forms
    "expcert",
    "dod-manual-8140",  # second copies of the policies
    "dodi_8140.02",
    "unclass-dod8140qualmatrix",  # superseded matrix, and the bulletin about it
    "matrix2.0",
    "cyber_enabler_memo",  # listed under "Archive - Do Not Use!"
)
_NOISE = re.compile(
    r"\(u\)|copy of|unclass-|final|signed"
    r"|\d{4}-\d{2}-\d{2}|^\d{8}(?=\D)|(?<!\d)20\d\d(?!\d)"  # dates
    r"|v\d+(?:\.\d+)*(?=[^\da-z]|$)"  # versions
)


def keep(url: str, _text: str) -> bool:
    """The workforce policies and strategy in the DoD CIO library."""
    return (library_name(url) or "").startswith(
        ("dodd-8140", "dodi-8140", "dodm-8140", "cwf-strategy", "cw-strategy")
    )


def keep_workforce(url: str, _text: str) -> bool:
    """Documents to take from cyberworkforce.mil's libraries."""
    parts = urlparse(url)
    path = unquote(parts.path).lower()
    return (
        parts.netloc.lower() == WORKFORCE_HOST
        and is_document_url(url)
        and "/portals/157/" in path
        and not any(folder in path for folder in _SKIP_FOLDERS)
        and not any(word in Path(path).name for word in _SKIP_NAMES)
    )


def same_document_key(url: str) -> str:
    """The file name without its date and version: equal for two versions of a document."""
    stem = Path(unquote(urlparse(url).path)).stem.lower()
    return re.sub(r"[^a-z0-9]+", "", _NOISE.sub(" ", stem))


def _page_of(url: str) -> str:
    return DCWF_PAGE if "/dcwf/" in url.lower() else LIBRARY_PAGES[0]


def _section_of(url: str) -> str:
    path = unquote(url).lower()
    if "/dcwf/" in path:
        return "Workforce framework (DCWF)"
    return "Memos" if "/memorandums/" in path else "Guides"


def read_listing(catalog_docs: tuple[DocumentEntry, ...]) -> Listing:
    """Current versions from cyberworkforce.mil, named and titled by the catalog."""
    known = {
        same_document_key(d.url): d
        for d in catalog_docs
        if urlparse(d.url).netloc.lower() == WORKFORCE_HOST
    }
    current: dict[str, DocumentEntry] = {}
    unread: list[str] = []
    for page in LIBRARY_PAGES:
        try:
            html, final_url = read_page(page)
            links = find_links(html, final_url, keep_workforce)
        except FetchError as exc:
            unread.append(f"{page}: {exc}")
            continue
        if not links:
            unread.append(f"{page}: no documents on the page")
            continue
        for link, _text in links:
            url = quote(link, safe=":/()%?=&")
            doc_key = same_document_key(url)
            if doc_key in current:
                continue  # two versions on one page: the first listed wins
            listed = known.get(doc_key)
            if listed is None:
                name = filename_for(url)
                current[doc_key] = DocumentEntry(
                    id=f"{CATALOG_KEY}/{doc_key}",
                    title=re.sub(r"[\s_]+", " ", Path(unquote(urlparse(url).path)).stem).strip(),
                    filename=name,
                    url=url,
                    section=_section_of(url),
                )
            else:
                name = Path(listed.filename).stem + Path(urlparse(url).path).suffix.lower()
                current[doc_key] = replace(listed, filename=name, url=url, mirrors=())

    unread_pages = {u.split(": ", 1)[0] for u in unread}
    fallback = [d for k, d in known.items() if k not in current and _page_of(d.url) in unread_pages]
    gone = [
        d.title
        for k, d in known.items()
        if k not in current and _page_of(d.url) not in unread_pages
    ]
    notices = []
    if unread:
        notices.append(
            f"Could not read every cyberworkforce.mil library page, so part of the list came "
            f"from the source catalog. Newer versions may exist. ({'; '.join(unread)})"
        )
    if gone:
        notices.append(
            f"No longer in the cyberworkforce.mil library: {', '.join(gone)}. "
            f"Remove them from the catalog."
        )
    live = frozenset(d.filename.lower() for d in current.values())
    others = [d for d in catalog_docs if urlparse(d.url).netloc.lower() != WORKFORCE_HOST]
    return Listing(
        documents=(*others, *current.values(), *fallback),
        names=live | {d.filename.lower() for d in fallback},
        live=live,
        notice=" ".join(notices),
    )


def run(
    output_dir: Path,
    dry_run: bool = False,
    force: bool = False,
    state: Optional["StateFile"] = None,
) -> DownloadResult:
    return capture(
        CATALOG_KEY,
        keep,
        output_dir,
        read_listing=read_listing,
        dry_run=dry_run,
        force=force,
        state=state,
    )
