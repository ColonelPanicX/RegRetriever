"""Tests for the shared fetch helper (TASK-119): retries, backoff, fallback, safe writes."""

from __future__ import annotations

import pytest
import requests

import regretriever.downloaders.base as base_mod


class FakeResp:
    def __init__(self, status: int, body: bytes = b"%PDF-1.7 demo", headers=None) -> None:
        self.status_code = status
        self.headers = headers or {}
        self._body = body
        self.closed = False

    @property
    def text(self) -> str:
        return self._body.decode()

    def iter_content(self, chunk_size: int = 8192):
        yield self._body

    def close(self) -> None:
        self.closed = True

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> None:
        self.close()


class FakeSession:
    """Replays a scripted list of responses (or exceptions) and records each request."""

    def __init__(self, *script) -> None:
        self.script = list(script)
        self.calls: list[dict] = []

    def request(self, method, url, **kw):
        self.calls.append({"method": method, "url": url, **kw})
        step = self.script.pop(0)
        if isinstance(step, Exception):
            raise step
        return step


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    waits: list[float] = []
    monkeypatch.setattr(base_mod.time, "sleep", waits.append)
    monkeypatch.setattr(base_mod.random, "uniform", lambda a, b: 0.0)
    return waits


@pytest.fixture(autouse=True)
def no_real_browser(monkeypatch):
    """Tests never start a real browser; the ones that need one patch it in."""
    monkeypatch.setattr(base_mod, "playwright_available", lambda: False)


URL = "https://example.gov/docs/guide.pdf"


# --- fetch() ---------------------------------------------------------------


@pytest.mark.unit
def test_fetch_retries_server_errors_with_backoff(no_sleep):
    session = FakeSession(FakeResp(503), FakeResp(502), FakeResp(200))
    resp = base_mod.fetch(session, URL)
    assert resp.status_code == 200
    assert len(session.calls) == 3
    assert no_sleep == [2.0, 4.0]  # exponential


@pytest.mark.unit
def test_fetch_honors_retry_after(no_sleep):
    session = FakeSession(FakeResp(429, headers={"Retry-After": "7"}), FakeResp(200))
    base_mod.fetch(session, URL)
    assert no_sleep == [7.0]


@pytest.mark.unit
def test_fetch_caps_retry_after(no_sleep):
    session = FakeSession(FakeResp(429, headers={"Retry-After": "86400"}), FakeResp(200))
    base_mod.fetch(session, URL)
    assert no_sleep == [base_mod.MAX_RETRY_WAIT]


@pytest.mark.unit
def test_fetch_404_fails_at_once_with_status():
    session = FakeSession(FakeResp(404))
    with pytest.raises(base_mod.FetchError) as info:
        base_mod.fetch(session, URL)
    assert info.value.status == 404
    assert str(info.value) == "HTTP 404"
    assert not info.value.blocked
    assert len(session.calls) == 1


@pytest.mark.unit
def test_fetch_retries_403_once_as_a_browser():
    session = FakeSession(FakeResp(403), FakeResp(200))
    base_mod.fetch(session, URL, headers={"User-Agent": "custom"})
    first, second = session.calls
    assert first["headers"] == {"User-Agent": "custom"}
    assert second["headers"]["Referer"] == "https://example.gov/"
    assert "Accept-Language" in second["headers"]


@pytest.mark.unit
def test_fetch_repeated_403_is_blocked():
    session = FakeSession(FakeResp(403), FakeResp(403))
    with pytest.raises(base_mod.FetchError) as info:
        base_mod.fetch(session, URL)
    assert info.value.status == 403
    assert info.value.blocked
    assert len(session.calls) == 2


@pytest.mark.unit
def test_fetch_connection_errors_exhaust_retries():
    session = FakeSession(*[requests.ConnectionError("refused")] * base_mod.REQUEST_RETRIES)
    with pytest.raises(base_mod.FetchError) as info:
        base_mod.fetch(session, URL)
    assert info.value.status is None
    assert info.value.blocked
    assert f"after {base_mod.REQUEST_RETRIES} attempts" in str(info.value)


@pytest.mark.unit
def test_fetch_keeps_given_referer():
    session = FakeSession(FakeResp(200))
    base_mod.fetch(session, URL, referer="https://example.gov/library")
    assert session.calls[0]["headers"]["Referer"] == "https://example.gov/library"


# --- download_file() -------------------------------------------------------


