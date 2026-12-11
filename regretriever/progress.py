"""Progress, cancel and document selection for a running job (UI-agnostic).

A front end (the desktop app, the command line) wraps a run in ``job(...)``. The
downloaders then call the module-level helpers below at a few fixed points:

- ``status(text)``: what is happening now, before files are known ("Reading the NIST
  publication list").
- ``set_total(n)``: how many files this framework will handle.
- ``file_done(name, outcome)``: one file finished ("downloaded", "skipped", "failed").
- ``check_cancel()``: raises ``Cancelled`` once the user asked to stop.
- ``wanted(filename)``: False for a document the user unticked.

Outside a job every helper does nothing, so downloaders behave exactly as before.
Helpers may be called from worker threads; the listener must be thread-safe (the
desktop app puts events on a queue).
"""

from __future__ import annotations

import threading
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Callable, Iterator, Optional

Listener = Callable[[str, tuple[Any, ...]], None]


class Cancelled(Exception):
    """The user asked to stop. Files already finished are kept."""


@dataclass
class _Job:
    listener: Optional[Listener]
    cancel: threading.Event
    wanted: Optional[frozenset[str]] = None  # lower-case filenames; None = everything
    lock: threading.Lock = field(default_factory=threading.Lock)


_current: Optional[_Job] = None


@contextmanager
def job(
    listener: Optional[Listener] = None,
    cancel: Optional[threading.Event] = None,
    wanted: Optional[set[str]] = None,
) -> Iterator[threading.Event]:
    """Run the enclosed downloads as one tracked job. Yields the cancel event."""
    global _current
    previous = _current
    event = cancel or threading.Event()
    _current = _Job(
        listener=listener,
        cancel=event,
        wanted=frozenset(n.lower() for n in wanted) if wanted is not None else None,
    )
    try:
        yield event
    finally:
        _current = previous


def _emit(kind: str, *args: Any) -> None:
    current = _current
    if current is not None and current.listener is not None:
        with current.lock:
            current.listener(kind, args)


def status(text: str) -> None:
    _emit("status", text)


def set_total(total: int) -> None:
    _emit("total", total)


def file_done(name: str, outcome: str) -> None:
    _emit("file", name, outcome)


def is_cancelled() -> bool:
    current = _current
    return current is not None and current.cancel.is_set()


def check_cancel() -> None:
    current = _current
    if current is not None and current.cancel.is_set():
        raise Cancelled()


def wanted(filename: str) -> bool:
    current = _current
    return current is None or current.wanted is None or filename.lower() in current.wanted
