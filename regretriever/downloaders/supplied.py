"""Documents the user supplies: standards sold by their publisher or behind a login.

RegRetriever never bypasses a paywall or login. It shows a placeholder for each document of
such a set, says where to get it, and files the user's own copy with everything else. Any
file name is accepted: the user says which document it is, so nothing has to be recognized.
Files without a placeholder, or dropped into the folder by hand, count as well.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import TYPE_CHECKING, Callable, Optional

from .base import DownloadResult, content_problem

if TYPE_CHECKING:
    from regretriever.state import StateFile

Runner = Callable[[Path, bool, bool, Optional["StateFile"]], DownloadResult]


class SupplyError(ValueError):
    """The file cannot be added; the message says why, for the user."""


class AlreadyThere(SupplyError):
    """A copy is there already and the user has not said to replace it."""


def files_in(folder: Path) -> list[Path]:
    """The supplied documents in *folder*, leaving out hidden and unfinished files."""
    if not folder.is_dir():
        return []
    return sorted(
        p
        for p in folder.rglob("*")
        if p.is_file() and not p.name.startswith((".", "~$")) and p.suffix != ".part"
    )


def find(folder: Path, placeholder: str) -> Optional[Path]:
    """The user's copy of *placeholder*, whatever its file type (PDF, Word, ...)."""
    stem = Path(placeholder).stem.lower()
    return next((p for p in files_in(folder) if p.stem.lower() == stem), None)


def add(
    source: Path, folder: Path, state: "StateFile", placeholder: str = "", replace: bool = False
) -> Path:
    """Copy the user's file *source* into *folder* and record it. Returns the copy.

    With *placeholder* (a catalog file name) the copy takes that name and keeps its own file
    type; without, it keeps its name. *source* itself is never changed.
    """
    if not source.is_file():
        raise SupplyError(f"{source} is not a file.")
    if source.stat().st_size == 0:
        raise SupplyError(f"{source.name} is empty.")
    name = Path(placeholder).stem + source.suffix.lower() if placeholder else source.name
    if name.startswith((".", "~$")) or not source.suffix or source.suffix == ".part":
        raise SupplyError(f"{source.name} does not look like a document.")
    with source.open("rb") as fh:
        problem = content_problem(fh.read(2048), name)
    if problem:
        raise SupplyError(f"{source.name} was not added: {problem}.")

    target = folder / name
    old = find(folder, placeholder) if placeholder else (target if target.exists() else None)
    if old is not None and old.resolve() == source.resolve():
        record(old, state)
        return old
    if old is not None and not replace:
        raise AlreadyThere(f"{old.name} is there already.")

    folder.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".part")
    try:
        shutil.copyfile(source, part)
        os.replace(part, target)
    finally:
        part.unlink(missing_ok=True)
    if old is not None and old.name.lower() != target.name.lower():
        old.unlink()  # the copy being replaced had another file type
        state.forget(old)
    record(target, state, source.name)
    return target


def record(path: Path, state: "StateFile", original: str = "") -> None:
    """Note that the user supplied *path*. It has no source address: we did not fetch it."""
    state.record(path, "", supplied=original or path.name)


def adopt(folder: Path, state: "StateFile") -> list[Path]:
    """Record files put into *folder* by hand, or changed since. Returns all files there."""
    files = files_in(folder)
    for path in files:
        if not state.is_fresh(path, ""):
            record(path, state)
    return files


def runner(subdir: str) -> Runner:
    """A 'download' of a supplied set: nothing is fetched, only what is there is counted."""

    def run(
        output_dir: Path,
        dry_run: bool = False,
        force: bool = False,
        state: Optional["StateFile"] = None,
    ) -> DownloadResult:
        folder = output_dir / subdir
        files = adopt(folder, state) if state is not None and not dry_run else files_in(folder)
        return DownloadResult(framework=subdir, skipped=[p.name for p in files])

    return run
