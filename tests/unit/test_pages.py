"""Tests for page capture (TASK-142): link finding, catalog merge, withdrawn documents."""

from __future__ import annotations

import pytest

import regretriever.downloaders.pages as pages_mod
from regretriever.catalog import DocumentEntry, load_catalog
from regretriever.downloaders import cmmc
from regretriever.downloaders.base import FetchError

PAGE = """
<html><body>
  <a href="/Portals/0/Documents/CMMC/FAQsv6.pdf">FAQs</a>
  <a href="https://dowcio.war.gov/Portals/0/Documents/CMMC/ModelOverviewv2.pdf#page=2">Model</a>
  <a href="/Portals/0/Documents/CMMC/FAQsv6.pdf">FAQs again</a>
  <a href="/Portals/0/Documents/Library/FulcrumAdvStrat.pdf">Strategic Plan</a>
  <a href="/Portals/0/Documents/Library/ImplementingSuspensionCMMC-PhaseII.pdf">Memo</a>
  <a href="https://www.federalregister.gov/documents/2024/10/15/2024-22905/cmmc">Rule</a>
  <a href="https://cyberab.org/Portals/0/CMMC%20Assessment%20Process%20v2.0.pdf?ver=x">CAP</a>
  <a href="https://cyberab.org/Portals/0/Documents/R1001-Manual.pdf">Manual</a>
  <a href="mailto:someone@example.gov">mail</a>
</body></html>
"""
BASE = "https://dowcio.war.gov/CMMC/Resources-Documentation/"


def _doc(name: str, url: str, **kw) -> DocumentEntry:
    return DocumentEntry(id=f"t/{name}", title=f"Title {name}", filename=name, url=url, **kw)


# --- link finding ------------------------------------------------------------


@pytest.mark.unit
def test_cmmc_filter_keeps_program_documents_only():
    links = pages_mod.find_links(PAGE, BASE, cmmc.keep)
    names = [pages_mod.filename_for(u) for u, _t in links]
    assert names == [
        "FAQsv6.pdf",
        "ModelOverviewv2.pdf",
        "ImplementingSuspensionCMMC-PhaseII.pdf",
        "CMMC_Assessment_Process_v2.0.pdf",
    ]
    assert links[1][0].endswith("ModelOverviewv2.pdf")  # fragment dropped


@pytest.mark.unit
def test_cmmc_twin_host_mirror():
    url = "https://dowcio.war.gov/Portals/0/Documents/CMMC/FAQsv6.pdf"
    assert cmmc.twin(url) == ("https://dodcio.defense.gov/Portals/0/Documents/CMMC/FAQsv6.pdf",)
    assert cmmc.twin(cmmc.twin(url)[0]) == (url,)
    assert cmmc.twin("https://cyberab.org/a.pdf") == ()


@pytest.mark.unit
def test_filename_decodes_spaces():
    url = "https://cyberab.org/Portals/0/CMMC%20Assessment%20Process%20v2.0.pdf"
    assert pages_mod.filename_for(url) == "CMMC_Assessment_Process_v2.0.pdf"


# --- merging pages with the catalog --------------------------------------------


@pytest.fixture
def one_page(monkeypatch):
    def fake_read(url, session=None):
        if url == BASE:
            return PAGE, BASE
        raise FetchError(url, "HTTP 403", 403)

    monkeypatch.setattr(pages_mod, "read_page", fake_read)


@pytest.mark.unit
def test_page_url_wins_and_catalog_adds_title_and_mirrors(one_page):
    listed = _doc(
        "FAQsv6.pdf",
        "https://dodcio.defense.gov/Portals/0/Documents/CMMC/FAQsv6.pdf",
        mirrors=("https://example.org/FAQsv6.pdf",),
    )
    docs, listed_only, errors, read = pages_mod.collect_documents(
        "cmmc", (BASE, "https://dowcio.war.gov/CMMC/"), (listed,), cmmc.keep, cmmc.twin
    )
    faq = docs[0]
    assert faq.url == "https://dowcio.war.gov/Portals/0/Documents/CMMC/FAQsv6.pdf"
    assert faq.title == "Title FAQsv6.pdf"
    assert faq.mirrors == (
        "https://dodcio.defense.gov/Portals/0/Documents/CMMC/FAQsv6.pdf",
        "https://example.org/FAQsv6.pdf",
    )
    assert read == 1 and len(errors) == 1 and not listed_only


