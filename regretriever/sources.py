"""The source list: one spreadsheet of every document RegRetriever knows and where it
came from.

``RegRetriever Sources.csv`` sits at the top of the data folder and is rewritten after
every run. Each row is one document, downloaded or not: the framework, title, file name and
folder, whether it is on this PC, when and how it got there (downloaded, or supplied by the
user, with the name their file had), the address it came from, the
publisher page that lists it, and whether RegRetriever converted it (a web page saved as
PDF, for example). The original is always one click away, and anyone can check exactly
where each file came from.

UI-agnostic: no printing, no widgets.
"""

from __future__ import annotations

import csv
import os
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Iterable, Optional

from regretriever.catalog import Catalog, CatalogError, DocumentEntry
from regretriever.downloaders.base import destination

SOURCES_FILE = "RegRetriever Sources.csv"

COLUMNS = (
    "Framework",
    "Title",
    "File name",
    "Folder",
    "On this PC",
    "Downloaded",
    "How",
    "Source URL",
    "Source page",
    "Publisher",
    "Converted",
    "SHA-256",
    "Link verified",
)


@dataclass(frozen=True)
class FrameworkInfo:
    """What the source list needs to know about one framework."""

    key: str
    label: str
    subdir: str


def _public_url(url: str) -> str:
    """The address a person should open for a catalog URL (eCFR API → eCFR page)."""
    from regretriever.downloaders.ecfr import API, public_url

    if url.startswith(API):
        return public_url(url)
    return url


def _day(iso: str) -> str:
    """YYYY-MM-DD in local time from a stored ISO timestamp ('' if unreadable)."""
    try:
        return datetime.fromisoformat(iso).astimezone().strftime("%Y-%m-%d")
    except (TypeError, ValueError):
        return ""


def _how(record: dict) -> str:
    """How a file got here. Files found on disk without a record say nothing."""
    if "supplied" in record:
        return f"Supplied by you ({record['supplied']})"
    return "Downloaded" if record else ""


def _folder(rel: str) -> str:
    """The folder part of a state key, in the platform's own spelling."""
    parent = PurePosixPath(rel).parent
    return str(Path(*parent.parts)) if parent.parts else ""


def build_rows(
    folder: Path,
    frameworks: Iterable[FrameworkInfo],
    catalog: Optional[Catalog],
    entries: dict[str, dict],
) -> list[dict[str, str]]:
    """One row per document, catalog documents first, then any other files on disk.

    *entries* is the state file's records (relative path → record).
    """
    rows: list[dict[str, str]] = []
    for fw in frameworks:
        try:
            source = catalog.framework(fw.key) if catalog is not None else None
        except CatalogError:
            source = None
        publisher = source.publisher if source else ""
        source_page = source.source_page if source else ""
        docs: tuple[DocumentEntry, ...] = source.documents if source else ()
        listed: set[str] = set()

        prefix = f"{PurePosixPath(fw.subdir).as_posix()}/"
        # Where each file name is recorded in this framework's folder (some frameworks
        # sort files into subfolders, e.g. NIST by series).
        recorded = {
            PurePosixPath(rel).name.lower(): rel for rel in entries if rel.startswith(prefix)
        }
        supplied = source is not None and source.supplied
        by_stem = {PurePosixPath(name).stem: rel for name, rel in recorded.items()}
        for doc in docs:
            default = destination(folder / fw.subdir, doc.filename, move=False)
            found = recorded.get(doc.filename.lower())
            if supplied:  # the user's copy may be of another file type
                found = found or by_stem.get(Path(doc.filename).stem.lower())
            rel = found or default.relative_to(folder).as_posix()
            path = folder / rel
            listed.add(rel.lower())
            record = entries.get(rel) or {}
            present = path.is_file()
            rows.append(
                {
                    "Framework": fw.label,
                    "Title": doc.title,
                    "File name": path.name,
                    "Folder": _folder(rel),
                    "On this PC": "Yes" if present else "No",
                    "Downloaded": _day(record.get("recorded_at", "")) if present else "",
                    "How": _how(record) if present else ("You supply it" if supplied else ""),
                    "Source URL": "" if supplied else record.get("url") or _public_url(doc.url),
                    "Source page": doc.url if supplied else doc.page or source_page,
                    "Publisher": publisher,
                    "Converted": record.get("converted", "") if present else "",
                    "SHA-256": record.get("sha256", "") if present else "",
                    "Link verified": doc.verified or "",
                }
            )

        for rel, record in sorted(entries.items()):
            if not rel.startswith(prefix) or rel.lower() in listed:
                continue
            path = folder / rel
            if not path.is_file():
                continue
            rows.append(
                {
                    "Framework": fw.label,
                    "Title": path.stem,
                    "File name": path.name,
                    "Folder": _folder(rel),
                    "On this PC": "Yes",
                    "Downloaded": _day(record.get("recorded_at", "")),
                    "How": _how(record),
                    "Source URL": record.get("url", ""),
                    "Source page": source_page,
                    "Publisher": publisher,
                    "Converted": record.get("converted", ""),
                    "SHA-256": record.get("sha256", ""),
                    "Link verified": "",
                }
            )
    return rows


def write_sources(
    folder: Path,
    frameworks: Iterable[FrameworkInfo],
    catalog: Optional[Catalog],
    entries: dict[str, dict],
) -> Path:
    """Rewrite the source list in *folder*. Returns its path.

    Raises OSError if it cannot be written (e.g. it is open in Excel on Windows); the
    previous copy is then left as it was.
    """
    rows = build_rows(folder, frameworks, catalog, entries)
    path = folder / SOURCES_FILE
    part = path.with_name(path.name + ".part")
    try:
        # utf-8-sig: Excel reads the file as UTF-8 only when it starts with a BOM.
        with part.open("w", encoding="utf-8-sig", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=COLUMNS)
            writer.writeheader()
            writer.writerows(rows)
        os.replace(part, path)
    finally:
        part.unlink(missing_ok=True)
    return path
