"""Refresh the NIST publication lists in the source catalog.

Reads CSRC's final and draft publication listings and each publication's page, the same
way a download run does, and writes every publication that links a document into
``regretriever/data/catalog.json`` (frameworks ``nist-finals`` and ``nist-drafts``): title,
file name, document address, DOI mirror, the publication's own page and its series. The
app uses the list to let people pick single publications before the first download; a
download run still reads CSRC live, so anything newer is not missed.

Usage::

    uv run python scripts/refresh-nist-catalog.py            # both lists
    uv run python scripts/refresh-nist-catalog.py --drafts   # one list
    uv run python scripts/refresh-nist-catalog.py --dry-run  # print counts, write nothing
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import re
import sys
from datetime import date
from pathlib import Path
from typing import Optional

import requests

from regretriever.downloaders import nist

DATA = Path(__file__).resolve().parents[1] / "regretriever" / "data"
CATALOG = DATA / "catalog.json"
MANIFEST = DATA / "document-manifest.json"  # the document counts the app shows
SERIES_ORDER = [
    "SP 800",
    "SP 1800",
    "FIPS",
    "NIST IR",
    "CSWP",
    "SP 500",
    "SP (other)",
    "Project descriptions",
    "NIST AI",
    "NIST TN",
    "NIST GCR",
]


def natural_key(text: str) -> list[object]:
    """Sort key that orders numbers by value: SP 800-12 before SP 800-100."""
    return [int(part) if part.isdigit() else part for part in re.split(r"(\d+)", text.lower())]


def _series_rank(label: str) -> tuple[int, str]:
    return (SERIES_ORDER.index(label) if label in SERIES_ORDER else len(SERIES_ORDER), label)


def _doc_id(series_type: str, detail_url: str) -> str:
    series, number = nist._extract_series_number(detail_url)
    stage = nist._stage(detail_url) or "final"
    suffix = "" if stage == "final" else f"-{stage}"
    return f"nist-{series_type}/{series}-{number}{suffix}".lower()


def _read(session: requests.Session, detail_url: str) -> tuple[str, Optional[str]]:
    html = nist._fetch(session, detail_url, nist.DETAIL_RATE_DELAY)
    if html is None:  # one unhurried retry, as a download run does
        html = nist._fetch(session, detail_url, nist.DETAIL_RATE_DELAY * 4)
    return detail_url, html


def collect(series_type: str) -> tuple[list[dict], list[str]]:
    """Catalog entries for one list, and the pages that could not be used."""
    session = requests.Session()
    source = json.loads(CATALOG.read_text(encoding="utf-8"))["frameworks"][f"nist-{series_type}"]
    detail_urls = nist._crawl_listings(session, source["source_page"], series_type)
    print(f"nist-{series_type}: {len(detail_urls)} publication pages listed", file=sys.stderr)
    today = date.today().isoformat()
    entries: list[dict] = []
    skipped: list[str] = []
    names: set[str] = set()
    with concurrent.futures.ThreadPoolExecutor(max_workers=nist.DETAIL_WORKERS) as pool:
        for detail_url, html in pool.map(lambda u: _read(session, u), detail_urls):
            if html is None:
                skipped.append(f"{detail_url} (page unreadable)")
                continue
            pdf = nist._parse_detail(html, detail_url)
            if pdf is None:
                skipped.append(f"{detail_url} (links no document)")
                continue
            if pdf.startswith("http://"):  # NIST serves the same files over HTTPS
                pdf = "https://" + pdf[len("http://") :]
            filename = nist._pub_filename(detail_url, pdf, series_type)
            if filename.lower() in names:
                skipped.append(f"{detail_url} (same file as another publication)")
                continue
            names.add(filename.lower())
            doi = nist._parse_doi(html)
            mirrors = [m for m in (*nist._mirrors(pdf), doi) if m and m != pdf]
            entry = {
                "id": _doc_id(series_type, detail_url),
                "title": nist.parse_title(html) or filename,
                "filename": filename,
                "url": pdf,
                "mirrors": mirrors,
                "page": detail_url,
                "section": nist.series_label(detail_url),
                "verified": today,
            }
            entries.append(entry)
    entries.sort(key=lambda e: (_series_rank(e["section"]), natural_key(e["title"])))
    return entries, skipped


def update_counts(text: str, counts: dict[str, int], today: str) -> str:
    """Set the document counts in the manifest's text, keeping its hand-aligned layout."""
    for key, n in counts.items():
        text, found = re.subn(
            rf'("{re.escape(key)}":\s*\{{\s*"total":\s*)\d+(,\s*"automated":\s*)\d+',
            rf"\g<1>{n}\g<2>{n}",
            text,
        )
        if not found:
            raise SystemExit(f"{key} not found in {MANIFEST.name}; update its counts by hand")
    return re.sub(r'("updated":\s*")[^"]*"', rf'\g<1>{today}"', text, count=1)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    which = parser.add_mutually_exclusive_group()
    which.add_argument("--finals", action="store_true", help="final publications only")
    which.add_argument("--drafts", action="store_true", help="draft publications only")
    parser.add_argument("--dry-run", action="store_true", help="print counts, write nothing")
    args = parser.parse_args()
    kinds = ["finals"] if args.finals else ["drafts"] if args.drafts else ["finals", "drafts"]

    catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
    counts: dict[str, int] = {}
    for kind in kinds:
        entries, skipped = collect(kind)
        by_series: dict[str, int] = {}
        for e in entries:
            by_series[e["section"]] = by_series.get(e["section"], 0) + 1
        print(f"nist-{kind}: {len(entries)} publications {by_series}", file=sys.stderr)
        print(f"nist-{kind}: {len(skipped)} not listed:", file=sys.stderr)
        for line in skipped:
            print(f"  {line}", file=sys.stderr)
        if not entries:
            print(f"nist-{kind}: nothing found, catalog left unchanged", file=sys.stderr)
            return 1
        catalog["frameworks"][f"nist-{kind}"]["documents"] = entries
        counts[f"nist-{kind}"] = len(entries)

    if args.dry_run:
        return 0
    today = date.today().isoformat()
    catalog["updated"] = today
    CATALOG.write_text(json.dumps(catalog, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {CATALOG}", file=sys.stderr)
    MANIFEST.write_text(update_counts(MANIFEST.read_text(encoding="utf-8"), counts, today))
    print(f"wrote {MANIFEST}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
