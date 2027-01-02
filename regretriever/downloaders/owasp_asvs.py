"""OWASP Application Security Verification Standard (ASVS): the current stable version.

Source (surveyed 01.01.2027, ASVS 5.0.0): the README of the OWASP/ASVS repository, which
links the latest stable version. GitHub's "latest release" is not used: since 2026 it is an
automatic preview that OWASP says not to rely on.

The English standard is saved as PDF, Word, CSV and JSON, under fixed names, so a new
version replaces the old one. Left out: translations, the other spellings of the same data
(XML, flat and "legacy" files, CycloneDX) and superseded versions.

License: CC BY-SA 4.0, OWASP Foundation.
"""

from __future__ import annotations

import re
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Optional

from regretriever.catalog import DocumentEntry

from .base import DownloadResult, FetchError, fetch_text
from .pages import Listing, run_page_capture

if TYPE_CHECKING:
    from regretriever.state import StateFile

CATALOG_KEY = "owasp-asvs"
README = "https://raw.githubusercontent.com/OWASP/ASVS/master/README.md"
REPO = "https://github.com/OWASP/ASVS"
STEM = "OWASP_Application_Security_Verification_Standard"

# The English PDF of a version: .../raw/v5.0.0/5.0/<STEM>_5.0.0_en.pdf
_PDF = re.compile(
    rf"{re.escape(REPO)}/raw/v(\d+(?:\.\d+)+)/([\d.]+)/{STEM}_(\d+(?:\.\d+)+)_en\.pdf"
)


def keep(_url: str, _text: str) -> bool:
    """The README's links carry the version in the file name; read_listing() handles them."""
    return False


def current_urls(readme: str) -> dict[str, tuple[str, str]]:
    """``{file type: (url, mirror)}`` for the newest stable version the README links."""
    found = [m.groups() for m in _PDF.finditer(readme) if m[1] == m[3]]
    if not found:
        return {}
    version, folder, _same = max(found, key=lambda f: [int(n) for n in f[0].split(".")])
    urls = {}
    for kind in ("pdf", "docx", "csv", "json"):
        name = f"{STEM}_{version}_en.{kind}"
        place = folder if kind == "pdf" else f"{folder}/docs_en"
        urls[kind] = (
            f"{REPO}/raw/v{version}/{place}/{name}",
            f"{REPO}/releases/download/v{version}_release/{name}",
        )
    return urls


def read_listing(catalog_docs: tuple[DocumentEntry, ...]) -> Listing:
    """The current address of each file, over the catalog's last known one."""
    problem = ""
    urls: dict[str, tuple[str, str]] = {}
    try:
        urls = current_urls(fetch_text(None, README))
    except FetchError as exc:
        problem = f" ({exc})"
    names = frozenset(d.filename.lower() for d in catalog_docs)
    if not urls:
        return Listing(
            documents=catalog_docs,
            names=names,
            live=frozenset(),
            notice=(
                "Could not find the current stable ASVS version, so the source catalog's "
                f"addresses were used. A newer version may exist.{problem}"
            ),
        )
    documents = []
    for doc in catalog_docs:
        url, mirror = urls[Path(doc.filename).suffix.lstrip(".").lower()]
        documents.append(replace(doc, url=url, mirrors=(mirror,)))
    return Listing(documents=tuple(documents), names=names, live=names)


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
