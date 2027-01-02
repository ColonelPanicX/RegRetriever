"""Executive orders on cybersecurity, as published in the Federal Register.

Source (surveyed 01.01.2027): the Federal Register API. It gives each order's official PDF
(on govinfo.gov) and the National Archives' notes on what later happened to it. The catalog
lists the orders. Each run asks for two things:

- the notes of the listed orders: one revoked since is left out, with a notice;
- orders published since the survey whose title is about cybersecurity: they are added.

Left out on purpose: orders that mention cybersecurity only in passing, and revoked ones
(EO 14110 on AI, EO 14141 on AI infrastructure).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any, Optional
from urllib.parse import urlencode

from regretriever.catalog import DocumentEntry

from .base import DownloadResult, FetchError, fetch_text, sanitize_filename
from .pages import Listing, run_page_capture

if TYPE_CHECKING:
    from regretriever.state import StateFile

CATALOG_KEY = "executive-orders"
API = "https://www.federalregister.gov/api/v1/documents"
SURVEYED = "2027-01-01"  # orders up to this date were looked at by hand
FIELDS = ("executive_order_number", "title", "document_number", "pdf_url", "executive_order_notes")

_REVOKED = re.compile(r"^(?:Revoked|Superseded) by:?\s*(.+)$", re.MULTILINE)
_ABOUT_CYBER = re.compile(r"\bcyber|cryptograph|information security", re.IGNORECASE)


def keep(_url: str, _text: str) -> bool:
    """The Federal Register's page is not read for links: the API answers."""
    return False


def number_of(filename: str) -> str:
    """ "EO-14028-Improving....pdf" -> "14028"."""
    match = re.match(r"EO-(\d+)", filename)
    return match[1] if match else ""


def document_number(url: str) -> str:
    """The Federal Register's number in an official PDF address: ".../2021-10460.pdf"."""
    return Path(url).stem


def _ask(address: str) -> list[dict[str, Any]]:
    reply = json.loads(fetch_text(None, address))
    return list(reply.get("results") or [])


def listed_address(docs: tuple[DocumentEntry, ...]) -> str:
    numbers = ",".join(document_number(d.url) for d in docs)
    return f"{API}/{numbers}.json?{urlencode([('fields[]', f) for f in FIELDS])}"


def newer_address() -> str:
    query = [
        ("conditions[type][]", "PRESDOCU"),
        ("conditions[presidential_document_type][]", "executive_order"),
        ("conditions[term]", "cybersecurity"),
        ("conditions[publication_date][gte]", SURVEYED),
        ("per_page", "100"),
        *(("fields[]", f) for f in FIELDS),
    ]
    return f"{API}.json?{urlencode(query)}"


def read_listing(catalog_docs: tuple[DocumentEntry, ...]) -> Listing:
    """The catalog's orders, less those revoked since, plus new ones on cybersecurity."""
    try:
        status = _ask(listed_address(catalog_docs))
        newer = _ask(newer_address())
    except (FetchError, ValueError, AttributeError) as exc:
        return Listing(
            documents=catalog_docs,
            names=frozenset(d.filename.lower() for d in catalog_docs),
            live=frozenset(),
            notice=(
                f"Could not ask the Federal Register about newer or revoked orders, so the "
                f"source catalog's list was used. ({exc})"
            ),
        )
    revoked: dict[str, str] = {}
    for order in status:
        note = _REVOKED.search(order.get("executive_order_notes") or "")
        if note:
            revoked[str(order.get("executive_order_number"))] = note[1].strip()
    documents = [d for d in catalog_docs if number_of(d.filename) not in revoked]
    known = {number_of(d.filename) for d in catalog_docs}
    for order in newer:
        number, title = str(order.get("executive_order_number")), str(order.get("title"))
        if number in known or not order.get("pdf_url") or not _ABOUT_CYBER.search(title):
            continue
        if _REVOKED.search(order.get("executive_order_notes") or ""):
            continue
        known.add(number)
        documents.append(
            DocumentEntry(
                id=f"{CATALOG_KEY}/eo-{number}",
                title=f"EO {number}: {title}",
                filename=f"EO-{number}-{sanitize_filename(title).replace('_', '-')[:80]}.pdf",
                url=str(order["pdf_url"]),
            )
        )
    gone = "; ".join(f"EO {n} (by {by})" for n, by in revoked.items())
    return Listing(
        documents=tuple(documents),
        names=frozenset(d.filename.lower() for d in (*catalog_docs, *documents)),
        live=frozenset(),
        notice=f"Revoked, so no longer downloaded: {gone}" if gone else "",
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
        keep,
        read_listing=read_listing,
        dry_run=dry_run,
        force=force,
        state=state,
    )
