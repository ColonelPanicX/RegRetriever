"""Colors and the stylesheet for the desktop app, in a dark and a light version."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PySide6 import QtSvg  # noqa: F401 - makes app builds include SVG support (check boxes)
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPalette, QPixmap
from PySide6.QtWidgets import QApplication

ASSETS = Path(__file__).resolve().parent / "assets"
ICON = ASSETS / "regretriever.ico"  # the dog, 16 to 256 px


@dataclass(frozen=True)
class Colors:
    name: str
    window: str
    sidebar: str
    panel: str
    raised: str
    line: str
    hover: str
    text: str
    muted: str
    accent: str
    accent_hover: str
    good: str
    warn: str
    bad: str
    bad_back: str
    good_back: str
    indicator: str


DARK = Colors(
    name="dark",
    window="#1b1d21",
    sidebar="#15171a",
    panel="#23262b",
    raised="#2b2f35",
    line="#343840",
    hover="#30343b",
    text="#e8ebf0",
    muted="#9aa3ad",
    accent="#3b82f6",
    accent_hover="#2f6fd8",
    good="#6fcf8e",
    warn="#f0b35a",
    bad="#f28b82",
    bad_back="#3a2526",
    good_back="#1f3a2a",
    indicator="#5a616b",
)

LIGHT = Colors(
    name="light",
    window="#f5f6f8",
    sidebar="#eaecef",
    panel="#ffffff",
    raised="#eef0f3",
    line="#d9dde3",
    hover="#e4e7eb",
    text="#1b1d21",
    muted="#5b6470",
    accent="#2563eb",
    accent_hover="#1d4fd7",
    good="#1b7a3a",
    warn="#9a5b00",
    bad="#b3261e",
    bad_back="#fbeaea",
    good_back="#e3f4e8",
    indicator="#8a929c",
)

current: Colors = DARK


def resolve(mode: str) -> Colors:
    """dark | light | system -> the colors to use."""
    if mode == "light":
        return LIGHT
    if mode == "system":
        scheme = QGuiApplication.styleHints().colorScheme()
        return LIGHT if scheme == Qt.ColorScheme.Light else DARK
    return DARK


def logo(size: int, ratio: float = 1.0) -> QPixmap:
    """The dog, *size* points square, sharp on high-resolution screens."""
    px = round(size * ratio)
    pix = QPixmap(_asset("logo.png")).scaled(
        px,
        px,
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )
    pix.setDevicePixelRatio(ratio)
    return pix


def assets_load() -> bool:
    """True when the icon, logo and check box images can be drawn (the build supports them)."""
    from PySide6.QtGui import QImage

    if QImage(str(ICON)).isNull() or QImage(_asset("logo.png")).isNull():
        return False
    return all(
        not QImage(_asset(f"{k}-{m}.svg")).isNull()
        for k in ("check", "partial")
        for m in ("dark", "light")
    )


def _asset(name: str) -> str:
    return (ASSETS / name).as_posix()


def stylesheet(c: Colors) -> str:
    check = _asset(f"check-{c.name}.svg")
    partial = _asset(f"partial-{c.name}.svg")
    return f"""
* {{ color: {c.text}; }}
QMainWindow, #body {{ background: {c.window}; }}
QScrollArea, #scrollBody {{ background: transparent; border: none; }}
#sidebar {{ background: {c.sidebar}; }}
#side {{ background: {c.panel}; }}
QLabel#h1 {{ font-size: 24px; font-weight: 700; }}
QLabel#h2 {{ font-size: 17px; font-weight: 700; }}
QLabel#h3 {{ font-size: 15px; font-weight: 700; }}
QLabel#muted {{ color: {c.muted}; font-size: 13px; }}
QLabel#small {{ color: {c.muted}; font-size: 12px; }}
QLabel#good {{ color: {c.good}; font-size: 13px; }}
QLabel#warn {{ color: {c.warn}; font-size: 13px; }}
QLabel#bad {{ color: {c.bad}; font-size: 13px; font-weight: 700; }}
QLabel#number {{ font-size: 28px; font-weight: 700; }}
QLabel#brand {{ font-size: 18px; font-weight: 700; }}
QLabel#path {{ background: {c.window}; border-radius: 6px; padding: 7px 8px; font-size: 12px; }}
QLabel#now {{ background: {c.panel}; border-radius: 6px; padding: 8px 10px; font-size: 13px; }}
QPlainTextEdit#log {{ background: {c.panel}; border: none; border-radius: 8px; padding: 6px;
                      font-size: 12px; color: {c.muted}; }}
QLabel#badge {{ border-radius: 22px; font-size: 22px; font-weight: 700; }}
QListWidget#nav {{ background: transparent; border: none; outline: 0; font-size: 14px; }}
QListWidget#nav::item {{ color: {c.muted}; padding: 9px 12px; margin: 2px 0;
                        border-radius: 8px; }}
QListWidget#nav::item:hover {{ background: {c.hover}; }}
QListWidget#nav::item:selected {{ background: {c.raised}; color: {c.text};
                                 border-left: 3px solid {c.accent}; }}