@pytest.mark.unit
def test_download_file_writes_file(tmp_path):
    dest = tmp_path / "guide.pdf"
    ok, msg = base_mod.download_file(FakeSession(FakeResp(200)), URL, dest)
    assert (ok, msg) == (True, "downloaded")
    assert dest.read_bytes() == b"%PDF-1.7 demo"
    assert not (tmp_path / "guide.pdf.part").exists()


@pytest.mark.unit
def test_failed_download_keeps_existing_copy(tmp_path):
    dest = tmp_path / "guide.pdf"
    dest.write_bytes(b"good copy")
    ok, msg = base_mod.download_file(FakeSession(FakeResp(404)), URL, dest, force=True)
    assert not ok and msg == "HTTP 404"
    assert dest.read_bytes() == b"good copy"
    assert not (tmp_path / "guide.pdf.part").exists()


@pytest.mark.unit
def test_empty_download_keeps_existing_copy(tmp_path):
    dest = tmp_path / "guide.pdf"
    dest.write_bytes(b"good copy")
    ok, msg = base_mod.download_file(FakeSession(FakeResp(200, b"")), URL, dest, force=True)
    assert not ok and "empty" in msg
    assert dest.read_bytes() == b"good copy"


@pytest.mark.unit
def test_fetch_page_follows_script_redirect():
    stub = (
        '<script>location.href="/legacy";</script>'
        '<meta http-equiv="refresh" content="0;url=/legacy">'
    )
    session = FakeSession(FakeResp(200, stub.encode()), FakeResp(200, b"<a href='a.pdf'>x</a>"))
    session.script[1].url = "https://example.gov/legacy"
    html, final = base_mod.fetch_page(session, "https://example.gov/rev5/documents/")
    assert "a.pdf" in html
    assert final == "https://example.gov/legacy"
    assert session.calls[1]["url"] == "https://example.gov/legacy"


@pytest.mark.unit
def test_fetch_page_ignores_redirect_text_in_real_pages():
    body = b"<html>" + b"x" * 5000 + b'location.href="/elsewhere"</html>'
    session = FakeSession(FakeResp(200, body))
    html, final = base_mod.fetch_page(session, URL)
    assert len(session.calls) == 1 and final == URL


@pytest.mark.unit
def test_no_browser_on_machine_is_reported_once(monkeypatch, tmp_path):
    monkeypatch.setattr(base_mod, "playwright_available", lambda: True)
    monkeypatch.setattr(
        base_mod,
        "playwright_navigate_file",
        lambda *a, **k: (False, f"playwright navigation failed: {base_mod.NO_BROWSER}: ..."),
    )
    monkeypatch.setattr(
        base_mod, "playwright_download_file", lambda *a, **k: pytest.fail("second launch")
    )
    ok, msg = base_mod.download_file(
        FakeSession(FakeResp(403), FakeResp(403)), URL, tmp_path / "g.pdf"
    )
    assert not ok
    assert msg == f"HTTP 403 ({base_mod.NO_BROWSER} for the browser fallback)"


@pytest.mark.unit
def test_launch_browser_tries_installed_browsers_first():
    tried: list = []

    class Chromium:
        def launch(self, **kw):
            tried.append(kw.get("channel"))
            if kw.get("channel") != "chrome":
                raise RuntimeError("not installed")
            return "browser"

    class P:
        chromium = Chromium()

    assert base_mod.launch_browser(P()) == "browser"
    assert tried == ["msedge", "chrome"]


@pytest.mark.unit
def test_launch_browser_explains_when_none_found():
    class Chromium:
        def launch(self, **kw):
            raise RuntimeError("not installed")

    class P:
        chromium = Chromium()

    with pytest.raises(base_mod.BrowserUnavailable, match="Edge or Google Chrome"):
        base_mod.launch_browser(P())


@pytest.mark.unit
def test_blocked_download_falls_back_to_browser(monkeypatch, tmp_path):
    monkeypatch.setattr(base_mod, "playwright_available", lambda: True)
    calls: list[str] = []

    def fake_navigate(url, dest, **kw):
        calls.append(url)
        dest.write_bytes(b"%PDF from browser")
        return True, "downloaded"

    monkeypatch.setattr(base_mod, "playwright_navigate_file", fake_navigate)
    dest = tmp_path / "guide.pdf"
    ok, msg = base_mod.download_file(FakeSession(FakeResp(403), FakeResp(403)), URL, dest)
    assert (ok, msg) == (True, "downloaded")
    assert calls == [URL]


