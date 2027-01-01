"""Regulations from the eCFR (DFARS / FAR and others): no network."""

from __future__ import annotations

import pytest

import regretriever.downloaders.ecfr as ecfr_module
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
        filename=f"DFARS-{number}.pdf",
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
    assert ecfr_module.public_url(f"{API}?{query}") == f"https://www.ecfr.gov/current/{expected}"


@pytest.mark.unit
def test_check_fragment():
    assert ecfr_module.check_fragment(_section("252.204-7012", "Safeguarding.")) is None
    assert ecfr_module.check_fragment(_section("252.204-7011", "[Reserved]")) == "reserved"
    assert ecfr_module.check_fragment("<html><body>Error</body></html>") is not None


@pytest.fixture
def ecfr(monkeypatch):
    """Run the downloader against scripted responses: url -> text or FetchError.

    The PDF step is replaced by a stub that writes the page markup after a PDF header;
    ``run.renders`` lists each file it was asked to make.
    """
    renders: list[str] = []

    def run(tmp_path, docs, responses, pdf=None, **kw):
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

        def fake_pdf(markup, dest, source_url):
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(b"%PDF-1.7\n" + markup.encode("utf-8"))
            renders.append(dest.name)

        monkeypatch.setattr(ecfr_module, "load_catalog", lambda: Cat())
        monkeypatch.setattr(ecfr_module, "fetch", fake_fetch)
        monkeypatch.setattr(ecfr_module, "html_to_pdf", pdf or fake_pdf)
        return ecfr_module.run_ecfr("dfars-far", tmp_path, "dfars-far", **kw)

    run.renders = renders  # type: ignore[attr-defined]
    return run


@pytest.mark.unit
def test_saves_pdf_then_skips_unchanged_then_replaces_changed(ecfr, tmp_path):
    from regretriever.state import StateFile

    doc = _doc("252.204-7012")
    first = ecfr(tmp_path, [doc], {doc.url: _section("252.204-7012", "Safeguarding.")})
    assert first.downloaded == ["DFARS-252.204-7012.pdf"]
    saved = (tmp_path / "dfars-far" / doc.filename).read_bytes()
    assert saved.startswith(b"%PDF")
    assert b'Source: <a href="https://www.ecfr.gov/current/title-48/section-' in saved
    record = StateFile(tmp_path).entry(tmp_path / "dfars-far" / doc.filename)
    assert record is not None
    assert record["url"] == "https://www.ecfr.gov/current/title-48/section-252.204-7012"
    assert record["converted"] == ecfr_module.CONVERTED_TEXT

    again = ecfr(tmp_path, [doc], {doc.url: _section("252.204-7012", "Safeguarding.")})
    assert again.skipped == [doc.filename] and not again.downloaded
    assert ecfr.renders == [doc.filename]  # not rendered a second time

    amended = ecfr(tmp_path, [doc], {doc.url: _section("252.204-7012", "Safeguarding (2027).")})
    assert amended.downloaded == [doc.filename]
    assert b"(2027)" in (tmp_path / "dfars-far" / doc.filename).read_bytes()
    assert not list((tmp_path / "dfars-far").glob("*.part"))


@pytest.mark.unit
def test_replaces_the_html_copy_an_older_version_saved(ecfr, tmp_path):
    from regretriever.state import StateFile

    doc = _doc("252.204-7012")
    old = tmp_path / "dfars-far" / "DFARS-252.204-7012.html"
    old.parent.mkdir(parents=True)
    old.write_text("<html>old</html>")
    StateFile(tmp_path).record(old, doc.url)
    stranger = tmp_path / "dfars-far" / "notes.html"
    stranger.write_text("mine")

    ecfr(tmp_path, [doc], {doc.url: _section("252.204-7012", "Safeguarding.")})
    assert not old.exists()
    assert stranger.exists()
    assert StateFile(tmp_path).entry(old) is None


@pytest.mark.unit
def test_pdf_failure_is_an_error_and_keeps_the_saved_copy(ecfr, tmp_path):
    doc = _doc("252.204-7012")
    ecfr(tmp_path, [doc], {doc.url: _section("252.204-7012", "Safeguarding.")})
    before = (tmp_path / "dfars-far" / doc.filename).read_bytes()

    def broken(markup, dest, source_url):
        raise FetchError(source_url, "could not save as PDF: no browser found")

    result = ecfr(tmp_path, [doc], {doc.url: _section("252.204-7012", "Amended.")}, pdf=broken)
    assert result.errors and "no browser found" in result.errors[0][1]
    assert (tmp_path / "dfars-far" / doc.filename).read_bytes() == before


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
        assert d.filename.endswith(".pdf")
        assert d.section in ("FAR", "DFARS")


@pytest.mark.unit
def test_names_the_right_cfr_title():
    base = "https://www.ecfr.gov/api/renderer/v1/content/enhanced/current/title-"
    assert ecfr_module.title_line(base + "45?part=164&subpart=C") == "45 CFR (Public Welfare)"
    assert ecfr_module.title_line(base + "99?part=1") == "99 CFR"


@pytest.mark.unit
def test_a_guide_beside_the_regulation_is_downloaded_the_usual_way(ecfr, tmp_path, monkeypatch):
    rule = _doc("252.204-7012")
    guide = DocumentEntry("x/guide", "Guide", "Guide.pdf", "https://www.ftc.gov/guide")
    lost = DocumentEntry("x/lost", "Lost", "Lost.pdf", "https://www.ftc.gov/lost")

    def download(session, doc, dest, **_kw):
        return (True, "downloaded", doc.url) if doc is guide else (False, "HTTP 404", doc.url)

    monkeypatch.setattr(ecfr_module, "download_document", download)
    text = {rule.url: _section("252.204-7012", "Safeguarding.")}
    result = ecfr(tmp_path, [rule, guide, lost], text)
    assert result.downloaded == [rule.filename, "Guide.pdf"]
    assert result.errors == [("Lost.pdf", "HTTP 404", lost.url)]


@pytest.mark.unit
@pytest.mark.parametrize("key", ["nispom", "hipaa", "ftc-safeguards", "section-508"])
def test_other_regulation_sets_name_a_known_title(key):
    docs = load_catalog().framework(key).documents
    rules = [d for d in docs if ecfr_module.is_regulation(d)]
    assert rules and all("(" in ecfr_module.title_line(d.url) for d in rules)
    assert len({d.filename.lower() for d in docs}) == len(docs)
