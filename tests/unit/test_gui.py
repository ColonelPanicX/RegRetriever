"""Desktop app: what the ticks mean (plain Python), and the Qt window starting off screen."""

from __future__ import annotations

import os

import pytest

from regretriever.engine import Document, Framework, FrameworkResult, JobResults
from regretriever.gui.selection import after_run, folder_for, plan


def _fw(key="demo", expected=3, docs=None):
    docs = docs if docs is not None else [Document(f"Doc {n}", f"doc-{n}.pdf") for n in "abc"]
    return Framework("Group", key, key.title(), key, expected, docs)


def _plan(fw, here, picks):
    return plan([fw], {fw.key: fw.documents}, {fw.key: here}, picks)


# --- plan: count only what is missing -----------------------------------------------


@pytest.mark.unit
def test_whole_framework_first_download_runs_everything():
    [item] = _plan(_fw(), set(), {"demo": None})
    assert (item.missing, item.have, item.wanted) == (3, 0, None)


@pytest.mark.unit
def test_whole_framework_fetches_only_missing_files():
    [item] = _plan(_fw(), {"doc-a.pdf"}, {"demo": None})
    assert (item.missing, item.have) == (2, 1)
    assert item.wanted == {"doc-b.pdf", "doc-c.pdf"}


@pytest.mark.unit
def test_everything_here_means_nothing_to_download():
    [item] = _plan(_fw(), {"doc-a.pdf", "doc-b.pdf", "doc-c.pdf"}, {"demo": None})
    assert (item.missing, item.have, item.wanted) == (0, 3, set())


@pytest.mark.unit
def test_single_documents_before_the_first_download():
    [item] = _plan(_fw(), set(), {"demo": frozenset({"doc-b.pdf"})})
    assert (item.missing, item.wanted) == (1, {"doc-b.pdf"})


@pytest.mark.unit
def test_not_published_documents_are_not_counted_as_missing():
    fw = _fw(docs=[Document("A", "a.pdf"), Document("Gone", "gone.pdf", watched=True)])
    [item] = _plan(fw, {"a.pdf"}, {"demo": None})
    assert (item.missing, item.have, item.not_published) == (0, 1, 1)


@pytest.mark.unit
def test_unticked_frameworks_are_left_out():
    assert _plan(_fw(), set(), {}) == []


# --- after a run: clear the ticks, keep failures --------------------------------------


def _results(**fields):
    return JobResults(
        started="2027-01-01T10:00:00", frameworks=[FrameworkResult("demo", "Demo", **fields)]
    )


@pytest.mark.unit
def test_clean_run_unticks_the_framework():
    docs = {"demo": _fw().documents}
    assert after_run({"demo": None}, _results(downloaded=["doc-a.pdf"]), docs) == {}


@pytest.mark.unit
def test_failed_files_stay_ticked_for_one_click_retry():
    docs = {"demo": _fw().documents}
    res = _results(failed=[["doc-b.pdf", "HTTP 404", ""]], manual=[["doc-c.pdf", "https://x.gov"]])
    assert after_run({"demo": None}, res, docs) == {"demo": frozenset({"doc-b.pdf", "doc-c.pdf"})}


@pytest.mark.unit
def test_failure_not_known_by_name_keeps_the_whole_framework():
    docs = {"demo": _fw().documents}
    res = _results(failed=[["surprise.pdf", "HTTP 500", ""]])
    assert after_run({"demo": frozenset({"doc-a.pdf"})}, res, docs) == {"demo": None}


@pytest.mark.unit
def test_stopped_run_keeps_the_ticks_and_other_frameworks_are_untouched():
    docs = {"demo": _fw().documents}
    picks = {"demo": None, "other": None}
    assert after_run(picks, _results(stopped=True), docs) == picks


@pytest.mark.unit
def test_open_folder_goes_to_the_framework_when_there_is_one(tmp_path):
    fw = _fw()
    (tmp_path / "demo").mkdir()
    assert folder_for(tmp_path, [fw], ["demo"]) == tmp_path / "demo"
    assert folder_for(tmp_path, [fw], ["demo", "other"]) == tmp_path
    assert folder_for(tmp_path, [_fw("empty")], ["empty"]) == tmp_path  # not created yet


# --- the Qt window --------------------------------------------------------------------


@pytest.fixture
def qt_app(monkeypatch, tmp_path):
    pytest.importorskip("PySide6.QtWidgets", exc_type=ImportError)
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("REGRETRIEVER_SETTINGS", str(tmp_path / "settings.json"))
    from regretriever.gui import theme
    from regretriever.gui.app import make_app

    app = make_app()
    theme.apply(app, "dark")
    return app


@pytest.mark.unit
def test_window_lists_every_framework_and_the_nist_series(qt_app, tmp_path):
    from PySide6.QtCore import Qt

    from regretriever.gui.app import MainWindow
    from regretriever.settings import Settings

    win = MainWindow(Settings(data_folder=str(tmp_path / "data"), refresh_catalog_on_start=False))
    lib = win.library
    assert set(lib.fw_items) == {fw.key for fw in win.frameworks}
    nist = lib.fw_items["nist-finals"]
    series = [nist.child(i).text(0) for i in range(nist.childCount())]
    assert "SP 800" in series and "FIPS" in series

    # Tick one document under a series: the framework is partly ticked, one to download.
    sp800 = nist.child(series.index("SP 800"))
    sp800.child(0).setCheckState(0, Qt.CheckState.Checked)
    picks = lib.read_picks()
    assert len(picks["nist-finals"]) == 1
    lib._update_summary()
    assert lib.download_btn.text() == "Download 1 document" and lib.download_btn.isEnabled()

    # The ticks survive a rebuild, and searching hides what does not match.
    lib.refresh()
    assert lib.read_picks() == picks
    lib.search.setText("zero trust")
    lib._filter()
    assert not lib.fw_items["cisa-zt"].isHidden() and lib.fw_items["nist-drafts"].isHidden()
    win.close()


@pytest.mark.unit
def test_switching_to_light_mode_restyles(qt_app, tmp_path):
    from regretriever.gui import theme
    from regretriever.gui.app import MainWindow
    from regretriever.settings import Settings

    win = MainWindow(Settings(data_folder=str(tmp_path / "data"), refresh_catalog_on_start=False))
    win.change_setting("appearance", "light")
    assert theme.current.name == "light" and "#f5f6f8" in qt_app.styleSheet()
    assert os.path.exists(tmp_path / "settings.json")
    win.close()
