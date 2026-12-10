"""Shared types and utilities for all downloaders."""

from __future__ import annotations

import base64
import importlib.util
import os
import random
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Optional
from urllib.parse import urljoin, urlsplit

import requests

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

    for attempt in range(REQUEST_RETRIES):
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
                time.sleep(_retry_wait(attempt))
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
            time.sleep(_retry_wait(attempt, resp))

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
            with part.open("wb") as fh:
                for chunk in resp.iter_content(chunk_size=65536):
                    if chunk:
                        fh.write(chunk)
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
        tried = [f"http: {http_msg}"]
        ok, msg = playwright_navigate_file(url, dest, force=True, referer=referer)
        if not ok and NO_BROWSER in msg:
            return False, f"{http_msg} ({NO_BROWSER} for the browser fallback)"
        if not ok and msg.startswith("HTTP "):
            # The browser got a real answer (404, 403...): waiting for a download is pointless.
            tried.append(f"browser: {msg}")
            return False, "; ".join(tried)
        if not ok:
            tried.append(f"browser: {_first_line(msg)}")
            ok, msg = playwright_download_file(url, dest, force=True)
            if not ok:
                tried.append(f"browser download: {_first_line(msg)}")
                return False, "; ".join(tried)

    if state is not None:
        state.record(dest, url)
    return True, "downloaded"


def _first_line(message: str) -> str:
    """Browser errors run to many lines of call log; the first line says what happened."""
    return message.strip().splitlines()[0] if message.strip() else message


def playwright_available() -> bool:
    """True when the optional browser support (Playwright) is installed."""
    return importlib.util.find_spec("playwright") is not None


@dataclass
class DownloadResult:
    framework: str
    downloaded: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    errors: list[tuple] = field(default_factory=list)  # (name, msg) or (name, msg, url)
    manual_required: list[tuple[str, str]] = field(default_factory=list)
    notices: list[str] = field(default_factory=list)

    @property
    def total(self) -> int:
        return len(self.downloaded) + len(self.skipped) + len(self.errors)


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
    for channel in BROWSER_CHANNELS:
        kwargs = {"channel": channel} if channel else {}
        try:
            return p.chromium.launch(headless=True, args=["--no-sandbox"], **kwargs)
        except Exception:  # noqa: BLE001 - try the next browser
            continue
    raise BrowserUnavailable(
        f"{NO_BROWSER}: install Microsoft Edge or Google Chrome, "
        f"or run `playwright install chromium`"
    )


def require_playwright() -> None:
    """Raise a clear error if Playwright is not installed."""
    try:
        import playwright  # noqa: F401
    except ImportError as exc:
        raise RuntimeError(
            "Playwright is required but not installed.\n"
            "Run: pip install playwright && playwright install chromium"
        ) from exc


def playwright_download_file(
    url: str,
    dest: Path,
    *,
    force: bool = False,
    state: Optional["StateFile"] = None,
) -> tuple[bool, str]:
    """Download a URL that the server serves as a browser attachment (not inline).

    Some government sites (CISA, FBI) respond to plain HTTP requests with 403 but
    serve the file correctly when a real browser navigates to it — the response
    includes Content-Disposition: attachment, which triggers a browser download
    rather than inline rendering. Playwright's accept_downloads mode catches that
    event and saves the file.

    Returns (success, message) with the same semantics as download_file().
    """
    if is_current(dest, url, force, state):
        return True, "skipped"

    require_playwright()
    from playwright.sync_api import sync_playwright

    try:
        with sync_playwright() as p:
            browser = launch_browser(p)
            ctx = browser.new_context(user_agent=USER_AGENT, accept_downloads=True)
            page = ctx.new_page()
            with page.expect_download(timeout=60_000) as dl_info:
                try:
                    page.goto(url, timeout=10_000)
                except Exception:
                    pass  # Navigation "fails" because the server triggers a download — expected
            dl = dl_info.value
            dest.parent.mkdir(parents=True, exist_ok=True)
            part = dest.with_name(dest.name + ".part")
            dl.save_as(str(part))
            browser.close()

        try:
            _check_content(part, url, dest.name)
        except FetchError as exc:
            part.unlink(missing_ok=True)
            return False, str(exc)
        os.replace(part, dest)

        if state is not None:
            state.record(dest, url)
        return True, "downloaded"

    except Exception as exc:  # noqa: BLE001
        return False, f"playwright download failed: {exc}"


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


def playwright_navigate_file(
    url: str,
    dest: Path,
    *,
    force: bool = False,
    referer: Optional[str] = None,
    state: Optional["StateFile"] = None,
) -> tuple[bool, str]:
    """Download a URL by navigating to it and capturing the response body directly.

    Use this for sites that serve files inline (not as Content-Disposition: attachment)
    but block plain HTTP requests. Unlike playwright_download_file(), this does NOT
    wait for a download event — it captures the raw response bytes from the navigation
    itself. Suitable for direct CDN file URLs (e.g. media.defense.gov).

    If referer is provided it is passed as an HTTP header on the request. Some CDNs
    (e.g. media.defense.gov) require a matching Referer from the parent site.

    Returns (success, message) with the same semantics as download_file().
    """
    if is_current(dest, url, force, state):
        return True, "skipped"

    require_playwright()
    from playwright.sync_api import sync_playwright

    try:
        with sync_playwright() as p:
            browser = launch_browser(p)
            extra_headers = {"Referer": referer} if referer else {}
            ctx = browser.new_context(user_agent=USER_AGENT, extra_http_headers=extra_headers)
            page = ctx.new_page()
            response = page.goto(url, timeout=60_000, wait_until="load")
            if response is None:
                browser.close()
                return False, "no response received"
            if response.status != 200:
                browser.close()
                return False, f"HTTP {response.status}"
            content = response.body()
            if content_problem(content[:2048], dest.name):
                # Chrome and Edge show PDFs in a built-in viewer, so the page body is the
                # viewer, not the file. Ask the browser itself for the bytes instead.
                content = _fetch_in_page(page, url)
            browser.close()

        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.with_name(dest.name + ".part")
        part.write_bytes(content)
        try:
            _check_content(part, url, dest.name)
        except FetchError as exc:
            part.unlink(missing_ok=True)
            return False, str(exc)
        os.replace(part, dest)

        if state is not None:
            state.record(dest, url)
        return True, "downloaded"

    except Exception as exc:  # noqa: BLE001
        return False, f"playwright navigation failed: {exc}"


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
        else:
            ok, msg = download_file(session, url, dest, force=force, referer=referer, state=state)
        if ok:
            return True, msg, url
        failures.append(msg if len(doc.urls) == 1 else f"{url}: {msg}")
    return False, "; ".join(failures), doc.url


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
    for doc in source.documents:
        dest = dest_dir / doc.filename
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
    return result
