"""OMB cybersecurity, privacy and AI memoranda in force, and Circular A-130.

Sources (surveyed 01.01.2027):

1. OMB's memoranda page on whitehouse.gov lists the current administration's memos. A new
   one on these subjects is picked up by its address, which carries its title.
2. Earlier memos still in force are on the National Archives' copy of the previous site
   (bidenwhitehouse.archives.gov), which no longer changes. The catalog lists them.

Left out, because OMB rescinded or replaced them: M-21-31 (by M-26-14), M-22-18 and M-23-16
(by M-26-05), M-24-10 (by M-25-21), M-24-18 (by M-25-22), M-24-04 (by M-25-04). Also left
out: yearly budget priorities. M-24-08 (accessibility) is in the Section 508 set.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING, Optional
from urllib.parse import unquote, urlparse

from .base import DownloadResult
from .pages import run_page_capture

if TYPE_CHECKING:
    from regretriever.state import StateFile

CATALOG_KEY = "omb"

_MEMO = re.compile(r"^m-\d\d-\d\d-.*\.pdf$")
_SUBJECTS = (
    "cyber",
    "cryptograph",
    "software",
    "information-security",
    "zero-trust",
    "artificial-intelligence",
    "use-of-ai",
    "fedramp",
    "authorization-management",
    "vulnerabilit",
    "identity",
    "login.gov",
)


def keep(url: str, _text: str) -> bool:
    """Numbered memos whose address names one of the set's subjects."""
    parts = urlparse(url)
    name = Path(unquote(parts.path)).name.lower()
    return (
        parts.netloc.lower() == "www.whitehouse.gov"
        and _MEMO.match(name) is not None
        and "rescission" not in name
        and any(subject in name for subject in _SUBJECTS)
    )


def run(
    output_dir: Path,
    dry_run: bool = False,
    force: bool = False,
    state: Optional["StateFile"] = None,
) -> DownloadResult:
    return run_page_capture(
        CATALOG_KEY, output_dir, CATALOG_KEY, keep, dry_run=dry_run, force=force, state=state
    )
