"""RegRetriever desktop app (Qt, through PySide6). Needs the ``gui`` extra."""

from __future__ import annotations

import sys
from pathlib import Path


def main() -> None:
    if len(sys.argv) >= 3 and sys.argv[1] == "--self-test":
        from regretriever.selftest import run_checks

        sys.exit(run_checks(sys.argv[2], [("window", window_check)]))
    from regretriever.gui.app import main as run

    run()


def window_check(work: Path) -> str:
    """Open and close the main window, off screen."""
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from regretriever.gui import theme
    from regretriever.gui.app import MainWindow, make_app
    from regretriever.settings import Settings

    app = make_app()
    theme.apply(app, "dark")
    win = MainWindow(Settings(data_folder=str(work), refresh_catalog_on_start=False))
    win.show()
    app.processEvents()
    shown = len(win.library.fw_items)
    docs = sum(len(d) for d in win.library.docs.values())
    win.close()
    app.processEvents()
    if not theme.assets_load():
        raise RuntimeError("the icon, logo or check box images did not load")
    return f"{shown} frameworks, {docs:,} documents listed"
