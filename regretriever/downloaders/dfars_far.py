"""DFARS / FAR cybersecurity clauses downloader.

Retrieves the current text of the cybersecurity, CUI, cloud and supply-chain
sections of the FAR and DFARS (48 CFR) from the eCFR renderer API, the
official, continuously updated online CFR. The list of sections is in the
source catalog under ``dfars-far``.

Regulations are amended in place: a section keeps its number while its text
changes. So every run fetches each section again (they are small) and replaces
the saved copy only when the text has changed. A section eCFR no longer
carries (404) or now marks ``[Reserved]`` is reported as removed, not as an
error.

Each file is saved as a standalone HTML page wrapping eCFR's section markup,
with a canonical link to the public eCFR page.
"""

from __future__ import annotations

import html
import os
import re
from pathlib import Path
from typing import TYPE_CHECKING, Optional
from urllib.parse import parse_qs, urlparse

import requests

from regretriever import progress
from regretriever.catalog import CatalogError, DocumentEntry, load_catalog

if TYPE_CHECKING:
    from regretriever.state import StateFile

from .base import DownloadResult, FetchError, dry_run_status, fetch

KEY = "dfars-far"
SUBDIR = "dfars-far"

_HEADING = re.compile(r"<h\d[^>]*data-hierarchy-metadata[^>]*>(.*?)</h\d>", re.S)
_RESERVED = re.compile(r"\[Reserved\]", re.I)


def public_url(api_url: str) -> str:
    """The public eCFR page for a renderer API URL (used as the canonical link)."""
    parsed = urlparse(api_url)
    title = parsed.path.rsplit("/", 1)[-1]
    query = parse_qs(parsed.query)
    if "section" in query:
        return f"https://www.ecfr.gov/current/{title}/section-{query['section'][0]}"
    if "subpart" in query:
        return f"https://www.ecfr.gov/current/{title}/subpart-{query['subpart'][0]}"
    return f"https://www.ecfr.gov/current/{title}/part-{query['part'][0]}"


def check_fragment(fragment: str) -> Optional[str]:
    """Why *fragment* is not usable section text ("reserved" if eCFR reserves it), or None."""
    match = _HEADING.search(fragment)
    if match is None:
        return "response is not eCFR section text"
    if _RESERVED.search(match.group(1)):
        return "reserved"
    return None


def wrap(doc: DocumentEntry, fragment: str) -> str:
    """A standalone HTML page holding eCFR's markup for *doc*."""
    return (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n<head>\n<meta charset="utf-8">\n'
        f"<title>{html.escape(doc.title)}</title>\n"
        f'<link rel="canonical" href="{html.escape(public_url(doc.url))}">\n'
        "</head>\n<body>\n"
        f"{fragment.strip()}\n"
        "</body>\n</html>\n"
    )


def save_if_changed(dest: Path, text: str) -> bool:
    """Write *text* to *dest* atomically. Returns False (and writes nothing) if unchanged."""
    data = text.encode("utf-8")
    if dest.exists() and dest.read_bytes() == data:
        return False
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    try:
        part.write_bytes(data)
        os.replace(part, dest)
    finally:
        part.unlink(missing_ok=True)
    return True


def run(
    output_dir: Path,
    dry_run: bool = False,
    force: bool = False,
    state: Optional["StateFile"] = None,
) -> DownloadResult:
    result = DownloadResult(framework=KEY)
    try:
        source = load_catalog().framework(KEY)
    except CatalogError as exc:
        result.errors.append(("", str(exc)))
        return result

    dest_dir = output_dir / SUBDIR
    session = requests.Session()
    removed: list[str] = []
    blocked: list[str] = []

    documents = [d for d in source.documents if progress.wanted(d.filename)]
    progress.set_total(len(documents))
    for doc in documents:
        progress.check_cancel()
        dest = dest_dir / doc.filename
        if dry_run:
            status = dry_run_status(dest, doc.url, force, state)
            (result.skipped if status == "skipped" else result.downloaded).append(doc.filename)
            continue
        try:
            resp = fetch(session, doc.url, referer=source.source_page)
        except FetchError as exc:
            progress.file_done(doc.filename, "failed")
            if exc.status in (404, 410):
                removed.append(doc.title)
            elif exc.blocked:
                result.manual_required.append((doc.filename, public_url(doc.url)))
                blocked.append(f"{doc.filename}: {exc}")
            else:
                result.errors.append((doc.filename, str(exc), doc.url))
            continue

        problem = check_fragment(resp.text)
        if problem:
            progress.file_done(doc.filename, "failed")
        if problem == "reserved":
            removed.append(doc.title)
            continue
        if problem:
            result.errors.append((doc.filename, problem, doc.url))
            continue

        changed = save_if_changed(dest, wrap(doc, resp.text))
        if changed or force:
            result.downloaded.append(doc.filename)
        else:
            result.skipped.append(doc.filename)
        progress.file_done(doc.filename, "downloaded" if changed or force else "skipped")
        if state is not None and (changed or state.needs_adopt(dest)):
            state.record(dest, doc.url)

    if blocked:
        result.notices.append(
            f"eCFR refused {len(blocked)} request(s) on every attempt. Open each page in a "
            f"browser and save it into the {SUBDIR} folder under the name shown, or try "
            f"again later. Reasons: {'; '.join(blocked)}"
        )
    if removed:
        result.notices.append(
            f"No longer in the eCFR (removed or now [Reserved]): {', '.join(removed)}. "
            f"Remove them from the catalog."
        )
    return result
