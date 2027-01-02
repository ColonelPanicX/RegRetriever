"""The engine behind RegRetriever's front ends: which frameworks exist, what is on this
PC, and running a download job in the background with progress, cancel and results.

UI-agnostic: no printing, no widgets. The desktop app and the command line both use it.
"""

from __future__ import annotations

import dataclasses
import json
import os
import subprocess
import sys
import threading
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional

from regretriever import progress
from regretriever.catalog import Catalog, CatalogError, load_catalog
from regretriever.catalog import _load_bundled as _bundled_catalog
from regretriever.downloaders import SERVICES_BY_KEY, supplied
from regretriever.downloaders.base import DownloadResult, browser_session, set_browser_fallback
from regretriever.manifest import Manifest, load_manifest
from regretriever.manifest import _load_bundled as _bundled_manifest
from regretriever.settings import Settings
from regretriever.sources import SOURCES_FILE, FrameworkInfo, write_sources
from regretriever.state import StateFile

LAST_RESULTS = ".regretriever-last-results.json"
REPORTS_FOLDER = "Reports"

# The frameworks rebuilt and checked against the live sites (TASK-142/143), in display
# order: (group, key, label). The rest of the registry joins as each is rebuilt.
CORE: list[tuple[str, str, str]] = [
    ("NIST", "nist-finals", "NIST Final Publications"),
    ("NIST", "nist-drafts", "NIST Draft Publications"),
    ("NIST", "nist-privacy", "NIST Privacy Framework 1.1"),
    ("NIST", "nist-rmf", "NIST RMF (Risk Management)"),
    ("NIST", "nist-oscal", "NIST OSCAL (machine-readable controls)"),
    ("FedRAMP", "fedramp", "FedRAMP 20x rules and Rev. 5 templates"),
    ("FedRAMP", "govramp", "GovRAMP (state and local government)"),
    ("DoD / Defense", "cmmc", "CMMC program documents"),
    ("DoD / Defense", "dfars-far", "DFARS / FAR cybersecurity clauses"),
    ("DoD / Defense", "disa", "DISA STIG Library"),
    ("DoD / Defense", "dod-rmf", "DoD RMF (Risk Management)"),
    ("DoD / Defense", "nispom", "NISPOM (industrial security)"),
    ("DoD / Defense", "dod-cloud", "DoD Cloud Computing SRG and cloud guidance"),
    ("DoD / Defense", "dod-zt", "DoD Zero Trust and core cybersecurity policy"),
    ("DoD / Defense", "dod-devsecops", "DoD DevSecOps and continuous ATO"),
    ("DoD / Defense", "dod-icam", "DoD Identity and access management (ICAM)"),
    ("DoD / Defense", "dod-8140", "DoD 8140 cyber workforce"),
    ("DoD / Defense", "cnss", "CNSS (national security systems)"),
    ("CISA", "cisa-bod", "Binding Operational Directives"),
    ("CISA", "cisa-ed", "Emergency Directives"),
    ("CISA", "cisa-kev", "Known Exploited Vulnerabilities"),
    ("CISA", "cisa-zt", "Zero Trust Maturity Model"),
    ("Threat Intel", "mitre-attack", "MITRE ATT&CK"),
    ("Threat Intel", "nsa", "NSA cybersecurity advisories and guidance"),
    ("Frameworks", "owasp-asvs", "OWASP ASVS (application security)"),
    ("Frameworks", "cis-controls", "CIS Critical Security Controls"),
    ("Frameworks", "csa-ccm", "CSA Cloud Controls Matrix"),
    ("Frameworks", "common-criteria", "Common Criteria (product evaluation)"),
    ("Policy / Regulatory", "omb", "OMB memos and Circular A-130"),
    ("Policy / Regulatory", "executive-orders", "Executive orders on cybersecurity"),
    ("Policy / Regulatory", "cjis", "CJIS Security Policy (FBI)"),
    ("Policy / Regulatory", "section-508", "Section 508 (accessibility)"),
    ("Policy / Regulatory", "hipaa", "HIPAA rules and guidance"),
    ("Policy / Regulatory", "ftc-safeguards", "FTC Safeguards Rule (GLBA)"),
    ("Policy / Regulatory", "gdpr", "GDPR (EU data protection)"),
    ("Documents you supply", "iso27k", "ISO/IEC 27000 series"),
    ("Documents you supply", "iec62443", "IEC 62443 (industrial systems)"),
    ("Documents you supply", "pci-dss", "PCI DSS (payment cards)"),
    ("Documents you supply", "soc2", "SOC 2 (AICPA)"),
    ("Documents you supply", "cis-benchmarks", "CIS Benchmarks"),
]