@pytest.mark.unit
def test_browser_fallback_reports_every_attempt(monkeypatch, tmp_path):
    monkeypatch.setattr(base_mod, "playwright_available", lambda: True)
    monkeypatch.setattr(
        base_mod, "playwright_navigate_file", lambda *a, **k: (False, "navigation failed")
    )
    monkeypatch.setattr(
        base_mod, "playwright_download_file", lambda *a, **k: pytest.fail("second browser try")
    )
    ok, msg = base_mod.download_file(
        FakeSession(FakeResp(403), FakeResp(403)), URL, tmp_path / "g.pdf"
    )
    assert not ok
    assert msg == "http: HTTP 403; browser: navigation failed"


@pytest.mark.unit
def test_no_browser_fallback_for_missing_page(monkeypatch, tmp_path):
    monkeypatch.setattr(base_mod, "playwright_available", lambda: True)
    monkeypatch.setattr(
        base_mod, "playwright_navigate_file", lambda *a, **k: pytest.fail("browser used on 404")
    )
    ok, msg = base_mod.download_file(FakeSession(FakeResp(404)), URL, tmp_path / "g.pdf")
    assert (ok, msg) == (False, "HTTP 404")


@pytest.mark.unit
def test_blocked_without_browser_says_so(monkeypatch, tmp_path):
    monkeypatch.setattr(base_mod, "playwright_available", lambda: False)
    ok, msg = base_mod.download_file(
        FakeSession(FakeResp(403), FakeResp(403)), URL, tmp_path / "g.pdf"
    )
    assert not ok
    assert msg == "HTTP 403 (browser fallback not installed)"


# --- content check ----------------------------------------------------------


@pytest.mark.unit
@pytest.mark.parametrize(
    "head,name,ok",
    [
        (b"%PDF-1.7\n...", "a.pdf", True),
        (b"\xef\xbb\xbf  %PDF-1.4", "a.PDF", True),
        (b"<!doctype html><html>viewer</html>", "a.pdf", False),
        (b"PK\x03\x04...", "a.docx", True),
        (b"<html>Access Denied</html>", "a.xlsx", False),
        (b'  {"vulnerabilities": []}', "kev.json", True),
        (b"<html>", "kev.json", False),
        (b"cveID,vendor\n", "kev.csv", True),
        (b"<!DOCTYPE html>\n<html>", "kev.csv", False),
        (b"<!DOCTYPE html>", "page.html", True),
    ],
)
def test_content_problem(head, name, ok):
    assert (base_mod.content_problem(head, name) is None) is ok


@pytest.mark.unit
def test_web_page_instead_of_pdf_is_rejected_and_keeps_old_copy(tmp_path):
    dest = tmp_path / "guide.pdf"
    dest.write_bytes(b"%PDF good copy")
    session = FakeSession(FakeResp(200, b"<!doctype html><title>Access Denied</title>"))
    ok, msg = base_mod.download_file(session, URL, dest, force=True)
    assert not ok and msg.startswith("file check failed: not a PDF")
    assert dest.read_bytes() == b"%PDF good copy"


@pytest.mark.unit
def test_browser_404_skips_download_wait(monkeypatch, tmp_path):
    monkeypatch.setattr(base_mod, "playwright_available", lambda: True)
    monkeypatch.setattr(base_mod, "playwright_navigate_file", lambda *a, **k: (False, "HTTP 404"))
    monkeypatch.setattr(
        base_mod, "playwright_download_file", lambda *a, **k: pytest.fail("waited for download")
    )
    ok, msg = base_mod.download_file(
        FakeSession(FakeResp(403), FakeResp(403)), URL, tmp_path / "g.pdf"
    )
    assert (ok, msg) == (False, "http: HTTP 403; browser: HTTP 404")


# --- shared browser and browser fetch -----------------------------------------------


class FakeDownload:
    def __init__(self, path):
        self._path = path

    def path(self):
        return str(self._path)


class FakeBrowserResponse:
    def __init__(self, status, body=b""):
        self.status = status
        self._body = body

    def body(self):
        return self._body


class FakePage:
    def __init__(self, script):
        self.script = script  # {"goto": response | Exception, "download": FakeDownload|None}
        self.handlers = []

    def on(self, event, handler):
        self.handlers.append(handler)

    def goto(self, url, **kw):
        if self.script.get("download_during_goto"):
            for h in self.handlers:
                h(self.script["download_during_goto"])
        result = self.script["goto"]
        if isinstance(result, Exception):
            raise result
        return result

    def wait_for_event(self, event, timeout):
        if self.script.get("download_after"):
            return self.script["download_after"]
        raise TimeoutError("Timeout waiting for download")


