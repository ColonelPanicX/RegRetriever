"""Tests for the NSA cybersecurity advisories downloader (TASK-143)."""

from __future__ import annotations

import pytest

from regretriever.catalog import _load_bundled
from regretriever.downloaders import nsa
from regretriever.downloaders.base import FetchError

HOST = "https://media.defense.gov"


def _docs():
    return _load_bundled().framework("nsa").documents


def _row(title, number, date, name="X.PDF"):
    return (
        f'<tr><td></td><td><a href="{HOST}/2026/Jan/08/{number}/-1/-1/0/{name}">{title}</a></td>'
        f"<td>{date}</td></tr>"
    )


def _table(*rows, pages=0):
    links = "".join(f'<a href="{nsa.TABLE}?smdpage16681={n}">{n}</a>' for n in range(2, pages + 1))
    return f"<table><tr><th>Title</th></tr>{''.join(rows)}</table>{links}"


def _site(monkeypatch, *pages):
    """Serve *pages*; None is a page that cannot be read."""

    def read_page(url):
        html = pages[int(url.partition("=")[2] or 1) - 1]
        if html is None:
            raise FetchError(url, "HTTP 403", 403)
        return html, url

    monkeypatch.setattr(nsa, "read_page", read_page)


@pytest.mark.unit
def test_rows_record_the_edition_and_quote_the_address():
    row, updated = nsa.table_rows(
        _table(
            _row("CSI: A &amp; B", "2000000001", "1/8/2026", "Two Words.PDF?ver=1"),
            _row("Info Sheet: C (Updated: April 2026)", "2000000002", "8/4/2020", "a%20b.PDF"),
            '<tr><td><a href="/about">About</a></td><td>1/8/2026</td></tr>',
        )
    )
    assert row.address == f"{HOST}/2026/Jan/08/2000000001/-1/-1/0/Two%20Words.PDF#2026-01-08"
    assert updated.address.endswith("a%20b.PDF#2020-08-04.April-2026")
    assert (row.subject, updated.subject) == ("A & B", "C")


@pytest.mark.unit
def test_keeps_the_newest_edition_and_skips_brochures():
    rows = nsa.table_rows(
        _table(
            _row("CTR: Secure Boot (March 2023 Update)", "2000000002", "3/20/2023"),
            _row("Secure Boot", "2000000001", "9/17/2020"),
            _row("NSA 2023 Cybersecurity Year in Review", "2000000003", "12/19/2023"),
            _row("Info Sheet: (Full) VPNs (June 2021)", "2000000004", "6/1/2021"),
            _row("Info Sheet: (Abridged) VPNs (June 2021)", "2000000005", "6/1/2021"),
        )
    )
    assert [r.number for r in nsa.current_rows(rows)] == ["2000000002", "2000000004", "2000000005"]


@pytest.mark.unit
def test_sections():
    def section(title):
        return nsa.Row("1", title, "2026-01-01", "x.pdf").section

    assert section("CSI: Hardening OT With ZT Principles") == nsa.ZERO_TRUST
    assert section("Joint CSA: A Threat") == section("Advisory: B") == nsa.ADVISORIES
    assert section("CSI: C") == section("Guidelines") == nsa.GUIDANCE


@pytest.mark.unit
def test_reads_every_page_and_matches_by_number_then_by_title(monkeypatch):
    docs = _docs()
    kubernetes = next(d for d in docs if d.filename == "Kubernetes-Hardening-Guide.pdf")
    dns = next(d for d in docs if d.filename == "Selecting-a-Protective-DNS-Service.pdf")
    _site(
        monkeypatch,
        _table(_row("A Renamed Guide", nsa.document_number(kubernetes.url), "1/2/2027"), pages=3),
        _table(_row("CSI: Selecting a Protective DNS Service", "2999999999", "1/3/2027")),
        _table(_row("CSI: Brand New", "2999999998", "1/4/2027")),
    )
    listing = nsa.read_listing(docs)
    found = {d.filename: d for d in listing.documents}
    assert len(found) == len(docs) + 1 and not listing.notice
    assert found[kubernetes.filename].url.endswith("#2027-01-02")
    assert "2999999999" in found[dns.filename].url
    assert found["Brand-New.pdf"].section == nsa.GUIDANCE
    # What NSA no longer lists can be reported as withdrawn.
    assert len(listing.live) == 3 and listing.names == listing.live


@pytest.mark.unit
def test_a_missed_page_is_reported_and_not_taken_for_withdrawal(monkeypatch):
    _site(monkeypatch, _table(_row("CSI: Brand New", "2999999998", "1/4/2027"), pages=2), None)
    listing = nsa.read_listing(_docs())
    assert "1 of the 2 pages" in listing.notice
    assert listing.names > listing.live


@pytest.mark.unit
def test_falls_back_to_the_catalog(monkeypatch):
    _site(monkeypatch, "<p>redesigned</p>")
    assert "could not be understood" in nsa.read_listing(_docs()).notice
    _site(monkeypatch, None)
    listing = nsa.read_listing(_docs())
    assert listing.documents == _docs() and not listing.live


@pytest.mark.unit
def test_long_titles_cut_to_the_same_name_stay_apart(monkeypatch):
    long = "word " * 40
    _site(
        monkeypatch,
        _table(
            _row(long + "one", "2999999998", "1/4/2027"),
            _row(long + "two", "2999999997", "1/4/2027"),
        ),
    )
    names = {d.filename for d in nsa.read_listing(()).documents}
    assert len(names) == 2 and all(len(n) < 130 for n in names)


@pytest.mark.unit
def test_catalog_is_consistent():
    docs = _docs()
    assert len({nsa.document_number(d.url) for d in docs}) == len(docs)
    assert {d.section for d in docs} == {nsa.ZERO_TRUST, nsa.ADVISORIES, nsa.GUIDANCE}
    assert all(d.url.startswith(HOST) and "#" in d.url for d in docs)