@dataclass
class Document:
    title: str
    filename: str
    section: str = ""  # grouping within a framework, e.g. a NIST series ("SP 800")
    watched: bool = False  # listed by a regulation but not published right now
    placeholder: str = ""  # set for a document the user supplies: its standard file name
    get_from: str = ""  # and the page to get it from


@dataclass
class Framework:
    group: str
    key: str
    label: str
    subdir: str
    expected: int  # documents the source is known to hold (manifest / catalog)
    documents: list[Document] = field(default_factory=list)  # known by name, if any
    supplied: bool = False  # the user adds these documents; RegRetriever cannot fetch them
    get_from: str = ""  # for a supplied set: the publisher's page


def apply_settings(settings: Settings) -> None:
    """Make the user's switches take effect for this process."""
    set_browser_fallback(settings.browser_fallback)
    if settings.refresh_catalog_on_start:
        os.environ.pop("REGRETRIEVER_OFFLINE", None)
    else:
        os.environ["REGRETRIEVER_OFFLINE"] = "1"


def frameworks(online: bool = False) -> list[Framework]:
    """The frameworks the app offers. *online* refreshes the catalog and counts first."""
    catalog: Catalog
    manifest: Manifest
    if online:
        catalog, manifest = load_catalog(), load_manifest()
    else:
        catalog, manifest = _bundled_catalog(), _bundled_manifest()
    out = []
    for group, key, label in CORE:
        svc = SERVICES_BY_KEY[key]
        try:
            source = catalog.framework(key)
        except CatalogError:
            source = None
        listed = source.documents if source else ()
        if source is not None and source.supplied:
            docs = [
                Document(
                    d.title,
                    d.filename,
                    d.section or "",
                    placeholder=d.filename,
                    get_from=d.url,
                )
                for d in listed
            ]
            out.append(
                Framework(group, key, label, svc.subdir, len(docs), docs, True, source.source_page)
            )
            continue
        docs = [Document(d.title, d.filename, d.section or "", bool(d.watch)) for d in listed]
        entry = manifest.frameworks.get(key)
        expected = (entry.total if entry and entry.total else 0) or len(docs)
        out.append(Framework(group, key, label, svc.subdir, expected, docs))
    return out


def catalog_date(online: bool = False) -> str:
    """The date (YYYY-MM-DD) of the document list in use."""
    return (load_catalog() if online else _bundled_catalog()).updated


def files_on_disk(folder: Path, fw: Framework) -> list[Path]:
    """Documents of *fw* already saved under *folder*."""
    root = folder / fw.subdir
    if not root.is_dir():
        return []
    return sorted(
        p
        for p in root.rglob("*")
        if p.is_file()
        and not p.name.startswith((".", "~$"))
        and not p.name.endswith((".part", ".tmp"))
    )


def documents_for(folder: Path, fw: Framework) -> list[Document]:
    """Every document of *fw* known by name: the catalog's, then any others on disk."""
    files = files_on_disk(folder, fw)
    listed = fw.documents
    if fw.supplied:  # the user's copy may be of another file type than the placeholder
        here = {p.stem.lower(): p.name for p in reversed(files)}
        listed = [
            dataclasses.replace(d, filename=here.get(Path(d.placeholder).stem.lower(), d.filename))
            for d in listed
        ]
    known = {d.filename.lower() for d in listed}
    return listed + [Document(p.name, p.name) for p in files if p.name.lower() not in known]


def add_document(
    folder: Path, fw: Framework, source: Path, placeholder: str = "", replace: bool = False
) -> Path:
    """File the user's own copy of a document under *fw*. Returns where it went.

    Raises ``supplied.SupplyError`` (``AlreadyThere`` when it would replace a copy) or
    OSError. Not to be called while a job runs: both write the record of files.
    """
    if not fw.supplied:
        raise supplied.SupplyError(f"{fw.label} is downloaded, not supplied by you.")
    state = StateFile(folder)
    path = supplied.add(source, folder / fw.subdir, state, placeholder, replace)
    update_sources(folder, state)
    return path