@pytest.mark.unit
def test_new_documents_on_the_page_are_added(one_page):
    docs, *_ = pages_mod.collect_documents("cmmc", (BASE,), (), cmmc.keep)
    assert {d.filename for d in docs} >= {"ImplementingSuspensionCMMC-PhaseII.pdf"}
    memo = next(d for d in docs if d.filename.startswith("Implementing"))
    assert memo.id == "cmmc/implementingsuspensioncmmc-phaseii"
    assert memo.title == "Memo"


@pytest.mark.unit
def test_catalog_only_documents_are_kept_and_flagged(one_page):
    gone = _doc("ScopingGuideL3v2.pdf", "https://dowcio.war.gov/x/ScopingGuideL3v2.pdf")
    docs, listed_only, _e, _r = pages_mod.collect_documents("cmmc", (BASE,), (gone,), cmmc.keep)
    assert docs[-1] is gone
    assert listed_only == {"scopingguidel3v2.pdf"}


# --- a full run -------------------------------------------------------------------


@pytest.fixture
def capture(monkeypatch, one_page):
    """Run CMMC capture with a scripted downloader: name -> (ok, msg)."""

    def run(tmp_path, outcomes, catalog_docs=()):
        class Source:
            source_page = BASE
            extra_pages = ()
            documents = tuple(catalog_docs)
            verified = "2026-12-10"

        class Cat:
            def framework(self, key):
                return Source()

        monkeypatch.setattr(pages_mod, "load_catalog", lambda: Cat())
        monkeypatch.setattr(
            pages_mod,
            "download_document",
            lambda s, doc, dest, **k: (*outcomes.get(doc.filename, (True, "downloaded")), doc.url),
        )
        return cmmc.run(tmp_path)

    return run


@pytest.mark.unit
def test_withdrawn_document_is_a_notice_not_an_error(capture, tmp_path):
    gone = _doc("HashingGuide_v2.14.pdf", "https://dowcio.war.gov/x/HashingGuide_v2.14.pdf")
    result = capture(tmp_path, {"HashingGuide_v2.14.pdf": (False, "HTTP 404")}, [gone])
    assert not result.errors and not result.manual_required
    assert any("No longer published" in n and "HashingGuide" in n for n in result.notices)
    assert len(result.downloaded) == 4


@pytest.mark.unit
@pytest.mark.parametrize("msg", ["HTTP 404", "http: HTTP 403; browser: HTTP 403"])
def test_watched_document_missing_is_a_watch_notice(capture, tmp_path, msg):
    watched = _doc(
        "ScopingGuideL3v2.pdf",
        "https://dowcio.war.gov/x/ScopingGuideL3v2.pdf",
        watch="listed in 32 CFR 170",
    )
    result = capture(tmp_path, {"ScopingGuideL3v2.pdf": (False, msg)}, [watched])
    assert not result.errors and not result.manual_required
    assert any(
        "Still not published" in n and "ScopingGuideL3v2.pdf (listed in 32 CFR 170)" in n
        for n in result.notices
    )
    assert not any("No longer published" in n for n in result.notices)
    assert result.watched == ["ScopingGuideL3v2.pdf: listed in 32 CFR 170"]


@pytest.mark.unit
def test_watched_document_back_online_downloads(capture, tmp_path):
    watched = _doc("ScopingGuideL3v2.pdf", "https://dowcio.war.gov/x/S.pdf", watch="why")
    result = capture(tmp_path, {}, [watched])
    assert "ScopingGuideL3v2.pdf" in result.downloaded
    assert not any("Still not published" in n for n in result.notices)


@pytest.mark.unit
def test_blocked_document_is_manual_with_reason(capture, tmp_path):
    result = capture(tmp_path, {"FAQsv6.pdf": (False, "http: HTTP 403; browser: HTTP 403")})
    assert result.manual_required == [
        ("FAQsv6.pdf", "https://dowcio.war.gov/Portals/0/Documents/CMMC/FAQsv6.pdf")
    ]
    assert not result.errors
    assert any("refused" in n and "HTTP 403" in n for n in result.notices)


@pytest.mark.unit
def test_page_document_404_is_an_error(capture, tmp_path):
    result = capture(tmp_path, {"FAQsv6.pdf": (False, "HTTP 404")})
    assert result.errors and result.errors[0][0] == "FAQsv6.pdf"


