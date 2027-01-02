"""Tests for NIST OSCAL and OWASP ASVS (TASK-143): the current release, and safe fallbacks."""

from __future__ import annotations

import json

import pytest

from regretriever.catalog import _load_bundled
from regretriever.downloaders import nist_oscal as oscal
from regretriever.downloaders import owasp_asvs as asvs
from regretriever.downloaders.base import FetchError


def _docs(key):
    return _load_bundled().framework(key).documents


def _tree(*paths):
    return json.dumps({"tree": [{"path": p} for p in paths]})


def _fail(session, url, **_k):
    raise FetchError(url, "HTTP 503", 503)


# --- NIST OSCAL -----------------------------------------------------------------------

CATALOG_53 = "NIST_SP-800-53_rev5_catalog.json"
TREE = _tree(
    "nist.gov/SP800-53/rev4/json/NIST_SP-800-53_rev4_catalog.json",
    f"nist.gov/SP800-53/rev5/json/{CATALOG_53}",
    "nist.gov/SP800-53/rev5/json/NIST_SP-800-53_rev5_catalog-min.json",
    "nist.gov/SP800-53/rev5/xml/NIST_SP-800-53_rev5_catalog.xml",
    "nist.gov/SP800-171/rev10/json/NIST_SP800-171_rev10_catalog.json",
    "nist.gov/SP800-171/rev3/json/NIST_SP800-171_rev3_catalog.json",
    "examples/catalog/json/basic-catalog.json",
)


@pytest.fixture
def github(monkeypatch):
    def use(final=f"https://github.com/{oscal.REPO}/releases/tag/v9.1.0", tree=TREE):
        asked = []
        monkeypatch.setattr(oscal, "fetch_page", lambda _s, _url, **_k: ("", final))
        monkeypatch.setattr(oscal, "fetch_text", lambda _s, url, **_k: asked.append(url) or tree)
        return oscal.read_listing(_docs("nist-oscal")), asked

    return use


@pytest.mark.unit
def test_oscal_keeps_the_newest_revision_as_readable_json():
    assert set(oscal.current_files(TREE)) == {CATALOG_53, "NIST_SP800-171_rev10_catalog.json"}


@pytest.mark.unit
def test_oscal_reads_the_files_of_the_current_release(github):
    listing, asked = github()
    assert "/v9.1.0?" in asked[0]
    docs = {d.filename: d for d in listing.documents}
    known = docs[CATALOG_53]
    assert known.url == f"{oscal.RAW}/v9.1.0/nist.gov/SP800-53/rev5/json/{CATALOG_53}"
    assert known.title.startswith("SP 800-53 Rev. 5 controls")  # from the catalog
    new = docs["NIST_SP800-171_rev10_catalog.json"]
    assert new.title == "NIST SP800-171 rev10 catalog (OSCAL)"
    assert len(docs) == 2 and listing.live == listing.names and not listing.notice


@pytest.mark.unit
@pytest.mark.parametrize(
    "answers",
    [
        {"final": f"https://github.com/{oscal.REPO}/releases"},  # no release named
        {"tree": '{"message": "API rate limit exceeded"}'},
        {"tree": _tree("README.md")},
        {"tree": "<html>"},
    ],
)
def test_oscal_falls_back_to_the_catalog_and_says_so(github, answers):
    listing, _asked = github(**answers)
    assert listing.documents == _docs("nist-oscal")
    assert not listing.live and "newer release may exist" in listing.notice


@pytest.mark.unit
def test_oscal_survives_github_being_down(monkeypatch):
    monkeypatch.setattr(oscal, "fetch_page", _fail)
    assert oscal.read_listing(_docs("nist-oscal")).documents == _docs("nist-oscal")


# --- OWASP ASVS -----------------------------------------------------------------------


def _link(version, folder="5.0", lang="en"):
    return f"* [PDF]({asvs.REPO}/raw/v{version}/{folder}/{asvs.STEM}_{version}_{lang}.pdf)\n"


@pytest.mark.unit
def test_asvs_follows_the_newest_stable_english_version(monkeypatch):
    readme = _link("5.0.9") + _link("5.0.10") + _link("6.0.0", "6.0", "fr")
    monkeypatch.setattr(asvs, "fetch_text", lambda *_a, **_k: readme)
    listing = asvs.read_listing(_docs("owasp-asvs"))
    docs = {d.filename: d for d in listing.documents}
    assert docs[f"{asvs.STEM}_en.pdf"].url == (
        f"{asvs.REPO}/raw/v5.0.10/5.0/{asvs.STEM}_5.0.10_en.pdf"
    )
    sheet = docs[f"{asvs.STEM}_en.csv"]
    assert sheet.url == f"{asvs.REPO}/raw/v5.0.10/5.0/docs_en/{asvs.STEM}_5.0.10_en.csv"
    assert sheet.mirrors == (
        f"{asvs.REPO}/releases/download/v5.0.10_release/{asvs.STEM}_5.0.10_en.csv",
    )
    assert len(docs) == 4 and listing.live == listing.names and not listing.notice


@pytest.mark.unit
@pytest.mark.parametrize("fetch", [_fail, lambda *_a, **_k: "no links here"])
def test_asvs_falls_back_to_the_catalog_and_says_so(monkeypatch, fetch):
    monkeypatch.setattr(asvs, "fetch_text", fetch)
    listing = asvs.read_listing(_docs("owasp-asvs"))
    assert listing.documents == _docs("owasp-asvs")
    assert not listing.live and "newer version may exist" in listing.notice


@pytest.mark.unit
def test_asvs_catalog_addresses_match_what_the_readme_gives():
    urls = asvs.current_urls(_link("5.0.0"))
    for doc in _docs("owasp-asvs"):
        assert doc.urls == urls[doc.filename.rsplit(".", 1)[1]]
