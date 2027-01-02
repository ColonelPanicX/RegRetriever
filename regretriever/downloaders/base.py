"""Shared types and utilities for all downloaders."""

from __future__ import annotations

import base64
import importlib.util
import os
import random
import re
import sys
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterator, Optional
from urllib.parse import urljoin, urlsplit

import requests

from regretriever import progress

if TYPE_CHECKING:
    from regretriever.catalog import DocumentEntry
    from regretriever.state import StateFile

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
REQUEST_TIMEOUT = 30
DOWNLOAD_TIMEOUT = 120
REQUEST_RETRIES = 4
RETRY_DELAY = 2.0
MAX_RETRY_WAIT = 60.0
RATE_LIMIT_DELAY = 0.25

# Statuses worth another try after a pause: timeouts, rate limits and server errors.
RETRYABLE_STATUS = frozenset({408, 425, 429, 500, 502, 503, 504})
# Statuses that mean "you look like a bot": a real browser may still get through.
BLOCKED_STATUS = frozenset({403, 429})


class FetchError(Exception):
    """A request that failed for good. *status* is the HTTP status, or None if no reply."""

    def __init__(self, url: str, message: str, status: Optional[int] = None) -> None:
        super().__init__(message)
        self.url = url
        self.status = status

    @property
    def blocked(self) -> bool:
        """True when a browser might succeed where plain HTTP did not."""
        return self.status is None or self.status in BLOCKED_STATUS or self.status >= 500


def browser_headers(referer: Optional[str] = None) -> dict[str, str]:
    """The headers a desktop browser sends when it opens a link."""
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": (
            "text/html,application/xhtml+xml,application/xml;q=0.9," "application/pdf,*/*;q=0.8"
        ),
        "Accept-Language": "en-US,en;q=0.9",
        "Upgrade-Insecure-Requests": "1",
    }
    if referer:
        headers["Referer"] = referer
    return headers


def _host(url: str) -> str:
    return urlsplit(url).netloc or url


def _site_root(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}/"


def _retry_wait(attempt: int, resp: Optional[requests.Response] = None) -> float:
    """Seconds to wait before the next try: the server's Retry-After, else backoff."""
    if resp is not None:
        retry_after = resp.headers.get("Retry-After", "")
        if retry_after.isdigit():
            return min(float(retry_after), MAX_RETRY_WAIT)
    return min(RETRY_DELAY * (2**attempt) + random.uniform(0, 1), MAX_RETRY_WAIT)


def fetch(
    session: Optional[requests.Session],
    url: str,
    *,
    method: str = "GET",
    referer: Optional[str] = None,
    headers: Optional[dict[str, str]] = None,
    timeout: float = REQUEST_TIMEOUT,
    stream: bool = False,
    allow_redirects: bool = True,
) -> requests.Response:
    """Request *url* with retries, and return the successful (2xx) response.

    The one HTTP path every downloader uses:

    - timeouts, connection errors, 429 and 5xx are retried with exponential backoff
      (or the server's Retry-After), up to REQUEST_RETRIES attempts;
    - a 403 is retried once with full browser headers and the site's home page as the
      referer, since some sites refuse requests that do not look like a browser;
    - anything else (404, 410, 401...) fails at once.

    Raises FetchError carrying the HTTP status. With stream=True the caller must close
    the response (use it as a context manager).
    """
    http = session or requests.Session()
    sent = dict(headers) if headers else browser_headers(referer)
    if referer and "Referer" not in sent:
        sent["Referer"] = referer
    retried_403 = False
    last = "no attempt made"
    last_status: Optional[int] = None

    def wait_to_retry(seconds: float, why: str) -> None:
        progress.activity(
            f"{_host(url)} {why}. Trying again in {seconds:.0f} s "
            f"(try {attempt + 2} of {REQUEST_RETRIES})",
            notable=True,
        )
        time.sleep(seconds)

    for attempt in range(REQUEST_RETRIES):
        progress.activity(f"Connecting to {_host(url)}")
        try:
            resp = http.request(
                method,
                url,
                headers=sent,
                timeout=timeout,
                stream=stream,
                allow_redirects=allow_redirects,
            )
        except requests.RequestException as exc:
            last, last_status = f"{type(exc).__name__}: {exc}", None
            if attempt < REQUEST_RETRIES - 1:
                wait_to_retry(_retry_wait(attempt), "did not answer")
            continue

        if 200 <= resp.status_code < 300:
            return resp
        resp.close()
        last_status = resp.status_code
        last = f"HTTP {resp.status_code}"

        if resp.status_code == 403 and not retried_403:
            retried_403 = True
            sent = browser_headers(referer or _site_root(url))
            continue
        if resp.status_code not in RETRYABLE_STATUS:
            break
        if attempt < REQUEST_RETRIES - 1:
            wait_to_retry(_retry_wait(attempt, resp), f"is busy (HTTP {resp.status_code})")

    retried = last_status is None or last_status in RETRYABLE_STATUS
    attempts = f" after {REQUEST_RETRIES} attempts" if retried else ""
    raise FetchError(url, f"{last}{attempts}", last_status)


