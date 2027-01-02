"""Checks that a built copy of RegRetriever works, without anyone at the screen.

Run with ``--self-test REPORT`` on the command line or the desktop app, which adds its own
window check. Needs the network and a browser.
"""

from __future__ import annotations

import tempfile
import time
import traceback
from pathlib import Path
from typing import Callable, Optional

Check = tuple[str, Callable[[Path], str]]


def app_version(_work: Path) -> str:
    from importlib.metadata import version

    return version("regretriever")  # fails if the build left out the package metadata


def document_lists(_work: Path) -> str:
    from regretriever.engine import frameworks

    known = frameworks()
    return f"{len(known)} frameworks, {sum(len(f.documents) for f in known):,} documents listed"


def http_download(work: Path) -> str:
    from regretriever.downloaders.nist_privacy import run

    result = run(work)
    if result.errors or not result.downloaded:
        raise RuntimeError(f"errors={result.errors} manual={result.manual_required}")
    return ", ".join(result.downloaded)


def browser_download(work: Path) -> str:
    from regretriever.downloaders.base import browser_session, playwright_navigate_file

    dest = work / "browser-test.pdf"
    url = "https://dowcio.war.gov/Portals/0/Documents/CMMC/FAQsv6.pdf"
    with browser_session():
        done, msg = playwright_navigate_file(url, dest, force=True)
    if not done:
        raise RuntimeError(msg)
    return f"{dest.stat().st_size:,} bytes"


def page_pdf(work: Path) -> str:
    from regretriever.downloaders.base import browser_session
    from regretriever.downloaders.pdf import html_to_pdf

    dest = work / "page-test.pdf"
    with browser_session():
        html_to_pdf(
            "<main><h1>RegRetriever self-test</h1><p>Saved as PDF.</p></main>",
            dest,
            "https://example.org/self-test",
        )
    if not dest.read_bytes().startswith(b"%PDF"):
        raise RuntimeError("the file is not a PDF")
    return f"{dest.stat().st_size:,} bytes"


def run_checks(report_path: str, extra: Optional[list[Check]] = None) -> int:
    """Run every check, write PASS or FAIL lines to *report_path*; 0 if all passed."""
    checks: list[Check] = [
        ("version", app_version),
        ("document lists", document_lists),
        *(extra or []),
        ("http download", http_download),
        ("browser download", browser_download),
        ("page saved as PDF", page_pdf),
    ]
    lines = []
    ok = True
    work = Path(tempfile.mkdtemp(prefix="regretriever-selftest-"))
    for name, check in checks:
        start = time.time()
        try:
            detail = check(work)
            lines.append(f"PASS {name} ({time.time() - start:.1f}s) {detail}".rstrip())
        except Exception:  # noqa: BLE001 - report it and go on to the next check
            ok = False
            lines.append(f"FAIL {name}\n{traceback.format_exc()}")
    lines.append("RESULT " + ("PASS" if ok else "FAIL"))
    Path(report_path).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return 0 if ok else 1