# ---------------------------------------------------------------------------
# Results
# ---------------------------------------------------------------------------


@dataclass
class FrameworkResult:
    key: str
    label: str
    downloaded: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    failed: list[list[str]] = field(default_factory=list)  # [name, message, url]
    manual: list[list[str]] = field(default_factory=list)  # [name, url]
    watched: list[str] = field(default_factory=list)
    notices: list[str] = field(default_factory=list)
    stopped: bool = False  # cancelled or crashed before it finished

    @classmethod
    def from_download(cls, key: str, label: str, r: DownloadResult) -> "FrameworkResult":
        return cls(
            key,
            label,
            downloaded=list(r.downloaded),
            skipped=list(r.skipped),
            failed=[[str(e[0]), str(e[1]), str(e[2]) if len(e) > 2 else ""] for e in r.errors],
            manual=[[str(n), str(u)] for n, u in r.manual_required],
            watched=list(r.watched),
            notices=list(r.notices),
        )


@dataclass
class JobResults:
    started: str
    finished: str = ""
    cancelled: bool = False
    folder: str = ""
    frameworks: list[FrameworkResult] = field(default_factory=list)
    notices: list[str] = field(default_factory=list)  # about the run as a whole

    @property
    def ok(self) -> int:
        return sum(len(f.downloaded) + len(f.skipped) for f in self.frameworks)

    @property
    def new(self) -> int:
        return sum(len(f.downloaded) for f in self.frameworks)

    def to_json(self) -> dict[str, Any]:
        return {
            "started": self.started,
            "finished": self.finished,
            "cancelled": self.cancelled,
            "folder": self.folder,
            "frameworks": [vars(f) for f in self.frameworks],
            "notices": self.notices,
        }

    @classmethod
    def from_json(cls, raw: dict[str, Any]) -> "JobResults":
        return cls(
            started=raw.get("started", ""),
            finished=raw.get("finished", ""),
            cancelled=bool(raw.get("cancelled")),
            folder=raw.get("folder", ""),
            frameworks=[FrameworkResult(**f) for f in raw.get("frameworks", [])],
            notices=list(raw.get("notices", [])),
        )


def update_sources(folder: Path, state: Optional[StateFile] = None) -> str:
    """Rewrite the source list for every framework the app offers.

    Returns "" on success, else a plain-English note saying why it was not updated.
    """
    known = frameworks()
    infos = [FrameworkInfo(f.key, f.label, f.subdir) for f in known]
    state = state or StateFile(folder)
    try:
        catalog: Optional[Catalog] = load_catalog()
    except CatalogError:
        catalog = None
    try:
        for fw in known:
            if fw.supplied:
                supplied.adopt(folder / fw.subdir, state)  # files put there by hand
        write_sources(folder, infos, catalog, state.entries())
    except OSError as exc:
        return (
            f"The source list ({SOURCES_FILE}) was not updated: {exc}. If it is open in "
            f"a spreadsheet, close it; it is updated again after the next download."
        )
    return ""


def sources_file(folder: Path) -> Path:
    """Where the source list lives in *folder* (it may not exist yet)."""
    return folder / SOURCES_FILE


def save_results(folder: Path, results: JobResults) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / LAST_RESULTS
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(results.to_json(), indent=2), encoding="utf-8")
    os.replace(tmp, path)


