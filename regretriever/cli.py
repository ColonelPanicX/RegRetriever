"""The ``regretriever`` command: list, search and download from a terminal or a script.

A thin front end on the same engine, settings and folder as the desktop app. Needs none of
the desktop app's libraries.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import shutil
import signal
import sys
import threading
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any, Optional

from regretriever import engine
from regretriever.catalog import is_offline
from regretriever.downloaders.supplied import AlreadyThere
from regretriever.settings import load_settings, save_settings

OK, PROBLEMS, USAGE, STOPPED = 0, 1, 2, 130

EPILOG = """examples:
  regretriever list                          every framework, and how much of it you have
  regretriever list cmmc                     the documents in one framework
  regretriever search "zero trust"           find documents by title or file name
  regretriever get cmmc hipaa                download two frameworks, or update them
  regretriever get nist-finals --only "*800-53*"   just the matching documents
  regretriever get --all --folder /srv/docs  everything, into another folder
  regretriever add iso27k my-copy.pdf --as ISO-IEC-27001   file a standard you bought

exit codes: 0 all fine, 1 some documents failed, 2 wrong command, 130 stopped with Ctrl+C
"""


def _get_version() -> str:
    try:
        return version("regretriever")
    except PackageNotFoundError:
        return "dev"


def _build_parser() -> argparse.ArgumentParser:
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument(
        "--folder", type=Path, metavar="PATH", help="use this folder instead of the saved one"
    )
    parser = argparse.ArgumentParser(
        prog="regretriever",
        description="Download cybersecurity compliance documents from their publishers and "
        "keep them current.",
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {_get_version()}")
    parser.add_argument("--self-test", metavar="REPORT", help=argparse.SUPPRESS)
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")

    p = sub.add_parser("list", parents=[shared], help="list frameworks, or their documents")
    p.add_argument("framework", nargs="*", help="show the documents of these frameworks")
    p.add_argument("--json", action="store_true", help="print JSON, for scripts")

    p = sub.add_parser("search", parents=[shared], help="find documents by title or file name")
    p.add_argument("words", nargs="+", help="every word must appear")
    p.add_argument("--json", action="store_true", help="print JSON, for scripts")

    p = sub.add_parser(
        "get", parents=[shared], help="download frameworks: what is missing, new or revised"
    )
    p.add_argument("framework", nargs="*", help="framework names, as shown by 'list'")
    p.add_argument("--all", action="store_true", help="every framework")
    p.add_argument(
        "--only",
        action="append",
        metavar="NAME",
        help="only documents with this file name; * matches anything; may be repeated",
    )
    p.add_argument("--quiet", action="store_true", help="print only the summary and problems")

    p = sub.add_parser(
        "add", parents=[shared], help="file your own copy of a document RegRetriever cannot fetch"
    )
    p.add_argument("framework", help="a framework under 'Documents you supply'")
    p.add_argument("file", type=Path, help="your copy; it is copied, not moved")
    p.add_argument("--as", dest="document", metavar="NAME", help="which document it is, as listed")
    p.add_argument("--replace", action="store_true", help="replace the copy already there")

    p = sub.add_parser("folder", help="show the folder documents are saved in, or change it")
    p.add_argument("path", nargs="?", type=Path, help="save documents here from now on")
    return parser


def _fail(message: str) -> int:
    print(f"regretriever: {message}", file=sys.stderr)
    return USAGE


def _pick(known: list[engine.Framework], names: list[str]) -> list[engine.Framework]:
    """The frameworks called *names*, in the order given. Raises ValueError if one is unknown."""
    by_key = {fw.key: fw for fw in known}
    unknown = [n for n in names if n.lower() not in by_key]
    if unknown:
        raise ValueError(f"no framework called {', '.join(unknown)}. Run 'regretriever list'.")
    return [by_key[n] for n in dict.fromkeys(n.lower() for n in names)]


# --- list and search ----------------------------------------------------------------


def _rows(folder: Path, fw: engine.Framework) -> list[dict[str, Any]]:
    """One row per document of *fw*, known by name or found on disk."""
    here = {p.name.lower(): p for p in engine.files_on_disk(folder, fw)}
    rows = []
    for doc in engine.documents_for(folder, fw):
        path = here.get(doc.filename.lower())
        rows.append(
            {
                "framework": fw.key,
                "title": doc.title,
                "file": doc.filename,
                "section": doc.section,
                "published": not doc.watched,
                "supplied_by_you": fw.supplied,
                "get_from": doc.get_from or None,
                "path": str(path) if path else None,
            }
        )
    return rows


def _print_rows(rows: list[dict[str, Any]], with_framework: bool = False) -> None:
    for row in rows:
        mark = "x" if row["path"] else " "
        note = "" if row["published"] or row["path"] else "  (not published right now)"
        if row["supplied_by_you"] and not row["path"]:
            note = "  (you supply this)"
        print(f"  [{mark}] {row['title']}{note}")
        where = f"{row['framework']}: " if with_framework else ""
        if with_framework or row["file"] != row["title"]:
            print(f"      {where}{row['file']}")


def _list(args: argparse.Namespace, folder: Path) -> int:
    known = engine.frameworks(online=True)
    if args.framework:
        chosen = _pick(known, args.framework)
        rows = {fw.key: _rows(folder, fw) for fw in chosen}
        if args.json:
            print(json.dumps([r for fw in chosen for r in rows[fw.key]], indent=2))
            return OK
        for fw in chosen:
            have = sum(1 for r in rows[fw.key] if r["path"])
            print(f"{fw.label} ({fw.key}): {have:,} of {len(rows[fw.key]):,} here")
            _print_rows(rows[fw.key])
            if fw.supplied:
                print(f"  Get them from {fw.get_from}")
                name = " --as NAME" if fw.documents else ""
                print(f"  then: regretriever add {fw.key} FILE{name}")
        return OK

    summary = [
        {
            "framework": fw.key,
            "label": fw.label,
            "group": fw.group,
            "documents": fw.expected,
            "here": len(engine.files_on_disk(folder, fw)),
            "supplied_by_you": fw.supplied,
        }
        for fw in known
    ]
    if args.json:
        print(json.dumps(summary, indent=2))
        return OK
    print(f"Folder: {folder}")
    print("Columns: files here / documents published")
    group = ""
    for item in summary:
        if item["group"] != group:
            group = str(item["group"])
            print(f"\n{group}")
        count = f"{item['here']:,} / {item['documents']:,}"
        print(f"  {item['framework']:<18}{count:>12}  {item['label']}")
    return OK


def _search(args: argparse.Namespace, folder: Path) -> int:
    words = [w.lower() for arg in args.words for w in arg.split()]
    found = [
        row
        for fw in engine.frameworks(online=True)
        for row in _rows(folder, fw)
        if all(w in f"{row['title']} {row['file']} {row['section']}".lower() for w in words)
    ]
    if args.json:
        print(json.dumps(found, indent=2))
    elif found:
        _print_rows(found, with_framework=True)
        print(f"\n{len(found):,} found. [x] = already here.")
    else:
        print("Nothing found.")
    return OK


# --- get ----------------------------------------------------------------------------


class _Printer:
    """Prints a job's events: a line per file, and a live status line on a terminal."""

    def __init__(self, labels: dict[str, str], quiet: bool) -> None:
        self.labels = labels
        self.quiet = quiet
        self.live = sys.stdout.isatty() and not quiet
        self.total = self.done = 0
        self.results: Optional[engine.JobResults] = None
        self._lock = threading.Lock()

    def _line(self, text: str) -> None:
        if not self.quiet:
            print(("\r\x1b[K" if self.live else "") + text, flush=True)

    def _status(self, text: str) -> None:
        if self.live:
            width = max(shutil.get_terminal_size().columns - 1, 20)
            print("\r\x1b[K" + f"  {text}"[:width], end="", flush=True)

    def __call__(self, kind: str, key: str, *args: Any) -> None:
        with self._lock:
            self._handle(kind, key, *args)

    def _handle(self, kind: str, key: str, *args: Any) -> None:
        if kind == "start":
            self.total = self.done = 0
            self._line(f"{self.labels[key]} ({key})")
        elif kind == "status":
            self._status(args[0])
        elif kind == "reading":
            self._status(f"Reading the document list: {args[0]} of {args[1]}")
        elif kind == "activity":
            if args[1]:
                self._line(f"  {args[0]}")
            else:
                self._status(args[0])
        elif kind == "transfer":
            name, done, total = args
            size = f"{done / 1e6:.1f} MB" + (f" of {total / 1e6:.1f}" if total else "")
            self._status(f"{name}  {size}")
        elif kind == "total":
            self.total = args[0]
        elif kind == "file":
            self.done += 1
            name, outcome = args
            count = f"[{self.done}/{max(self.total, self.done)}]"
            if outcome == "skipped":
                self._status(f"{count} already here: {name}")
            else:
                word = {"downloaded": "saved", "watched": "not published"}.get(outcome, outcome)
                self._line(f"  {count} {word}: {name}")
        elif kind == "done":
            self._status("")
            if self.live:
                print("\r\x1b[K", end="")
        elif kind == "finished":
            self.results = args[0]


