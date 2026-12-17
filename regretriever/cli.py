"""RegRetriever — compliance document aggregator.

Entry point for the ``regretriever`` command. Handles ``--version`` / ``--help``
and the dependency check, then launches the Textual TUI.
"""

from __future__ import annotations

import argparse
import sys
from importlib.metadata import PackageNotFoundError, version

# ---------------------------------------------------------------------------
# Dependency check — must run before any third-party imports
# ---------------------------------------------------------------------------


def _check_dependencies() -> None:
    """Verify required packages are installed and print install instructions if not."""
    required = [
        ("requests", "requests"),
        ("beautifulsoup4", "bs4"),
        ("pymupdf", "fitz"),
        ("textual", "textual"),
    ]
    missing_pkgs = []
    for pkg_name, import_name in required:
        try:
            __import__(import_name)
        except ImportError:
            missing_pkgs.append(pkg_name)

    if missing_pkgs:
        print("RegRetriever is missing required packages:\n")
        for pkg in missing_pkgs:
            print(f"  - {pkg}")
        print()
        print("Install with: uv sync  or  pip install regretriever")
        print()
        sys.exit(1)


# ---------------------------------------------------------------------------
# Version
# ---------------------------------------------------------------------------


def _get_version() -> str:
    try:
        return version("regretriever")
    except PackageNotFoundError:
        return "dev"


# ---------------------------------------------------------------------------
# Argument parser
# ---------------------------------------------------------------------------


def _build_parser() -> argparse.ArgumentParser:
    return argparse.ArgumentParser(
        description="RegRetriever — compliance document aggregator.",
        epilog="Run without flags to launch the interactive TUI.",
    )


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def main() -> None:
    parser = _build_parser()
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {_get_version()}",
    )
    parser.parse_args()

    _check_dependencies()

    from regretriever.tui import main as tui_main

    tui_main()
