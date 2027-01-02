"""NIST OSCAL content: NIST's control catalogs and baselines as machine-readable JSON.

Source (surveyed 01.01.2027, release 1.6.0): the usnistgov/oscal-content repository. The
address ``releases/latest`` names the current release. GitHub's file list of that release
names the files, so a new publication or revision is picked up by itself. Files are read at
the release, not from the main branch, which also holds unreleased work.

Kept: the readable JSON of the newest revision of each publication. Left out: the same
content as XML, YAML and minified JSON, superseded revisions (SP 800-53 Rev. 4), and the
samples in ``examples/``. The SP 800-53 catalog includes the SP 800-53A assessment
procedures, and is at release 5.2.0 while NIST's spreadsheets of both are still at 5.1.

NIST places this content in the public domain (CC0).
"""

from __future__ import annotations

import json
import re
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Optional
from urllib.parse import quote

from regretriever.catalog import DocumentEntry

from .base import DownloadResult, FetchError, fetch_page, fetch_text
from .pages import Listing, run_page_capture

if TYPE_CHECKING:
    from regretriever.state import StateFile

CATALOG_KEY = "nist-oscal"
REPO = "usnistgov/oscal-content"
LATEST = f"https://github.com/{REPO}/releases/latest"
TREE = f"https://api.github.com/repos/{REPO}/git/trees"
RAW = f"https://raw.githubusercontent.com/{REPO}"

_TAG = re.compile(r"/releases/tag/(v\d+(?:\.\d+)+)$")
_FILE = re.compile(r"nist\.gov/([^/]+)/([^/]+)/json/([^/]+\.json)")


def keep(_url: str, _text: str) -> bool:
    """Nothing is linked from the repository's page: the release's file list names it all."""
    return False


def _revision(folder: str) -> tuple[int, ...]:
    """ "rev5" -> (5,), "v2.0" -> (2, 0)."""
    return tuple(int(n) for n in re.findall(r"\d+", folder))


def current_files(tree: str) -> dict[str, str]:
    """``{file name: path}`` of the newest revision of each publication in a file list."""
    newest: dict[str, tuple[int, ...]] = {}
    found: list[tuple[str, tuple[int, ...], str, str]] = []
    for item in json.loads(tree)["tree"]:
        match = _FILE.fullmatch(item["path"])
        if match is None or match[3].endswith("-min.json"):
            continue
        publication, revision, name = match[1], _revision(match[2]), match[3]
        newest[publication] = max(newest.get(publication, revision), revision)
        found.append((publication, revision, name, item["path"]))
    return {name: path for pub, rev, name, path in found if rev == newest[pub]}


def read_listing(catalog_docs: tuple[DocumentEntry, ...]) -> Listing:
    """The files of NIST's current release, titled by the catalog where it knows them."""
    try:
        _html, final_url = fetch_page(None, LATEST)
        tag = _TAG.search(final_url)
        if tag is None:
            raise FetchError(LATEST, f"no release named at {final_url}")
        files = current_files(fetch_text(None, f"{TREE}/{tag[1]}?recursive=1"))
        if not files:
            raise FetchError(TREE, "no OSCAL files in the release's file list")
    except (FetchError, ValueError, KeyError, TypeError) as exc:
        return Listing(
            documents=catalog_docs,
            names=frozenset(d.filename.lower() for d in catalog_docs),
            live=frozenset(),
            notice=(
                f"Could not read NIST's current OSCAL release, so the source catalog's list "
                f"was used. A newer release may exist. ({exc})"
            ),
        )
    known = {d.filename: d for d in catalog_docs}
    documents = []
    for name, path in files.items():
        url = f"{RAW}/{tag[1]}/{quote(path)}"
        if name in known:
            documents.append(replace(known[name], url=url, mirrors=()))
        else:
            stem = Path(name).stem
            documents.append(
                DocumentEntry(
                    id=f"{CATALOG_KEY}/{stem.lower()}",
                    title=f"{stem.replace('_', ' ')} (OSCAL)",
                    filename=name,
                    url=url,
                )
            )
    names = frozenset(name.lower() for name in files)
    return Listing(documents=tuple(documents), names=names, live=names)


def run(
    output_dir: Path,
    dry_run: bool = False,
    force: bool = False,
    state: Optional["StateFile"] = None,
) -> DownloadResult:
    return run_page_capture(
        CATALOG_KEY,
        output_dir,
        CATALOG_KEY,
        keep,
        read_listing=read_listing,
        dry_run=dry_run,
        force=force,
        state=state,
    )
