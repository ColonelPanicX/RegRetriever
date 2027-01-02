"""Committee on National Security Systems (CNSS): policies, directives and instructions.

Source (surveyed 01.01.2027): the issuance pages of www.cnss.gov. Two things set it apart:

- **Its certificate** comes from the DoD's own authority, which PCs do not trust by default.
  The site is checked against DoD Root CA 6 (data/dod-root-ca-6.pem, from DISA's certificate
  bundle on dl.dod.cyber.mil). That root is used for www.cnss.gov and nothing else, and the
  check is never turned off.
- **Its download links** are made for one visit and stop working after it. So documents are
  known by number and release date: the recorded address is the page that lists the document,
  with "#CNSSI-1253.2022-08-01" added. A new release has a new date and replaces the old file.

Kept: the newest release of every issuance the site offers to the public. Left out: those
marked FOUO (the site gives no public link), an older release whose newer one is not public,
the directive template, memoranda, and working papers.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from importlib import resources
from pathlib import Path
from typing import TYPE_CHECKING, Any, Optional
from urllib.parse import urljoin

import requests
from requests.adapters import HTTPAdapter

from regretriever import progress
from regretriever.catalog import CatalogError, load_catalog

from .base import (
    DownloadResult,
    FetchError,
    destination,
    download_file,
    dry_run_status,
    fetch_text,
    is_current,
)

if TYPE_CHECKING:
    from regretriever.state import StateFile

CATALOG_KEY = "cnss"
SITE = "https://www.cnss.gov"
SECTIONS = ("Policies", "Directives", "Instructions")
ROOT_CERTIFICATE = "dod-root-ca-6.pem"

_NUMBER = re.compile(
    r"^(CNSS[PDI]|NSTISS[PDI]|NTISS[PDI])\b[\s-]*(?:No\.?\s*)?(\d+(?:\.\d+)?[A-Z]?)", re.I
)
_ATTACHMENT = re.compile(r"Attachment\s+(\d+(?:\.\d+)?)", re.I)
_RELEASED = re.compile(r"Release Date:\s*(\d\d/\d\d/\d{4})")


@dataclass(frozen=True)
class Issuance:
    """One row of an issuance page."""

    section: str
    number: str  # "CNSSI-1253F-Attachment-6"
    title: str
    released: str  # ISO date
    link: str  # this visit's download link, or "" if not public

    @property
    def filename(self) -> str:
        return f"{self.number}.pdf"

    @property
    def address(self) -> str:
        return f"{page_address(self.section)}#{self.number}.{self.released}"


def page_address(section: str) -> str:
    return f"{SITE}/CNSS/issuances/{section}.cfm"


class _DodTrust(HTTPAdapter):
    """Checks the site's certificate against the DoD root instead of the PC's usual list."""

    def send(self, request: Any, *args: Any, **kwargs: Any) -> requests.Response:
        with resources.as_file(resources.files("regretriever") / "data" / ROOT_CERTIFICATE) as pem:
            kwargs["verify"] = str(pem)
            return super().send(request, *args, **kwargs)


def open_session() -> requests.Session:
    session = requests.Session()
    session.mount(f"{SITE}/", _DodTrust())
    return session


def issuance_number(name: str, title: str) -> str:
    """One spelling for "CNSSP 11", "CNSSP-11" and "CNSSI 1253F, Attachment 2"; "" if none."""
    match = _NUMBER.match(name.strip())
    if match is None:
        return ""
    number = f"{match[1].upper()}-{match[2].upper()}"
    attachment = _ATTACHMENT.search(f"{name} {title}")
    return f"{number}-Attachment-{attachment[1]}" if attachment else number


def read_rows(html: str, section: str) -> list[Issuance]:
    from bs4 import BeautifulSoup

    rows = []
    for row in BeautifulSoup(html, "html.parser").find_all("tr"):
        name_tag, title_tag = (
            row.find(attrs={"itemprop": "name"}),
            row.find(attrs={"itemprop": "description"}),
        )
        released = _RELEASED.search(row.get_text(" ", strip=True))
        if name_tag is None or released is None:
            continue
        name = " ".join(name_tag.get_text(" ").split())
        title = " ".join(title_tag.get_text(" ").split()) if title_tag else ""
        number = issuance_number(name, title)
        if not number:
            continue
        anchor = row.find("a", href=re.compile(r"openDoc\.cfm"))
        rows.append(
            Issuance(
                section,
                number,
                title or name,
                datetime.strptime(released[1], "%m/%d/%Y").date().isoformat(),
                urljoin(SITE, str(anchor["href"])) if anchor else "",
            )
        )
    return rows


def current_issuances(rows: list[Issuance]) -> list[Issuance]:
    """The newest release of each issuance, if the public may have it."""
    newest: dict[str, Issuance] = {}
    for row in rows:
        held = newest.get(row.number)
        if held is None or row.released > held.released:
            newest[row.number] = row
    return [row for row in newest.values() if row.link]


def run(
    output_dir: Path,
    dry_run: bool = False,
    force: bool = False,
    state: Optional["StateFile"] = None,
) -> DownloadResult:
    result = DownloadResult(framework=CATALOG_KEY)
    session = open_session()
    rows: list[Issuance] = []
    progress.status("Reading the publisher's pages to find the documents")
    for count, section in enumerate(SECTIONS):
        progress.reading(count, len(SECTIONS))
        try:
            rows += read_rows(fetch_text(session, page_address(section)), section)
        except FetchError as exc:
            result.errors.append(("", f"Could not read {page_address(section)}: {exc}"))
    issuances = [i for i in current_issuances(rows) if progress.wanted(i.filename)]
    if not issuances:
        if not result.errors:
            result.errors.append(("", "No documents found on www.cnss.gov"))
        return result

    progress.set_total(len(issuances))
    for item in issuances:
        progress.check_cancel()
        dest = destination(output_dir / CATALOG_KEY, item.filename, state, move=not dry_run)
        entry = state.entry(dest) if state is not None else None
        renewed = bool(entry and entry.get("url") and entry["url"] != item.address)
        if dry_run:
            status = dry_run_status(dest, item.address, force or renewed, state)
            (result.skipped if status == "skipped" else result.downloaded).append(item.filename)
            continue
        if is_current(dest, item.address, force or renewed, state):
            result.skipped.append(item.filename)
            progress.file_done(item.filename, "skipped")
            continue
        ok, msg = download_file(session, item.link, dest, force=True, browser_fallback=False)
        if ok:
            result.downloaded.append(item.filename)
            if state is not None:
                state.record(dest, item.address)
        else:
            result.errors.append((item.filename, msg, page_address(item.section)))
        progress.file_done(item.filename, "downloaded" if ok else "failed")

    _report_withdrawn(result, {i.filename for i in current_issuances(rows)})
    return result


def _report_withdrawn(result: DownloadResult, offered: set[str]) -> None:
    """Say which catalog documents the site no longer offers (only if it was read whole)."""
    if any(not error[0] for error in result.errors):
        return
    try:
        listed = load_catalog().framework(CATALOG_KEY).documents
    except CatalogError:
        return
    gone = [d.title for d in listed if d.filename not in offered]
    if gone:
        result.notices.append(f"No longer offered by www.cnss.gov: {', '.join(gone)}")
