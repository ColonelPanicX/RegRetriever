"""Colors and fonts for the desktop app. Each color is (light mode, dark mode)."""

from __future__ import annotations

import sys
from typing import Any

import customtkinter as ctk

WINDOW = ("#f2f2f2", "#242424")
PANEL = ("#e3e3e3", "#2b2b2b")
FIELD = ("#f9f9fa", "#343638")
FIELD_BORDER = ("#979da2", "#565b5e")
LINE = ("#cfcfcf", "#3a3a3a")
HOVER = ("#d6d6d6", "#333638")
TEXT = ("#1a1a1a", "#dce4ee")
MUTED = ("#535b63", "#a7b0b9")
ACCENT = ("#1f6aa5", "#1f6aa5")
ACCENT_HOVER = ("#144870", "#144870")
SECONDARY = ("#c9cccf", "#3a3d40")
SECONDARY_HOVER = ("#b5b9bd", "#4a4d50")
GOOD = ("#1b6e2e", "#8fd19e")
WARN = ("#8a5300", "#f0b35a")
BAD = ("#a3261e", "#f28b82")
TRACK = ("#c4c7ca", "#4a4d50")

# CustomTkinter ships Roboto and uses it on Windows and macOS; Linux falls back to a
# monospace look, so name a common sans font there.
FAMILY = "DejaVu Sans" if sys.platform.startswith("linux") else None


def font(size: int = 14, weight: str = "normal") -> ctk.CTkFont:
    kwargs: dict[str, Any] = {"size": size, "weight": weight}
    if FAMILY:
        kwargs["family"] = FAMILY
    return ctk.CTkFont(**kwargs)
