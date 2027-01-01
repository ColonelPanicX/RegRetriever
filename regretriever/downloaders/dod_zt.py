"""DoD Zero Trust, with the two instructions all DoD cybersecurity rests on.

Source: the DoD CIO library (see dod_cio.py). Zero Trust strategy, reference architecture,
capabilities, roadmap and operational technology activities; the Cybersecurity Reference
Architecture; DoDI 8500.01 (Cybersecurity) and DoDI 8510.01 (Risk Management Framework).
DTM 25-003 (implementing the strategy) is not linked there, so the catalog lists it: past
its 07.17.2026 expiration date but still on the Directives Division's list on 01.01.2027.
Left out: the program office newsletter.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Optional

from .base import DownloadResult
from .dod_cio import capture, issuance_name, library_name

if TYPE_CHECKING:
    from regretriever.state import StateFile

CATALOG_KEY = "dod-zt"
ISSUANCES = frozenset({"850001_2014.pdf", "850001p.pdf", "851001p.pdf"})


def keep(url: str, _text: str) -> bool:
    if issuance_name(url) in ISSUANCES:
        return True
    name = library_name(url) or ""
    if "newsletter" in name:
        return False
    return name.startswith(("zt-", "dod-zt", "(u)zt", "cs-ref-architecture")) or (
        "zerotrust" in name.replace(" ", "")
    )


def run(
    output_dir: Path,
    dry_run: bool = False,
    force: bool = False,
    state: Optional["StateFile"] = None,
) -> DownloadResult:
    return capture(CATALOG_KEY, keep, output_dir, dry_run=dry_run, force=force, state=state)
