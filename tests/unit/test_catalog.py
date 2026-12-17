"""Unit tests for regretriever.catalog and the catalog-driven download helpers."""

import copy
import json
from pathlib import Path

import pytest

from regretriever import catalog as catalog_mod
from regretriever.catalog import (
    SCHEMA_VERSION,
    Catalog,
    CatalogError,
    DocumentEntry,
    _newest,
    load_catalog,
    parse_catalog,
)
from regretriever.downloaders import SERVICES_BY_KEY
from regretriever.downloaders import base as base_mod

CORE_KEYS = {
    "nist-finals",
    "nist-drafts",
    "nist-privacy",
    "fedramp",
    "cmmc",
    "disa",
    "cisa-bod",
    "cisa-ed",
    "cisa-zt",
    "cisa-kev",
}

_VALID_RAW: dict = {
    "schema_version": SCHEMA_VERSION,
    "updated": "2026-12-09",
    "frameworks": {
        "demo": {
            "publisher": "Example Agency",
            "source_page": "https://example.gov/docs",
            "discovery": "none",
            "documents": [
                {
                    "id": "demo/guide",
                    "title": "Demo Guide",
                    "filename": "demo-guide.pdf",
                    "url": "https://example.gov/demo-guide.pdf",
                    "mirrors": ["https://mirror.example.org/demo-guide.pdf"],
                    "verified": "2026-12-01",
                }
            ],
        }
    },
}


def _raw(**changes) -> dict:
    raw = copy.deepcopy(_VALID_RAW)
    raw.update(changes)
    return raw


def _doc_raw(raw: dict) -> dict:
    return raw["frameworks"]["demo"]["documents"][0]


@pytest.fixture(autouse=True)
def _fresh_catalog():
    load_catalog.cache_clear()
    yield
    load_catalog.cache_clear()


# ---------------------------------------------------------------------------
# Bundled catalog
# ---------------------------------------------------------------------------


@pytest.mark.unit
def test_bundled_catalog_is_valid_and_covers_core_frameworks():
    cat = catalog_mod._load_bundled()
    assert cat.schema_version == SCHEMA_VERSION
    assert CORE_KEYS <= set(cat.frameworks)


@pytest.mark.unit
def test_every_catalog_framework_is_a_registered_service():
    cat = catalog_mod._load_bundled()
    assert set(cat.frameworks) <= set(SERVICES_BY_KEY)


@pytest.mark.unit
def test_bundled_catalog_uses_https_everywhere():
    cat = catalog_mod._load_bundled()
    for source in cat.frameworks.values():
        assert source.source_page.startswith("https://")
        for doc in source.documents:
            assert all(u.startswith("https://") for u in doc.urls)


# ---------------------------------------------------------------------------
# parse_catalog()
# ---------------------------------------------------------------------------


@pytest.mark.unit
def test_parse_valid_catalog():
    cat = parse_catalog(_raw())
    source = cat.framework("demo")
    assert source.publisher == "Example Agency"
    doc = source.documents[0]
    assert doc.urls == (
        "https://example.gov/demo-guide.pdf",
        "https://mirror.example.org/demo-guide.pdf",
    )
    assert doc.fetch == "http"
    assert source.verified == "2026-12-01"


@pytest.mark.unit
def test_unknown_framework_raises():
    with pytest.raises(CatalogError, match="not in the source catalog"):
        parse_catalog(_raw()).framework("nope")


@pytest.mark.unit
def test_wrong_schema_version_rejected():
    with pytest.raises(CatalogError, match="schema_version"):
        parse_catalog(_raw(schema_version=SCHEMA_VERSION + 1))


@pytest.mark.unit
@pytest.mark.parametrize(
    "field,value,match",
    [
        ("url", "http://example.gov/plain.pdf", "https"),
        ("filename", "../escape.pdf", "path"),
        ("filename", "sub\\dir.pdf", "path"),
        ("fetch", "carrier-pigeon", "fetch method"),
        ("title", "", "title"),
    ],
)
def test_bad_document_rejected(field, value, match):
    raw = _raw()
    _doc_raw(raw)[field] = value
    with pytest.raises(CatalogError, match=match):
        parse_catalog(raw)


@pytest.mark.unit
def test_bad_mirror_rejected():
    raw = _raw()
    _doc_raw(raw)["mirrors"] = ["ftp://example.gov/x.pdf"]
    with pytest.raises(CatalogError, match="mirror"):
        parse_catalog(raw)


@pytest.mark.unit
def test_duplicate_filename_rejected():
    raw = _raw()
    dup = dict(_doc_raw(raw), id="demo/other")
    raw["frameworks"]["demo"]["documents"].append(dup)
    with pytest.raises(CatalogError, match="duplicate filename"):
        parse_catalog(raw)


@pytest.mark.unit
def test_duplicate_id_rejected():
    raw = _raw()
    dup = dict(_doc_raw(raw), filename="other.pdf")
    raw["frameworks"]["demo"]["documents"].append(dup)
    with pytest.raises(CatalogError, match="duplicate document id"):
        parse_catalog(raw)


@pytest.mark.unit
def test_probe_needs_probe_base():
    raw = _raw()
    raw["frameworks"]["demo"]["discovery"] = "probe"
    with pytest.raises(CatalogError, match="probe_base"):
        parse_catalog(raw)


# ---------------------------------------------------------------------------
# Choosing between copies
# ---------------------------------------------------------------------------


def _cat(updated: str, origin: str) -> Catalog:
    return Catalog(schema_version=SCHEMA_VERSION, updated=updated, frameworks={}, origin=origin)


@pytest.mark.unit
def test_newest_copy_wins():
    assert _newest([_cat("2026-12-01", "bundled"), _cat("2026-12-05", "remote")]).origin == "remote"


