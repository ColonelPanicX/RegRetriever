"""Tests for the DoD CIO library frameworks (TASK-143) and the shared page reading."""

from __future__ import annotations

from urllib.parse import quote

import pytest

import regretriever.downloaders.pages as pages_mod
from regretriever.catalog import DocumentEntry, _load_bundled
from regretriever.downloaders import (
    cmmc,
    dod_8140,
    dod_cloud,
    dod_devsecops,
    dod_icam,
    dod_rmf,
    dod_zt,
)
from regretriever.downloaders.base import FetchError, browser_session

LIBRARY = "https://dowcio.war.gov/Portals/0/Documents/Library/"
ESD = "https://www.esd.whs.mil/Portals/54/Documents/DD/issuances/dodi/"
WORKFORCE = "https://www.cyberworkforce.mil/Portals/157/8140/"
FRAMEWORKS = (dod_zt, dod_devsecops, dod_icam, dod_8140, dod_cloud)


def _docs(key: str):
    return _load_bundled().framework(key).documents


# --- filters ------------------------------------------------------------------------


@pytest.mark.unit
@pytest.mark.parametrize("module", FRAMEWORKS[:4])
def test_filter_keeps_every_library_document_in_the_catalog(module):
    docs = [d for d in _docs(module.CATALOG_KEY) if "cyberworkforce.mil" not in d.url]
    docs = [d for d in docs if "/dtm/" not in d.url]  # catalog only
    assert len(docs) >= 5 and all(module.keep(d.url, "") for d in docs)
    assert len({d.filename.lower() for d in docs}) == len(docs)


@pytest.mark.unit
def test_no_library_document_belongs_to_two_frameworks():
    modules = (*FRAMEWORKS, cmmc)
    for module in FRAMEWORKS:
        for doc in _docs(module.CATALOG_KEY):
            owners = [m.CATALOG_KEY for m in modules if m.keep(doc.url, "")]
            assert owners in ([module.CATALOG_KEY], []), doc.url


@pytest.mark.unit
@pytest.mark.parametrize(
    "url",
    [
        LIBRARY + "ZT-NewsletterNov.pdf",
        LIBRARY + "20220204-cATO-memo.PDF",  # second copy
        LIBRARY + "FulcrumAdvStrat.pdf",
        ESD + "801001p.pdf",
        "https://example.org/Documents/ICAM_Strategy.pdf",
    ],
)
def test_filters_leave_out(url):
    assert not any(m.keep(url, "") for m in FRAMEWORKS)


# --- DoD 8140: versions in file names ---------------------------------------------------


@pytest.mark.unit
@pytest.mark.parametrize(
    ("old", "new"),
    [
        (
            "(U) 2026-07-01_8140LearningModsv2.0.pdf?ver=a",
            "(U) 2027-01-15_8140LearningModsv2.1.pdf",
        ),
        ("Copy of (U) 2026-10-05 DoD 8140 Qual Matrix v3.0.xlsx", "DoD 8140 Qual Matrix v4.xlsx"),
        ("08192025 DCWF Coding Guide V1.6.pdf", "(U) 2027-02-01 DCWF Coding Guide V2.pdf"),
        ("DCWF_DoW-Factsheet_2026_V2.pdf", "DCWF_DoW-Factsheet_2027_V1.pdf"),
    ],
)
def test_versions_of_one_document_share_a_key(old, new):
    assert dod_8140.same_document_key(WORKFORCE + old) == dod_8140.same_document_key(
        WORKFORCE + new
    )


@pytest.mark.unit
def test_catalog_documents_have_distinct_keys():
    docs = [d for d in _docs("dod-8140") if "cyberworkforce.mil" in d.url]
    assert len({dod_8140.same_document_key(d.url) for d in docs}) == len(docs) > 20
    assert all(dod_8140.keep_workforce(d.url, "") for d in docs)


@pytest.fixture
def workforce(monkeypatch):
    """Read the 8140 listing with scripted library pages (None: the site refuses)."""

    def use(library, dcwf):
        pages = dict(zip(dod_8140.LIBRARY_PAGES, (library, dcwf)))

        def read(url, session=None):
            if pages[url] is None:
                raise FetchError(url, "HTTP 403", 403)
            return "".join(f'<a href="{u}">Download</a>' for u in pages[url]), url

        monkeypatch.setattr(dod_8140, "read_page", read)
        return dod_8140.read_listing(_docs("dod-8140"))

    return use