def _wanted(
    folder: Path, chosen: list[engine.Framework], patterns: list[str]
) -> dict[str, set[str]]:
    """The documents matching *patterns*, per framework."""
    out = {}
    for fw in chosen:
        names = {
            doc.filename
            for doc in engine.documents_for(folder, fw)
            if any(fnmatch.fnmatchcase(doc.filename.lower(), p.lower()) for p in patterns)
        }
        if names:
            out[fw.key] = names
    return out


def _get(args: argparse.Namespace, folder: Path) -> int:
    if bool(args.framework) == args.all:
        return _fail("name the frameworks to download, or use --all. Run 'regretriever list'.")
    known = engine.frameworks(online=True)
    chosen = [f for f in known if not f.supplied] if args.all else _pick(known, args.framework)
    yours = [fw for fw in chosen if fw.supplied]
    if yours:
        return _fail(
            f"{yours[0].label} cannot be downloaded: it is sold or behind a login. Get it from "
            f"{yours[0].get_from}, then run 'regretriever add {yours[0].key} FILE'."
        )
    wanted = None
    if args.only:
        wanted = _wanted(folder, chosen, args.only)
        chosen = [fw for fw in chosen if fw.key in wanted]
        if not chosen:
            return _fail(f"no document is called {', '.join(args.only)}.")

    printer = _Printer({fw.key: fw.label for fw in chosen}, args.quiet)
    job = engine.Job(folder, chosen, printer, wanted)

    def stop(_signal: int, _frame: Any) -> None:
        if job.cancelled:
            raise KeyboardInterrupt  # the second press: main() leaves at once
        job.cancel()
        print("\nStopping after this step. Press Ctrl+C again to stop now.", file=sys.stderr)

    # A handler, not `except KeyboardInterrupt`: an exception raised inside join() makes
    # Python take the thread for finished while it is still running.
    before = signal.signal(signal.SIGINT, stop)
    try:
        job.start()
        while job.is_alive():
            job.join(timeout=0.5)
    finally:
        signal.signal(signal.SIGINT, before)
    if printer.results is None:
        print("regretriever: the download stopped unexpectedly.", file=sys.stderr)
        return PROBLEMS
    return _summary(printer.results)