# A stub page that only sends the browser elsewhere: <meta http-equiv="refresh"> or a
# one-line location.href script. Browsers follow these; so do we.
_SOFT_REDIRECT = re.compile(
    r"""(?:http-equiv=["']?refresh["']?[^>]*?content=["']?\s*\d+\s*;\s*url=|"""
    r"""location\.(?:href\s*=|replace\s*\(|assign\s*\()\s*)["']?([^"'>\s);]+)""",
    re.IGNORECASE,
)
_SOFT_REDIRECT_MAX_BODY = 4096
_SOFT_REDIRECT_MAX_HOPS = 3


def fetch_page(
    session: Optional[requests.Session],
    url: str,
    *,
    referer: Optional[str] = None,
    headers: Optional[dict[str, str]] = None,
    timeout: float = REQUEST_TIMEOUT,
) -> tuple[str, str]:
    """GET a web page through fetch() and return ``(html, final_url)``.

    Follows HTTP redirects and the small script or meta-refresh redirect pages some
    sites leave at old addresses. Resolve relative links against *final_url*.
    Raises FetchError.
    """
    for _hop in range(_SOFT_REDIRECT_MAX_HOPS + 1):
        resp = fetch(session, url, referer=referer, headers=headers, timeout=timeout)
        html, final = resp.text, getattr(resp, "url", None) or url
        match = _SOFT_REDIRECT.search(html) if len(html) <= _SOFT_REDIRECT_MAX_BODY else None
        if match is None:
            break
        referer, url = final, urljoin(final, match.group(1))
    return html, final


def fetch_text(
    session: Optional[requests.Session],
    url: str,
    *,
    referer: Optional[str] = None,
    headers: Optional[dict[str, str]] = None,
    timeout: float = REQUEST_TIMEOUT,
) -> str:
    """GET a web page through fetch_page() and return its HTML. Raises FetchError."""
    return fetch_page(session, url, referer=referer, headers=headers, timeout=timeout)[0]


_ZIP_TYPES = frozenset({".docx", ".xlsx", ".pptx", ".zip"})
_HTML_TYPES = frozenset({".html", ".htm"})


def content_problem(head: bytes, filename: str) -> Optional[str]:
    """Why the first bytes of a file do not match its type, or None if they look right.

    Catches the usual failure: a site answering with a web page (an error, a bot check,
    a browser's PDF viewer) where a document should be.
    """
    suffix = Path(filename).suffix.lower()
    start = head.lstrip()[:64].lower()
    if suffix == ".pdf":
        return None if b"%PDF" in head[:1024] else "not a PDF"
    if suffix in _ZIP_TYPES:
        return None if head.startswith(b"PK") else f"not a {suffix[1:]} file"
    if suffix == ".json":
        return None if start[:1] in (b"{", b"[") else "not JSON"
    if suffix not in _HTML_TYPES and start.startswith((b"<!doctype html", b"<html")):
        return "a web page, not the document"
    return None


def _check_content(path: Path, url: str, filename: str) -> None:
    """Raise FetchError if *path* is empty or its bytes do not match *filename*'s type."""
    with path.open("rb") as fh:
        head = fh.read(2048)
    if not head:
        raise FetchError(url, "server sent an empty file", None)
    problem = content_problem(head, filename)
    if problem:
        raise FetchError(url, f"file check failed: {problem}", None)


