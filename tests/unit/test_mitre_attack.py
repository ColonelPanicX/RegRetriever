"""Tests for MITRE ATT&CK (TASK-143): finding the current version, falling back safely."""

from __future__ import annotations

import json

import pytest

from regretriever.catalog import _load_bundled
from regretriever.downloaders import mitre_attack as mitre
from regretriever.downloaders.base import FetchError

RAW = "https://raw.githubusercontent.com/mitre-attack/attack-stix-data/master"
BOOKS = "/docs/attack-excel-files"


def _collection(domain: str, *versions: str) -> dict:
    return {
        "versions": [
            {"version": v, "url": f"{RAW}/{domain}-attack/{domain}-attack-{v}.json"}
            for v in versions
        ]
    }


INDEX = json.dumps(
    {
        "collections": [
            _collection("enterprise", "9.0", "21.0", "20.2"),
            _collection("ics", "20.2"),
            _collection("mobile", "20.2"),
        ]
    }
)
PAGE = "".join(
    f'<a href="{BOOKS}/v{v}/{d}-attack/{d}-attack-v{v}{topic}.xlsx">x</a>'
    for d in mitre.DOMAINS
    for v in ("9.0", "21.0")
    for topic in ("", "-groups")
)


def _docs():
    return _load_bundled().framework("mitre-attack").documents


@pytest.fixture
def sites(monkeypatch):
    def use(index=INDEX, page=PAGE):
        def answer(value):
            def reply(session, url, **_k):
                if value is None:
                    raise FetchError(url, "HTTP 503", 503)
                return value

            return reply

        monkeypatch.setattr(mitre, "fetch_text", answer(index))
        monkeypatch.setattr(mitre, "fetch_page", answer(None if page is None else (page, "")))
        return mitre.read_listing(_docs())

    return use


@pytest.mark.unit
def test_newest_version_is_by_number_not_order_or_text():
    assert mitre.stix_urls(INDEX)["enterprise"] == (
        f"{RAW}/enterprise-attack/enterprise-attack-21.0.json",
        "21.0",
    )
    books = mitre.workbook_urls(PAGE)
    assert set(books) == set(mitre.DOMAINS)
    assert books["ics"] == f"https://attack.mitre.org{BOOKS}/v21.0/ics-attack/ics-attack-v21.0.xlsx"


@pytest.mark.unit
def test_listing_updates_addresses_under_fixed_names(sites):
    listing = sites()
    by_name = {d.filename: d for d in listing.documents}
    assert set(by_name) == {d.filename for d in _docs()}
    stix = by_name["enterprise-attack.json"]
    assert stix.url.endswith("enterprise-attack-21.0.json")
    assert stix.mirrors == (f"{mitre.STIX_RELEASES}/v21.0/enterprise-attack.json",)
    assert listing.live == listing.names and len(listing.names) == 6
    assert listing.notice == ""


@pytest.mark.unit
@pytest.mark.parametrize("index", [None, "not json", "{}", "[]"])
def test_one_source_down_keeps_the_other_live(sites, index):
    listing = sites(index=index)
    assert listing.live == {f"{d}-attack.xlsx" for d in mitre.DOMAINS}
    assert "enterprise-attack.json" in listing.notice
    stix = next(d for d in listing.documents if d.filename == "enterprise-attack.json")
    assert stix in _docs()  # the catalog's own entry


@pytest.mark.unit
def test_redesigned_tools_page_is_reported(sites):
    listing = sites(page="<html></html>")
    assert "ics-attack.xlsx" in listing.notice
    assert listing.live == {f"{d}-attack.json" for d in mitre.DOMAINS}


@pytest.mark.unit
def test_filter_keeps_only_the_philosophy_papers():
    docs = "https://attack.mitre.org/docs/"
    assert mitre.keep(docs + "ATTACK_Design_and_Philosophy_March_2020.pdf", "")
    assert not mitre.keep(docs + "attack_roadmap_2024_april.pdf", "")
    assert not mitre.keep("https://example.org/philosophy.pdf", "")
