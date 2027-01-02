"""FBI CJIS Security Policy, its Requirements Companion Document and use cases.

Source (surveyed 01.01.2027, version 6.1): the FBI's CJIS Security Policy Resource Center.
It links the current policy by version and date; the two companions keep one address for
every version. All are saved under fixed names, so a new version replaces the old one. The
policy's version is added to the companions' addresses as "#v6-1" (never sent to the site),
so they are fetched again together with the policy.
"""

from __future__ import annotations

import re
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Optional
from urllib.parse import urldefrag

from regretriever.catalog import DocumentEntry

from .base import DownloadResult, FetchError
from .pages import Listing, find_links, read_page, run_page_capture

if TYPE_CHECKING:
    from regretriever.state import StateFile

CATALOG_KEY = "cjis"
CENTER = "https://le.fbi.gov/cjis-division/cjis-security-policy-resource-center"
POLICY = "CJIS-Security-Policy.pdf"

_POLICY_LINK = re.compile(
    r"/cjis_security_policy_(v\d+(?:-\d+)*)_(\d{8})[^/]*\.pdf$", re.IGNORECASE
)


def keep(_url: str, _text: str) -> bool:
    """The page's links are viewer pages or carry a version; read_listing() handles them."""
    return False


def current_policy(html: str, page_url: str = CENTER) -> Optional[tuple[str, str]]:
    """``(url, version)`` of the newest policy the Resource Center links."""
    found = []
    for url, _text in find_links(html, page_url, lambda u, _t: bool(_POLICY_LINK.search(u))):
        match = _POLICY_LINK.search(url)
        if match:
            found.append((match[2], url, match[1].lower()))
    return max(found)[1:] if found else None


def read_listing(catalog_docs: tuple[DocumentEntry, ...]) -> Listing:
    names = frozenset(d.filename.lower() for d in catalog_docs)
    problem = "no policy is linked there"
    policy = None
    try:
        policy = current_policy(*read_page(CENTER))
    except FetchError as exc:
        problem = str(exc)
    if policy is None:
        return Listing(
            documents=catalog_docs,
            names=names,
            live=frozenset(),
            notice=(
                f"Could not find the current CJIS Security Policy at {CENTER}, so the source "
                f"catalog's address was used. A newer version may exist. ({problem})"
            ),
        )
    url, version = policy
    documents = tuple(
        replace(d, url=url if d.filename == POLICY else f"{urldefrag(d.url)[0]}#{version}")
        for d in catalog_docs
    )
    return Listing(documents=documents, names=names, live=names)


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