def is_current(dest: Path, url: str, force: bool, state: Optional["StateFile"]) -> bool:
    """True when *dest* already holds a good copy of *url* and need not be fetched."""
    if force:
        return False
    if state is not None:
        if state.needs_adopt(dest):
            state.adopt(dest, url)
        return state.is_fresh(dest, url)
    return dest.exists() and dest.stat().st_size > 0


def _content_length(resp: requests.Response) -> int:
    """The size the site announced, or 0. A compressed reply's size is not the file's."""
    headers = getattr(resp, "headers", {})
    length = headers.get("Content-Length", "")
    return int(length) if length.isdigit() and not headers.get("Content-Encoding") else 0


def _http_download(
    session: Optional[requests.Session],
    url: str,
    dest: Path,
    *,
    referer: Optional[str],
    headers: Optional[dict[str, str]],
    timeout: float,
) -> None:
    """Stream *url* into *dest* through a temporary file. Raises FetchError or OSError.

    The temporary file replaces *dest* only once the download is complete, so a
    failed download never damages a copy already on disk.
    """
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    try:
        with fetch(
            session, url, referer=referer, headers=headers, timeout=timeout, stream=True
        ) as resp:
            size, received = _content_length(resp), 0
            with part.open("wb") as fh:
                for chunk in resp.iter_content(chunk_size=65536):
                    if chunk:
                        fh.write(chunk)
                        received += len(chunk)
                        progress.transfer(dest.name, received, size)
            progress.transfer(dest.name, received, received, final=True)
        _check_content(part, url, dest.name)
        os.replace(part, dest)
    except requests.RequestException as exc:
        raise FetchError(url, f"connection dropped mid-download: {exc}", None) from exc
    finally:
        part.unlink(missing_ok=True)


def download_file(
    session: Optional[requests.Session],
    url: str,
    dest: Path,
    *,
    force: bool = False,
    referer: Optional[str] = None,
    state: Optional["StateFile"] = None,
    headers: Optional[dict[str, str]] = None,
    timeout: float = DOWNLOAD_TIMEOUT,
    browser_fallback: bool = True,
) -> tuple[bool, str]:
    """Download *url* to *dest*. Returns (success, message).

    Message is "skipped" or "downloaded" on success. Tries plain HTTP first (with
    retries, see fetch()); if the site refuses it (403, 429, 5xx, no reply) and the
    optional browser support is installed, opens the URL in a headless browser the
    way a person would. On failure the message names every attempt and its status.
    """
    if is_current(dest, url, force, state):
        return True, "skipped"

    time.sleep(RATE_LIMIT_DELAY)
    try:
        _http_download(session, url, dest, referer=referer, headers=headers, timeout=timeout)
    except (FetchError, OSError) as exc:
        http_msg = str(exc)
        blocked = isinstance(exc, FetchError) and exc.blocked
        if not (browser_fallback and blocked):
            return False, http_msg
        if not playwright_available():
            return False, f"{http_msg} (browser fallback not installed)"
        progress.activity(
            f"{_host(url)} refused the direct download. Trying through your browser",
            notable=True,
        )
        ok, msg = playwright_navigate_file(url, dest, force=True, referer=referer, state=state)
        if not ok and NO_BROWSER in msg:
            return False, f"{http_msg} ({NO_BROWSER} for the browser fallback)"
        if not ok:
            return False, f"http: {http_msg}; browser: {_first_line(msg)}"
        return True, "downloaded"

    if state is not None:
        state.record(dest, url)
    return True, "downloaded"


def _first_line(message: str) -> str:
    """Browser errors run to many lines of call log; the first line says what happened."""
    return message.strip().splitlines()[0] if message.strip() else message


_browser_allowed = True


def set_browser_fallback(enabled: bool) -> None:
    """Turn the browser fallback on or off for this process (a user setting)."""
    global _browser_allowed
    _browser_allowed = enabled


def playwright_available() -> bool:
    """True when the browser fallback is allowed and Playwright is installed."""
    return _browser_allowed and importlib.util.find_spec("playwright") is not None


@dataclass
class DownloadResult:
    framework: str
    downloaded: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    errors: list[tuple] = field(default_factory=list)  # (name, msg) or (name, msg, url)
    manual_required: list[tuple[str, str]] = field(default_factory=list)
    notices: list[str] = field(default_factory=list)
    watched: list[str] = field(default_factory=list)  # "name: why", not published now

    @property
    def total(self) -> int:
        return len(self.downloaded) + len(self.skipped) + len(self.errors)


