"""Source catalog: the one place RegRetriever keeps the URLs it retrieves from.

The catalog is a JSON file bundled with the package at ``regretriever/data/catalog.json``.
When online, RegRetriever also checks the copy on GitHub (cached for 24 hours at
``~/.regretriever/catalog-cache.json``) and uses whichever copy is newest, so a broken URL
can be fixed by editing one line of the catalog without shipping a new release.

Set ``REGRETRIEVER_OFFLINE=1`` to skip the GitHub check and use the bundled copy only.

Usage::

    from regretriever.catalog import load_catalog

    source = load_catalog().framework("cisa-kev")
    for doc in source.documents:
        print(doc.filename, doc.urls)   # primary URL first, then mirrors
"""

from __future__ import annotations

import functools
import json
import logging
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional
from urllib.error import URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

log = logging.getLogger(__name__)

SCHEMA_VERSION = 1

CATALOG_URL = (
    "https://raw.githubusercontent.com/ColonelPanicX/RegRetriever/main"
    "/regretriever/data/catalog.json"
)

_CACHE_DIR = Path.home() / ".regretriever"
_CACHE_FILE = _CACHE_DIR / "catalog-cache.json"
_CACHE_TTL_HOURS = 24
_REMOTE_TIMEOUT = 5

_BUNDLED = Path(__file__).parent / "data" / "catalog.json"

# How a document is fetched.
#   http              plain HTTP request
#   browser-download  headless browser; the server sends the file as an attachment
#   browser-navigate  headless browser; the file is captured from the page response
#   page-pdf          the document is a web page: open it in the headless browser and
#                     save it as a PDF (the file name ends in .pdf)
FETCH_METHODS = frozenset({"http", "browser-download", "browser-navigate", "page-pdf"})

# How a framework finds documents beyond the ones listed in the catalog.
#   none     the catalog list is complete
#   scrape   read links from source_page (and any extra_pages); the catalog list is the
#            fallback and is merged with what the pages show
#   listing  crawl a paginated listing at source_page (e.g. NIST publications)
#   probe    guess the current file name from probe_base (e.g. DISA monthly library)
DISCOVERY_METHODS = frozenset({"none", "scrape", "listing", "probe"})


class CatalogError(ValueError):
    """The catalog is malformed, or a requested framework is not in it."""


@dataclass(frozen=True)
class DocumentEntry:
    """One document RegRetriever knows how to retrieve."""

    id: str
    title: str
    filename: str
    url: str
    mirrors: tuple[str, ...] = ()
    fetch: str = "http"
    keywords: tuple[str, ...] = ()
    verified: Optional[str] = None  # ISO date the URL was last confirmed working
    section: Optional[str] = None  # optional grouping within a framework
    # Why a document that is not currently published is still checked on every run
    # (e.g. required by a regulation but taken down by its publisher). A watched
    # document that is missing is reported as a notice, not as an error.
    watch: Optional[str] = None
    page: Optional[str] = None  # the publisher's own page for this document, if it has one

    @property
    def urls(self) -> tuple[str, ...]:
        """Primary URL first, then mirrors, in the order to try them."""
        return (self.url, *self.mirrors)


@dataclass(frozen=True)
class FrameworkSource:
    """Where one framework's documents come from."""

    key: str
    publisher: str
    source_page: str
    discovery: str
    documents: tuple[DocumentEntry, ...] = ()
    probe_base: Optional[str] = None
    extra_pages: tuple[str, ...] = ()  # more pages to read links from, after source_page
    # True: behind a payment, license or login, so the user adds their own copies. The
    # documents are then placeholders, and their URLs say where to get each one.
    supplied: bool = False

    @property
    def verified(self) -> Optional[str]:
        """Oldest verification date among the listed documents, if any are dated."""
        dates = [d.verified for d in self.documents if d.verified]
        return min(dates) if dates else None


@dataclass(frozen=True)
class Catalog:
    """Parsed source catalog."""

    schema_version: int
    updated: str
    frameworks: dict[str, FrameworkSource]
    origin: str = "bundled"  # bundled | cache | remote

    def framework(self, key: str) -> FrameworkSource:
        """Return the source for *key*. Raises CatalogError if it is not in the catalog."""
        try:
            return self.frameworks[key]
        except KeyError:
            raise CatalogError(f"Framework {key!r} is not in the source catalog") from None


# ------------------------------------------------------------------
# Parsing and validation
# ------------------------------------------------------------------


def _check_url(url: Any, where: str) -> str:
    if not isinstance(url, str) or urlparse(url).scheme != "https" or not urlparse(url).netloc:
        raise CatalogError(f"{where}: URL must be an https:// address, got {url!r}")
    return url


def _parse_document(raw: dict, where: str) -> DocumentEntry:
    for field_name in ("id", "title", "filename", "url"):
        if not isinstance(raw.get(field_name), str) or not raw[field_name]:
            raise CatalogError(f"{where}: missing or empty {field_name!r}")
    filename = raw["filename"]
    if "/" in filename or "\\" in filename or filename in (".", ".."):
        raise CatalogError(f"{where}: filename must not contain a path, got {filename!r}")
    watch = raw.get("watch")
    if watch is not None and not isinstance(watch, str):
        raise CatalogError(f"{where}: 'watch' must be a string explaining why, got {watch!r}")
    fetch = raw.get("fetch", "http")
    if fetch not in FETCH_METHODS:
        raise CatalogError(f"{where}: unknown fetch method {fetch!r}")
    return DocumentEntry(
        id=raw["id"],
        title=raw["title"],
        filename=filename,
        url=_check_url(raw["url"], where),
        mirrors=tuple(_check_url(m, f"{where} mirror") for m in raw.get("mirrors", [])),
        fetch=fetch,
        keywords=tuple(str(k) for k in raw.get("keywords", [])),
        verified=raw.get("verified"),
        section=raw.get("section"),
        watch=watch or None,
        page=_check_url(raw["page"], f"{where} page") if raw.get("page") else None,
    )


