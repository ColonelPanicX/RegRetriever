"""NSA cybersecurity advisories and guidance.

Source (surveyed 01.01.2027): the table on nsa.gov, 15 documents to a page, whose files are on
media.defense.gov. Both hosts refuse plain HTTP and many server networks; an ordinary Windows
PC gets them through its installed browser.

- **A document is known by its number** in the address (".../2003071836/..."). NSA keeps the
  number when it updates a document and usually renames the file.
- **Updates** are recorded by adding "#2026-10-13" (the table's date) to the address, plus the
  month of an "(October 2026 Update)" title, because NSA does not always change the date.

Kept: everything NSA still lists. Left out: its year-in-review brochures, second copies, and
an older edition whose newer one is on the same list.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Optional
from urllib.parse import quote, unquote, urldefrag, urljoin, urlparse

from regretriever import progress
from regretriever.catalog import DocumentEntry

from .base import DownloadResult, FetchError, sanitize_filename
from .pages import Listing, is_document_url, read_page, run_page_capture

if TYPE_CHECKING:
    from regretriever.state import StateFile

CATALOG_KEY = "nsa"
TABLE = "https://www.nsa.gov/Cybersecurity/Cybersecurity-Advisories-Guidance/"
MAX_PAGES = 60  # 19 when surveyed
MAX_NAME = 110

ZERO_TRUST = "Zero trust"
ADVISORIES = "Threat and vulnerability advisories"
GUIDANCE = "Guidance and technical reports"

# Older editions under a different title from the one that replaced them.
_REPLACED = frozenset(
    {
        "2002158056",  # home network (2018): replaced by the 2023 sheet
        "2002157851",  # modern processors (January 2018): replaced by Update 2
        "2002157853",  # modern processors (January 2019): replaced by Update 2
    }
)
_BROCHURE = re.compile(r"\byear in review\b|\bcybersecurity highlights\b", re.I)
_NUMBER = re.compile(r"/(\d{10})/")
_PAGE = re.compile(r"[?&/](smdpage\d+)[=/](\d+)")
_MONTH = (
    r"(?:January|February|March|April|May|June|July|August|September|October|November|December|Jan)"
)
_EDITION = re.compile(rf"\s*\((?:Updated:\s*)?(?:\d+\s+)?{_MONTH}\s*\d{{4}}(\s+update)?\)", re.I)
_UPDATE = re.compile(
    rf"\((?:Updated:\s*({_MONTH}\s*\d{{4}})|({_MONTH}\s*\d{{4}})\s+update)\)", re.I
)
_KIND = re.compile(
    r"^\s*(?:(?:joint\s+)?(?:CSA|CSI|CTR)|ESF|advisory|info sheet|tech(?:nical)? report|fact sheet"
    r"|public service announcement|cybersecurity (?:advisory|information sheet)(?: \(CS[AI]\))?)"
    r"\s*:\s*",
    re.I,
)
_ADVISORY = re.compile(
    r"^\s*(?:joint\s+)?(?:CSA|(?:cybersecurity )?advisory|public service)\b", re.I
)


@dataclass(frozen=True)
class Row:
    """One row of NSA's table."""

    number: str
    title: str
    date: str  # ISO date
    url: str

    @property
    def subject(self) -> str:
        """The title without its kind ("CSI:") and edition ("(March 2023 Update)")."""
        return " ".join(_EDITION.sub("", _KIND.sub("", self.title)).split())

    @property
    def address(self) -> str:
        found = _UPDATE.search(self.title)
        update = "." + re.sub(r"\s+", "-", found[1] or found[2]) if found else ""
        return f"{self.url}#{self.date}{update}"

    @property
    def section(self) -> str:
        if re.search(r"\bzero trust\b|\bZT\b", self.title, re.I):
            return ZERO_TRUST
        return ADVISORIES if _ADVISORY.search(self.title) else GUIDANCE


def document_number(url: str) -> str:
    found = _NUMBER.search(urlparse(url).path)
    return found[1] if found else ""


def table_rows(html: str, page_url: str = TABLE) -> list[Row]:
    from bs4 import BeautifulSoup

    rows = []
    for tr in BeautifulSoup(html, "html.parser").find_all("tr"):
        link = tr.find("a", href=True)
        cells = [" ".join(td.get_text(" ").split()) for td in tr.find_all("td")]
        if link is None or not cells:
            continue
        url = urldefrag(urljoin(page_url, str(link["href"]).strip()))[0].split("?")[0]
        parts = urlparse(url)
        url = parts._replace(path=quote(unquote(parts.path))).geturl()
        title, number = " ".join(link.get_text(" ").split()), document_number(url)
        try:
            date = datetime.strptime(cells[-1], "%m/%d/%Y").date().isoformat()
        except ValueError:
            continue
        if title and number and is_document_url(url):
            rows.append(Row(number, title, date, url))
    return rows