# Data files meant for programs, not people, go in a subfolder of the framework's folder so
# the documents a person reads are not mixed with them. CSV stays with the documents: it
# opens in a spreadsheet.
MACHINE_READABLE_SUFFIXES = frozenset({".json", ".xml"})
MACHINE_READABLE_DIR = "machine-readable"


def destination(
    dest_dir: Path, filename: str, state: Optional["StateFile"] = None, *, move: bool = True
) -> Path:
    """Where *filename* is saved in a framework's folder *dest_dir*.

    Machine-readable files go in ``machine-readable/``. A copy an earlier version saved
    directly in *dest_dir* is moved there (with its state record) unless *move* is False.
    """
    if Path(filename).suffix.lower() not in MACHINE_READABLE_SUFFIXES:
        return dest_dir / filename
    new = dest_dir / MACHINE_READABLE_DIR / filename
    old = dest_dir / filename
    if move and old.is_file() and not new.exists():
        new.parent.mkdir(parents=True, exist_ok=True)
        os.replace(old, new)
        if state is not None:
            state.move(old, new)
    return new


def sanitize_filename(name: str) -> str:
    safe = re.sub(r"[^a-zA-Z0-9._-]+", "_", name)
    return safe.strip("_") or "file"


# Browsers tried for the fallback, in order: the Edge or Chrome already installed on the
# machine, then Playwright's own Chromium (only present after `playwright install chromium`).
BROWSER_CHANNELS: tuple[Optional[str], ...] = ("msedge", "chrome", None)
NO_BROWSER = "no browser found"


class BrowserUnavailable(RuntimeError):
    """No browser could be started for the fallback."""


def launch_browser(p: Any) -> Any:
    """Start a headless browser from a Playwright handle, trying each of BROWSER_CHANNELS."""
    progress.activity("Starting the browser in the background")
    for channel in BROWSER_CHANNELS:
        kwargs = {"channel": channel} if channel else {}
        try:
            return p.chromium.launch(headless=True, args=["--no-sandbox"], **kwargs)
        except Exception:  # noqa: BLE001 - try the next browser
            continue
    advice = f"{NO_BROWSER}: install Microsoft Edge or Google Chrome"
    if not getattr(sys, "frozen", False):  # a packaged copy has no playwright command
        advice += ", or run `playwright install chromium`"
    raise BrowserUnavailable(advice)


# One browser per run: starting Edge or Chrome takes 3-12 seconds, so code that may need
# the browser many times (a framework capture) wraps its work in browser_session(), and
# every browser fallback inside it on the same thread reuses one browser. Playwright's
# sync API is bound to the thread that started it, hence thread-local. Outside a session
# each fallback starts and closes its own browser, as before.
_local = threading.local()


@contextmanager
def browser_session() -> Iterator[None]:
    """Within this block, browser fallbacks on this thread share one browser, started on
    first use and closed at the end. Nested sessions join the outer one."""
    if getattr(_local, "active", False):
        yield
        return
    _local.active, _local.pw, _local.browser, _local.error = True, None, None, None
    _local.pages = {}
    try:
        yield
    finally:
        browser, pw = _local.browser, _local.pw
        _local.active, _local.pw, _local.browser, _local.error = False, None, None, None
        _local.pages = None
        for close in (getattr(browser, "close", None), getattr(pw, "stop", None)):
            if close is not None:
                try:
                    close()
                except Exception:  # noqa: BLE001 - already gone is fine
                    pass


def session_pages() -> Optional[dict[str, Any]]:
    """Web pages already read in this browser session, or None outside one. Several
    frameworks share a source page; reading it once per run is faster and keeps the
    publisher's site from refusing us for asking too often."""
    pages: Optional[dict[str, Any]] = getattr(_local, "pages", None)
    return pages


@contextmanager
def open_browser() -> Iterator[Any]:
    """Yield a running headless browser: the session's shared one, or a fresh one."""
    require_playwright()
    from playwright.sync_api import sync_playwright

    if not getattr(_local, "active", False):
        with sync_playwright() as p:
            browser = launch_browser(p)
            try:
                yield browser
            finally:
                browser.close()
        return
    if _local.error is not None:
        raise _local.error  # no browser on this machine: do not try again for every file
    if _local.browser is None or not _local.browser.is_connected():
        if _local.pw is None:
            _local.pw = sync_playwright().start()
        try:
            _local.browser = launch_browser(_local.pw)
        except BrowserUnavailable as exc:
            _local.error = exc
            raise
    yield _local.browser


