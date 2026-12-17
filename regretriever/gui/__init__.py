"""RegRetriever desktop app (CustomTkinter). Needs the ``gui`` extra."""

from __future__ import annotations

import sys


def main() -> None:
    if len(sys.argv) >= 3 and sys.argv[1] == "--self-test":
        sys.exit(self_test(sys.argv[2]))
    from regretriever.gui.app import main as run

    run()


def self_test(report_path: str) -> int:
    """Check a built copy works, without anyone at the screen; write the outcome to a file.

    Opens and closes the main window, downloads one document over plain HTTP, and fetches
    one file through the browser fallback. Used to test the Windows .exe over SSH.
    """
    import tempfile
    import time
    import traceback
    from pathlib import Path

    lines: list[str] = []
    ok = True

    def check(name: str, fn) -> None:  # type: ignore[no-untyped-def]
        nonlocal ok
        start = time.time()
        try:
            detail = fn()
            lines.append(f"PASS {name} ({time.time() - start:.1f}s) {detail or ''}".rstrip())
        except Exception:  # noqa: BLE001
            ok = False
            lines.append(f"FAIL {name}\n{traceback.format_exc()}")

    work = Path(tempfile.mkdtemp(prefix="regretriever-selftest-"))

    def window() -> str:
        from regretriever.gui.app import App
        from regretriever.settings import Settings

        app = App(Settings(data_folder=str(work), refresh_catalog_on_start=False))
        app.update()
        shown = len(app.frameworks)
        app.destroy()
        return f"{shown} frameworks listed"

    def http_download() -> str:
        from regretriever.downloaders.nist_privacy import run

        result = run(work)
        if result.errors or not result.downloaded:
            raise RuntimeError(f"errors={result.errors} manual={result.manual_required}")
        return ", ".join(result.downloaded)

    def browser_download() -> str:
        from regretriever.downloaders.base import browser_session, playwright_navigate_file

        dest = work / "browser-test.pdf"
        url = "https://dowcio.war.gov/Portals/0/Documents/CMMC/FAQsv6.pdf"
        with browser_session():
            done, msg = playwright_navigate_file(url, dest, force=True)
        if not done:
            raise RuntimeError(msg)
        return f"{dest.stat().st_size:,} bytes"

    def app_version() -> str:
        from importlib.metadata import version

        return version("regretriever")  # fails if the build left out the package metadata

    check("version", app_version)
    check("window", window)
    check("http download", http_download)
    check("browser download", browser_download)
    lines.append("RESULT " + ("PASS" if ok else "FAIL"))
    Path(report_path).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return 0 if ok else 1
