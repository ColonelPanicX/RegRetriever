"""Tests for OMB memos, executive orders, CJIS and CNSS (TASK-143)."""

from __future__ import annotations

import json
import ssl
from importlib import resources

import pytest
import requests

from regretriever.catalog import _load_bundled
from regretriever.downloaders import cjis, cnss, omb
from regretriever.downloaders import executive_orders as eo
from regretriever.downloaders.base import FetchError
from regretriever.state import StateFile


def _docs(key):
    return _load_bundled().framework(key).documents


def _fail(*_a, **_k):
    raise FetchError("https://example.gov", "HTTP 503", 503)


# --- OMB ------------------------------------------------------------------------------


@pytest.mark.unit
@pytest.mark.parametrize(
    ("name", "wanted"),
    [
        ("2026/06/M-26-15-Execution-of-the-Migration-to-Post-Quantum-Cryptography.pdf", True),
        ("2027/02/M-27-09-Fiscal-Year-2027-Guidance-on-Federal-Information-Security.pdf", True),
        ("2026/04/M-26-13-DHS-Reopening-Memo-20260430-v2.pdf", False),
        ("2025/02/AI-Memo-Fact-Sheet.pdf", False),
        ("2027/02/M-27-10-Rescission-of-the-Cybersecurity-Memo.pdf", False),
    ],
)
def test_omb_picks_numbered_memos_on_its_subjects(name, wanted):
    base = "https://www.whitehouse.gov/wp-content/uploads/"
    assert omb.keep(base + name, "") is wanted
    assert not omb.keep("https://example.org/" + name, "")


@pytest.mark.unit
def test_omb_list_has_no_rescinded_memo():
    names = " ".join(d.filename for d in _docs("omb"))
    for rescinded in ("M-21-31", "M-22-18", "M-23-16", "M-24-10", "M-24-18", "M-24-04"):
        assert rescinded not in names


# --- executive orders -----------------------------------------------------------------


def _order(number, title="Something", notes="", pdf="https://www.govinfo.gov/x/2027-1.pdf"):
    return {
        "executive_order_number": number,
        "title": title,
        "pdf_url": pdf,
        "executive_order_notes": notes,
    }


@pytest.mark.unit
def test_orders_drop_the_revoked_and_add_new_ones_on_cybersecurity(monkeypatch):
    status = [
        _order(14028, notes="See: EO 14144\nRevoked by: EO 14999, March 1, 2027"),
        _order(14144, notes="Amended by: EO 14306, June 6, 2025"),
        _order(13800, notes="Partially revoked by: EO 14998, March 1, 2027"),
    ]
    newer = [
        _order(15001, "Strengthening the Nation's Cyber Defenses"),
        _order(15002, "Promoting Small Farms"),  # mentions it only in passing
        _order(15003, "Cybersecurity of Ports", notes="Revoked by: EO 15004, May 1, 2027"),
        _order(14412, "Securing the Nation Against Advanced Cryptographic Attacks"),  # known
    ]

    def answer(_session, url, **_k):
        return json.dumps({"results": newer if "conditions" in url else status})

    monkeypatch.setattr(eo, "fetch_text", answer)
    listing = eo.read_listing(_docs("executive-orders"))
    numbers = [eo.number_of(d.filename) for d in listing.documents]
    assert "14028" not in numbers and {"14144", "13800", "15001"} <= set(numbers)
    assert not {"15002", "15003"} & set(numbers) and numbers.count("14412") == 1
    assert (
        listing.documents[-1].filename == "EO-15001-Strengthening-the-Nation-s-Cyber-Defenses.pdf"
    )
    assert "EO 14028 (by EO 14999, March 1, 2027)" in listing.notice


@pytest.mark.unit
def test_orders_fall_back_to_the_catalog(monkeypatch):
    monkeypatch.setattr(eo, "fetch_text", _fail)
    listing = eo.read_listing(_docs("executive-orders"))
    assert listing.documents == _docs("executive-orders") and "Could not ask" in listing.notice


# --- CJIS -----------------------------------------------------------------------------


@pytest.mark.unit
def test_cjis_new_version_renews_the_policy_and_its_companions(monkeypatch):
    page = "".join(
        f'<a href="/file-repository/cjis_security_policy_{v}.pdf">x</a>'
        for v in ("v6-1_20260625-1", "v6-10_20280101", "v5-9-5_20240709")
    )
    monkeypatch.setattr(cjis, "read_page", lambda _u: (page, cjis.CENTER))
    listing = cjis.read_listing(_docs("cjis"))
    urls = {d.filename: d.url for d in listing.documents}
    assert urls[cjis.POLICY].endswith("/file-repository/cjis_security_policy_v6-10_20280101.pdf")
    others = [u for name, u in urls.items() if name != cjis.POLICY]
    assert len(others) == 2 and all(u.endswith("#v6-10") and u.count("#") == 1 for u in others)
    assert listing.live == listing.names


