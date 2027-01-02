"""Tests for GovRAMP, CIS Controls, CSA CCM, GDPR and Common Criteria (TASK-143)."""

from __future__ import annotations

import base64
import json

import pytest

from regretriever.catalog import _load_bundled
from regretriever.downloaders import cis_controls, common_criteria, csa_ccm, gdpr, govramp
from regretriever.downloaders.base import FetchError


def _docs(key):
    return _load_bundled().framework(key).documents


def _fail(*_a, **_k):
    raise FetchError("https://example.gov", "HTTP 503", 503)


# --- CIS Controls ---------------------------------------------------------------------


@pytest.mark.unit
def test_cis_keeps_the_documentation_pages():
    base = "https://cas8.docs.cisecurity.org/en/latest/"
    assert cis_controls.keep(base + "source/Controls18/", "")
    assert not cis_controls.keep(base, "")
    assert not cis_controls.keep(base + "source/contributing.rst/", "")
    assert not cis_controls.keep("https://example.org/latest/source/Controls1/", "")
    assert all(cis_controls.keep(d.url, "") for d in _docs("cis-controls"))


# --- GovRAMP --------------------------------------------------------------------------


def _row(title, path):
    return (
        f'<tr><td data-column="document_title"> {title} </td>'
        f'<td><a href="https://govramp.org/hubfs/{path}?hsLang=en"></a></td></tr>'
    )


def _library(monkeypatch, *rows):
    html = "<table>" + "".join(_row(*r) for r in rows) + "</table>"
    monkeypatch.setattr(govramp, "read_page", lambda _u: (html, govramp.LIBRARY))


@pytest.mark.unit
def test_govramp_matches_by_title_adds_new_rows_and_skips_paperwork(monkeypatch):
    _library(
        monkeypatch,
        ("GovRAMP Security Assessment Framework", "Framework%20(May%202027).pdf"),
        ("GovRAMP New Guide – Part 1", "x.pdf"),
        ("GovRAMP Adopted Bylaws", "Bylaws.pdf"),
        ("GovRAMP Steering Committee Charter", "Charter.pdf"),
    )
    listing = govramp.read_listing(_docs("govramp"))
    urls = {d.filename: d.url for d in listing.documents}
    assert urls["GovRAMP-Security-Assessment-Framework.pdf"].endswith("(May%202027).pdf")
    assert "GovRAMP-New-Guide-Part-1.pdf" in urls
    assert len(urls) == len(_docs("govramp")) + 1
    # Only what the table showed is "live"; the rest can be reported as withdrawn.
    assert len(listing.live) == len(listing.names) == 2


@pytest.mark.unit
def test_govramp_falls_back_to_the_catalog(monkeypatch):
    _library(monkeypatch)
    assert "could not be understood" in govramp.read_listing(_docs("govramp")).notice
    monkeypatch.setattr(govramp, "read_page", _fail)
    listing = govramp.read_listing(_docs("govramp"))
    assert listing.documents == _docs("govramp") and not listing.live


@pytest.mark.unit
def test_govramp_catalog_names_match_the_rule():
    assert all(govramp.file_name(d.title, d.url) == d.filename for d in _docs("govramp"))


# --- Common Criteria ------------------------------------------------------------------


@pytest.mark.unit
def test_common_criteria_takes_the_newest_release(monkeypatch):
    names = (
        "CC2022PART1R1.pdf",
        "CC2022PART1R2.pdf",
        "CCPART1V3.1R5.pdf",
        "CCMB-2025-001-v1_2-Errata_Interpretation_CC_CEM_2022.pdf",
        "CCMB-2027-001-v1_10-Errata_Interpretation_CC_CEM_2022.pdf",
        "CCMB-2024-02-001-v1_0-Final-Errata_Interpretation_CC_CEM_2022_Release Candidate.pdf",
    )
    html = "".join(f'<a href="../files/ccfiles/{n}">{n}</a>' for n in names)
    monkeypatch.setattr(common_criteria, "read_page", lambda _u: (html, common_criteria.PORTAL))
    listing = common_criteria.read_listing(_docs("common-criteria"))
    urls = {d.filename: d.url for d in listing.documents}
    assert urls["CC2022-Part-1-Introduction-and-General-Model.pdf"].endswith("PART1R2.pdf")
    assert "v1_10" in urls["CC2022-Errata-and-Interpretation.pdf"]
    assert urls["CC31R5-Part-1-Introduction-and-General-Model.pdf"].endswith("V3.1R5.pdf")
    assert len(listing.live) == 2 and len(urls) == len(_docs("common-criteria"))