def parse_catalog(raw: dict, origin: str = "bundled") -> Catalog:
    """Parse and validate a raw catalog dict. Raises CatalogError on any problem."""
    if raw.get("schema_version") != SCHEMA_VERSION:
        raise CatalogError(
            f"Catalog schema_version {raw.get('schema_version')!r} != expected {SCHEMA_VERSION}"
        )
    frameworks: dict[str, FrameworkSource] = {}
    seen_ids: set[str] = set()
    for key, entry in raw.get("frameworks", {}).items():
        where = f"framework {key!r}"
        discovery = entry.get("discovery", "none")
        if discovery not in DISCOVERY_METHODS:
            raise CatalogError(f"{where}: unknown discovery method {discovery!r}")
        docs = []
        filenames: set[str] = set()
        for i, raw_doc in enumerate(entry.get("documents", [])):
            doc = _parse_document(raw_doc, f"{where} document {i}")
            if doc.id in seen_ids:
                raise CatalogError(f"{where}: duplicate document id {doc.id!r}")
            if doc.filename in filenames:
                raise CatalogError(f"{where}: duplicate filename {doc.filename!r}")
            seen_ids.add(doc.id)
            filenames.add(doc.filename)
            docs.append(doc)
        probe_base = entry.get("probe_base")
        if discovery == "probe" and not probe_base:
            raise CatalogError(f"{where}: discovery 'probe' needs a probe_base")
        frameworks[key] = FrameworkSource(
            key=key,
            publisher=str(entry.get("publisher", "")),
            source_page=_check_url(entry.get("source_page"), f"{where} source_page"),
            discovery=discovery,
            documents=tuple(docs),
            supplied=entry.get("supplied") is True,
            probe_base=_check_url(probe_base, f"{where} probe_base") if probe_base else None,
            extra_pages=tuple(
                _check_url(u, f"{where} extra page") for u in entry.get("extra_pages", [])
            ),
        )
    return Catalog(
        schema_version=raw["schema_version"],
        updated=str(raw.get("updated", "")),
        frameworks=frameworks,
        origin=origin,
    )


# ------------------------------------------------------------------
# Loading
# ------------------------------------------------------------------


def _load_bundled() -> Catalog:
    raw = json.loads(_BUNDLED.read_text(encoding="utf-8"))
    return parse_catalog(raw, origin="bundled")


def _load_cached() -> Optional[Catalog]:
    """Return the cached catalog if it is fresh and valid, else None."""
    if not _CACHE_FILE.exists():
        return None
    try:
        age_hours = (datetime.now(timezone.utc).timestamp() - _CACHE_FILE.stat().st_mtime) / 3600
        if age_hours > _CACHE_TTL_HOURS:
            return None
        raw = json.loads(_CACHE_FILE.read_text(encoding="utf-8"))
        return parse_catalog(raw, origin="cache")
    except (json.JSONDecodeError, OSError, CatalogError) as exc:
        log.debug("Catalog cache invalid, ignoring: %s", exc)
        return None


def _fetch_remote() -> Optional[Catalog]:
    """Fetch the catalog from GitHub and cache it. Returns None on any failure."""
    try:
        req = Request(CATALOG_URL, headers={"User-Agent": "RegRetriever/catalog-refresh"})
        with urlopen(req, timeout=_REMOTE_TIMEOUT) as resp:
            raw = json.loads(resp.read().decode("utf-8"))
        catalog = parse_catalog(raw, origin="remote")
        _CACHE_DIR.mkdir(parents=True, exist_ok=True)
        tmp = _CACHE_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(raw, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, _CACHE_FILE)
        return catalog
    except (URLError, OSError, json.JSONDecodeError, CatalogError) as exc:
        log.debug("Catalog remote fetch failed: %s", exc)
        return None


def is_offline() -> bool:
    return os.environ.get("REGRETRIEVER_OFFLINE", "").strip().lower() in {"1", "true", "yes"}


def _newest(candidates: list[Catalog]) -> Catalog:
    """Pick the catalog with the latest ``updated`` date; later candidates win ties."""
    best = candidates[0]
    for cand in candidates[1:]:
        if cand.updated >= best.updated:
            best = cand
    return best


@functools.lru_cache(maxsize=1)
def load_catalog() -> Catalog:
    """Load the source catalog. Never raises unless the bundled copy itself is broken.

    Resolution: the bundled copy is always read; then the cache (if under 24 hours old)
    or, failing that, GitHub (5 second timeout). The newest by ``updated`` date wins, so
    an older cache never overrides a newer bundled copy after an app upgrade.
    The result is cached for the life of the process; call ``load_catalog.cache_clear()``
    to reload.
    """
    candidates = [_load_bundled()]
    if not is_offline():
        newer = _load_cached() or _fetch_remote()
        if newer is not None:
            candidates.append(newer)
    catalog = _newest(candidates)
    log.debug("Using %s catalog (updated %s)", catalog.origin, catalog.updated)
    return catalog
