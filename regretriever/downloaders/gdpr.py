"""EU General Data Protection Regulation (Regulation (EU) 2016/679) and its procedures.

Source (surveyed 01.01.2027): the EU Publications Office, which holds the files behind
EUR-Lex (EUR-Lex itself puts a browser check in front of them). The consolidated text, with
corrections and later amendments worked in, is replaced when the Office publishes a newer
one; the version as adopted does not change.
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Optional
from urllib.parse import urlencode

import requests

from regretriever.catalog import DocumentEntry

from .base import USER_AGENT, DownloadResult, FetchError, fetch_text
from .pages import Listing, run_page_capture

if TYPE_CHECKING:
    from regretriever.state import StateFile

CATALOG_KEY = "gdpr"
CONSOLIDATED = "GDPR-Consolidated.pdf"
OFFICE = "https://publications.europa.eu"

_QUERY = """PREFIX cdm: <http://publications.europa.eu/ontology/cdm#>
SELECT DISTINCT ?c WHERE {
  ?w cdm:act_consolidated_consolidates_resource_legal ?b .
  ?b cdm:resource_legal_id_celex "32016R0679"^^<http://www.w3.org/2001/XMLSchema#string> .
  ?w cdm:resource_legal_id_celex ?c }"""


def keep(_url: str, _text: str) -> bool:
    """Nothing to collect from EUR-Lex pages; read_listing() asks the Publications Office."""
    return False


def newest_version() -> str:
    """CELEX number of the newest consolidated text, e.g. ``02016R0679-20160504``."""
    query = urlencode({"query": _QUERY, "format": "application/sparql-results+json"})
    url = f"{OFFICE}/webapi/rdf/sparql?{query}"
    try:
        rows = json.loads(fetch_text(requests.Session(), url))["results"]["bindings"]
        return max(v for v in (r["c"]["value"] for r in rows) if v.startswith("02016R0679-"))
    except (ValueError, KeyError, TypeError) as exc:
        raise FetchError(url, "unexpected answer from the EU Publications Office") from exc


def pdf_address(celex: str) -> str:
    """Address of the English PDF of *celex*, ending in "#<celex>" to record the version."""
    url = f"{OFFICE}/resource/celex/{celex}"
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/pdf;type=pdfa1a, application/pdf;type=pdfa2a",
        "Accept-Language": "eng",
    }
    try:
        with requests.get(url, headers=headers, timeout=30, stream=True) as resp:
            if resp.status_code != 200 or "pdf" not in resp.headers.get("Content-Type", ""):
                raise FetchError(url, f"HTTP {resp.status_code}, no PDF", resp.status_code)
            return resp.url.replace("http://", "https://", 1) + f"#{celex}"
    except requests.RequestException as exc:
        raise FetchError(url, str(exc)) from exc


def read_listing(catalog_docs: tuple[DocumentEntry, ...]) -> Listing:
    names = frozenset(d.filename.lower() for d in catalog_docs)
    documents = list(catalog_docs)
    try:
        celex = newest_version()
        for i, doc in enumerate(documents):
            if doc.filename == CONSOLIDATED and not doc.url.endswith(f"#{celex}"):
                documents[i] = replace(doc, url=pdf_address(celex))
    except FetchError as exc:
        return Listing(
            documents=catalog_docs,
            names=names,
            live=frozenset(),
            notice=(
                f"Could not ask the EU Publications Office for a newer consolidated GDPR, so "
                f"the source catalog's version was used. ({exc})"
            ),
        )
    return Listing(documents=tuple(documents), names=names, live=frozenset({CONSOLIDATED.lower()}))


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