class FakeBrowser:
    def __init__(self, script=None):
        self.script = script or {}
        self.closed = False
        self.contexts_closed = 0

    def new_context(self, **kw):
        browser = self

        class Ctx:
            def new_page(self):
                return FakePage(browser.script)

            def close(self):
                browser.contexts_closed += 1

        return Ctx()

    def is_connected(self):
        return not self.closed

    def close(self):
        self.closed = True


@pytest.fixture
def fake_playwright(monkeypatch):
    """Replace Playwright start-up; returns a record of launches and stops."""
    import playwright.sync_api as sync_api

    record = {"launches": 0, "stops": 0, "browsers": [], "script": {}, "fail": False}

    class PW:
        def start(self):
            return self

        def stop(self):
            record["stops"] += 1

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self.stop()

    def fake_launch(p):
        if record["fail"]:
            raise base_mod.BrowserUnavailable(f"{base_mod.NO_BROWSER}: install Edge")
        record["launches"] += 1
        browser = FakeBrowser(record["script"])
        record["browsers"].append(browser)
        return browser

    monkeypatch.setattr(sync_api, "sync_playwright", lambda: PW())
    monkeypatch.setattr(base_mod, "launch_browser", fake_launch)
    return record


@pytest.mark.unit
def test_browser_session_shares_one_browser(fake_playwright):
    with base_mod.browser_session():
        with base_mod.open_browser() as first:
            pass
        with base_mod.open_browser() as second:
            pass
        assert first is second and not first.closed
    assert fake_playwright["launches"] == 1
    assert first.closed and fake_playwright["stops"] == 1


@pytest.mark.unit
def test_without_session_each_use_gets_its_own_browser(fake_playwright):
    for _ in range(2):
        with base_mod.open_browser() as browser:
            pass
        assert browser.closed
    assert fake_playwright["launches"] == 2


@pytest.mark.unit
def test_session_remembers_no_browser(fake_playwright, monkeypatch):
    fake_playwright["fail"] = True
    with base_mod.browser_session():
        with pytest.raises(base_mod.BrowserUnavailable):
            with base_mod.open_browser():
                pass
        fake_playwright["fail"] = False  # a second try would now "succeed": it must not happen
        with pytest.raises(base_mod.BrowserUnavailable):
            with base_mod.open_browser():
                pass
    assert fake_playwright["launches"] == 0


@pytest.mark.unit
def test_browser_fetch_inline_pdf(fake_playwright):
    fake_playwright["script"].update(goto=FakeBrowserResponse(200, b"%PDF-1.7 inline"))
    assert base_mod._browser_fetch(URL, "g.pdf", None) == b"%PDF-1.7 inline"
    assert fake_playwright["browsers"][0].contexts_closed == 1


@pytest.mark.unit
def test_browser_fetch_error_status(fake_playwright):
    fake_playwright["script"].update(goto=FakeBrowserResponse(404))
    with pytest.raises(base_mod.FetchError) as info:
        base_mod._browser_fetch(URL, "g.pdf", None)
    assert info.value.status == 404 and str(info.value) == "HTTP 404"


@pytest.mark.unit
@pytest.mark.parametrize("when", ["download_during_goto", "download_after"])
def test_browser_fetch_attachment_download(fake_playwright, tmp_path, when):
    saved = tmp_path / "tmpdl"
    saved.write_bytes(b"%PDF-1.4 attachment")
    fake_playwright["script"].update(
        {"goto": RuntimeError("net::ERR_ABORTED Download is starting"), when: FakeDownload(saved)}
    )
    assert base_mod._browser_fetch(URL, "g.pdf", None) == b"%PDF-1.4 attachment"


@pytest.mark.unit
def test_browser_fetch_failed_navigation_without_download(fake_playwright):
    fake_playwright["script"].update(goto=RuntimeError("net::ERR_TIMED_OUT\ncall log ..."))
    with pytest.raises(base_mod.FetchError, match="^net::ERR_TIMED_OUT$"):
        base_mod._browser_fetch(URL, "g.pdf", None)


@pytest.mark.unit
def test_navigate_file_saves_checked_file(fake_playwright, tmp_path):
    fake_playwright["script"].update(goto=FakeBrowserResponse(200, b"%PDF-1.7 ok"))
    dest = tmp_path / "g.pdf"
    assert base_mod.playwright_navigate_file(URL, dest) == (True, "downloaded")
    assert dest.read_bytes() == b"%PDF-1.7 ok"
    fake_playwright["script"].update(goto=FakeBrowserResponse(200, b"<html>blocked</html>"))
    ok, msg = base_mod.playwright_navigate_file(URL, dest, force=True)
    assert not ok and dest.read_bytes() == b"%PDF-1.7 ok"