@pytest.mark.unit
def test_unreadable_pages_fall_back_to_catalog(monkeypatch, capture, tmp_path):
    monkeypatch.setattr(
        pages_mod, "read_page", lambda u, s=None: (_ for _ in ()).throw(FetchError(u, "HTTP 403"))
    )
    listed = _doc("FAQsv6.pdf", "https://dowcio.war.gov/Portals/0/Documents/CMMC/FAQsv6.pdf")
    result = capture(tmp_path, {}, [listed])
    assert result.downloaded == ["FAQsv6.pdf"]
    assert any("came from the source catalog" in n for n in result.notices)


@pytest.mark.unit
def test_read_page_uses_browser_when_http_refused(monkeypatch):
    monkeypatch.setattr(
        pages_mod, "fetch_page", lambda s, u: (_ for _ in ()).throw(FetchError(u, "HTTP 403"))
    )
    monkeypatch.setattr(pages_mod, "playwright_available", lambda: True)
    monkeypatch.setattr(pages_mod, "browser_page", lambda u: ("<html>ok</html>", u))
    assert pages_mod.read_page(BASE) == ("<html>ok</html>", BASE)


@pytest.mark.unit
def test_bundled_cmmc_catalog_shape():
    from regretriever.catalog import load_catalog

    src = load_catalog().framework("cmmc")
    assert src.source_page.startswith("https://dowcio.war.gov/")
    assert "https://cyberab.org/Resources/Downloads" in src.extra_pages
    names = {d.filename for d in src.documents}
    assert {"FAQsv6.pdf", "32-CFR-Part-170.pdf", "CMMC_Assessment_Process_v2.0.pdf"} <= names
    for d in src.documents:
        if "dowcio.war.gov" in d.url:
            assert d.mirrors == cmmc.twin(d.url)
    watched = {d.filename for d in src.documents if d.watch}
    assert watched == {"ScopingGuideL3v2.pdf", "AssessmentGuideL3v2.pdf", "HashingGuide_v2.14.pdf"}


@pytest.mark.unit
@pytest.mark.parametrize(
    "url,kept",
    [
        ("https://www.fedramp.gov/legacy/assets/LEGACY FedRAMP-POAM-Template.xlsx", True),
        ("https://www.fedramp.gov/legacy/assets/fedramp-legacy-assets.zip", False),
        ("https://www.fedramp.gov/2026/sources/latest/fedramp-definitions.json", True),
        ("https://www.fedramp.gov/2026/sources/latest/fedramp-definitions-min.json", False),
        ("https://www.fedramp.gov/2026/llms-full.txt", False),  # catalog lists it by name
        ("https://github.com/FedRAMP/rules/releases/x.zip", False),
    ],
)
def test_fedramp_filter(url, kept):
    from regretriever.downloaders import fedramp

    assert fedramp.keep(url, "") is kept


D = "https://www.cisa.gov/news-events/directives/"


@pytest.mark.unit
@pytest.mark.parametrize(
    "slug,bod,ed",
    [
        ("bod-26-04-prioritizing-security-updates-based-risk", True, False),
        ("binding-operational-directive-23-02", True, False),
        ("bod-23-01-implementation-guidance-improving-asset-visibility", True, False),
        ("ed-26-03-mitigate-vulnerabilities-cisco-sd-wan-systems", False, True),
        ("v1-ed-25-03-identify-and-mitigate-potential-compromise-cisco-devices", False, True),
        ("supplemental-direction-v2-ed-24-01-mitigate-ivanti", False, True),
        ("homeland-security-presidential-directive-7", False, False),
        ("all", False, False),
        ("archive", False, False),
    ],
)
def test_cisa_directive_filters(slug, bod, ed):
    from regretriever.downloaders import cisa_bod, cisa_ed

    assert cisa_bod.keep(D + slug, "") is bod
    assert cisa_ed.keep(D + slug, "") is ed


@pytest.mark.unit
def test_directive_pages_are_saved_as_pdf():
    assert pages_mod.filename_for(D + "bod-18-01-enhance-email-and-web-security") == (
        "bod-18-01-enhance-email-and-web-security.pdf"
    )
    assert pages_mod.filename_for(D + "bod-18-01-x/") == "bod-18-01-x.pdf"
    assert pages_mod.filename_for("https://www.cisa.gov/f/kev.json") == "kev.json"


