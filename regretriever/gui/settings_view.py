"""Settings screen: save folder, switches, appearance."""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QVBoxLayout,
    QWidget,
)

from regretriever.engine import open_path
from regretriever.gui.widgets import button, frame, label

if TYPE_CHECKING:
    from regretriever.gui.app import MainWindow

SWITCHES = (
    (
        "open_folder_after_download",
        "Open the folder when a download finishes",
        "Opens the framework's own folder when you downloaded one framework, or the main "
        "folder when you downloaded several.",
    ),
    (
        "refresh_catalog_on_start",
        "Update the document list when the app opens",
        "Gets fixed web addresses and newly added documents. Takes a second and needs "
        "internet. Takes effect the next time the app opens.",
    ),
    (
        "browser_fallback",
        "Use your web browser when a website blocks a download",
        "Some government sites refuse plain downloads. RegRetriever can ask Microsoft Edge "
        "or Google Chrome, already on your PC, to fetch the file instead. The browser stays "
        "hidden. Web pages are always saved as PDF with the browser.",
    ),
)
APPEARANCE = (("Dark", "dark"), ("Light", "light"), ("System", "system"))


def app_version() -> str:
    try:
        return version("regretriever")
    except PackageNotFoundError:
        return "(development copy)"


class SettingsView(QWidget):
    def __init__(self, win: "MainWindow") -> None:
        super().__init__()
        self.setObjectName("body")
        self.win = win
        v = QVBoxLayout(self)
        v.setContentsMargins(40, 24, 40, 24)
        v.addWidget(label("Settings", "h1"))
        v.addSpacing(14)

        box = self._section(v)
        box.addWidget(label("Where documents are saved", "h3"))
        row = QHBoxLayout()
        self.folder = label("", "path")
        row.addWidget(self.folder, 1)
        browse = button("Browse…")
        browse.clicked.connect(self._browse)
        row.addWidget(browse)
        opener = button("Open")
        opener.setAccessibleName("Open the documents folder")
        opener.clicked.connect(lambda: open_path(self.win.folder))
        row.addWidget(opener)
        box.addLayout(row)
        note = label(
            "Each framework gets its own folder inside. RegRetriever Sources.csv in this "
            "folder lists every document and where it came from.",
            "muted",
        )
        note.setWordWrap(True)
        box.addWidget(note)

        box = self._section(v)
        self.checks: dict[str, QCheckBox] = {}
        for i, (key, text, help_text) in enumerate(SWITCHES):
            if i:
                box.addSpacing(8)
            check = QCheckBox(text)
            check.setChecked(bool(getattr(win.settings, key)))
            check.toggled.connect(lambda on, k=key: self.win.change_setting(k, on))
            box.addWidget(check)
            helper = label(help_text, "muted")
            helper.setWordWrap(True)
            helper.setContentsMargins(30, 0, 0, 0)
            box.addWidget(helper)
            self.checks[key] = check

        box = self._section(v)
        row = QHBoxLayout()
        row.addWidget(label("Appearance", "h3"))
        row.addStretch()
        self.modes = QButtonGroup(self)
        for text, mode in APPEARANCE:
            seg = button(text, "seg")
            seg.setCheckable(True)
            seg.setChecked(win.settings.appearance == mode)
            seg.clicked.connect(lambda _c=False, m=mode: self.win.change_setting("appearance", m))
            self.modes.addButton(seg)
            row.addWidget(seg)
        box.addLayout(row)

        v.addSpacing(6)
        v.addWidget(label(f"RegRetriever {app_version()}", "muted"))
        v.addStretch()

    def _section(self, parent: QVBoxLayout) -> QVBoxLayout:
        box: QFrame = frame("panel")
        inner = QVBoxLayout(box)
        inner.setContentsMargins(22, 18, 22, 18)
        inner.setSpacing(8)
        parent.addWidget(box)
        parent.addSpacing(14)
        return inner

    def refresh(self) -> None:
        self.folder.setText(str(self.win.folder))

    def _browse(self) -> None:
        picked = QFileDialog.getExistingDirectory(
            self, "Where should RegRetriever save documents?", str(self.win.folder)
        )
        if picked:
            self.win.set_folder(Path(picked))
