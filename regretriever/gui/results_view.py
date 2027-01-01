"""Results screen: shown as soon as a download finishes. Totals, one line per framework
with its own Open folder, and anything that needs a look explained in plain English."""

from __future__ import annotations

import webbrowser
from datetime import datetime
from typing import TYPE_CHECKING, Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from regretriever.engine import FrameworkResult, JobResults, open_path, sources_file, write_report
from regretriever.gui.selection import folder_for, plural
from regretriever.gui.widgets import button, clear_layout, frame, label, scroller, separator

if TYPE_CHECKING:
    from regretriever.gui.app import MainWindow


def _wrap(text: str, name: str = "") -> QLabel:
    w = label(text, name or None)
    w.setWordWrap(True)
    return w


def summary_line(f: FrameworkResult) -> str:
    parts = [plural(len(f.downloaded) + len(f.skipped), "document")]
    if f.downloaded:
        parts.append(f"{len(f.downloaded):,} new")
    problems = len(f.failed) + len(f.manual)
    if problems:
        parts.append(f"{problems:,} need a look")
    if f.watched:
        parts.append(f"{len(f.watched):,} not published")
    if f.stopped:
        parts.append("stopped early")
    elif not f.downloaded and not problems:
        parts.append("all up to date")
    return " · ".join(parts)


