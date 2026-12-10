"""DFARS / FAR (eCFR) downloader tests: no network."""

from __future__ import annotations

import pytest

import regretriever.downloaders.dfars_far as dfars
from regretriever.catalog import DocumentEntry, load_catalog
from regretriever.downloaders.base import FetchError

API = "https://www.ecfr.gov/api/renderer/v1/content/enhanced/current/title-48"


def _section(number: str, heading: str) -> str:
    return (
        f'<div class="section" id="{number}">\n'
        f'<h4 data-hierarchy-metadata=\'{{"citation":"48 CFR {number}"}}\'>'
        f"{number} {heading}</h4>\n<p>Text.</p>\n</div>\n"
    )


def _doc(number: str, kind: str = "section") -> DocumentEntry:
    part = number.split(".")[0]
    return DocumentEntry(
        id=f"dfars-far/{number}",
        title=f"DFARS {number} Test",
        filename=f"DFARS-{number}.html",
        url=f"{API}?part={part}&{kind}={number}",
    )


@pytest.mark.unit
@pytest.mark.parametrize(
    "query,expected",
    [
        ("part=252&section=252.204-7012", "title-48/section-252.204-7012"),
        ("part=204&subpart=204.73", "title-48/subpart-204.73"),
        ("part=170", "title-48/part-170"),
    ],
)
def test_public_url(query, expected):
    assert dfars.public_url(f"{API}?{query}") == f"https://www.ecfr.gov/current/{expected}"


@pytest.mark.unit
def test_check_fragment():
    assert dfars.check_fragment(_section("252.204-7012", "Safeguarding.")) is None
    assert dfars.check_fragment(_section("252.204-7011", "[Reserved]")) == "reserved"
    assert dfars.check_fragment("<html><body>Error</body></html>") is not None


@pytest.fixture
def ecfr(monkeypatch):
    """Run the downloader against scripted responses: url -> text or FetchError."""

    def run(tmp_path, docs, responses, **kw):
        class Source:
            source_page = "https://www.ecfr.gov/current/title-48"
            documents = tuple(docs)

        class Cat:
            def framework(self, key):
                return Source()

        class Resp:
            def __init__(self, text):
                self.text = text

        def fake_fetch(session, url, **k):
            answer = responses[url]
            if isinstance(answer, Exception):
                raise answer
            return Resp(answer)

        monkeypatch.setattr(dfars, "load_catalog", lambda: Cat())
        monkeypatch.setattr(dfars, "fetch", fake_fetch)
        return dfars.run(tmp_path, **kw)

    return run


@pytest.mark.unit
def test_saves_wrapped_page_then_skips_unchanged_then_replaces_changed(ecfr, tmp_path):
    doc = _doc("252.204-7012")
    first = ecfr(tmp_path, [doc], {doc.url: _section("252.204-7012", "Safeguarding.")})
    assert first.downloaded == ["DFARS-252.204-7012.html"]
    saved = (tmp_path / "dfars-far" / doc.filename).read_text()
    assert saved.startswith("<!DOCTYPE html>")
    assert '<link rel="canonical" href="https://www.ecfr.gov/current/title-48/section-' in saved

    again = ecfr(tmp_path, [doc], {doc.url: _section("252.204-7012", "Safeguarding.")})
    assert again.skipped == [doc.filename] and not again.downloaded

    amended = ecfr(tmp_path, [doc], {doc.url: _section("252.204-7012", "Safeguarding (2027).")})
    assert amended.downloaded == [doc.filename]
    assert "(2027)" in (tmp_path / "dfars-far" / doc.filename).read_text()
    assert not list((tmp_path / "dfars-far").glob("*.part"))


@pytest.mark.unit
def test_removed_and_reserved_sections_are_notices(ecfr, tmp_path):
    gone, reserved = _doc("252.204-7099"), _doc("252.204-7011")
    result = ecfr(
        tmp_path,
        [gone, reserved],
        {
            gone.url: FetchError(gone.url, "HTTP 404", status=404),
            reserved.url: _section("252.204-7011", "[Reserved]"),
        },
    )
    assert not result.errors and not result.downloaded
    assert any("No longer in the eCFR" in n and "7099" in n and "7011" in n for n in result.notices)
    assert not (tmp_path / "dfars-far" / reserved.filename).exists()


@pytest.mark.unit
def test_refused_request_is_manual_with_public_page(ecfr, tmp_path):
    doc = _doc("252.204-7012")
    result = ecfr(tmp_path, [doc], {doc.url: FetchError(doc.url, "HTTP 403", status=403)})
    assert result.manual_required == [
        (doc.filename, "https://www.ecfr.gov/current/title-48/section-252.204-7012")
    ]


@pytest.mark.unit
def test_unexpected_body_is_an_error_and_nothing_saved(ecfr, tmp_path):
    doc = _doc("252.204-7012")
    result = ecfr(tmp_path, [doc], {doc.url: "<html>maintenance</html>"})
    assert result.errors and result.errors[0][0] == doc.filename
    assert not (tmp_path / "dfars-far" / doc.filename).exists()


@pytest.mark.unit
def test_bundled_dfars_catalog_shape():
    src = load_catalog().framework("dfars-far")
    numbers = {d.url.rsplit("=", 1)[-1] for d in src.documents}
    assert {"252.204-7012", "252.204-7021", "252.204-7025", "52.204-21", "204.75"} <= numbers
    for d in src.documents:
        assert d.url.startswith(API + "?part=")
        assert d.filename.endswith(".html")
        assert d.section in ("FAR", "DFARS")
