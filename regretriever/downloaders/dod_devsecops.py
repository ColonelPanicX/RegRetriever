"""DoD DevSecOps and continuous authorization to operate (cATO).

Source: the DoD CIO library (see dod_cio.py). Fundamentals, guidebooks, playbook, reference
designs (two are published as drafts) and the cATO memo, criteria and implementation guide.
The library links the cATO memo twice; the signed and cleared copy is kept.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Optional

from .base import DownloadResult
from .dod_cio import capture, library_name

if TYPE_CHECKING:
    from regretriever.state import StateFile

CATALOG_KEY = "dod-devsecops"


def keep(url: str, _text: str) -> bool:
    name = library_name(url) or ""
    if name == "20220204-cato-memo.pdf":  # the same memo as ...-signed-cleared.pdf
        return False
    return any(
        word in name
        for word in (
            "devsecops",
            "cato",
            "continuousauthorization",
            "dodreferencedesign-cncf",
            "dodrefdesigncloudgithub",
        )
    )


def run(
    output_dir: Path,
    dry_run: bool = False,
    force: bool = False,
    state: Optional["StateFile"] = None,
) -> DownloadResult:
    return capture(CATALOG_KEY, keep, output_dir, dry_run=dry_run, force=force, state=state)
