"""Downloading screen: overall and per-framework progress, with Cancel."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QGridLayout,
    QHBoxLayout,
    QProgressBar,
    QVBoxLayout,
    QWidget,
)

from regretriever.engine import Framework, FrameworkResult
from regretriever.gui.widgets import button, clear_layout, frame, label, scroller

if TYPE_CHECKING:
    from regretriever.gui.app import MainWindow

VERB = {
    "downloaded": "Downloading",
    "skipped": "Checking",
    "failed": "Trying",
    "watched": "Checking",
}
SCALE = 1000  # progress bars count in thousandths


class _Row:
    def __init__(self, grid: QGridLayout, fw: Framework, row: int, total: int) -> None:
        self.fw = fw
        self.total = total
        self.done = 0
        name = label(fw.label)
        name.setMinimumWidth(260)
        grid.addWidget(name, row, 0)
        self.bar = QProgressBar()
        self.bar.setRange(0, SCALE)
        self.bar.setTextVisible(False)
        self.bar.setAccessibleName(f"{fw.label} progress")
        grid.addWidget(self.bar, row, 1)
        self.text = label("Waiting", "muted")
        self.text.setMinimumWidth(220)
        self.text.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        grid.addWidget(self.text, row, 2)

    def set_text(self, text: str, tone: str = "muted") -> None:
        self.text.setText(text)
        if self.text.objectName() != tone:
            self.text.setObjectName(tone)
            self.text.style().unpolish(self.text)
            self.text.style().polish(self.text)


class RunView(QWidget):
    def __init__(self, win: "MainWindow") -> None:
        super().__init__()
        self.setObjectName("body")
        self.win = win
        self.rows: dict[str, _Row] = {}
        v = QVBoxLayout(self)
        v.setContentsMargins(40, 28, 40, 28)
        self.heading = label("Downloading…", "h1")
        v.addWidget(self.heading)
        self.sub = label(
            "You can keep using your PC. Cancel stops safely: finished files are kept.", "muted"
        )
        v.addWidget(self.sub)
        v.addSpacing(18)

        top = QHBoxLayout()
        top.addWidget(label("Overall"))
        top.addStretch()
        self.count = label("")
        top.addWidget(self.count)
        v.addLayout(top)
        self.overall = QProgressBar()
        self.overall.setObjectName("overall")
        self.overall.setRange(0, SCALE)
        self.overall.setTextVisible(False)
        self.overall.setAccessibleName("Overall progress")
        v.addWidget(self.overall)
        v.addSpacing(18)

        self.panel = frame("panel")
        self.grid = QGridLayout(self.panel)
        self.grid.setContentsMargins(20, 12, 20, 12)
        self.grid.setHorizontalSpacing(16)
        self.grid.setVerticalSpacing(14)
        self.grid.setColumnStretch(1, 1)
        scroll, hv = scroller()
        hv.addWidget(self.panel)
        hv.addStretch()
        v.addWidget(scroll, 1)
        v.addSpacing(12)

        v.addWidget(label("Now", "small"))
        self.now = label("", "now")
        self.now.setMinimumWidth(100)
        v.addWidget(self.now)
        v.addSpacing(16)
        buttons = QHBoxLayout()
        buttons.addStretch()
        self.cancel_btn = button("Cancel")
        self.cancel_btn.setFixedWidth(150)
        self.cancel_btn.clicked.connect(self._cancel)
        buttons.addWidget(self.cancel_btn)
        v.addLayout(buttons)

    # --- a new job -------------------------------------------------------------------

    def begin(self, chosen: list[Framework], expected: dict[str, int], heading: str) -> None:
        clear_layout(self.grid)
        self.rows = {
            fw.key: _Row(self.grid, fw, i, expected[fw.key]) for i, fw in enumerate(chosen)
        }
        self.heading.setText(heading)
        self.now.setText("Starting…")
        self.cancel_btn.setEnabled(True)
        self.cancel_btn.setText("Cancel")
        self._update_overall()

    def _cancel(self) -> None:
        self.win.cancel_job()
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.setText("Stopping…")
        self.now.setText("Stopping after the current file…")

    # --- events from the job ---------------------------------------------------------

    def handle(self, kind: str, key: str, *args: Any) -> None:
        row = self.rows.get(key)
        if kind == "start" and row:
            row.set_text("Starting", "")
            self.now.setText(f"{row.fw.label}: starting")
        elif kind == "status" and row:
            row.set_text("Looking for documents", "")
            self.now.setText(f"{row.fw.label}: {args[0]}")
        elif kind == "total" and row:
            row.total = int(args[0])
            row.set_text(f"0 of {row.total:,}", "")
        elif kind == "file" and row:
            name, outcome = args
            row.done += 1
            row.bar.setValue(int(SCALE * min(row.done / row.total, 1)) if row.total else SCALE)
            row.set_text(f"{row.done:,} of {max(row.total, row.done):,}", "")
            self.now.setText(f"{VERB.get(outcome, 'Checking')}  {name}")
        elif kind == "done" and row:
            self._finish_row(row, args[0])
        self._update_overall()

    def _finish_row(self, row: _Row, result: FrameworkResult) -> None:
        problems = len(result.failed) + len(result.manual)
        if result.stopped:
            row.set_text("Stopped", "warn")
            return
        row.bar.setValue(SCALE)
        row.done = row.total = max(row.done, row.total)
        if problems:
            row.set_text(f"Done · {problems} need a look", "warn")
        elif result.downloaded:
            row.set_text(f"Done · {len(result.downloaded):,} new", "good")
        else:
            row.set_text("Done · all up to date", "good")

    def _update_overall(self) -> None:
        total = sum(r.total for r in self.rows.values())
        done = sum(min(r.done, r.total) for r in self.rows.values())
        self.overall.setValue(int(SCALE * done / total) if total else 0)
        self.count.setText(f"{done:,} of {total:,} documents")