def load_results(folder: Path) -> Optional[JobResults]:
    try:
        return JobResults.from_json(json.loads((folder / LAST_RESULTS).read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError):
        return None


def write_report(folder: Path, results: JobResults) -> Path:
    """Save *results* as a Markdown report under the data folder. Returns its path."""
    when = datetime.fromisoformat(results.finished or results.started)
    path = folder / REPORTS_FOLDER / f"RegRetriever Report {when:%Y-%m-%d %H%M}.md"
    lines = [
        "# RegRetriever Report",
        "",
        f"- Run: {when:%m.%d.%Y %I:%M %p}"
        + (" (stopped before the end)" if results.cancelled else ""),
        f"- Folder: {results.folder}",
        f"- New or changed: {results.new}; already up to date: {results.ok - results.new}",
        "",
        "| Framework | New | Up to date | Need your help | Not published | Failed |",
        "|---|---|---|---|---|---|",
    ]
    for f in results.frameworks:
        lines.append(
            f"| {f.label}{' (stopped)' if f.stopped else ''} | {len(f.downloaded)} | "
            f"{len(f.skipped)} | {len(f.manual)} | {len(f.watched)} | {len(f.failed)} |"
        )
    for f in results.frameworks:
        if not (f.failed or f.manual or f.notices):
            continue
        lines += ["", f"## {f.label}", ""]
        lines += [f"- Need your help: {name}, open {url}" for name, url in f.manual]
        lines += [f"- Failed: {name}: {msg}" for name, msg, _url in f.failed]
        lines += [f"- {n}" for n in f.notices]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def open_path(path: Path) -> None:
    """Open a folder or file with the system's own viewer."""
    if sys.platform == "win32":
        os.startfile(str(path))  # type: ignore[attr-defined]  # noqa: S606
    else:
        opener = "open" if sys.platform == "darwin" else "xdg-open"
        subprocess.Popen([opener, str(path)])  # noqa: S603


# ---------------------------------------------------------------------------
# Running a job
# ---------------------------------------------------------------------------

# Events sent to the listener, always (kind, key, *args):
#   ("start", key)                     a framework begins
#   ("status", key, text)              what is happening before files are known
#   ("reading", key, done, total)      pages read while the document list is built
#   ("activity", key, text, notable)   the step under way; notable ones explain a wait
#   ("transfer", key, name, done, total)  bytes of one file so far (total 0 = unknown)
#   ("total", key, n)                  files this framework will handle
#   ("file", key, name, outcome)       downloaded | skipped | failed | watched
#   ("done", key, FrameworkResult)     a framework finished (or stopped)
#   ("finished", "", JobResults)       the whole job is over
Listener = Callable[..., None]


class Job(threading.Thread):
    """Download the chosen frameworks in the background. Call cancel() to stop."""

    def __init__(
        self,
        folder: Path,
        chosen: list[Framework],
        listener: Listener,
        wanted: Optional[dict[str, set[str]]] = None,
    ) -> None:
        super().__init__(daemon=True, name="regretriever-job")
        self.folder = folder
        self.chosen = chosen
        self.listener = listener
        self.wanted = wanted or {}
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    @property
    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def run(self) -> None:
        results = JobResults(started=datetime.now().isoformat(timespec="seconds"))
        results.folder = str(self.folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        state = StateFile(self.folder)
        with browser_session():
            for fw in self.chosen:
                if self._cancel.is_set():
                    break
                results.frameworks.append(self._run_one(fw, state))
        results.cancelled = self._cancel.is_set()
        results.finished = datetime.now().isoformat(timespec="seconds")
        note = update_sources(self.folder, state)
        if note:
            results.notices.append(note)
        try:
            save_results(self.folder, results)
        except OSError:
            pass
        self.listener("finished", "", results)

    def _run_one(self, fw: Framework, state: StateFile) -> FrameworkResult:
        key = fw.key
        seen: dict[str, list[str]] = {
            "downloaded": [],
            "skipped": [],
            "failed": [],
            "watched": [],
        }

        def relay(kind: str, args: tuple[Any, ...]) -> None:
            if kind == "file":
                seen.setdefault(args[1], []).append(args[0])
            self.listener(kind, key, *args)

        self.listener("start", key)
        try:
            with progress.job(relay, self._cancel, self.wanted.get(key)):
                raw = SERVICES_BY_KEY[key].runner(self.folder, False, False, state)
            out = FrameworkResult.from_download(key, fw.label, raw)
        except progress.Cancelled:
            out = self._partial(fw, seen, "Stopped by you.")
        except Exception as exc:  # noqa: BLE001 - one framework's crash must not end the job
            out = self._partial(fw, seen, f"Stopped by an unexpected problem: {exc}")
        self.listener("done", key, out)
        return out

    @staticmethod
    def _partial(fw: Framework, seen: dict[str, list[str]], why: str) -> FrameworkResult:
        return FrameworkResult(
            fw.key,
            fw.label,
            downloaded=seen["downloaded"],
            skipped=seen["skipped"],
            failed=[[n, "did not finish", ""] for n in seen["failed"]],
            watched=seen["watched"],
            notices=[why],
            stopped=True,
        )
