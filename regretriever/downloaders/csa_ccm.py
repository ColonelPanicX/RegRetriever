"""CSA Cloud Controls Matrix (CCM) and its questionnaire (CAIQ).

Source (surveyed 01.01.2027, version 4.1): the Cloud Security Alliance. Two bundles need no
account: the spreadsheets with the implementation guidelines, and the machine-readable
files. Others (auditing guidelines, AI Controls Matrix) need a login and are not fetched.

A download address stays the same when CSA replaces the file behind it, but redirects to a
numbered upload. That number is added to the recorded address ("#upload-68180", never sent
to the site), so a replaced file is downloaded again.
"""

from __future__ import annotations

import base64
import json
import re
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Optional
from urllib.parse import urldefrag

import requests

from regretriever.catalog import DocumentEntry

from .base import DownloadResult, FetchError, browser_headers
from .pages import Listing, find_links, read_page, run_page_capture

if TYPE_CHECKING:
    from regretriever.state import StateFile

CATALOG_KEY = "csa-ccm"
RESEARCH = "https://cloudsecurityalliance.org/research/cloud-controls-matrix"
DOWNLOADS = "https://cloudsecurityalliance.org/download/artifacts/"
MATRIX = "CSA-CCM-and-CAIQ-Bundle.zip"

_MATRIX_PAGE = re.compile(r"/artifacts/(cloud-controls-matrix-v(\d+)(?:-(\d+))?)/?$")
_UPLOAD = re.compile(r"/blobs/redirect/([A-Za-z0-9_=-]+?)(?:--|/)")


def keep(_url: str, _text: str) -> bool:
    """The links lead to article pages; read_listing() finds the files."""
    return False


def newest_matrix(html: str, page_url: str = RESEARCH) -> Optional[str]:
    """Download address of the newest CCM version the research page links."""
    found = []
    for url, _text in find_links(html, page_url, lambda u, _t: bool(_MATRIX_PAGE.search(u))):
        match = _MATRIX_PAGE.search(url)
        if match:
            found.append((int(match[2]), int(match[3] or 0), match[1]))
    return DOWNLOADS + max(found)[2] if found else None


def upload_number(location: str) -> Optional[str]:
    """The upload a download address redirects to, or None if there is none to read."""
    match = _UPLOAD.search(location)
    if not match:
        return None
    try:
        token = match[1] + "=" * (-len(match[1]) % 4)
        return str(int(json.loads(base64.urlsafe_b64decode(token))["_rails"]["data"]))
    except (ValueError, KeyError, TypeError):
        return None


def current_address(url: str) -> Optional[str]:
    """*url* with the number of the upload now behind it."""
    try:
        resp = requests.head(url, headers=browser_headers(), timeout=20, allow_redirects=False)
    except requests.RequestException:
        return None
    upload = upload_number(resp.headers.get("Location", ""))
    return f"{url}#upload-{upload}" if upload else None


def read_listing(catalog_docs: tuple[DocumentEntry, ...]) -> Listing:
    try:
        matrix = newest_matrix(*read_page(RESEARCH))
    except FetchError:  # reported when the page itself is read
        matrix = None
    documents, live = [], set()
    for doc in catalog_docs:
        url = matrix if matrix and doc.filename == MATRIX else urldefrag(doc.url)[0]
        address = current_address(url)
        if address:
            live.add(doc.filename.lower())
        documents.append(replace(doc, url=address) if address else doc)
    missed = [d.title for d in catalog_docs if d.filename.lower() not in live]
    return Listing(
        documents=tuple(documents),
        names=frozenset(d.filename.lower() for d in catalog_docs),
        live=frozenset(live),
        notice=(
            f"Could not ask CSA for its current version of: {'; '.join(missed)}. The source "
            f"catalog's address was used."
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
        keep,
        read_listing=read_listing,
        dry_run=dry_run,
        force=force,
        state=state,
    )
