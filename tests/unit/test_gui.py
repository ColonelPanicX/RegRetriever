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
    assert set(lib.fw_items) == {fw.key for fw in win.frameworks if not fw.supplied}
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


def _window(tmp_path, have=()):
    """A window whose data folder already holds the first *n* documents of some frameworks."""
    from regretriever.gui.app import MainWindow
    from regretriever.settings import Settings

    data = tmp_path / "data"
    win = MainWindow(Settings(data_folder=str(data), refresh_catalog_on_start=False))
    for key, n in have:
        fw = next(f for f in win.frameworks if f.key == key)
        (data / fw.subdir).mkdir(parents=True, exist_ok=True)
        for d in [d for d in fw.documents if not d.watched][:n]:
            (data / fw.subdir / d.filename).write_bytes(b"x")
    win.library.refresh()
    return win


@pytest.mark.unit
def test_fedramp_lists_single_documents_first_then_its_submenus(qt_app, tmp_path):
    win = _window(tmp_path)
    item = win.library.fw_items["fedramp"]
    rows = [(item.child(i).text(0), item.child(i).childCount()) for i in range(item.childCount())]
    assert [n for _, n in rows[:3]] == [0, 0, 0]
    assert rows[3:] == [("LEGACY", 26), ("FedRAMP 20x", 3), ("FedRAMP Rev5", 3)]
    win.close()


@pytest.mark.unit
def test_documents_on_this_pc_are_counted_and_marked_without_any_ticks(qt_app, tmp_path):
    from regretriever.gui.library import ON_PC

    win = _window(tmp_path, [("cmmc", 99), ("dfars-far", 1), ("cisa-zt", 1)])
    lib = win.library
    assert lib.read_picks() == {}
    assert (lib.stats["here_fw"].text(), lib.stats["here"].text()) == ("3", "17")
    assert "have" not in lib.stats  # one count of what is here, not two
    assert lib.fw_items["cmmc"].data(0, ON_PC) and lib.fw_items["cisa-zt"].child(0).data(0, ON_PC)
    assert not lib.fw_items["dfars-far"].data(0, ON_PC)  # only one of its documents is here
    win.close()


@pytest.mark.unit
def test_groups_collapse_stay_collapsed_and_open_for_a_search(qt_app, tmp_path):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    win = _window(tmp_path)
    win.show()
    lib = win.library

    def nist():
        return lib.tree.topLevelItem(0)

    def click(dx):
        at = lib.tree.visualItemRect(nist())
        QTest.mouseClick(
            lib.tree.viewport(),
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            QPoint(dx, at.center().y()),
        )

    assert nist().isExpanded()
    click(60)  # the heading
    assert not nist().isExpanded()
    click(10)  # the arrow
    assert nist().isExpanded()
    click(60)
    lib.refresh()
    assert not nist().isExpanded()
    lib.search.setText("800-171")
    lib._filter()
    assert nist().isExpanded()
    lib.search.setText("")
    lib._filter()
    assert not nist().isExpanded()
    win.close()


@pytest.mark.unit
def test_icon_and_logo_load(qt_app):
    from regretriever.gui import theme

    assert theme.assets_load()
    sizes = {s.width() for s in qt_app.windowIcon().availableSizes()}
    assert {16, 24, 32, 48, 256} <= sizes
    sharp = theme.logo(36, 2.0)
    assert sharp.width() == 72 and sharp.devicePixelRatio() == 2.0


@pytest.mark.unit
def test_downloading_screen_shows_signs_of_life(qt_app, tmp_path, monkeypatch):
    from regretriever.gui import run_view
    from regretriever.gui.app import MainWindow
    from regretriever.settings import Settings

    win = MainWindow(Settings(data_folder=str(tmp_path / "data"), refresh_catalog_on_start=False))
    monkeypatch.setattr(MainWindow, "job_running", property(lambda self: True))
    view, fw = win.run_view, _fw()
    view.begin([fw], {fw.key: 3}, "Downloading…")
    row = view.rows[fw.key]

    # Nothing to count yet: the bar keeps moving and the step says what is under way.
    view.handle("start", fw.key)
    view.handle("activity", fw.key, "Connecting to example.gov", False)
    assert row.bar.maximum() == 0 and view.step.text() == "Connecting to example.gov"
    assert "Connecting" not in view.log.toPlainText()
    view.handle("activity", fw.key, "example.gov did not answer. Trying again in 4 s", True)
    assert "did not answer" in view.log.toPlainText()

    # A long silence is explained, not hidden.
    view.last_news -= run_view.QUIET_SECONDS + 1
    view.tick()
    assert "still working" in view.pulse.text()

    # Files: a real bar, bytes counted once, and a line in the log.
    view.handle("total", fw.key, 2)
    view.handle("transfer", fw.key, "a.pdf", 1_000_000, 4_000_000)
    assert row.bar.maximum() == run_view.SCALE and "25%" in view.step.text()
    view.handle("transfer", fw.key, "a.pdf", 4_000_000, 4_000_000)
    view.handle("file", fw.key, "a.pdf", "downloaded")
    assert view.received == 4_000_000
    assert "Saved: a.pdf (4.0 MB)" in view.log.toPlainText()

    # If the work dies without a word, the screen says so instead of ticking forever.
    monkeypatch.setattr(MainWindow, "job_running", property(lambda self: False))
    for _ in range(3):
        view.tick()
    assert "stopped unexpectedly" in view.now.text() and not view.ticker.isActive()
    win.close()


@pytest.mark.unit
def test_sidebar_dots_move_only_while_a_download_runs(qt_app, tmp_path, monkeypatch):
    from regretriever.gui import app as gui_app
    from regretriever.gui import widgets
    from regretriever.settings import Settings

    class FakeJob:
        def __init__(self, *_args, **_kwargs):
            self.alive = True

        def start(self):
            pass

        def is_alive(self):
            return self.alive

        def join(self, timeout=None):
            self.alive = False

    monkeypatch.setattr(gui_app.engine, "Job", FakeJob)
    monkeypatch.setattr(widgets, "reduced_motion", lambda: False)
    win = gui_app.MainWindow(
        Settings(
            data_folder=str(tmp_path),
            refresh_catalog_on_start=False,
            open_folder_after_download=False,
        )
    )
    work = [(win.frameworks[0], None)]
    assert widgets.reduced_motion() is False
    assert not win.dots.timer.isActive()
    win.start_job(work)
    assert win.dots.on and win.dots.timer.isActive()
    win._on_event(("finished", "", JobResults(started="2027-01-01T00:00:00")))
    assert not win.dots.on and not win.dots.timer.isActive()

    # A job that dies stops the dots too, and "reduce motion" keeps them still.
    monkeypatch.setattr(widgets, "reduced_motion", lambda: True)
    win.start_job(work)
    assert win.dots.on and not win.dots.timer.isActive()
    win.job.alive = False
    for _ in range(3):
        win.run_view.tick()
    assert not win.dots.on
    win.close()


@pytest.mark.unit
def test_sizes_and_times_read_naturally():
    pytest.importorskip("PySide6.QtWidgets", exc_type=ImportError)
    from regretriever.gui.run_view import clock_text, size_text

    assert [size_text(n) for n in (640_000, 6_200_000, 1_400_000_000)] == [
        "640 KB",
        "6.2 MB",
        "1.40 GB",
    ]
    assert [clock_text(s) for s in (7, 760, 3723)] == ["0:07", "12:40", "1:02:03"]
