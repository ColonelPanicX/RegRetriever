"""RegRetriever desktop app: the main window, sidebar and the link to the engine."""

from __future__ import annotations

import os
import sys
import threading
from pathlib import Path
from typing import Any, Optional

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QCloseEvent, QGuiApplication, QIcon
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from regretriever import engine
from regretriever.downloaders.base import set_browser_fallback
from regretriever.gui import theme
from regretriever.gui.library import LibraryView
from regretriever.gui.results_view import ResultsView
from regretriever.gui.run_view import RunView
from regretriever.gui.selection import after_run, folder_for
from regretriever.gui.settings_view import SettingsView
from regretriever.gui.widgets import WorkingDots, label
from regretriever.settings import Settings, load_settings, save_settings

PAGES = (
    ("library", "Library"),
    ("run", "Downloading"),
    ("results", "Results"),
    ("settings", "Settings"),
)
Work = list[tuple[engine.Framework, Optional[set[str]]]]


class _Bridge(QObject):
    """Carries events from worker threads to the window, on the window's own thread."""

    message = Signal(object)


class MainWindow(QMainWindow):
    def __init__(self, settings: Optional[Settings] = None) -> None:
        super().__init__()
        self.settings = settings or load_settings()
        _apply_environment(self.settings)
        self.setWindowTitle("RegRetriever")
        self.resize(1200, 760)
        self.setMinimumSize(1040, 660)

        self.frameworks = engine.frameworks(online=False)
        self.job: Optional[engine.Job] = None
        self.check_only = False
        self.bridge = _Bridge()
        self.bridge.message.connect(self._on_event)

        central = QWidget()
        row = QHBoxLayout(central)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        row.addWidget(self._build_sidebar())
        self.stack = QStackedWidget()
        row.addWidget(self.stack, 1)
        self.setCentralWidget(central)

        self.library = LibraryView(self)
        self.run_view = RunView(self)
        self.results_view = ResultsView(self)
        self.settings_view = SettingsView(self)
        self.pages: dict[str, QWidget] = {
            "library": self.library,
            "run": self.run_view,
            "results": self.results_view,
            "settings": self.settings_view,
        }
        for page in self.pages.values():
            self.stack.addWidget(page)
        self.library.refresh()
        self.settings_view.refresh()
        self.results_view.show_results(engine.load_results(self.folder))
        self.show_page("library")
        if self.settings.refresh_catalog_on_start:
            threading.Thread(target=self._refresh_online, daemon=True).start()

    # --- layout --------------------------------------------------------------------

    @property
    def folder(self) -> Path:
        return self.settings.folder

    def _build_sidebar(self) -> QFrame:
        bar = QFrame()
        bar.setObjectName("sidebar")
        bar.setFixedWidth(210)
        v = QVBoxLayout(bar)
        v.setContentsMargins(12, 22, 12, 20)
        brand = QHBoxLayout()
        brand.setContentsMargins(2, 0, 0, 18)
        brand.setSpacing(9)
        logo = label("")
        logo.setPixmap(theme.logo(36, self.devicePixelRatioF()))
        logo.setFixedSize(36, 36)
        logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        logo.setAccessibleName("RegRetriever")
        brand.addWidget(logo)
        brand.addWidget(label("RegRetriever", "brand"))
        brand.addStretch()
        v.addLayout(brand)
        self.nav = QListWidget()
        self.nav.setObjectName("nav")
        self.nav.setAccessibleName("Pages")
        self.nav.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.nav.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        for key, text in PAGES:
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, key)
            self.nav.addItem(item)
        self.nav.setFixedHeight(len(PAGES) * 46)
        self.nav.currentItemChanged.connect(self._nav_changed)
        self.nav.setRowHidden(1, True)  # Downloading: shown while a download runs
        self.dots = WorkingDots()
        self.nav.setItemWidget(self.nav.item(1), self.dots)
        v.addWidget(self.nav)
        v.addStretch()
        self.side_note = label("", "small")
        v.addWidget(self.side_note)
        self._update_side_note()
        return bar

    def _update_side_note(self, updated: str = "") -> None:
        updated = updated or engine.catalog_date(online=False)
        self.side_note.setText(f"Document list from\n{_us_date(updated)}")

    def show_page(self, name: str) -> None:
        index = [key for key, _ in PAGES].index(name)
        if self.nav.currentRow() != index:
            self.nav.setCurrentRow(index)  # calls _nav_changed
        else:
            self._nav_changed(self.nav.item(index), None)

    def _nav_changed(self, item: Optional[QListWidgetItem], _old: Any) -> None:
        if item is None:
            return
        name = item.data(Qt.ItemDataRole.UserRole)
        self.stack.setCurrentWidget(self.pages[name])
        if name == "library" and not self.job_running:
            self.library.refresh()

    # --- settings ------------------------------------------------------------------

    def set_folder(self, folder: Path) -> None:
        self.settings.data_folder = str(folder)
        save_settings(self.settings)
        self.library.refresh()
        self.settings_view.refresh()
        self.results_view.show_results(engine.load_results(folder))

    def change_setting(self, key: str, value: Any) -> None:
        setattr(self.settings, key, value)
        save_settings(self.settings)
        _apply_environment(self.settings)
        if key == "appearance":
            self.restyle()

    def restyle(self) -> None:
        app = QApplication.instance()
        if isinstance(app, QApplication):
            theme.apply(app, self.settings.appearance)
        self.library.refresh()
        self.results_view.show_results(self.results_view.results)

    def _refresh_online(self) -> None:
        try:
            fresh = engine.frameworks(online=True)
            updated = engine.catalog_date(online=True)
        except Exception:  # noqa: BLE001 - offline or the site is down: keep the bundled list
            return
        self.bridge.message.emit(("catalog", "", fresh, updated))

    # --- jobs ----------------------------------------------------------------------

    @property
    def job_running(self) -> bool:
        return self.job is not None and self.job.is_alive()

    def start_job(self, work: Work, check_only: bool = False) -> None:
        if self.job_running:
            self.show_page("run")
            return
        chosen = [fw for fw, _ in work]
        wanted = {fw.key: names for fw, names in work if names is not None}
        expected = {
            fw.key: len(names) if names is not None else max(fw.expected, 1) for fw, names in work
        }
        self.check_only = check_only
        heading = "Checking for updates…" if check_only else "Downloading…"
        self.run_view.begin(chosen, expected, heading)
        self.nav.setRowHidden(1, False)
        self.dots.start()
        self.show_page("run")
        self.job = engine.Job(
            self.folder, chosen, lambda *e: self.bridge.message.emit(e), wanted=wanted or None
        )
        self.job.start()
        self.library.refresh()  # disables Download while this runs

    def retry(self, result: engine.FrameworkResult) -> None:
        fw = next((f for f in self.frameworks if f.key == result.key), None)
        if fw is None:
            return
        names = {str(item[0]) for item in result.failed + result.manual}
        self.start_job([(fw, names or None)])

    def cancel_job(self) -> None:
        if self.job is not None:
            self.job.cancel()

    def _on_event(self, event: tuple[Any, ...]) -> None:
        kind, key, *args = event
        if kind == "catalog":
            self.frameworks = args[0]
            self._update_side_note(args[1])
            if not self.job_running:
                self.library.refresh()
            return
        self.run_view.handle(kind, key, *args)
        if kind == "finished":
            self._finished(args[0])

    def _finished(self, results: engine.JobResults) -> None:
        if self.job is not None:
            self.job.join(timeout=5)
        picks = self.library.read_picks()
        if not self.check_only:
            picks = after_run(picks, results, self.library.docs)
        self.library.set_picks(picks)
        self.results_view.show_results(results)
        self.nav.setRowHidden(1, True)
        self.dots.stop()
        self.show_page("results")
        if self.settings.open_folder_after_download and not results.cancelled:
            keys = [f.key for f in results.frameworks]
            engine.open_path(folder_for(self.folder, self.frameworks, keys))

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - Qt's name
        if self.job_running:
            answer = QMessageBox.question(
                self,
                "Stop downloading?",
                "A download is still running. Stop it and close RegRetriever?\n\n"
                "Files already finished are kept.",
            )
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            self.cancel_job()
            assert self.job is not None
            self.job.join(timeout=15)
        event.accept()


def _apply_environment(settings: Settings) -> None:
    set_browser_fallback(settings.browser_fallback)
    if settings.refresh_catalog_on_start:
        os.environ.pop("REGRETRIEVER_OFFLINE", None)
    else:
        os.environ["REGRETRIEVER_OFFLINE"] = "1"


def _us_date(iso: str) -> str:
    """2026-12-10 -> 12.10.2026."""
    parts = iso[:10].split("-")
    return f"{parts[1]}.{parts[2]}.{parts[0]}" if len(parts) == 3 else iso


def make_app() -> QApplication:
    existing = QApplication.instance()
    if isinstance(existing, QApplication):
        return existing
    app = QApplication(sys.argv)
    app.setApplicationName("RegRetriever")
    app.setOrganizationName("RegRetriever")
    app.setWindowIcon(QIcon(str(theme.ICON)))
    return app


def main() -> None:
    app = make_app()
    settings = load_settings()
    theme.apply(app, settings.appearance)
    win = MainWindow(settings)

    def follow_system(_scheme: Any) -> None:
        if win.settings.appearance == "system":
            win.restyle()

    QGuiApplication.styleHints().colorSchemeChanged.connect(follow_system)
    win.show()
    sys.exit(app.exec())
