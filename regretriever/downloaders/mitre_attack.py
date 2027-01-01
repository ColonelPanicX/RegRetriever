"""MITRE ATT&CK: the Enterprise, ICS and Mobile knowledge bases and the philosophy papers.

Sources (surveyed 01.01.2027, ATT&CK v20.2), all plain HTTP:

1. STIX 2.1 data: index.json in the mitre-attack/attack-stix-data repository names the
   current version and file of each domain. Read straight from the repository, so GitHub's
   API rate limit does not apply. The release asset of the same version is the mirror.
2. Spreadsheets: the ATT&CK Data & Tools page links one full workbook per domain, built
   by MITRE from the STIX data. Its one-topic workbooks (groups, software, ...) repeat
   sheets of the full one and are skipped.
3. Papers: the Resources page links the ATT&CK philosophy paper and its ICS extension.

Addresses name the version. Files are saved under fixed names, so a new ATT&CK version
replaces the old one. MITRE's terms of use license ATT&CK royalty-free for research,
development and commercial use, with its copyright notice kept.
"""

from __future__ import annotations

import json
import re
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Optional
from urllib.parse import urljoin, urlparse

from regretriever.catalog import DocumentEntry

from .base import DownloadResult, FetchError, fetch_page, fetch_text
from .pages import Listing, run_page_capture

if TYPE_CHECKING:
    from regretriever.state import StateFile

CATALOG_KEY = "mitre-attack"
SUBDIR = "mitre-attack"
STIX_INDEX = "https://raw.githubusercontent.com/mitre-attack/attack-stix-data/master/index.json"
STIX_RELEASES = "https://github.com/mitre-attack/attack-stix-data/releases/download"
TOOLS_PAGE = "https://attack.mitre.org/resources/attack-data-and-tools/"
DOMAINS = ("enterprise", "ics", "mobile")

_STIX_FILE = re.compile(r"/(enterprise|ics|mobile)-attack-[\d.]+\.json$")
_WORKBOOK = re.compile(
    r"href=\"([^\"]+/(enterprise|ics|mobile)-attack-v(\d+(?:\.\d+)*)\.xlsx)\"", re.I
)


def keep(url: str, _text: str) -> bool:
    """The philosophy papers on the Resources page."""
    parts = urlparse(url)
    path = parts.path.lower()
    return (
        parts.netloc.lower() == "attack.mitre.org"
        and path.endswith(".pdf")
        and "philosophy" in path
    )


def _version(text: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", text))


def stix_urls(index: str) -> dict[str, tuple[str, str]]:
    """``{domain: (url, version)}`` for the newest version of each domain in index.json."""
    found: dict[str, tuple[str, str]] = {}
    for collection in json.loads(index)["collections"]:
        newest = max(collection["versions"], key=lambda v: _version(v["version"]))
        match = _STIX_FILE.search(newest["url"])
        if match:
            found[match[1]] = (newest["url"], newest["version"])
    return found


def workbook_urls(html: str) -> dict[str, str]:
    """``{domain: url}`` for the newest full workbook of each domain on the tools page."""
    found: dict[str, tuple[tuple[int, ...], str]] = {}
    for href, domain, version in _WORKBOOK.findall(html):
        candidate = (_version(version), urljoin(TOOLS_PAGE, href))
        found[domain.lower()] = max(found.get(domain.lower(), candidate), candidate)
    return {domain: url for domain, (_v, url) in found.items()}


def read_listing(catalog_docs: tuple[DocumentEntry, ...]) -> Listing:
    """The current address of each data file, over the catalog's last known one."""
    current: dict[str, tuple[str, tuple[str, ...]]] = {}  # file name -> (url, mirrors)
    problems: list[str] = []
    try:
        for domain, (url, version) in stix_urls(fetch_text(None, STIX_INDEX)).items():
            name = f"{domain}-attack.json"
            current[name] = (url, (f"{STIX_RELEASES}/v{version}/{name}",))
    except (FetchError, ValueError, KeyError, TypeError) as exc:
        problems.append(f"{STIX_INDEX}: {exc}")
    try:
        html, _final = fetch_page(None, TOOLS_PAGE)
        for domain, url in workbook_urls(html).items():
            current[f"{domain}-attack.xlsx"] = (url, ())
    except FetchError as exc:
        problems.append(f"{TOOLS_PAGE}: {exc}")

    owned = frozenset(f"{d}-attack{ext}" for d in DOMAINS for ext in (".json", ".xlsx"))
    missing = sorted(owned - set(current))
    notice = ""
    if missing:
        why = f" ({'; '.join(problems)})" if problems else ""
        notice = (
            f"Could not find the current ATT&CK version of {', '.join(missing)}, so the "
            f"source catalog's address was used. A newer version may exist.{why}"
        )
    return Listing(
        documents=tuple(
            (
                replace(d, url=current[d.filename][0], mirrors=current[d.filename][1])
                if d.filename in current
                else d
            )
            for d in catalog_docs
        ),
        names=owned,
        live=frozenset(current),
        notice=notice,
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
        SUBDIR,
        keep,
        read_listing=read_listing,
        dry_run=dry_run,
        force=force,
        state=state,
    )
