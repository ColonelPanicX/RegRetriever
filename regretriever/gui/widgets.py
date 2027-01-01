"""Small helpers for building the screens."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt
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
