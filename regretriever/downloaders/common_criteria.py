"""Common Criteria (ISO/IEC 15408) and its evaluation methodology (CEM).

Source (surveyed 01.01.2027): the Common Criteria Portal's publications page. CC:2022 is
current. Version 3.1 Release 5 is kept too: the portal's transition policy accepts
evaluations against protection profiles written for it until 12/31/2027. Files whose name
carries a release are saved under fixed names, so a newer release replaces the old one.
"""

from __future__ import annotations

import re
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Optional
from urllib.parse import unquote

from regretriever.catalog import DocumentEntry

from .base import DownloadResult, FetchError
from .pages import Listing, find_links, read_page, run_page_capture

if TYPE_CHECKING:
    from regretriever.state import StateFile

CATALOG_KEY = "common-criteria"
PORTAL = "https://www.commoncriteriaportal.org/cc/index.cfm"

# Our file name -> the portal's, with its release number in groups.
RELEASED: dict[str, "re.Pattern[str]"] = {
    "CC2022-Part-1-Introduction-and-General-Model.pdf": re.compile(r"/CC2022PART1R(\d+)\.pdf$"),
    "CC2022-Part-2-Security-Functional-Components.pdf": re.compile(r"/CC2022PART2R(\d+)\.pdf$"),
    "CC2022-Part-3-Security-Assurance-Components.pdf": re.compile(r"/CC2022PART3R(\d+)\.pdf$"),
    "CC2022-Part-4-Evaluation-Methods-and-Activities.pdf": re.compile(r"/CC2022PART4R(\d+)\.pdf$"),
    "CC2022-Part-5-Predefined-Packages.pdf": re.compile(r"/CC2022PART5R(\d+)\.pdf$"),
    "CEM2022-Evaluation-Methodology.pdf": re.compile(r"/CEM2022R(\d+)\.pdf$"),
    "CC2022-Errata-and-Interpretation.pdf": re.compile(
        r"-v(\d+)_(\d+)-(?:Final-)?Errata_Interpretation_CC_CEM_2022[^/]*\.pdf$"
    ),
}


def keep(_url: str, _text: str) -> bool:
    """The page also links superseded releases; read_listing() picks the current ones."""
    return False


def newest_releases(html: str, page_url: str = PORTAL) -> dict[str, str]:
    """Our file name -> address of the newest release the page links."""
    links = [url for url, _text in find_links(html, page_url, lambda _u, _t: True)]
    newest = {}
    for name, pattern in RELEASED.items():
        found = []
        for url in links:
            match = pattern.search(unquote(url))
            if match:
                found.append((tuple(int(n) for n in match.groups()), url))
        if found:
            newest[name] = max(found)[1]
    return newest


def read_listing(catalog_docs: tuple[DocumentEntry, ...]) -> Listing:
    try:
        newest = newest_releases(*read_page(PORTAL))
    except FetchError:  # reported when the page itself is read
        newest = {}
    live = frozenset(name.lower() for name in newest)
    return Listing(
        documents=tuple(replace(d, url=newest.get(d.filename, d.url)) for d in catalog_docs),
        names=live,
        live=live,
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