class ResultsView(QWidget):
    def __init__(self, win: "MainWindow") -> None:
        super().__init__()
        self.setObjectName("body")
        self.win = win
        self.results: Optional[JobResults] = None
        v = QVBoxLayout(self)
        v.setContentsMargins(32, 26, 32, 24)

        head = QHBoxLayout()
        self.badge = label("✓", "badge")
        self.badge.setFixedSize(44, 44)
        self.badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        head.addWidget(self.badge)
        head.addSpacing(10)
        titles = QVBoxLayout()
        titles.setSpacing(0)
        self.headline = label("Results", "h1")
        titles.addWidget(self.headline)
        self.subline = label("", "muted")
        titles.addWidget(self.subline)
        head.addLayout(titles)
        head.addStretch()
        self.open_btn = button("Open folder", "primary")
        self.open_btn.setMinimumWidth(170)
        self.open_btn.clicked.connect(self._open_main)
        head.addWidget(self.open_btn)
        v.addLayout(head)
        v.addSpacing(18)

        tiles = QHBoxLayout()
        tiles.setSpacing(12)
        self.tiles: list[QLabel] = []
        for text in ("New", "Already here", "Need a look", "Not published right now"):
            box = frame("panel")
            bl = QVBoxLayout(box)
            bl.setContentsMargins(18, 12, 18, 12)
            bl.setSpacing(0)
            number = label("0", "number")
            bl.addWidget(number)
            bl.addWidget(label(text, "muted"))
            tiles.addWidget(box)
            self.tiles.append(number)
        v.addLayout(tiles)
        v.addSpacing(18)
        v.addWidget(label("By framework", "h3"))
        v.addSpacing(4)

        scroll, self.list = scroller()
        v.addWidget(scroll, 1)
        v.addSpacing(12)

        foot = QHBoxLayout()
        self.footnote = _wrap("", "small")
        foot.addWidget(self.footnote)
        foot.addStretch()
        back = button("Back to library")
        back.clicked.connect(lambda: win.show_page("library"))
        foot.addWidget(back)
        self.sources_btn = button("Open source list")
        self.sources_btn.setToolTip("Every document, where it came from, and whether you have it")
        self.sources_btn.clicked.connect(lambda: open_path(sources_file(self.win.folder)))
        foot.addWidget(self.sources_btn)
        self.report_btn = button("Save report")
        self.report_btn.clicked.connect(self._save_report)
        foot.addWidget(self.report_btn)
        v.addLayout(foot)

    # --- filling in ------------------------------------------------------------------

    def show_results(self, results: Optional[JobResults]) -> None:
        self.results = results
        clear_layout(self.list)
        has = results is not None
        self.open_btn.setVisible(has)
        self.report_btn.setEnabled(has)
        self.sources_btn.setEnabled(sources_file(self.win.folder).exists())
        if results is None:
            self._badge("", "")
            self.headline.setText("No downloads yet")
            self.subline.setText("Pick documents in the Library and press Download.")
            self.footnote.setText("")
            for tile in self.tiles:
                tile.setText("0")
            self.list.addStretch()
            return

        fws = results.frameworks
        problems = sum(len(f.failed) + len(f.manual) for f in fws)
        gone = sum(len(f.watched) for f in fws)
        if results.cancelled:
            self._badge("■", "warn")
            self.headline.setText("Download stopped")
        elif problems:
            self._badge("!", "warn")
            self.headline.setText("Download finished")
        else:
            self._badge("✓", "good")
            self.headline.setText("Download complete")
        parts = [
            plural(results.ok + problems, "document"),
            f"{results.new:,} new",
            f"{results.ok - results.new:,} already here",
        ]
        if problems:
            parts.append(f"{problems:,} need a look")
        self.subline.setText(": ".join([parts[0], ", ".join(parts[1:])]))
        for tile, n in zip(self.tiles, (results.new, results.ok - results.new, problems, gone)):
            tile.setText(f"{n:,}")
        when = datetime.fromisoformat(results.finished or results.started)
        self.footnote.setText(f"Saved to {results.folder}   ·   {when:%m.%d.%Y, %I:%M %p}")
        keys = [f.key for f in fws]
        self.open_btn.setToolTip(str(folder_for(self.win.folder, self.win.frameworks, keys)))

        panel = frame("panel")
        pv = QVBoxLayout(panel)
        pv.setContentsMargins(18, 6, 18, 6)
        for i, f in enumerate(fws):
            if i:
                pv.addWidget(separator())
            pv.addLayout(self._framework_block(f))
        self.list.addWidget(panel)
        for note in results.notices:
            box = frame("card")
            bl = QVBoxLayout(box)
            bl.setContentsMargins(14, 10, 14, 10)
            bl.addWidget(_wrap(note, "muted"))
            self.list.addSpacing(10)
            self.list.addWidget(box)
        self.list.addStretch()

    def _badge(self, text: str, tone: str) -> None:
        from regretriever.gui import theme

        c = theme.current
        color, back = {
            "good": (c.good, c.good_back),
            "warn": (c.warn, c.raised),
        }.get(tone, (c.muted, c.raised))
        self.badge.setText(text)
        self.badge.setVisible(bool(text))
        self.badge.setStyleSheet(f"color: {color}; background: {back};")

    def _framework_block(self, f: FrameworkResult) -> QVBoxLayout:
        block = QVBoxLayout()
        block.setContentsMargins(0, 10, 0, 10)
        top = QHBoxLayout()
        problems = f.failed or f.manual
        dot = label("●", "bad" if problems else ("warn" if f.stopped else "good"))
        dot.setAccessibleName("needs a look" if problems else "done")
        top.addWidget(dot)
        top.addSpacing(6)
        top.addWidget(label(f.label, "h3"))
        top.addStretch()
        top.addWidget(label(summary_line(f), "muted"))
        link = button("Open folder", "link")
        link.setAccessibleName(f"Open the {f.label} folder")
        link.clicked.connect(lambda _c=False, k=f.key: self._open_framework(k))
        top.addWidget(link)
        block.addLayout(top)

        if f.failed:
            block.addWidget(
                self._issue(
                    f,
                    f"{plural(len(f.failed), 'file')} could not be downloaded",
                    "The publisher's site answered, but the file was not there or was not a "
                    "real document. Retry checks again; it is dropped if the publisher has "
                    "removed it for good.",
                    [(f"{name}: {msg}", None) for name, msg, _url in f.failed],
                )
            )
        if f.manual:
            block.addWidget(
                self._issue(
                    f,
                    f"The website refused {plural(len(f.manual), 'file')}",
                    "Some government sites refuse automated downloads from certain networks. "
                    "Open each page and save the file into this framework's folder under the "
                    "name shown, or retry from another connection.",
                    [(name, url) for name, url in f.manual],
                )
            )
        if f.watched:
            names = ", ".join(f.watched)
            block.addWidget(
                _wrap(
                    f"Not published right now: {names}. A regulation lists these, but the "
                    f"publisher's site does not have them. RegRetriever checks again on every "
                    f"update.",
                    "small",
                )
            )
        for note in f.notices:
            if note.startswith("Still not published") or "refused by the site" in note:
                continue
            block.addWidget(_wrap(note, "small"))
        return block

    def _issue(
        self,
        f: FrameworkResult,
        title: str,
        plain: str,
        lines: list[tuple[str, Optional[str]]],
    ) -> QWidget:
        box = frame("fail")
        grid = QGridLayout(box)
        grid.setContentsMargins(14, 10, 14, 10)
        grid.setColumnStretch(0, 1)
        grid.addWidget(label(title, "bad"), 0, 0)
        grid.addWidget(_wrap(plain), 1, 0)
        row = 2
        for text, url in lines[:20]:
            grid.addWidget(_wrap(text, "small"), row, 0)
            if url:
                page = button("Open page", "link")
                page.setToolTip(url)
                page.clicked.connect(lambda _c=False, u=url: webbrowser.open(u))
                grid.addWidget(page, row, 1)
            row += 1
        if len(lines) > 20:
            grid.addWidget(
                label(f"+ {len(lines) - 20:,} more in the saved report", "small"), row, 0
            )
        retry = button("Retry")
        retry.setAccessibleName(f"Retry {f.label}")
        retry.setEnabled(not self.win.job_running)
        retry.clicked.connect(lambda _c=False, fr=f: self.win.retry(fr))
        grid.addWidget(retry, 0, 1, 2, 1, Qt.AlignmentFlag.AlignTop)
        return box

    # --- actions ---------------------------------------------------------------------

    def _open_framework(self, key: str) -> None:
        open_path(folder_for(self.win.folder, self.win.frameworks, [key]))

    def _open_main(self) -> None:
        keys = [f.key for f in self.results.frameworks] if self.results else []
        open_path(folder_for(self.win.folder, self.win.frameworks, keys))

    def _save_report(self) -> None:
        if self.results is None:
            return
        path = write_report(self.win.folder, self.results)
        self.footnote.setText(f"Report saved: {path.name} (in the Reports folder)")