@pytest.mark.unit
def test_older_cache_never_overrides_newer_bundled():
    assert _newest([_cat("2026-12-09", "bundled"), _cat("2026-11-01", "cache")]).origin == "bundled"


@pytest.mark.unit
def test_same_date_prefers_downloaded_copy():
    assert _newest([_cat("2026-12-09", "bundled"), _cat("2026-12-09", "cache")]).origin == "cache"


@pytest.mark.unit
def test_offline_uses_bundled_without_network(monkeypatch):
    monkeypatch.setenv("REGRETRIEVER_OFFLINE", "1")

    def _no_network():
        raise AssertionError("network used while offline")

    monkeypatch.setattr(catalog_mod, "_fetch_remote", _no_network)
    monkeypatch.setattr(catalog_mod, "_load_cached", _no_network)
    assert load_catalog().origin == "bundled"


@pytest.mark.unit
def test_newer_cache_is_used(monkeypatch, tmp_path):
    monkeypatch.delenv("REGRETRIEVER_OFFLINE", raising=False)
    cache = tmp_path / "catalog-cache.json"
    raw = json.loads(catalog_mod._BUNDLED.read_text(encoding="utf-8"))
    raw["updated"] = "2099-01-01"
    cache.write_text(json.dumps(raw), encoding="utf-8")
    monkeypatch.setattr(catalog_mod, "_CACHE_FILE", cache)
    monkeypatch.setattr(catalog_mod, "_fetch_remote", lambda: None)
    cat = load_catalog()
    assert cat.origin == "cache"
    assert cat.updated == "2099-01-01"


@pytest.mark.unit
def test_corrupt_cache_falls_back_to_bundled(monkeypatch, tmp_path):
    monkeypatch.delenv("REGRETRIEVER_OFFLINE", raising=False)
    cache = tmp_path / "catalog-cache.json"
    cache.write_text("{not json", encoding="utf-8")
    monkeypatch.setattr(catalog_mod, "_CACHE_FILE", cache)
    monkeypatch.setattr(catalog_mod, "_fetch_remote", lambda: None)
    assert load_catalog().origin == "bundled"


# ---------------------------------------------------------------------------
# Download helpers
# ---------------------------------------------------------------------------


def _doc(**kw) -> DocumentEntry:
    base = dict(
        id="demo/guide",
        title="Demo Guide",
        filename="demo-guide.pdf",
        url="https://example.gov/demo-guide.pdf",
        mirrors=("https://mirror.example.org/demo-guide.pdf",),
    )
    base.update(kw)
    return DocumentEntry(**base)


@pytest.mark.unit
def test_download_document_falls_back_to_mirror(monkeypatch, tmp_path):
    tried: list[str] = []

    def fake_download(session, url, dest, **kw):
        tried.append(url)
        return (url.startswith("https://mirror."), "downloaded" if "mirror" in url else "HTTP 403")

    monkeypatch.setattr(base_mod, "download_file", fake_download)
    ok, msg, url = base_mod.download_document(None, _doc(), tmp_path / "demo-guide.pdf")
    assert ok and msg == "downloaded"
    assert url == "https://mirror.example.org/demo-guide.pdf"
    assert tried == [
        "https://example.gov/demo-guide.pdf",
        "https://mirror.example.org/demo-guide.pdf",
    ]


@pytest.mark.unit
def test_download_document_reports_every_failure(monkeypatch, tmp_path):
    monkeypatch.setattr(base_mod, "download_file", lambda *a, **k: (False, "HTTP 403"))
    ok, msg, url = base_mod.download_document(None, _doc(), tmp_path / "demo-guide.pdf")
    assert not ok
    assert url == "https://example.gov/demo-guide.pdf"
    assert msg.count("HTTP 403") == 2


@pytest.mark.unit
def test_download_document_uses_browser_for_browser_fetch(monkeypatch, tmp_path):
    calls: list[str] = []
    monkeypatch.setattr(
        base_mod,
        "playwright_download_file",
        lambda url, dest, **kw: (calls.append(url) or True, "downloaded"),
    )
    monkeypatch.setattr(base_mod, "download_file", lambda *a, **k: pytest.fail("used plain HTTP"))
    ok, _msg, _url = base_mod.download_document(
        None, _doc(fetch="browser-download", mirrors=()), tmp_path / "x.pdf"
    )
    assert ok and calls == ["https://example.gov/demo-guide.pdf"]


@pytest.mark.unit
def test_run_catalog_documents_dry_run_lists_catalog_files(monkeypatch, tmp_path):
    monkeypatch.setenv("REGRETRIEVER_OFFLINE", "1")
    result = base_mod.run_catalog_documents("cisa-kev", tmp_path, "cisa-kev", dry_run=True)
    assert sorted(result.downloaded) == [
        "known_exploited_vulnerabilities.csv",
        "known_exploited_vulnerabilities.json",
        "known_exploited_vulnerabilities_schema.json",
    ]
    assert not result.errors


@pytest.mark.unit
def test_run_catalog_documents_unknown_framework_is_an_error(monkeypatch, tmp_path):
    monkeypatch.setenv("REGRETRIEVER_OFFLINE", "1")
    result = base_mod.run_catalog_documents("nope", tmp_path, "nope", dry_run=True)
    assert result.errors and "not in the source catalog" in result.errors[0][1]


@pytest.mark.unit
def test_dry_run_existing_file_is_skipped(tmp_path: Path):
    dest = tmp_path / "f.pdf"
    dest.write_bytes(b"%PDF-1.7")
    assert base_mod.dry_run_status(dest, "https://x.gov/f.pdf", False, None) == "skipped"
    assert base_mod.dry_run_status(dest, "https://x.gov/f.pdf", True, None) == "download"
