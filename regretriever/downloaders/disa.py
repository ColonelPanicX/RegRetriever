"""DISA STIGs library downloader — probes for the current monthly ZIP."""

from __future__ import annotations

import calendar
import re
import time
from pathlib import Path
from typing import TYPE_CHECKING, Optional
from urllib.parse import urlparse

import requests

from regretriever.catalog import CatalogError, load_catalog

if TYPE_CHECKING:
    from regretriever.state import StateFile

from .base import (
    DownloadResult,
    FetchError,
    download_file,
    fetch,
    sanitize_filename,
)

CATALOG_KEY = "disa"  # probe_base (library folder) and source_page (referer) come from the catalog
PROBE_MONTHS_BACK = 24


def _probe_url(library_base: str) -> str | None:
    """Probe recent month/year combinations to find the current library ZIP."""
    session = requests.Session()
    now = time.gmtime()
    year, month = now.tm_year, now.tm_mon

    for _ in range(PROBE_MONTHS_BACK):
        month_name = calendar.month_name[month]
        candidate = f"{library_base}U_SRG-STIG_Library_{month_name}_{year}.zip"
        try:
            fetch(session, candidate, method="HEAD").close()
            return candidate
        except FetchError:
            pass
        month -= 1
        if month == 0:
            month = 12
            year -= 1

    return None


def _download_zip(
    url: str,
    dest: Path,
    force: bool,
    referer: str,
    state: Optional["StateFile"] = None,
) -> tuple[bool, str]:
    """Stream-download the STIG library ZIP to dest."""
    return download_file(None, url, dest, force=force, referer=referer, state=state, timeout=300)


def run(
    output_dir: Path,
    dry_run: bool = False,
    force: bool = False,
    state: Optional["StateFile"] = None,
) -> DownloadResult:
    result = DownloadResult(framework="disa")
    dest = output_dir / "disa-stigs"
    try:
        source = load_catalog().framework(CATALOG_KEY)
    except CatalogError as exc:
        result.errors.append(("", str(exc)))
        return result

    url = _probe_url(source.probe_base or "")
    if not url:
        result.errors.append(
            (
                "U_SRG-STIG_Library.zip",
                f"Archive not found within {PROBE_MONTHS_BACK} months — "
                "check the DISA probe_base URL in the source catalog",
            )
        )
        return result

    filename = sanitize_filename(re.sub(r"[^a-zA-Z0-9._-]", "_", urlparse(url).path.split("/")[-1]))
    target = dest / filename

    if dry_run:
        if not force and target.exists() and target.stat().st_size > 0:
            result.skipped.append(filename)
        else:
            result.downloaded.append(filename)
        return result

    ok, msg = _download_zip(url, target, force, source.source_page, state)
    if msg == "skipped":
        result.skipped.append(filename)
    elif ok:
        result.downloaded.append(filename)
    else:
        result.errors.append((filename, msg))

    return result