def require_playwright() -> None:
    """Raise a clear error if Playwright is not installed."""
    try:
        import playwright  # noqa: F401
    except ImportError as exc:
        raise RuntimeError(
            "Playwright is required but not installed.\n"
            "Run: pip install playwright && playwright install chromium"
        ) from exc


_IN_PAGE_FETCH = """async (url) => {
    const resp = await fetch(url, {credentials: "include"});
    const bytes = new Uint8Array(await resp.arrayBuffer());
    let text = "";
    for (let i = 0; i < bytes.length; i += 32768) {
        text += String.fromCharCode.apply(null, bytes.subarray(i, i + 32768));
    }
    return [resp.status, btoa(text)];
}"""


def _fetch_in_page(page: Any, url: str) -> bytes:
    """Fetch *url* from inside an open page, through the browser's own network stack."""
    status, data = page.evaluate(_IN_PAGE_FETCH, url)
    if status != 200:
        return b""
    return base64.b64decode(data)


# After a navigation is cut short, how long to wait for the download it started.
DOWNLOAD_GRACE_MS = 5_000


def _browser_fetch(url: str, filename: str, referer: Optional[str]) -> bytes:
    """Open *url* in the headless browser the way a person would; return the file's bytes.

    Handles both ways sites send files: inline (the response body, or for a PDF the bytes
    behind the browser's built-in viewer) and as a download (Content-Disposition:
    attachment, which cuts the navigation short). Raises FetchError, with the status set
    when the site answered with an error.
    """
    with open_browser() as browser:
        ctx = browser.new_context(
            user_agent=USER_AGENT,
            accept_downloads=True,
            extra_http_headers={"Referer": referer} if referer else {},
        )
        progress.activity(f"Downloading {filename} through the browser from {_host(url)}")
        try:
            page = ctx.new_page()
            downloads: list[Any] = []
            page.on("download", lambda dl: downloads.append(dl))  # a plain callable
            try:
                response = page.goto(url, timeout=60_000, wait_until="load")
            except Exception as exc:  # noqa: BLE001 - a download start aborts the navigation
                if not downloads:
                    try:
                        downloads.append(page.wait_for_event("download", timeout=DOWNLOAD_GRACE_MS))
                    except Exception:  # noqa: BLE001 - no download came: report the navigation
                        raise FetchError(url, _first_line(str(exc))) from exc
                response = None
            if downloads:
                return Path(downloads[0].path()).read_bytes()
            if response is None:
                raise FetchError(url, "no response received")
            if response.status != 200:
                raise FetchError(url, f"HTTP {response.status}", status=response.status)
            content = response.body()
            if content_problem(content[:2048], filename):
                content = _fetch_in_page(page, url)
            return bytes(content)
        finally:
            ctx.close()


def playwright_navigate_file(
    url: str,
    dest: Path,
    *,
    force: bool = False,
    referer: Optional[str] = None,
    state: Optional["StateFile"] = None,
) -> tuple[bool, str]:
    """Download *url* to *dest* through the headless browser. Returns (success, message).

    For sites that refuse plain HTTP but serve a real browser, whether they send the file
    inline or as a download. The message is "skipped" or "downloaded" on success, "HTTP
    <status>" when the site answered with an error, and otherwise says what failed. The
    file is written atomically and checked before it replaces *dest*.
    """
    if is_current(dest, url, force, state):
        return True, "skipped"
    try:
        content = _browser_fetch(url, dest.name, referer)
    except (FetchError, BrowserUnavailable) as exc:
        return False, str(exc)
    except Exception as exc:  # noqa: BLE001
        return False, f"browser failed: {_first_line(str(exc))}"

    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    part.write_bytes(content)
    progress.transfer(dest.name, len(content), len(content), final=True)
    try:
        _check_content(part, url, dest.name)
    except FetchError as exc:
        part.unlink(missing_ok=True)
        return False, str(exc)
    os.replace(part, dest)
    if state is not None:
        state.record(dest, url)
    return True, "downloaded"


