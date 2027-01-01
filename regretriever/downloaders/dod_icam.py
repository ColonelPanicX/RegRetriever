"""DoD identity, credential and access management (ICAM).

Source: the DoD CIO library (see dod_cio.py). ICAM strategy, reference design, guides and
memos; the multi-factor authentication and mobile PKI memos; DoDI 8520.02 (PKI), 8520.03
(identity authentication) and 8520.04 (access management).
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Optional

from .base import DownloadResult
from .dod_cio import capture, issuance_name, library_name

if TYPE_CHECKING:
    from regretriever.state import StateFile

CATALOG_KEY = "dod-icam"
ISSUANCES = frozenset({"852002p.pdf", "852003p.pdf", "852004p.pdf"})


def keep(url: str, _text: str) -> bool:
    if issuance_name(url) in ISSUANCES:
        return True
    name = library_name(url) or ""
    return "icam" in name or "mobilepki" in name or name.startswith("mfa-")


def run(
    output_dir: Path,
    dry_run: bool = False,
    force: bool = False,
    state: Optional["StateFile"] = None,
) -> DownloadResult:
    return capture(CATALOG_KEY, keep, output_dir, dry_run=dry_run, force=force, state=state)