QLineEdit {{ background: {c.panel}; border: 1px solid {c.line}; border-radius: 8px;
             padding: 9px 12px; font-size: 14px; selection-background-color: {c.accent}; }}
QLineEdit:focus {{ border: 1px solid {c.accent}; }}
QTreeWidget {{ background: {c.panel}; border: none; border-radius: 10px; font-size: 14px;
               padding: 6px; outline: 0; }}
QTreeWidget::item {{ height: 32px; border: none; }}
QTreeWidget::item:hover {{ background: {c.hover}; }}
QTreeWidget::item:selected {{ background: {c.raised}; color: {c.text}; }}
QTreeWidget::indicator {{ width: 14px; height: 14px; border: 2px solid {c.indicator};
                          border-radius: 4px; background: transparent; }}
QTreeWidget::indicator:checked {{ border: none; width: 18px; height: 18px;
                                  image: url({check}); }}
QTreeWidget::indicator:indeterminate {{ border: none; width: 18px; height: 18px;
                                        image: url({partial}); }}
QCheckBox {{ font-size: 14px; spacing: 10px; }}
QCheckBox::indicator {{ width: 14px; height: 14px; border: 2px solid {c.indicator};
                        border-radius: 4px; }}
QCheckBox::indicator:checked {{ border: none; width: 18px; height: 18px;
                                image: url({check}); }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 4px; }}
QScrollBar::handle:vertical {{ background: {c.line}; border-radius: 3px; min-height: 40px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar:horizontal {{ height: 0; }}
QFrame#card {{ background: {c.raised}; border-radius: 10px; }}
QFrame#panel {{ background: {c.panel}; border-radius: 10px; }}
QFrame#fail {{ background: {c.bad_back}; border-radius: 8px; }}
QFrame#sep {{ background: {c.line}; max-height: 1px; min-height: 1px; border: none; }}
QProgressBar {{ background: {c.line}; border: none; border-radius: 4px; max-height: 8px; }}
QProgressBar#overall {{ max-height: 12px; border-radius: 6px; }}
QProgressBar::chunk {{ background: {c.accent}; border-radius: 4px; }}
QPushButton {{ background: {c.raised}; border: none; border-radius: 10px; padding: 9px 16px;
               font-size: 14px; }}
QPushButton:hover {{ background: {c.hover}; }}
QPushButton:focus {{ outline: none; border: 2px solid {c.accent}; }}
QPushButton:disabled {{ color: {c.muted}; }}
QPushButton#primary {{ background: {c.accent}; color: white; font-weight: 700; font-size: 15px;
                       padding: 13px 6px; }}
QPushButton#primary:hover {{ background: {c.accent_hover}; }}
QPushButton#primary:disabled {{ background: {c.raised}; color: {c.muted}; }}
QPushButton#outline {{ background: transparent; border: 1px solid {c.line}; border-radius: 8px;
                       font-size: 13px; padding: 7px; }}
QPushButton#outline:hover {{ background: {c.hover}; }}
QPushButton#link {{ background: transparent; color: {c.accent}; font-size: 13px;
                    padding: 4px 8px; }}
QPushButton#link:hover {{ background: {c.hover}; border-radius: 6px; }}
QPushButton#seg {{ background: {c.raised}; border-radius: 8px; font-size: 13px;
                   padding: 7px 16px; }}
QPushButton#seg:checked {{ background: {c.accent}; color: white; font-weight: 700; }}
QToolTip {{ background: {c.raised}; color: {c.text}; border: 1px solid {c.line};
            padding: 4px 6px; }}
QMessageBox {{ background: {c.window}; }}
"""


def apply(app: QApplication, mode: str) -> Colors:
    """Style the whole app for *mode* (dark | light | system). Returns the colors used."""
    global current
    c = resolve(mode)
    current = c
    app.setStyle("Fusion")
    pal = QPalette()
    for role, value in (
        (QPalette.ColorRole.Window, c.window),
        (QPalette.ColorRole.Base, c.panel),
        (QPalette.ColorRole.AlternateBase, c.raised),
        (QPalette.ColorRole.Text, c.text),
        (QPalette.ColorRole.WindowText, c.text),
        (QPalette.ColorRole.Button, c.raised),
        (QPalette.ColorRole.ButtonText, c.text),
        (QPalette.ColorRole.Highlight, c.accent),
        (QPalette.ColorRole.HighlightedText, "#ffffff"),
        (QPalette.ColorRole.PlaceholderText, c.muted),
        (QPalette.ColorRole.ToolTipBase, c.raised),
        (QPalette.ColorRole.ToolTipText, c.text),
        (QPalette.ColorRole.Link, c.accent),
    ):
        pal.setColor(role, QColor(value))
    app.setPalette(pal)
    font = QFont(app.font())
    font.setPointSize(10)
    app.setFont(font)
    app.setStyleSheet(stylesheet(c))
    return c