@pytest.mark.unit
def test_page_links_are_fetched_as_pdf_and_files_over_http(monkeypatch):
    html = f'<a href="{D}bod-18-01-x">BOD</a><a href="/f/kev.csv">CSV</a>'
    monkeypatch.setattr(pages_mod, "read_page", lambda u, s=None: (html, "https://www.cisa.gov/"))
    docs, *_ = pages_mod.collect_documents(
        "cisa-bod", ("https://www.cisa.gov/",), (), lambda u, t: True
    )
    assert [(d.filename, d.fetch) for d in docs] == [
        ("bod-18-01-x.pdf", "page-pdf"),
        ("kev.csv", "http"),
    ]


@pytest.mark.unit
def test_bundled_directives_are_pdf_pages():
    cat = load_catalog()
    for key in ("cisa-bod", "cisa-ed"):
        docs = cat.framework(key).documents
        assert docs
        assert all(d.fetch == "page-pdf" and d.filename.endswith(".pdf") for d in docs)


@pytest.mark.unit
def test_save_page_as_pdf_records_source_and_replaces_old_html(monkeypatch, tmp_path):
    from regretriever.downloaders import base
    from regretriever.downloaders import pdf as pdf_mod
    from regretriever.state import StateFile

    calls: list[str] = []

    def fake_page_to_pdf(url, dest):
        calls.append(url)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"%PDF-1.7 page")

    monkeypatch.setattr(pdf_mod, "page_to_pdf", fake_page_to_pdf)
    monkeypatch.setattr(base, "playwright_available", lambda: True)
    monkeypatch.setattr(base, "RATE_LIMIT_DELAY", 0)
    state = StateFile(tmp_path)
    old = tmp_path / "cisa-bod" / "bod-18-01-x.html"
    old.parent.mkdir(parents=True)
    old.write_text("<html>old</html>")
    state.record(old, D + "bod-18-01-x")
    dest = tmp_path / "cisa-bod" / "bod-18-01-x.pdf"

    assert base.save_page_as_pdf(D + "bod-18-01-x", dest, state=state) == (True, "downloaded")
    record = state.entry(dest)
    assert record is not None and record["converted"] == pdf_mod.CONVERTED_PAGE
    assert record["url"] == D + "bod-18-01-x"
    assert not old.exists() and state.entry(old) is None

    assert base.save_page_as_pdf(D + "bod-18-01-x", dest, state=state) == (True, "skipped")
    assert calls == [D + "bod-18-01-x"]


@pytest.mark.unit
def test_save_page_as_pdf_failure_reports_the_reason(monkeypatch, tmp_path):
    from regretriever.downloaders import base
    from regretriever.downloaders import pdf as pdf_mod

    def refuse(url, dest):
        raise FetchError(url, "HTTP 404", 404)

    monkeypatch.setattr(pdf_mod, "page_to_pdf", refuse)
    monkeypatch.setattr(base, "playwright_available", lambda: True)
    monkeypatch.setattr(base, "RATE_LIMIT_DELAY", 0)
    ok, msg = base.save_page_as_pdf(D + "gone", tmp_path / "gone.pdf")
    assert not ok and "HTTP 404" in msg


@pytest.mark.unit
def test_pdf_footer_names_source_and_date():
    from datetime import date

    from regretriever.downloaders.pdf import footer_html

    footer = footer_html("https://www.cisa.gov/a?b=1&c=2", date(2026, 12, 31))
    assert "https://www.cisa.gov/a?b=1&amp;c=2" in footer and "2026-12-31" in footer


@pytest.mark.unit
def test_same_stem_different_types_get_distinct_ids(monkeypatch):
    html = '<a href="/f/kev.csv">CSV</a><a href="/f/kev.json">JSON</a>'
    monkeypatch.setattr(pages_mod, "read_page", lambda u, s=None: (html, "https://www.cisa.gov/"))
    docs, *_ = pages_mod.collect_documents(
        "cisa-kev", ("https://www.cisa.gov/",), (), lambda u, t: True
    )
    assert [d.id for d in docs] == ["cisa-kev/kev", "cisa-kev/kev-json"]


# --- DISA ---------------------------------------------------------------------


@pytest.mark.unit
def test_disa_newest_library_wins():
    from regretriever.downloaders import disa

    base = "https://dl.dod.cyber.mil/wp-content/uploads/stigs/zip/"
    urls = [
        base + "U_SRG-STIG_Library_July_2026.zip",
        base + "U_SRG-STIG_Library_October_2026.zip",
        base + "U_SRG-STIG_Library_January_2026.zip",
    ]
    assert disa._newest(urls) == urls[1]
    assert disa._newest([]) is None


