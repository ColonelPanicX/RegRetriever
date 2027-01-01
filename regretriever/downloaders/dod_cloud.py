"""DoD cloud: the Cloud Computing SRG, DISA's cloud authorization guides, DoD CIO cloud guidance.

Sources (surveyed 01.01.2027):

1. DISA's DCCS Document Library, https://www.cyber.mil/dccs/dccs-documents/. It holds the
   Cloud Computing SRG (one ZIP: Cloud Service Provider SRG, Mission Owner overview and
   STIGs, revision history) and the guides for getting a cloud service authorized. The
   table loads from a background data call, so a browser is needed to read it. DISA gives
   each entry a lasting file number ("File-0246"), while addresses change with every
   release and superseded releases stay online. So entries are matched to the catalog by
   file number (the end of the catalog id) and saved under the catalog's fixed name: a new
   release replaces the old one.
2. The DoD CIO library, https://dowcio.war.gov/Library/: cloud security playbooks, CNAP
   reference design, strategies and memos. Refuses plain HTTP; the browser fallback works.

Left out: DISA's blank request forms (change, extension, IATT, end of life), which hold no
requirements; its archive of superseded documents; the DevSecOps reference designs
(framework dod-devsecops); and the FedRAMP equivalency memo (framework cmmc).
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, Optional
from urllib.parse import quote, unquote, urlparse

from regretriever.catalog import DocumentEntry

from .base import DownloadResult
from .cmmc import TWIN_HOSTS, twin
from .pages import Listing, filename_for, is_document_url, page_data, run_page_capture

if TYPE_CHECKING:
    from regretriever.state import StateFile

CATALOG_KEY = "dod-cloud"
SUBDIR = "dod-cloud"
DISA_LIBRARY = "https://www.cyber.mil/dccs/dccs-documents/"
DISA_SECTION = "DISA"
DISA_HOST = "dl.dod.cyber.mil"

_CLOUD_WORDS = ("cloud", "cnap")
_OTHER_FRAMEWORKS = ("devsecops", "refdesigncloudgithub", "equivalency")


def keep(url: str, _text: str) -> bool:
    """Cloud documents in the DoD CIO library that no other framework already covers."""
    parts = urlparse(url)
    path = unquote(parts.path).lower()
    if parts.netloc.lower() not in TWIN_HOSTS or not is_document_url(url):
        return False
    name = Path(path).name
    return (
        "/documents/" in path
        and any(w in name for w in _CLOUD_WORDS)
        and not any(w in name for w in _OTHER_FRAMEWORKS)
    )


def table_rows(body: str) -> list[dict[str, Any]]:
    """The document rows in one of the library page's data replies, if it holds any."""
    data = json.loads(body)
    rows = data.get("returnValue") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        return []
    return [
        r
        for r in rows
        if isinstance(r, dict)
        and r.get("Name")
        and r.get("FileName")
        and urlparse(str(r.get("DownloadLink"))).netloc.lower() == DISA_HOST
        and "request form" not in str(r["FileName"]).lower()
    ]


def merge_table(rows: list[dict[str, Any]], catalog_docs: tuple[DocumentEntry, ...]) -> Listing:
    """DISA's current documents, named and titled by the catalog where it knows them."""
    known = {d.id: d for d in catalog_docs if d.section == DISA_SECTION}
    others = tuple(d for d in catalog_docs if d.section != DISA_SECTION)
    if not rows:
        return Listing(
            documents=catalog_docs,
            names=frozenset(d.filename.lower() for d in known.values()),
            live=frozenset(),
            notice=(
                f"Could not read DISA's cloud document library ({DISA_LIBRARY}), so its "
                f"documents came from the source catalog. A newer release may exist."
            ),
        )
    current: dict[str, DocumentEntry] = {}
    for row in rows:
        doc_id = f"{CATALOG_KEY}/{str(row['Name']).lower()}"
        url = quote(str(row["DownloadLink"]), safe=":/()%")
        listed = known.get(doc_id)
        if listed is None:
            current[doc_id] = DocumentEntry(
                id=doc_id,
                title=str(row["FileName"]),
                filename=filename_for(url),
                url=url,
                section=DISA_SECTION,
            )
            continue
        # Same document, perhaps a new release, perhaps now another file type.
        name = Path(listed.filename).stem + Path(urlparse(url).path).suffix.lower()
        current[doc_id] = replace(listed, filename=name, url=url, mirrors=())
    gone = [d.title for i, d in known.items() if i not in current]
    names = frozenset(d.filename.lower() for d in current.values())
    return Listing(
        documents=(*current.values(), *others),
        names=names,
        live=names,
        notice=(
            f"No longer in DISA's cloud document library: {', '.join(gone)}. "
            f"Remove them from the catalog."
            if gone
            else ""
        ),
    )


def read_listing(catalog_docs: tuple[DocumentEntry, ...]) -> Listing:
    return merge_table(page_data(DISA_LIBRARY, table_rows), catalog_docs)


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
        mirrors_for=twin,
        read_listing=read_listing,
        dry_run=dry_run,
        force=force,
        state=state,
    )
