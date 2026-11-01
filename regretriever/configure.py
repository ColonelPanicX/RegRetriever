"""RegRetriever configuration persistence.

Configuration is persisted to .regretriever-config.json in the working directory
and edited through the TUI settings screen.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Optional

# ---------------------------------------------------------------------------
# Config file
# ---------------------------------------------------------------------------

CONFIG_FILENAME = ".regretriever-config.json"
LEGACY_CONFIG_FILENAME = ".compligator-config.json"  # pre-rename name, migrated on load

DEFAULT_CONFIG: dict = {
    "auto_check_on_launch": False,
    "tracked_frameworks": None,  # None = all frameworks enabled
    "known_frameworks": None,  # snapshot of all keys at last settings save
}


def get_config_path(cwd: Optional[Path] = None) -> Path:
    return (cwd or Path.cwd()) / CONFIG_FILENAME


def load_config(cwd: Optional[Path] = None) -> dict:
    """Load config from disk, merging with defaults for any missing keys."""
    path = get_config_path(cwd)
    legacy = (cwd or Path.cwd()) / LEGACY_CONFIG_FILENAME
    if not path.exists() and legacy.exists():
        os.replace(legacy, path)
    if path.exists():
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            return {**DEFAULT_CONFIG, **data}
        except Exception:
            pass
    return dict(DEFAULT_CONFIG)


def save_config(cfg: dict, cwd: Optional[Path] = None) -> None:
    path = get_config_path(cwd)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)


# ---------------------------------------------------------------------------
# Tracked-framework helpers
# ---------------------------------------------------------------------------


def active_service_keys(cfg: dict, all_keys: list[str]) -> list[str]:
    """Return the list of framework keys that are currently enabled.

    Frameworks not present in known_frameworks (added after the last settings
    save) are treated as newly added and included automatically.
    """
    tracked = cfg.get("tracked_frameworks")
    if tracked is None:
        return all_keys
    tracked_set = set(tracked)
    known_set = set(cfg.get("known_frameworks") or [])
    # Include: explicitly enabled keys + any key not known at last config save
    return [k for k in all_keys if k in tracked_set or k not in known_set]