@pytest.mark.unit
def test_disa_library_pattern_reads_page_data():
    from regretriever.downloaders import disa

    blob = (
        '{"link":"https://dl.dod.cyber.mil/wp-content/uploads/stigs/zip/'
        'U_SRG-STIG_Library_October_2026.zip","x":"https://dl.dod.cyber.mil/'
        'wp-content/uploads/stigs/zip/U_Rev_4_SRG-STIG_Sunset_Compilation.zip"}'
    )
    assert disa._LIBRARY_URL.findall(blob) == [
        "https://dl.dod.cyber.mil/wp-content/uploads/stigs/zip/U_SRG-STIG_Library_October_2026.zip"
    ]


@pytest.mark.unit
def test_disa_probe_walks_back_by_month(monkeypatch):
    from regretriever.downloaders import disa

    tried: list[str] = []

    def fake_fetch(session, url, method="GET", **kw):
        tried.append(url.rsplit("_", 2)[-2])
        if "_October_" not in url:
            raise FetchError(url, "HTTP 404", 404)

        class R:
            def close(self):
                pass

        return R()

    monkeypatch.setattr(
        disa.time, "gmtime", lambda: type("T", (), {"tm_year": 2026, "tm_mon": 12})()
    )
    monkeypatch.setattr(disa, "fetch", fake_fetch)
    assert disa._probe_url("https://x.mil/").endswith("U_SRG-STIG_Library_October_2026.zip")
    assert tried == ["December", "November", "October"]


# --- NIST ---------------------------------------------------------------------


@pytest.mark.unit
@pytest.mark.parametrize(
    "path,stage,series,number",
    [
        ("/pubs/sp/800/53/r5/upd1/final", "final", "sp", "800-53-r5-upd1"),
        ("/pubs/sp/800/73/pt1/6/iwd", "iwd", "sp", "800-73-pt1-6"),
        ("/pubs/sp/1800/38/iprd-(1)", "iprd-(1)", "sp", "1800-38"),
        ("/pubs/ir/8546/2pd", "2pd", "ir", "8546"),
        ("/publications/final-pubs", None, "unknown", "unknown"),
    ],
)
def test_nist_stage_and_number(path, stage, series, number):
    from regretriever.downloaders import nist

    url = "https://csrc.nist.gov" + path
    assert nist._stage(url) == stage
    assert nist._extract_series_number(url) == (series, number)


@pytest.mark.unit
def test_nist_listing_splits_finals_from_any_draft_stage():
    from regretriever.downloaders import nist

    html = "".join(
        f'<a href="/pubs/{p}">x</a>'
        for p in ("sp/800/53/r5/final", "sp/800/60/r2/iwd", "sp/800/38/d/r1/2prd", "ir/1/ipd")
    )
    finals = nist._parse_listing(html, "https://csrc.nist.gov/publications/x", "finals")
    drafts = nist._parse_listing(html, "https://csrc.nist.gov/publications/x", "drafts")
    assert [u.rsplit("/", 1)[1] for u in finals] == ["final"]
    assert [u.rsplit("/", 1)[1] for u in drafts] == ["iwd", "2prd", "ipd"]


@pytest.mark.unit
def test_nist_nccoe_www_mirror():
    from regretriever.downloaders import nist

    url = "https://nccoe.nist.gov/sites/default/files/library/x.pdf"
    assert nist._mirrors(url) == ("https://www.nccoe.nist.gov/sites/default/files/library/x.pdf",)
    assert nist._mirrors("https://nvlpubs.nist.gov/x.pdf") == ()


@pytest.mark.unit
def test_nist_detail_prefers_pdf_over_web_version():
    from regretriever.downloaders import nist

    html = (
        '<a href="https://nvlpubs.nist.gov/nistpubs/SpecialPublications/NIST.SP.800-171r3.html">'
        "HTML</a>"
        '<a href="https://nvlpubs.nist.gov/nistpubs/SpecialPublications/NIST.SP.800-171r3.pdf">'
        "PDF</a>"
        '<a href="https://doi.org/10.6028/NIST.SP.800-171r3">DOI</a>'
    )
    url = "https://csrc.nist.gov/pubs/sp/800/171/r3/final"
    assert nist._parse_detail(html, url).endswith("NIST.SP.800-171r3.pdf")
    assert nist._parse_doi(html) == "https://doi.org/10.6028/NIST.SP.800-171r3"


