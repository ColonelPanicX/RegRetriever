"""User settings for RegRetriever's front ends: where documents go, and a few switches.

Stored as JSON in the user's own settings folder (``%APPDATA%\\RegRetriever`` on
Windows, ``~/.config/regretriever`` elsewhere), never in the folder the program was
started from. ``REGRETRIEVER_SETTINGS`` points at another settings file (tests).
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, fields
from pathlib import Path

APP_FOLDER = "RegRetriever"


def settings_path() -> Path:
    override = os.environ.get("REGRETRIEVER_SETTINGS")
    if override:
        return Path(override)
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
        return base / APP_FOLDER / "settings.json"
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "regretriever" / "settings.json"


def default_data_folder() -> Path:
    """``Documents\\RegRetriever`` (``~/Documents/RegRetriever``, or ``~/RegRetriever``
    when there is no Documents folder)."""
    documents = Path.home() / "Documents"
    return (documents if documents.is_dir() or sys.platform == "win32" else Path.home()) / (
        APP_FOLDER
    )


@dataclass
class Settings:
    data_folder: str = ""
    refresh_catalog_on_start: bool = True
    browser_fallback: bool = True
    appearance: str = "dark"  # dark | light | system
    open_folder_after_download: bool = False

    @property
    def folder(self) -> Path:
        return Path(self.data_folder) if self.data_folder else default_data_folder()


def load_settings() -> Settings:
    path = settings_path()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return Settings()
    known = {f.name for f in fields(Settings)}
    values = {k: v for k, v in raw.items() if k in known} if isinstance(raw, dict) else {}
    try:
        return Settings(**values)
    except TypeError:
        return Settings()


def save_settings(settings: Settings) -> None:
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(asdict(settings), indent=2), encoding="utf-8")
    os.replace(tmp, path)