@pytest.mark.unit
@pytest.mark.parametrize("reader", [_fail, lambda _u: ("<p>moved</p>", cjis.CENTER)])
def test_cjis_falls_back_to_the_catalog(monkeypatch, reader):
    monkeypatch.setattr(cjis, "read_page", reader)
    listing = cjis.read_listing(_docs("cjis"))
    assert listing.documents == _docs("cjis") and not listing.live and listing.notice


# --- CNSS -----------------------------------------------------------------------------


def _row(name, title, released, link="a=1"):
    open_, close = (f'<a href="/CNSS/openDoc.cfm?{link}">', "</a>") if link else ("", "")
    return (
        f'<tr><td><p>{open_}<span itemprop="name">{name}</span>{close}<br/>'
        f'<span itemprop="description">{title}</span></p> Release Date: {released} , '
        f"File Size: 1</td></tr>"
    )


PAGE = "<table>" + "".join(
    [
        _row("CNSSP 15", "Old", "10/20/2016"),
        _row("CNSSP-15", "Use of Public Standards", "03/04/2025", "a=new"),
        _row("CNSSI 1253F, Attachment 2", "Space Platform Overlay", "06/01/2013"),
        _row("CNSSI 1253", "Categorization", "08/01/2022"),
        _row("CNSSI 1010", "Cyber Incident Response (FOUO)", "09/27/2021", ""),
        _row("CNSSI 3021", "Public first release", "01/10/2006"),
        _row("CNSSI 3021", "Newer release, FOUO", "02/01/2024", ""),
        _row("1-16", "CNSS Directive Template", "07/29/2016"),
    ]
)


@pytest.mark.unit
def test_cnss_keeps_the_newest_public_release_of_each_issuance():
    found = {i.number: i for i in cnss.current_issuances(cnss.read_rows(PAGE, "Policies"))}
    assert set(found) == {"CNSSP-15", "CNSSI-1253F-Attachment-2", "CNSSI-1253"}
    newest = found["CNSSP-15"]
    assert newest.link == "https://www.cnss.gov/CNSS/openDoc.cfm?a=new"
    assert newest.address.endswith("/Policies.cfm#CNSSP-15.2025-03-04")


@pytest.fixture
def site(monkeypatch):
    """cnss.gov with one policy, whose link is different on every visit."""
    visits = []

    def serve(released):
        def page(_session, url, **_k):
            visits.append(url)
            row = _row("CNSSP 15", "Standards", released, f"a={len(visits)}")
            return f"<table>{row}</table>" if "Policies" in url else ""

        monkeypatch.setattr(cnss, "fetch_text", page)

    def download(_session, _url, dest, **_k):
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"%PDF-1.7 " + str(len(visits)).encode())
        return True, "downloaded"

    monkeypatch.setattr(cnss, "download_file", download)
    return serve


@pytest.mark.unit
def test_cnss_skips_saved_files_although_links_change_and_takes_new_releases(site, tmp_path):
    state = StateFile(tmp_path)
    site("03/04/2025")
    assert cnss.run(tmp_path, state=state).downloaded == ["CNSSP-15.pdf"]
    assert cnss.run(tmp_path, state=state).skipped == ["CNSSP-15.pdf"]
    site("01/05/2027")
    assert cnss.run(tmp_path, dry_run=True, state=state).downloaded == ["CNSSP-15.pdf"]
    assert cnss.run(tmp_path, state=state).downloaded == ["CNSSP-15.pdf"]
    entry = state.entry(tmp_path / "cnss" / "CNSSP-15.pdf")
    assert entry["url"].endswith("#CNSSP-15.2027-01-05")


@pytest.mark.unit
def test_cnss_site_down_is_an_error_not_a_withdrawal(monkeypatch, tmp_path):
    monkeypatch.setattr(cnss, "fetch_text", _fail)
    result = cnss.run(tmp_path)
    assert len(result.errors) == 3 and not result.notices


@pytest.mark.unit
def test_dod_root_is_used_for_cnss_only_and_checking_stays_on(monkeypatch):
    seen = []
    monkeypatch.setattr(
        requests.adapters.HTTPAdapter,
        "send",
        lambda self, request, *a, **k: seen.append(k["verify"]) or requests.Response(),
    )
    session = cnss.open_session()
    adapter = session.get_adapter("https://www.cnss.gov/CNSS/x.cfm")
    adapter.send(None, verify=False)
    assert seen[0].endswith(cnss.ROOT_CERTIFICATE)
    for other in ("https://www.cnss.gov.example.org/", "https://example.gov/"):
        assert type(session.get_adapter(other)) is requests.adapters.HTTPAdapter


@pytest.mark.unit
def test_dod_root_is_the_published_certificate():
    import hashlib

    pem = (resources.files("regretriever") / "data" / cnss.ROOT_CERTIFICATE).read_text()
    digest = hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest()
    assert digest == "2a5e41aca93df7cc496d2369b7a0a037045d502f1abaaf76975fc07c6660cf93"