@pytest.mark.unit
def test_new_matrix_keeps_our_name_and_dcwf_page_falls_back(workforce):
    new = WORKFORCE + "QM/XLS/(U) 2027-01-20 DoD 8140 Qual Matrix v3.1.xlsx"
    listing = workforce([new], None)
    matrix = next(d for d in listing.documents if d.title == "DoD 8140 Qualification Matrix")
    assert matrix.filename == "DoD-8140-Qualification-Matrix.xlsx"
    assert matrix.url == quote(new, safe=":/()%?=&")
    assert listing.live == {"dod-8140-qualification-matrix.xlsx"}
    names = {d.filename for d in listing.documents}
    assert "DCWF-Tool.xlsx" in names  # its page was refused: the catalog's copy stands in
    assert "DoD-8140-Desk-Guide.pptx" not in names  # its page was read and no longer has it
    assert "DoD 8140 Desk Guide" in listing.notice and "HTTP 403" in listing.notice
    assert "DoDD-8140-01.pdf" in names  # from the DoD CIO library


@pytest.mark.unit
def test_both_workforce_pages_refused_uses_the_catalog(workforce):
    listing = workforce(None, None)
    assert {d.id for d in listing.documents} == {d.id for d in _docs("dod-8140")}
    assert not listing.live and "No longer in" not in listing.notice


@pytest.mark.unit
def test_empty_workforce_page_is_not_read_as_everything_withdrawn(workforce):
    listing = workforce([], [])
    assert len(listing.documents) == len(_docs("dod-8140"))
    assert "no documents on the page" in listing.notice


# --- shared page reading ------------------------------------------------------------


@pytest.mark.unit
def test_readable_catalog_name_matches_by_address(monkeypatch):
    html = f'<a href="{ESD}851001p.pdf?ver=abc">DoWI 8510.01</a>'
    monkeypatch.setattr(pages_mod, "read_page", lambda u, s=None: (html, u))
    listed = DocumentEntry(id="t/rmf", title="RMF", filename="RMF.pdf", url=ESD + "851001p.pdf")
    docs, listed_only, _e, _r = pages_mod.collect_documents("t", ("p",), (listed,), dod_zt.keep)
    assert [(d.filename, d.title) for d in docs] == [("RMF.pdf", "RMF")]
    assert docs[0].url.endswith("?ver=abc") and not listed_only


@pytest.mark.unit
@pytest.mark.parametrize("refused", [False, True])
def test_a_page_is_read_once_per_session(monkeypatch, refused):
    calls = []

    def fetch(session, url):
        calls.append(url)
        if refused:
            raise FetchError(url, "HTTP 403", 403)
        return "<html></html>", url

    monkeypatch.setattr(pages_mod, "fetch_page", fetch)
    monkeypatch.setattr(pages_mod, "playwright_available", lambda: False)

    def read():
        try:
            return pages_mod.read_page("https://x.gov/")
        except FetchError as exc:
            return exc.status

    with browser_session():
        assert read() == read() and len(calls) == 1
    read()
    read()
    assert len(calls) == 3  # outside a session nothing is remembered


class _Page:
    """A browser page whose main document answers with each of *statuses* in turn."""

    url, main_frame = "https://x.mil/", "main"

    def __init__(self, statuses):
        self.statuses = statuses

    def on(self, _event, handler):
        self.handler = handler

    def goto(self, url, **_k):
        for status, frame in self.statuses:
            request = type("R", (), {"is_navigation_request": lambda self: True})()
            self.handler(type("A", (), {"status": status, "frame": frame, "request": request})())

    def wait_for_timeout(self, _ms):
        pass

    def content(self):
        return "<h1>page</h1>"

    def close(self):
        pass


@pytest.mark.unit
@pytest.mark.parametrize(
    ("statuses", "ok"),
    [
        ([(200, "main")], True),
        ([(403, "main")], False),
        ([(403, "main"), (200, "main")], True),  # a browser check, then the page
        ([(200, "main"), (404, "ad")], True),  # an embedded frame does not count
    ],
)
def test_browser_error_page_is_not_a_page(monkeypatch, statuses, ok):
    from contextlib import contextmanager

    browser = type("B", (), {"new_page": lambda self, **_k: _Page(statuses)})()

    @contextmanager
    def opened():
        yield browser

    monkeypatch.setattr(pages_mod, "open_browser", opened)
    if ok:
        assert pages_mod.browser_page("https://x.mil/")[0] == "<h1>page</h1>"
    else:
        with pytest.raises(FetchError, match="HTTP 403"):
            pages_mod.browser_page("https://x.mil/")


# --- DoD RMF ------------------------------------------------------------------------


@pytest.mark.unit
def test_dod_rmf_filter_matches_its_catalog_and_shares_only_the_core_policies():
    docs = _docs("dod-rmf")
    assert all(dod_rmf.keep(d.url, "") for d in docs)
    assert not dod_rmf.keep(LIBRARY + "20220204-cATO-memo.PDF", "")  # in the DevSecOps set
    shared = {d.url for d in docs if any(m.keep(d.url, "") for m in FRAMEWORKS)}
    assert shared == {d.url for d in docs if "/dodi/85" in d.url and "858201" not in d.url}
    zero_trust = {d.filename: d.url for d in _docs("dod-zt")}
    assert all(zero_trust[d.filename] == d.url for d in docs if d.url in shared)
