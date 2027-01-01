"""What the Library's ticks mean: what to download, what is already here, and what stays
ticked after a run. Plain Python (no Qt) so it can be tested without a screen.

A selection ("picks") maps a framework key to either ``None`` (the whole framework) or a
set of lower-case file names (just those documents). Frameworks not in the map are not
ticked.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from regretriever.engine import Document, Framework, JobResults

Picks = dict[str, Optional[frozenset[str]]]


@dataclass
class PlanItem:
    """One ticked framework: what a Download press would fetch."""

    framework: Framework
    wanted: Optional[set[str]]  # file names to fetch; None = run the whole framework
    missing: int  # ticked documents not on this PC yet
    have: int  # ticked documents already on this PC
    not_published: int  # ticked documents the publisher has taken down for now


def names_on_disk(files: list[Path]) -> set[str]:
    return {p.name.lower() for p in files}


def plan(
    frameworks: list[Framework],
    docs: dict[str, list[Document]],
    on_disk: dict[str, set[str]],
    picks: Picks,
) -> list[PlanItem]:
    """Turn the ticks into download work, counting only documents not on this PC yet."""
    out = []
    for fw in frameworks:
        if fw.key not in picks:
            continue
        chosen = picks[fw.key]
        listed = docs.get(fw.key, [])
        here = on_disk.get(fw.key, set())
        selected = [d for d in listed if chosen is None or d.filename.lower() in chosen]
        gone = [d for d in selected if d.watched and d.filename.lower() not in here]
        selected = [d for d in selected if d not in gone]
        missing = [d for d in selected if d.filename.lower() not in here]
        have = len(selected) - len(missing)
        if chosen is None and not listed:
            # Nothing known by name: the framework's own count is the best guess.
            missing_n = max(fw.expected - len(here), 0) if here else max(fw.expected, 1)
            out.append(PlanItem(fw, None, missing_n, min(len(here), fw.expected), 0))
            continue
        if chosen is None and have == 0:
            wanted: Optional[set[str]] = None  # first download: let it find everything
        else:
            wanted = {d.filename for d in missing}
        out.append(PlanItem(fw, wanted, len(missing), have, len(gone)))
    return out


def after_run(picks: Picks, results: JobResults, docs: dict[str, list[Document]]) -> Picks:
    """The ticks to keep once a run is over.

    Frameworks that finished cleanly are unticked. Where some files failed, only those stay
    ticked, so one press retries them. A framework stopped part way keeps its ticks: what
    finished is now on this PC and no longer counted.
    """
    kept = dict(picks)
    for f in results.frameworks:
        if f.key not in kept:
            continue
        if f.stopped:
            continue
        problems = {str(item[0]).lower() for item in f.failed + f.manual}
        known = {d.filename.lower() for d in docs.get(f.key, [])}
        retry = problems & known
        if retry:
            kept[f.key] = frozenset(retry)
        elif problems:
            kept[f.key] = None  # failed files not known by name: retry the framework
        else:
            del kept[f.key]
    return kept


def folder_for(folder: Path, frameworks: list[Framework], keys: list[str]) -> Path:
    """The folder to open after a run: the framework's own when there is just one."""
    subdirs = {fw.key: fw.subdir for fw in frameworks}
    if len(keys) == 1 and keys[0] in subdirs:
        own = folder / subdirs[keys[0]]
        if own.is_dir():
            return own
    return folder


def plural(n: int, word: str) -> str:
    return f"{n:,} {word}{'' if n == 1 else 's'}"