def page_addresses(html: str) -> list[str]:
    """Pages 2 to the last, from the first page's own page links."""
    found = [(name, int(number)) for name, number in _PAGE.findall(html)]
    if not found:
        return []
    last = min(max(number for _, number in found), MAX_PAGES)
    return [f"{TABLE}?{found[0][0]}={number}" for number in range(2, last + 1)]


def current_rows(rows: list[Row]) -> list[Row]:
    """The newest edition of each document, in the table's order."""
    newest: dict[str, Row] = {}
    for row in rows:
        if row.number in _REPLACED or _BROCHURE.search(row.title):
            continue
        held = newest.get(row.subject.lower())
        if held is None or (row.date, row.number) > (held.date, held.number):
            newest[row.subject.lower()] = row
    return list(newest.values())


def file_name(row: Row) -> str:
    """A readable name from the title; NSA's own names are often codes or "... - Copy.pdf"."""
    subject = row.subject.replace("’", "").replace("'", "").replace("U.S.", "US")
    stem = re.sub(r"[^A-Za-z0-9]+", "-", subject).strip("-")
    if len(stem) > MAX_NAME:
        stem = stem[:MAX_NAME].rsplit("-", 1)[0]
    return sanitize_filename(stem + Path(urlparse(row.url).path).suffix.lower())


def new_document(row: Row) -> DocumentEntry:
    name = file_name(row)
    return DocumentEntry(
        id=f"{CATALOG_KEY}/{Path(name).stem.lower()}",
        title=row.title,
        filename=name,
        url=row.address,
        section=row.section,
    )


def read_table() -> tuple[list[Row], int, int]:
    """Every page of the table: ``(rows, pages missed, pages in all)``."""
    html, _ = read_page(TABLE)
    rows, missed = table_rows(html), 0
    others = page_addresses(html)
    for number, address in enumerate(others, 1):
        progress.check_cancel()
        progress.reading(number, len(others) + 1)
        try:
            found = table_rows(read_page(address)[0])
        except FetchError:
            found = []
        rows += found
        missed += not found
    return rows, missed, len(others) + 1


def read_listing(catalog_docs: tuple[DocumentEntry, ...]) -> Listing:
    names = frozenset(d.filename.lower() for d in catalog_docs)
    try:
        rows, missed, pages = read_table()
    except FetchError:  # reported when the page itself is read
        return Listing(documents=catalog_docs, names=frozenset(), live=frozenset())
    if not rows:
        return Listing(
            documents=catalog_docs,
            names=names,
            live=frozenset(),
            notice=(
                f"The document table at {TABLE} could not be understood, so the source "
                f"catalog's list was used. Newer documents may exist."
            ),
        )
    by_number = {document_number(d.url): d for d in catalog_docs}
    by_name = {d.filename.lower(): d for d in catalog_docs}
    documents: dict[str, DocumentEntry] = {}
    for row in current_rows(rows):
        # A new edition can have a new number; then its title, and so its name, is the same.
        known = by_number.get(row.number) or by_name.get(file_name(row).lower())
        entry = replace(known, url=row.address) if known else new_document(row)
        if entry.filename.lower() in documents:  # two long titles, cut to the same name
            stem = f"{Path(entry.filename).stem}-{row.number}"
            entry = replace(
                entry,
                id=f"{CATALOG_KEY}/{stem.lower()}",
                filename=stem + Path(entry.filename).suffix,
            )
        documents[entry.filename.lower()] = entry
    live = frozenset(documents)
    rest = [d for d in catalog_docs if d.filename.lower() not in live]
    return Listing(
        documents=(*documents.values(), *rest),
        names=live | names if missed else live,
        live=live,
        notice=(
            f"{missed} of the {pages} pages of NSA's table could not be read, so the source "
            f"catalog's list was used for them. Newer documents may exist."
            if missed
            else ""
        ),
    )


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
        lambda _url, _text: False,  # the table supplies the documents, see read_listing()
        read_listing=read_listing,
        dry_run=dry_run,
        force=force,
        state=state,
    )