@pytest.mark.unit
def test_common_criteria_names_are_in_the_catalog(monkeypatch):
    assert set(common_criteria.RELEASED) <= {d.filename for d in _docs("common-criteria")}
    monkeypatch.setattr(common_criteria, "read_page", _fail)
    listing = common_criteria.read_listing(_docs("common-criteria"))
    assert listing.documents == _docs("common-criteria") and not listing.live


# --- CSA CCM --------------------------------------------------------------------------


def _redirect(number):
    token = base64.urlsafe_b64encode(
        json.dumps({"_rails": {"data": number, "pur": "blob_id"}}).encode()
    ).decode()
    return (
        f"https://cloudsecurityalliance.org/rails/active_storage/blobs/redirect/{token}--ab/x.zip"
    )


@pytest.mark.unit
def test_csa_upload_number():
    assert csa_ccm.upload_number(_redirect(68180)) == "68180"
    for other in ("", "https://example.org/login", "https://x/blobs/redirect/notjson--ab/x.zip"):
        assert csa_ccm.upload_number(other) is None


@pytest.mark.unit
def test_csa_takes_the_newest_matrix_and_records_the_upload(monkeypatch):
    html = "".join(
        f'<a href="/artifacts/cloud-controls-matrix-{v}">x</a>' for v in ("v4-1", "v4-10", "v4")
    )
    monkeypatch.setattr(csa_ccm, "read_page", lambda _u: (html, csa_ccm.RESEARCH))
    monkeypatch.setattr(csa_ccm, "current_address", lambda url: f"{url}#upload-9")
    listing = csa_ccm.read_listing(_docs("csa-ccm"))
    urls = {d.filename: d.url for d in listing.documents}
    assert urls[csa_ccm.MATRIX] == csa_ccm.DOWNLOADS + "cloud-controls-matrix-v4-10#upload-9"
    assert all(u.count("#") == 1 for u in urls.values())
    assert listing.live == listing.names and not listing.notice


@pytest.mark.unit
def test_csa_falls_back_to_the_catalog(monkeypatch):
    monkeypatch.setattr(csa_ccm, "read_page", _fail)
    monkeypatch.setattr(csa_ccm, "current_address", lambda _u: None)
    listing = csa_ccm.read_listing(_docs("csa-ccm"))
    assert listing.documents == _docs("csa-ccm") and not listing.live and listing.notice


# --- GDPR -----------------------------------------------------------------------------


def _versions(monkeypatch, *celex):
    answer = {"results": {"bindings": [{"c": {"value": c}} for c in celex]}}
    monkeypatch.setattr(gdpr, "fetch_text", lambda *_a, **_k: json.dumps(answer))


@pytest.mark.unit
def test_gdpr_replaces_the_consolidated_text_only_when_newer(monkeypatch):
    monkeypatch.setattr(gdpr, "pdf_address", lambda celex: f"https://eu.example/DOC_1#{celex}")
    _versions(monkeypatch, "02016R0679-20160504", "01995L0046-20180525")
    assert gdpr.read_listing(_docs("gdpr")).documents == _docs("gdpr")
    _versions(monkeypatch, "02016R0679-20160504", "02016R0679-20270601")
    listing = gdpr.read_listing(_docs("gdpr"))
    changed = [d for d, old in zip(listing.documents, _docs("gdpr")) if d != old]
    assert [d.filename for d in changed] == [gdpr.CONSOLIDATED]
    assert changed[0].url.endswith("#02016R0679-20270601")
    assert listing.live == {gdpr.CONSOLIDATED.lower()}


@pytest.mark.unit
def test_gdpr_falls_back_to_the_catalog(monkeypatch):
    _versions(monkeypatch)  # an empty answer
    listing = gdpr.read_listing(_docs("gdpr"))
    assert listing.documents == _docs("gdpr") and not listing.live and listing.notice