# --- machine-readable folder --------------------------------------------------


@pytest.mark.unit
def test_machine_readable_files_go_in_their_own_folder(tmp_path):
    from regretriever.downloaders.base import destination

    assert destination(tmp_path, "rules.json") == tmp_path / "machine-readable" / "rules.json"
    assert destination(tmp_path, "catalog.XML") == tmp_path / "machine-readable" / "catalog.XML"
    for name in ("guide.pdf", "kev.csv", "notes.md", "template.xlsx"):
        assert destination(tmp_path, name) == tmp_path / name


@pytest.mark.unit
def test_machine_readable_file_saved_earlier_is_moved_with_its_record(tmp_path):
    from regretriever.downloaders.base import destination
    from regretriever.state import StateFile

    state = StateFile(tmp_path)
    old = tmp_path / "fedramp" / "rules.json"
    old.parent.mkdir()
    old.write_text("{}")
    state.record(old, "https://example.gov/rules.json")

    assert destination(tmp_path / "fedramp", "rules.json", state, move=False) != old
    assert old.exists()  # a dry run moves nothing

    new = destination(tmp_path / "fedramp", "rules.json", state)
    assert new.read_text() == "{}" and not old.exists()
    assert state.entry(old) is None
    assert state.entry(new)["url"] == "https://example.gov/rules.json"
    assert state.is_fresh(new, "https://example.gov/rules.json")


# --- NIST publication list -------------------------------------------------------


@pytest.mark.unit
@pytest.mark.parametrize(
    "path,label",
    [
        ("sp/800/53/r5/upd1/final", "SP 800"),
        ("sp/1800/35/final", "SP 1800"),
        ("sp/500/268/v1/final", "SP 500"),
        ("sp/250/ipd", "SP (other)"),
        ("fips/140-3/final", "FIPS"),
        ("ir/8286/r1/final", "NIST IR"),
        ("cswp/29/final", "CSWP"),
        ("pd/123/final", "Project descriptions"),
        ("vts/200-1/final", "VTS"),
    ],
)
def test_nist_series_label(path, label):
    from regretriever.downloaders.nist import series_label

    assert series_label(f"https://csrc.nist.gov/pubs/{path}") == label


@pytest.mark.unit
def test_nist_title_from_page():
    from regretriever.downloaders.nist import parse_title

    page = "<html><head><title>\n SP 800-53 Rev. 5, Security &amp; Privacy Controls | CSRC</title>"
    assert parse_title(page) == "SP 800-53 Rev. 5, Security & Privacy Controls"
    assert parse_title("<html></html>") is None


@pytest.mark.unit
def test_bundled_nist_lists_are_grouped_and_https():
    cat = load_catalog()
    for key in ("nist-finals", "nist-drafts"):
        docs = cat.framework(key).documents
        assert len(docs) > 50
        assert all(d.section and d.page and d.url.startswith("https://") for d in docs)


@pytest.mark.unit
def test_page_that_refuses_the_browser_is_asked_for_by_name(monkeypatch, tmp_path):
    import regretriever.downloaders.pdf as pdf_mod

    asked, printed = [], []

    def refuse(status):
        def page(url, _dest):
            raise FetchError(url, f"HTTP {status}", status)

        return page

    class Reply:
        text = '<html><head lang="en"><title>WCAG</title></head><body>Text</body></html>'

    def fetch(_session, url, headers):
        asked.append(headers["User-Agent"])
        return Reply()

    monkeypatch.setattr(pdf_mod, "_browser_page_to_pdf", refuse(403))
    monkeypatch.setattr(pdf_mod, "fetch", fetch)
    monkeypatch.setattr(pdf_mod, "html_to_pdf", lambda markup, *_a: printed.append(markup))
    pdf_mod.page_to_pdf("https://www.w3.org/TR/x/", tmp_path / "x.pdf")
    assert asked == ["RegRetriever"]
    assert '<head lang="en"><base href="https://www.w3.org/TR/x/">' in printed[0]

    # A page that is simply gone is not asked for again.
    monkeypatch.setattr(pdf_mod, "_browser_page_to_pdf", refuse(404))
    with pytest.raises(FetchError):
        pdf_mod.page_to_pdf("https://www.w3.org/TR/x/", tmp_path / "x.pdf")
    assert len(asked) == 1
