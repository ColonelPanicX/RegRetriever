"""Regulations from the eCFR, the official, continuously updated online CFR.

Shared by every framework that rests on a regulation (DFARS / FAR, NISPOM, HIPAA, FTC
Safeguards, Section 508). The catalog lists each section, subpart or part by its eCFR
renderer API address. A framework may also list ordinary documents (a guide, a memo);
those are downloaded the usual way.

Regulations are amended in place: a section keeps its number while its text
changes. So every run fetches each one again (they are small) and replaces
the saved copy only when the text has changed (compared by the hash of eCFR's
text, kept in the state file, since two PDFs of the same text still differ). A
section eCFR no longer carries (404) or now marks ``[Reserved]`` is reported as
removed, not as an error.

Each one is laid out as a clean page (title, citation, source link, date)
around eCFR's markup and saved as a PDF with the headless browser. The
state file records the public eCFR page as the source.
"""

from __future__ import annotations

import hashlib
import html
import re
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Optional
from urllib.parse import parse_qs, urlparse

import requests

from regretriever import progress
from regretriever.catalog import CatalogError, DocumentEntry, load_catalog

if TYPE_CHECKING:
    from regretriever.state import StateFile

from .base import (
    DownloadResult,
    FetchError,
    _outcome,
    browser_session,
    download_document,
    dry_run_status,
    fetch,
)
from .pdf import html_to_pdf, retire_page_copy

CONVERTED_TEXT = "eCFR text saved as PDF"
API = "https://www.ecfr.gov/api/renderer/"
TITLE_NAMES = {
    "16": "Commercial Practices",
    "32": "National Defense",
    "36": "Parks, Forests, and Public Property",
    "45": "Public Welfare",
    "48": "Federal Acquisition Regulations System",
}

_HEADING = re.compile(r"<h\d[^>]*data-hierarchy-metadata[^>]*>(.*?)</h\d>", re.S)
_RESERVED = re.compile(r"\[Reserved\]", re.I)


def is_regulation(doc: DocumentEntry) -> bool:
    """True for a document that is eCFR text, as opposed to an ordinary file or page."""
    return doc.url.startswith(API)


def title_line(api_url: str) -> str:
    """Which CFR title the text is from: ``45 CFR (Public Welfare)``."""
    number = urlparse(api_url).path.rsplit("title-", 1)[-1]
    name = TITLE_NAMES.get(number)
    return f"{number} CFR ({name})" if name else f"{number} CFR"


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


_STYLE = """
body { font-family: Georgia, "Times New Roman", serif; font-size: 11pt; line-height: 1.45;
       color: #111; }
header { border-bottom: 2px solid #1f4e79; margin-bottom: 18px; padding-bottom: 8px; }
header h1 { font-family: Arial, Helvetica, sans-serif; font-size: 16pt; color: #1f4e79;
            margin: 0 0 6px 0; }
header p { font-family: Arial, Helvetica, sans-serif; font-size: 8.5pt; color: #444;
           margin: 2px 0; }
h1, h2, h3, h4 { font-family: Arial, Helvetica, sans-serif; color: #1f4e79; }
h2, h3, h4 { font-size: 12pt; margin: 16px 0 6px 0; }
p { margin: 0 0 8px 0; }
a { color: #1f4e79; }
"""


def wrap(doc: DocumentEntry, fragment: str, saved: Optional[date] = None) -> str:
    """A standalone HTML document holding eCFR's markup for *doc*, ready to print."""
    link = html.escape(public_url(doc.url))
    day = (saved or date.today()).isoformat()
    return (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n<head>\n<meta charset="utf-8">\n'
        f"<title>{html.escape(doc.title)}</title>\n"
        f'<link rel="canonical" href="{link}">\n'
        f"<style>{_STYLE}</style>\n"
        "</head>\n<body>\n"
        f"<header><h1>{html.escape(doc.title)}</h1>\n"
        f"<p>{title_line(doc.url)}, current text from the eCFR</p>\n"
        f'<p>Source: <a href="{link}">{link}</a></p>\n'
        f"<p>Retrieved {day}</p></header>\n"
        f"{fragment.strip()}\n"
        "</body>\n</html>\n"
    )


def text_hash(fragment: str) -> str:
    """The fingerprint of a section's text, to tell an amendment from a re-render."""
    return hashlib.sha256(fragment.strip().encode("utf-8")).hexdigest()


def run_ecfr(
    key: str,
    output_dir: Path,
    subdir: str,
    *,
    dry_run: bool = False,
    force: bool = False,
    state: Optional["StateFile"] = None,
) -> DownloadResult:
    """Retrieve every regulation and document the catalog lists for framework *key*."""
    result = DownloadResult(framework=key)
    try:
        source = load_catalog().framework(key)
    except CatalogError as exc:
        result.errors.append(("", str(exc)))
        return result

    dest_dir = output_dir / subdir
    session = requests.Session()
    removed: list[str] = []
    blocked: list[str] = []
    if state is None and not dry_run:
        from regretriever.state import StateFile

        state = StateFile(output_dir)

    documents = [d for d in source.documents if progress.wanted(d.filename)]
    progress.set_total(len(documents))
    with browser_session():
        for doc in documents:
            progress.check_cancel()
            dest = dest_dir / doc.filename
            if dry_run:
                status = dry_run_status(dest, doc.url, force, state)
                (result.skipped if status == "skipped" else result.downloaded).append(doc.filename)
                continue
            if not is_regulation(doc):
                ok, msg, used = download_document(
                    session, doc, dest, force=force, referer=source.source_page, state=state
                )
                progress.file_done(doc.filename, _outcome(ok, msg))
                if ok:
                    (result.skipped if msg == "skipped" else result.downloaded).append(doc.filename)
                else:
                    result.errors.append((doc.filename, msg, used))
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

            fingerprint = text_hash(resp.text)
            assert state is not None
            known = state.entry(dest)
            if (
                not force
                and dest.exists()
                and known is not None
                and known.get("source_sha256") == fingerprint
            ):
                retire_page_copy(dest, state)
                result.skipped.append(doc.filename)
                progress.file_done(doc.filename, "skipped")
                continue
            try:
                html_to_pdf(wrap(doc, resp.text), dest, public_url(doc.url))
            except FetchError as exc:
                progress.file_done(doc.filename, "failed")
                result.errors.append((doc.filename, str(exc), doc.url))
                continue
            state.record(
                dest,
                public_url(doc.url),
                converted=CONVERTED_TEXT,
                source_sha256=fingerprint,
                source_api=doc.url,
            )
            retire_page_copy(dest, state)
            result.downloaded.append(doc.filename)
            progress.file_done(doc.filename, "downloaded")

    if blocked:
        result.notices.append(
            f"eCFR refused {len(blocked)} request(s) on every attempt. Open each page in a "
            f"browser and save it into the {subdir} folder under the name shown, or try "
            f"again later. Reasons: {'; '.join(blocked)}"
        )
    if removed:
        result.notices.append(
            f"No longer in the eCFR (removed or now [Reserved]): {', '.join(removed)}. "
            f"Remove them from the catalog."
        )
    return result
