"""Source list (RegRetriever Sources.csv) tests: no network."""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from regretriever.catalog import Catalog, DocumentEntry, FrameworkSource
from regretriever.sources import COLUMNS, SOURCES_FILE, FrameworkInfo, build_rows, write_sources
from regretriever.state import StateFile

PAGE = "https://www.cisa.gov/news-events/directives/all"


def _catalog() -> Catalog:
    docs = (
        DocumentEntry(
            id="cisa-bod/bod-18-01",
            title="BOD 18-01: Enhance Email and Web Security",
            filename="bod-18-01.pdf",
            url="https://www.cisa.gov/news-events/directives/bod-18-01",
            fetch="page-pdf",
            verified="2026-12-10",
        ),
        DocumentEntry(
            id="cisa-bod/bod-22-01",
            title="BOD 22-01",
            filename="bod-22-01.pdf",
            url="https://www.cisa.gov/news-events/directives/bod-22-01",
            fetch="page-pdf",
        ),
        DocumentEntry(
            id="cisa-bod/schema",
            title="Schema",
            filename="schema.json",
            url="https://www.cisa.gov/schema.json",
        ),
    )
    src = FrameworkSource("cisa-bod", "CISA", PAGE, "scrape", docs)
    return Catalog(1, "2026-12-31", {"cisa-bod": src})


FW = [FrameworkInfo("cisa-bod", "Binding Operational Directives", "cisa-bod")]


@pytest.mark.unit
def test_rows_cover_downloaded_missing_and_extra_files(tmp_path: Path) -> None:
    state = StateFile(tmp_path)
    got = tmp_path / "cisa-bod" / "bod-18-01.pdf"
    got.parent.mkdir()
    got.write_bytes(b"%PDF-1.7")
    state.record(
        got,
        "https://www.cisa.gov/news-events/directives/bod-18-01",
        converted="web page saved as PDF",
    )
    schema = tmp_path / "cisa-bod" / "machine-readable" / "schema.json"
    schema.parent.mkdir()
    schema.write_text("{}")
    state.record(schema, "https://www.cisa.gov/schema.json")
    extra = tmp_path / "cisa-bod" / "bod-26-09.pdf"
    extra.write_bytes(b"%PDF-1.7")
    state.record(extra, "https://www.cisa.gov/news-events/directives/bod-26-09")

    rows = build_rows(tmp_path, FW, _catalog(), state.entries())
    by_name = {r["File name"]: r for r in rows}
    assert list(by_name) == ["bod-18-01.pdf", "bod-22-01.pdf", "schema.json", "bod-26-09.pdf"]

    first = by_name["bod-18-01.pdf"]
    assert first["On this PC"] == "Yes" and len(first["Downloaded"]) == 10
    assert first["Converted"] == "web page saved as PDF"
    assert first["Source page"] == PAGE and first["Publisher"] == "CISA"
    assert first["Link verified"] == "2026-12-10" and len(first["SHA-256"]) == 64

    missing = by_name["bod-22-01.pdf"]
    assert missing["On this PC"] == "No" and missing["Downloaded"] == missing["SHA-256"] == ""
    assert missing["Source URL"] == "https://www.cisa.gov/news-events/directives/bod-22-01"

    assert by_name["schema.json"]["Folder"] == str(Path("cisa-bod", "machine-readable"))
    assert by_name["schema.json"]["On this PC"] == "Yes"
    assert by_name["bod-26-09.pdf"]["Source URL"].endswith("bod-26-09")


@pytest.mark.unit
def test_dfars_source_is_the_public_ecfr_page(tmp_path: Path) -> None:
    api = "https://www.ecfr.gov/api/renderer/v1/content/enhanced/current/title-48"
    doc = DocumentEntry("dfars-far/x", "DFARS X", "x.pdf", f"{api}?part=252&section=252.204-7012")
    src = FrameworkSource(
        "dfars-far", "eCFR", "https://www.ecfr.gov/current/title-48", "none", (doc,)
    )
    rows = build_rows(
        tmp_path,
        [FrameworkInfo("dfars-far", "DFARS", "dfars-far")],
        Catalog(1, "", {"dfars-far": src}),
        {},
    )
    assert rows[0]["Source URL"] == "https://www.ecfr.gov/current/title-48/section-252.204-7012"


@pytest.mark.unit
def test_written_file_opens_as_utf8_csv_with_header(tmp_path: Path) -> None:
    path = write_sources(tmp_path, FW, _catalog(), {})
    assert path == tmp_path / SOURCES_FILE
    assert path.read_bytes().startswith(b"\xef\xbb\xbf")  # BOM, so Excel reads UTF-8
    with path.open(encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        assert tuple(reader.fieldnames or ()) == COLUMNS
        assert len(list(reader)) == 3
    assert not list(tmp_path.glob("*.part"))


@pytest.mark.unit
def test_unknown_framework_still_lists_files_on_disk(tmp_path: Path) -> None:
    state = StateFile(tmp_path)
    f = tmp_path / "final-pubs" / "SP" / "NIST.SP.800-53r5.pdf"
    f.parent.mkdir(parents=True)
    f.write_bytes(b"%PDF")
    state.record(f, "https://nvlpubs.nist.gov/nistpubs/SpecialPublications/NIST.SP.800-53r5.pdf")
    rows = build_rows(
        tmp_path,
        [FrameworkInfo("nist-finals", "NIST Final Publications", "final-pubs")],
        None,
        state.entries(),
    )
    assert [r["File name"] for r in rows] == ["NIST.SP.800-53r5.pdf"]
    assert rows[0]["Folder"] == str(Path("final-pubs", "SP"))
