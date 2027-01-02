"""Documents the user supplies. Every file here is a dummy: nothing depends on real ones."""

from __future__ import annotations

import csv
import os

import pytest

from regretriever import engine
from regretriever.downloaders.supplied import AlreadyThere, SupplyError
from regretriever.state import StateFile

pytestmark = pytest.mark.unit
SETS = ["iso27k", "iec62443", "pci-dss", "soc2", "cis-benchmarks"]


def _fw(key):
    return next(f for f in engine.frameworks() if f.key == key)


def _file(folder, name, data=b"%PDF-1.7 dummy"):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_bytes(data)
    return folder / name


def _sources(folder):
    with (folder / "RegRetriever Sources.csv").open(encoding="utf-8-sig", newline="") as fh:
        return {(r["Framework"], r["File name"]): r for r in csv.DictReader(fh)}


def test_every_placeholder_says_where_to_get_it_and_names_no_edition():
    assert [f.key for f in engine.frameworks() if f.supplied] == SETS
    for key in SETS:
        fw = _fw(key)
        assert fw.get_from.startswith("https://") and fw.expected == len(fw.documents)
        stems = [d.placeholder for d in fw.documents]
        assert len(set(stems)) == len(stems)
        assert all(d.get_from.startswith("https://") for d in fw.documents)
        assert not any(y in d.title + d.filename for d in fw.documents for y in ("201", "202"))


def test_any_file_name_and_type_fills_a_placeholder(tmp_path):
    fw, data = _fw("iso27k"), tmp_path / "data"
    mine = _file(tmp_path / "mine", "scan 0042 (final).DOCX", b"PK\x03\x04 dummy")
    path = engine.add_document(data, fw, mine, "ISO-IEC-27001.pdf")
    assert path == data / "iso27k" / "ISO-IEC-27001.docx" and mine.exists()
    doc = next(d for d in engine.documents_for(data, fw) if "27001" in d.title)
    assert doc.filename == "ISO-IEC-27001.docx" and doc.placeholder == "ISO-IEC-27001.pdf"
    assert len(engine.documents_for(data, fw)) == len(fw.documents)
    row = _sources(data)[(fw.label, "ISO-IEC-27001.docx")]
    assert row["How"] == "Supplied by you (scan 0042 (final).DOCX)"
    assert (row["On this PC"], row["Source URL"]) == ("Yes", "")


def test_replacing_needs_a_yes_and_leaves_one_copy(tmp_path):
    fw, data = _fw("pci-dss"), tmp_path / "data"
    old = _file(tmp_path, "old.pdf")
    new = _file(tmp_path, "new.docx", b"PK\x03\x04 new")
    engine.add_document(data, fw, old, "PCI-DSS.pdf")
    with pytest.raises(AlreadyThere):
        engine.add_document(data, fw, new, "PCI-DSS.pdf")
    assert (data / "pci-dss" / "PCI-DSS.pdf").read_bytes() == old.read_bytes()
    engine.add_document(data, fw, new, "PCI-DSS.pdf", replace=True)
    assert [p.name for p in engine.files_on_disk(data, fw)] == ["PCI-DSS.docx"]
    assert list(StateFile(data).entries()) == ["pci-dss/PCI-DSS.docx"]


@pytest.mark.parametrize(
    "name, data",
    [
        ("a.pdf", b""),
        ("a.pdf", b"<html>please log in</html>"),
        ("noext", b"x"),
        (".x.pdf", b"%PDF"),
    ],
)
def test_what_is_not_a_document_is_refused(tmp_path, name, data):
    with pytest.raises(SupplyError):
        engine.add_document(tmp_path / "data", _fw("soc2"), _file(tmp_path, name, data))
    assert not (tmp_path / "data" / "soc2").exists()


def test_only_supplied_sets_take_files(tmp_path):
    with pytest.raises(SupplyError):
        engine.add_document(tmp_path, _fw("gdpr"), _file(tmp_path / "m", "a.pdf"))


def test_adding_the_copy_already_in_place_changes_nothing(tmp_path):
    fw = _fw("soc2")
    path = _file(tmp_path / "soc2", "AICPA-SOC-2-Guide.pdf")
    assert engine.add_document(tmp_path, fw, path, "AICPA-SOC-2-Guide.pdf", replace=True) == path
    assert path.read_bytes() == b"%PDF-1.7 dummy"


def test_files_put_in_the_folder_by_hand_count(tmp_path):
    fw = _fw("cis-benchmarks")
    _file(tmp_path / "cis-benchmarks" / "Windows", "CIS Windows 11.pdf")
    _file(tmp_path / "cis-benchmarks", "~$open in Word.docx", b"lock")
    assert [d.filename for d in engine.documents_for(tmp_path, fw)] == ["CIS Windows 11.pdf"]
    assert engine.update_sources(tmp_path) == ""
    row = _sources(tmp_path)[(fw.label, "CIS Windows 11.pdf")]
    assert row["How"] == "Supplied by you (CIS Windows 11.pdf)"
    assert row["Folder"] == os.path.join("cis-benchmarks", "Windows")


def test_library_adds_a_file_to_a_placeholder(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QFileDialog, QMessageBox, QPushButton

    from regretriever.gui.app import MainWindow, make_app
    from regretriever.settings import Settings

    monkeypatch.setenv("REGRETRIEVER_SETTINGS", str(tmp_path / "settings.json"))
    app = make_app()
    data = tmp_path / "data"
    win = MainWindow(Settings(data_folder=str(data), refresh_catalog_on_start=False))
    lib = win.library

    def press(name):
        found = [b for b in lib.tree.findChildren(QPushButton) if b.accessibleName() == name]
        found[-1].click()
        app.sendPostedEvents(None, 52)  # DeferredDelete: the rebuilt list's old buttons
        app.processEvents()

    title = "SOC 2 reporting guide"
    bad = _file(tmp_path, "login.pdf", b"<html>")
    warned = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: warned.append(a[-1]))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a: (str(bad), ""))
    press(f"Add file: {title}")
    assert warned and not (data / "soc2").exists()

    good = _file(tmp_path, "whatever.pdf")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a: (str(good), ""))
    press(f"Add file: {title}")
    assert (data / "soc2" / "AICPA-SOC-2-Guide.pdf").exists()
    assert lib.stats["here"].text() == "1"
    press(f"Replace: {title}")  # now offered instead of Add
    assert not lib.read_picks() and not lib.update_btn.isEnabled()  # nothing to download
    win.close()
