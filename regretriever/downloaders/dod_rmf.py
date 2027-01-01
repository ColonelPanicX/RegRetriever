"""DoD Risk Management Framework (RMF): policy, reciprocity, acquisition and AI tailoring.

Source: the DoD CIO library (see dod_cio.py). DoDI 8510.01 is the RMF instruction. It and
DoDI 8500.01 are also in the DoD Zero Trust set, and are repeated here so this folder is a
complete set. Continuous authorization (cATO) is in the DoD DevSecOps set.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Optional

from .base import DownloadResult
from .dod_cio import capture, issuance_name, library_name

if TYPE_CHECKING:
    from regretriever.state import StateFile

CATALOG_KEY = "dod-rmf"
ISSUANCES = frozenset({"850001_2014.pdf", "850001p.pdf", "851001p.pdf", "858201p.pdf"})
WORDS = ("rmf", "reciprocity", "ato-101", "rmtailoring")


def keep(url: str, _text: str) -> bool:
    if issuance_name(url) in ISSUANCES:
        return True
    name = library_name(url) or ""
    return any(word in name for word in WORDS)


def run(
    output_dir: Path,
    dry_run: bool = False,
    force: bool = False,
    state: Optional["StateFile"] = None,
) -> DownloadResult:
    return capture(CATALOG_KEY, keep, output_dir, dry_run=dry_run, force=force, state=state)