def _summary(results: engine.JobResults) -> int:
    print("\nSummary")
    for f in results.frameworks:
        parts = [f"{len(f.downloaded):,} new", f"{len(f.skipped):,} already here"]
        if f.failed:
            parts.append(f"{len(f.failed):,} failed")
        if f.manual:
            parts.append(f"{len(f.manual):,} need your help")
        if f.watched:
            parts.append(f"{len(f.watched):,} not published")
        if f.stopped:
            parts.append("stopped early")
        print(f"  {f.label}: {', '.join(parts)}")
        for name, message, url in f.failed:
            print(f"    failed: {name}: {message}" + (f" ({url})" if url else ""))
        for name, url in f.manual:
            print(f"    get this one yourself: {name}, from {url}")
        for notice in f.notices:
            print(f"    note: {notice}")
    for notice in results.notices:
        print(f"  note: {notice}")
    print(f"Folder: {results.folder}")
    if results.cancelled:
        return STOPPED
    bad = any(f.failed or f.manual or f.stopped for f in results.frameworks)
    return PROBLEMS if bad else OK


# --- add ----------------------------------------------------------------------------


def _add(args: argparse.Namespace, folder: Path) -> int:
    (fw,) = _pick(engine.frameworks(online=True), [args.framework])
    placeholder = ""
    if args.document:
        asked = args.document.lower()
        names = {Path(d.placeholder).stem.lower(): d.placeholder for d in fw.documents}
        placeholder = names.get(asked) or names.get(Path(asked).stem, "")
        if not placeholder:
            return _fail(f"{fw.key} lists no {args.document}. Run 'regretriever list {fw.key}'.")
    try:
        path = engine.add_document(
            folder, fw, args.file.expanduser(), placeholder, replace=args.replace
        )
    except AlreadyThere as exc:
        return _fail(f"{exc} Use --replace to replace it.")
    except OSError as exc:
        return _fail(f"{args.file} could not be copied: {exc}")
    print(f"Added: {path}")
    return OK


# --- folder and entry point -----------------------------------------------------------


def _folder(args: argparse.Namespace) -> int:
    settings = load_settings()
    if args.path is not None:
        path = args.path.expanduser().resolve()
        if path.exists() and not path.is_dir():
            return _fail(f"{path} is a file, not a folder.")
        settings.data_folder = str(path)
        save_settings(settings)
    print(settings.folder)
    return OK


def run(argv: Optional[list[str]] = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.self_test:
        from regretriever.selftest import run_checks

        return run_checks(args.self_test)
    if args.command is None:
        parser.print_help()
        return OK
    if args.command == "folder":
        return _folder(args)
    settings = load_settings()
    if is_offline():  # the environment variable wins over the saved setting
        settings.refresh_catalog_on_start = False
    engine.apply_settings(settings)
    folder = args.folder.expanduser().resolve() if args.folder else settings.folder
    commands = {"list": _list, "search": _search, "get": _get, "add": _add}
    try:
        return commands[args.command](args, folder)
    except ValueError as exc:
        return _fail(str(exc))


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")  # a console that cannot show a character
    try:
        sys.exit(run())
    except BrokenPipeError:  # e.g. `regretriever list | head`
        sys.stderr.close()
        sys.exit(OK)
    except KeyboardInterrupt:
        sys.exit(STOPPED)