def playwright_download_file(
    url: str,
    dest: Path,
    *,
    force: bool = False,
    state: Optional["StateFile"] = None,
) -> tuple[bool, str]:
    """Same as playwright_navigate_file(), which handles downloads too. Kept for callers."""
    return playwright_navigate_file(url, dest, force=force, state=state)


def download_document(
    session: requests.Session,
    doc: "DocumentEntry",
    dest: Path,
    *,
    force: bool = False,
    referer: Optional[str] = None,
    state: Optional["StateFile"] = None,
) -> tuple[bool, str, str]:
    """Download a catalog document, trying its primary URL and then each mirror.

    Uses the fetch method the catalog names for the document. Returns
    ``(success, message, url)`` where *url* is the address that worked, or the
    primary URL if every address failed (the message then lists each failure).
    """
    failures: list[str] = []
    for url in doc.urls:
        if doc.fetch == "browser-download":
            ok, msg = playwright_download_file(url, dest, force=force, state=state)
        elif doc.fetch == "browser-navigate":
            ok, msg = playwright_navigate_file(url, dest, force=force, referer=referer, state=state)
        elif doc.fetch == "page-pdf":
            ok, msg = save_page_as_pdf(url, dest, force=force, state=state)
        else:
            ok, msg = download_file(session, url, dest, force=force, referer=referer, state=state)
        if ok:
            return True, msg, url
        failures.append(msg if len(doc.urls) == 1 else f"{url}: {msg}")
    return False, "; ".join(failures), doc.url


def save_page_as_pdf(
    url: str, dest: Path, *, force: bool = False, state: Optional["StateFile"] = None
) -> tuple[bool, str]:
    """Save the web page at *url* as a PDF at *dest*. Returns (success, message) like
    download_file(). Needs the browser support (the same browser as the fallback)."""
    from .pdf import CONVERTED_PAGE, page_to_pdf, retire_page_copy

    if is_current(dest, url, force, state):
        retire_page_copy(dest, state)
        return True, "skipped"
    if not playwright_available():
        return False, "saving a web page as PDF needs the browser support, which is not installed"
    time.sleep(RATE_LIMIT_DELAY)
    try:
        page_to_pdf(url, dest)
    except FetchError as exc:
        return False, str(exc)
    if state is not None:
        state.record(dest, url, converted=CONVERTED_PAGE)
    retire_page_copy(dest, state)
    return True, "downloaded"


def dry_run_status(dest: Path, url: str, force: bool, state: Optional["StateFile"]) -> str:
    """Return "skipped" if *dest* is already current, else "download"."""
    if force:
        return "download"
    if state is not None and state.is_fresh(dest, url):
        return "skipped"
    if dest.exists() and dest.stat().st_size > 0:
        return "skipped"
    return "download"


def run_catalog_documents(
    key: str,
    output_dir: Path,
    subdir: str,
    *,
    dry_run: bool = False,
    force: bool = False,
    state: Optional["StateFile"] = None,
) -> DownloadResult:
    """Retrieve every document the catalog lists for framework *key*.

    For frameworks whose catalog list is complete (discovery ``none``).
    """
    from regretriever.catalog import CatalogError, load_catalog

    result = DownloadResult(framework=key)
    try:
        source = load_catalog().framework(key)
    except CatalogError as exc:
        result.errors.append(("", str(exc)))
        return result

    dest_dir = output_dir / subdir
    session = requests.Session()
    documents = [d for d in source.documents if progress.wanted(d.filename)]
    progress.set_total(len(documents))
    for doc in documents:
        progress.check_cancel()
        dest = destination(dest_dir, doc.filename, state, move=not dry_run)
        if dry_run:
            if dry_run_status(dest, doc.url, force, state) == "skipped":
                result.skipped.append(doc.filename)
            else:
                result.downloaded.append(doc.filename)
            continue
        ok, msg, url = download_document(
            session, doc, dest, force=force, referer=source.source_page, state=state
        )
        if ok and msg == "skipped":
            result.skipped.append(doc.filename)
        elif ok:
            result.downloaded.append(doc.filename)
        else:
            result.errors.append((doc.filename, msg, url))
        progress.file_done(doc.filename, _outcome(ok, msg))
    return result


def _outcome(ok: bool, msg: str) -> str:
    """The progress outcome for a download_document() result."""
    return ("skipped" if msg == "skipped" else "downloaded") if ok else "failed"
