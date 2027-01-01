"""Downloading screen: overall and per-framework progress, with Cancel.

Connecting to a slow site can take a minute with nothing to count, so the screen always
shows signs of life: a clock that ticks, a moving bar while documents are being looked
for, the step under way, the bytes received, and a log of what happened so far.
"""

from __future__ import annotations

import time
from datetime import datetime
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QGridLayout,
    QHBoxLayout,
    QPlainTextEdit,
    QProgressBar,
    QVBoxLayout,
    QWidget,
)

from regretriever.engine import Framework, FrameworkResult
from regretriever.gui.widgets import button, clear_layout, frame, label, scroller

if TYPE_CHECKING:
    from regretriever.gui.app import MainWindow

LOG_MARK = {
    "downloaded": "Saved",
    "skipped": "Already up to date",
    "failed": "Did not download",
    "watched": "Not published right now",
}
SCALE = 1000  # progress bars count in thousandths
LOG_LINES = 2000
QUIET_SECONDS = 10  # after this long without news, say that we are still waiting


def size_text(count: int) -> str:
    """Bytes in the unit a person would use: 640 KB, 6.2 MB, 1.4 GB."""
    if count < 1_000_000:
        return f"{max(count, 0) / 1000:,.0f} KB"
    if count < 1_000_000_000:
        return f"{count / 1_000_000:,.1f} MB"
    return f"{count / 1_000_000_000:,.2f} GB"


def clock_text(seconds: float) -> str:
    """Elapsed time: 0:07, 12:40, 1:02:03."""
    minutes, secs = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02}:{secs:02}" if hours else f"{minutes}:{secs:02}"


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

    def busy(self, on: bool) -> None:
        """A bar that keeps moving, for work that cannot be counted yet."""
        self.bar.setRange(0, 0 if on else SCALE)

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

        head = QHBoxLayout()
        head.addWidget(label("Now", "small"))
        head.addStretch()
        self.pulse = label("", "small")
        head.addWidget(self.pulse)
        v.addLayout(head)
        self.now = label("", "now")
        self.now.setMinimumWidth(100)
        v.addWidget(self.now)
        self.step = label("", "muted")
        self.step.setMinimumWidth(100)
        v.addWidget(self.step)
        v.addSpacing(10)
        v.addWidget(label("Activity", "small"))
        self.log = QPlainTextEdit()
        self.log.setObjectName("log")
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(LOG_LINES)
        self.log.setFixedHeight(130)
        self.log.setAccessibleName("Activity log")
        v.addWidget(self.log)
        v.addSpacing(16)
        buttons = QHBoxLayout()
        buttons.addStretch()
        self.cancel_btn = button("Cancel")
        self.cancel_btn.setFixedWidth(150)
        self.cancel_btn.clicked.connect(self._cancel)
        buttons.addWidget(self.cancel_btn)
        v.addLayout(buttons)

        self.started = self.last_news = time.monotonic()
        self.received = 0
        self._in_flight: dict[str, int] = {}
        self._gone = 0
        self.ticker = QTimer(self)
        self.ticker.setInterval(1000)
        self.ticker.timeout.connect(self.tick)

    # --- a new job -------------------------------------------------------------------

    def begin(self, chosen: list[Framework], expected: dict[str, int], heading: str) -> None:
        clear_layout(self.grid)
        self.rows = {
            fw.key: _Row(self.grid, fw, i, expected[fw.key]) for i, fw in enumerate(chosen)
        }
        self.heading.setText(heading)
        self.now.setText("Starting…")
        self.step.setText("")
        self.log.clear()
        self._note(heading.rstrip("…"))
        self.started = self.last_news = time.monotonic()
        self.received = self._gone = 0
        self._in_flight = {}
        self.ticker.start()
        self.tick()
        self.cancel_btn.setEnabled(True)
        self.cancel_btn.setText("Cancel")
        self._update_overall()

    def _cancel(self) -> None:
        self.win.cancel_job()
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.setText("Stopping…")
        self.now.setText("Stopping after the current file…")

    # --- signs of life ---------------------------------------------------------------

    def _note(self, text: str) -> None:
        self.log.appendPlainText(f"{datetime.now():%I:%M:%S %p}  {text}")

    def tick(self) -> None:
        """Once a second: the clock, the bytes so far, and an honest word about a wait."""
        now = time.monotonic()
        parts = [f"Running for {clock_text(now - self.started)}"]
        if self.received:
            parts.append(f"{size_text(self.received)} received")
        quiet = int(now - self.last_news)
        if not self.win.job_running:
            # The "finished" event normally arrives before the next tick.
            self._gone += 1
            if self._gone >= 3:
                self.ticker.stop()
                self.win.dots.stop()
                for row in self.rows.values():
                    row.busy(False)
                self.now.setText("The download stopped unexpectedly.")
                self.step.setText("Finished files are kept. Go to the library and try again.")
                self.cancel_btn.setEnabled(False)
                self._note("The download stopped unexpectedly")
            return
        self._gone = 0
        if quiet >= QUIET_SECONDS:
            parts.append(
                f"still working, waiting {quiet} s for the site (slow sites can take a minute)"
            )
        self.pulse.setText("  ·  ".join(parts))

    def _transfer(self, name: str, done: int, total: int) -> None:
        self.received += max(done - self._in_flight.get(name, 0), 0)
        self._in_flight[name] = done
        of = f" of {size_text(total)} ({min(done / total, 1):.0%})" if total else ""
        self.step.setText(f"Receiving {name}: {size_text(done)}{of}")

    # --- events from the job ---------------------------------------------------------

    def handle(self, kind: str, key: str, *args: Any) -> None:
        row = self.rows.get(key)
        self.last_news = time.monotonic()
        if kind == "finished":
            self.ticker.stop()
        elif kind == "activity":
            self.step.setText(args[0])
            if args[1]:
                self._note(args[0])
            return
        elif kind == "transfer":
            self._transfer(*args)
            return
        elif kind == "reading" and row:
            done, total = args
            if total > 1:
                row.set_text(f"Reading page {min(done + 1, total):,} of {total:,}", "")
            return
        elif kind == "start" and row:
            row.busy(True)
            row.set_text("Starting", "")
            self.now.setText(f"{row.fw.label}: starting")
            self._note(f"{row.fw.label}: starting")
        elif kind == "status" and row:
            row.set_text("Looking for documents", "")
            self.now.setText(f"{row.fw.label}: {args[0]}")
            self._note(args[0])
        elif kind == "total" and row:
            row.total = int(args[0])
            row.busy(False)
            row.set_text(f"0 of {row.total:,}", "")
        elif kind == "file" and row:
            name, outcome = args
            row.done += 1
            row.bar.setValue(int(SCALE * min(row.done / row.total, 1)) if row.total else SCALE)
            row.set_text(f"{row.done:,} of {max(row.total, row.done):,}", "")
            self.now.setText(f"{row.fw.label}: {row.done:,} of {max(row.total, row.done):,}")
            self.step.setText(f"{LOG_MARK.get(outcome, 'Checked')}: {name}")
            size = self._in_flight.pop(name, 0)
            self._note(
                f"{LOG_MARK.get(outcome, 'Checked')}: {name}"
                + (f" ({size_text(size)})" if size and outcome == "downloaded" else "")
            )
        elif kind == "done" and row:
            self._finish_row(row, args[0])
            self._note(f"{row.fw.label}: {row.text.text()}")
        self._update_overall()

    def _finish_row(self, row: _Row, result: FrameworkResult) -> None:
        problems = len(result.failed) + len(result.manual)
        row.busy(False)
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
