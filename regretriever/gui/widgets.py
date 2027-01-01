"""Small helpers for building the screens."""

from __future__ import annotations

import math
import time
from typing import Any, Optional

from PySide6.QtCore import QPointF, Qt, QTimer
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPaintEvent
from PySide6.QtWidgets import (
    QFrame,
    QLabel,
    QLayout,
    QPushButton,
    QScrollArea,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from regretriever.gui import theme


def label(text: str, name: Optional[str] = None) -> QLabel:
    w = QLabel(text)
    if name:
        w.setObjectName(name)
    w.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
    return w


def button(text: str, name: Optional[str] = None) -> QPushButton:
    b = QPushButton(text)
    if name:
        b.setObjectName(name)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    return b


def separator() -> QFrame:
    line = QFrame()
    line.setObjectName("sep")
    return line


def frame(name: str) -> QFrame:
    box = QFrame()
    box.setObjectName(name)
    return box


def clear_layout(layout: QLayout) -> None:
    """Remove and delete everything in *layout*."""
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget() if item is not None else None
        if widget is not None:
            widget.hide()  # gone at once, not when Qt gets round to deleting it
            widget.deleteLater()


def children(item: QTreeWidgetItem) -> list[QTreeWidgetItem]:
    found = (item.child(i) for i in range(item.childCount()))
    return [c for c in found if c is not None]


def top_items(tree: QTreeWidget) -> list[QTreeWidgetItem]:
    found = (tree.topLevelItem(i) for i in range(tree.topLevelItemCount()))
    return [c for c in found if c is not None]


def scroller() -> tuple[QScrollArea, QVBoxLayout]:
    """A borderless, see-through scroll area and the layout to fill."""
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    holder = QWidget()
    holder.setObjectName("scrollBody")
    layout = QVBoxLayout(holder)
    layout.setContentsMargins(0, 0, 0, 0)
    scroll.setWidget(holder)
    viewport = scroll.viewport()
    if viewport is not None:
        viewport.setAutoFillBackground(False)
    return scroll, layout


def reduced_motion() -> bool:
    """True when the computer is set to show fewer animations."""
    style: Any = QGuiApplication.styleHints()  # kept: Qt frees the hints along with it
    try:
        return bool(style.accessibility().motionPreference().name == "ReducedMotion")
    except (AttributeError, RuntimeError):  # Qt before 6.11 cannot say
        return False


class WorkingDots(QWidget):
    """Three dots that ripple at the right edge while work runs; still if motion is reduced."""

    CYCLE = 1.2  # seconds for one ripple
    DOT, GAP, MARGIN = 2.5, 8.0, 16.0

    def __init__(self) -> None:
        super().__init__()
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.on = False
        self.timer = QTimer(self)
        self.timer.setInterval(40)
        self.timer.timeout.connect(self.update)

    def start(self) -> None:
        self.on = True
        if not reduced_motion():
            self.timer.start()
        self.update()

    def stop(self) -> None:
        self.on = False
        self.timer.stop()
        self.update()

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 - Qt's name
        if not self.on:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        color = QColor(theme.current.accent)
        phase = time.monotonic() / self.CYCLE
        for i in range(3):
            lift = 1.0
            if self.timer.isActive():
                lift = max(math.sin((phase - i * 0.15) * 2 * math.pi), 0.0)
            color.setAlphaF(0.35 + 0.65 * lift)
            painter.setBrush(color)
            x = self.width() - self.MARGIN - (2 - i) * self.GAP
            y = self.height() / 2 - (2.5 * lift if self.timer.isActive() else 0)
            painter.drawEllipse(QPointF(x, y), self.DOT, self.DOT)
        painter.end()
