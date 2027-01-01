"""Tests for DoD cloud (TASK-143): link filter, DISA's table, new releases replacing old."""

from __future__ import annotations

import json

import pytest

import regretriever.downloaders.pages as pages_mod
from regretriever.catalog import _load_bundled
from regretriever.downloaders import dod_cloud
from regretriever.downloaders.base import FetchError
from regretriever.state import StateFile

CIO = "https://dowcio.war.gov/Portals/0/Documents/Library/"
DL = "https://dl.dod.cyber.mil/wp-content/uploads/"
OLD_SRG = DL + "stigs/zip/U_Cloud_Computing_Y26M06_SRG.zip"
NEW_SRG = DL + "stigs/zip/U_Cloud_Computing_Y26M12_SRG.zip"
SRG_FILE = "DoD-Cloud-Computing-SRG.zip"


def _row(number: str, title: str, url: str) -> dict:
    return {"Name": number, "FileName": title, "DownloadLink": url}


def _catalog_docs():
    return _load_bundled().framework("dod-cloud").documents


@pytest.mark.unit
@pytest.mark.parametrize(
    ("url", "kept"),
    [
        (CIO + "CloudSecurityPlaybookVol1.pdf", True),
        (CIO + "CNAP_RefDesign_v1.0.pdf", True),
        (CIO + "DoDCloudFinOpsStrategy.pdf", True),
        (CIO + "DoDRefDesignCloudGithub.pdf?ver=x", False),  # dod-devsecops
        (CIO + "FEDRAMP-EquivalencyCloudServiceProviders.pdf", False),  # cmmc
        (CIO + "DevSecOpsStateOf.pdf", False),
        ("https://example.org/Documents/Cloud.pdf", False),
        ("https://dowcio.war.gov/Library/Cloud", False),
    ],
)
def test_filter(url, kept):
    assert dod_cloud.keep(url, "") is kept


@pytest.mark.unit
def test_every_cio_document_in_the_catalog_passes_the_filter():
    docs = [d for d in _catalog_docs() if d.section != dod_cloud.DISA_SECTION]
    assert docs and all(dod_cloud.keep(d.url, d.title) for d in docs)
    assert all(pages_mod.filename_for(d.url) == d.filename for d in docs)


@pytest.mark.unit
def test_table_rows_skip_forms_other_hosts_and_other_replies():
    rows = [
        _row("File-0246", "Cloud Computing SRG", OLD_SRG),
        _row("File-0244", "Cloud Change Request Form", DL + "cloud/pdf/form.pdf"),
        _row("File-9", "Elsewhere", "https://example.org/a.pdf"),
        {"Name": "File-10"},
    ]
    assert dod_cloud.table_rows(json.dumps({"returnValue": rows})) == rows[:1]
    assert dod_cloud.table_rows(json.dumps({"menuItems": []})) == []
    assert dod_cloud.table_rows("[]") == []


@pytest.mark.unit
def test_new_release_keeps_our_name_and_title():
    listing = dod_cloud.merge_table([_row("File-0246", "Cloud SRG", NEW_SRG)], _catalog_docs())
    srg = listing.documents[0]
    assert (srg.filename, srg.url, srg.mirrors) == (SRG_FILE, NEW_SRG, ())
    assert srg.title.startswith("DoD Cloud Computing Security Requirements Guide")
    assert listing.live and "No longer in DISA's" in listing.notice  # the other eight
    assert sum(d.section == "DISA" for d in listing.documents) == 1


@pytest.mark.unit
def test_unknown_row_is_added_under_its_own_name():
    row = _row("File-3000", "New Guide", DL + "cloud/pdf/New Guide v1.pdf")
    doc = dod_cloud.merge_table([row], ()).documents[0]
    assert (doc.id, doc.title, doc.filename) == (
        "dod-cloud/file-3000",
        "New Guide",
        "New_Guide_v1.pdf",
    )
    assert doc.url.endswith("New%20Guide%20v1.pdf")


@pytest.mark.unit
def test_unreadable_table_falls_back_to_the_catalog():
    listing = dod_cloud.merge_table([], _catalog_docs())
    assert listing.documents == _catalog_docs() and not listing.live
    assert "Could not read DISA" in listing.notice


@pytest.fixture
def cloud(monkeypatch, tmp_path):
    """Run dod-cloud with a scripted DISA table; returns {file name: forced?} and the result."""
    state = StateFile(tmp_path)
    dest = tmp_path / "dod-cloud" / SRG_FILE
    dest.parent.mkdir()
    dest.write_bytes(b"PK old")

    def no_page(url, session=None):
        raise FetchError(url, "HTTP 403", 403)

    def run(rows, recorded, dry_run=False, msg=(True, "downloaded")):
        state.record(dest, recorded)
        forced = {}

        def download(session, doc, path, *, force, **_k):
            forced[doc.filename] = force
            return (*msg, doc.url)

        monkeypatch.setattr(pages_mod, "read_page", no_page)
        monkeypatch.setattr(pages_mod, "load_catalog", _load_bundled)
        monkeypatch.setattr(pages_mod, "download_document", download)
        monkeypatch.setattr(dod_cloud, "page_data", lambda url, find: rows)
        return forced, dod_cloud.run(tmp_path, dry_run=dry_run, state=state)

    return run


@pytest.mark.unit
def test_new_release_replaces_the_copy_on_disk(cloud):
    rows = [_row("File-0246", "Cloud SRG", NEW_SRG)]
    forced, _ = cloud(rows, recorded=OLD_SRG)
    assert forced[SRG_FILE] is True
    _, dry = cloud(rows, recorded=OLD_SRG, dry_run=True)
    assert SRG_FILE in dry.downloaded


@pytest.mark.unit
def test_same_release_is_not_fetched_again(cloud):
    forced, _ = cloud([_row("File-0246", "Cloud SRG", OLD_SRG)], recorded=OLD_SRG)
    assert forced[SRG_FILE] is False


@pytest.mark.unit
def test_catalog_fallback_never_replaces_a_newer_copy(cloud):
    forced, result = cloud([], recorded=NEW_SRG)
    assert forced[SRG_FILE] is False
    assert any("Could not read DISA" in n for n in result.notices)


@pytest.mark.unit
def test_missing_disa_file_is_an_error_not_withdrawn(cloud):
    rows = [_row("File-0246", "Cloud SRG", OLD_SRG)]
    _, result = cloud(rows, recorded=OLD_SRG, msg=(False, "HTTP 404"))
    assert SRG_FILE in [e[0] for e in result.errors]
