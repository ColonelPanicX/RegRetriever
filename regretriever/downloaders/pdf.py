"""Save web pages as PDF documents.

Some publishers put documents on web pages instead of in files: CISA's directives, the
eCFR's regulation text. A saved web page opens without its styling, so RegRetriever prints
the page to PDF in the same headless browser it uses as a download fallback (Edge on
Windows, Chrome or Chromium elsewhere). The publisher's own print layout is used, and each
page carries a footer naming the source address and the date it was saved, so anyone can go
back to the original.

The source list (``RegRetriever Sources.csv``) marks these files as converted.
"""

from __future__ import annotations

import html
import os
import re
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Optional

from regretriever import progress

from .base import USER_AGENT, FetchError, fetch, open_browser

if TYPE_CHECKING:
    from regretriever.state import StateFile

CONVERTED_PAGE = "web page saved as PDF"
PAGE_TIMEOUT_MS = 60_000
PAGE_SETTLE_MS = 1_500
_MARGIN = {"top": "0.6in", "bottom": "0.7in", "left": "0.6in", "right": "0.6in"}

# Keep the page's main content and drop the site around it (banner, menus, search,
# breadcrumbs, share buttons, footer), and stop print styles from writing each link's
# address after its text. A page with no main element is printed as it is.
_KEEP_MAIN_CONTENT = """() => {
  const main = document.querySelector('main, [role="main"], #main-content');
  if (!main) return false;
  if (!main.querySelector('h1')) {  // the title sits in the banner we are about to drop
    const title = document.createElement('h1');
    const banner = document.querySelector('h1');
    title.textContent = (banner && banner.textContent.trim()) || document.title.split(' | ')[0];
    main.prepend(title);
  }
  document.body.replaceChildren(main);
  const style = document.createElement('style');
  style.textContent = `
    main nav, main aside, main form, main [role="navigation"], main .usa-sidenav,
    main .usa-breadcrumb, main .c-breadcrumb, main [class*="share"],
    main [class*="side-nav"], main [class*="related"] { display: none !important; }
    a[href]::after { content: none !important; }
    body, main { margin: 0 !important; padding: 0 !important; }
    main { max-width: none !important; }
  `;
  document.head.appendChild(style);
  return true;
}"""


def footer_html(source_url: str, saved: Optional[date] = None) -> str:
    """The footer printed on every page: source address, date saved, page number."""
    day = (saved or date.today()).isoformat()
    return (
        '<div style="font-size:7px; color:#555; width:100%; padding:0 0.6in; '
        'font-family:Arial, sans-serif; display:flex; justify-content:space-between;">'
        f"<span>Source: {html.escape(source_url)} &middot; saved {day} by RegRetriever</span>"
        '<span><span class="pageNumber"></span> / <span class="totalPages"></span></span>'
        "</div>"
    )


def _print(page: object, dest: Path, source_url: str) -> None:
    """Print the open *page* to *dest* through a temporary file, then check it."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    try:
        page.emulate_media(media="print")  # type: ignore[attr-defined]
        page.pdf(  # type: ignore[attr-defined]
            path=str(part),
            format="Letter",
            print_background=True,
            margin=_MARGIN,
            display_header_footer=True,
            header_template="<span></span>",
            footer_template=footer_html(source_url),
        )
        with part.open("rb") as fh:
            if not fh.read(1024).startswith(b"%PDF"):
                raise FetchError(source_url, "the browser did not produce a PDF", None)
        os.replace(part, dest)
    finally:
        part.unlink(missing_ok=True)


PLAIN_NAME = "RegRetriever"  # who we say we are when a site refuses the headless browser


def page_to_pdf(url: str, dest: Path) -> None:
    """Open the web page at *url* and save it as a PDF at *dest*. Raises FetchError.

    Some sites (w3.org) refuse a headless browser but answer a plain request made under
    the program's own name, so a refused page is asked for once that way.
    """
    try:
        _browser_page_to_pdf(url, dest)
    except FetchError as refused:
        if refused.status not in (401, 403):
            raise
        progress.activity("The site refused the browser. Asking for the page directly", True)
        try:
            resp = fetch(None, url, headers={"User-Agent": PLAIN_NAME})
        except FetchError:
            raise refused from None
        base = f'<base href="{html.escape(url)}">'
        html_to_pdf(re.sub(r"(<head[^>]*>)", rf"\g<1>{base}", resp.text, count=1), dest, url)


def _browser_page_to_pdf(url: str, dest: Path) -> None:
    try:
        with open_browser() as browser:
            progress.activity(f"Saving the page as PDF: {dest.name}")
            page = browser.new_page(user_agent=USER_AGENT)
            try:
                response = page.goto(url, timeout=PAGE_TIMEOUT_MS, wait_until="load")
                status = response.status if response is not None else None
                if status is not None and status >= 400:
                    raise FetchError(url, f"HTTP {status}", status)
                page.wait_for_timeout(PAGE_SETTLE_MS)
                final_url = page.url or url
                try:
                    page.evaluate(_KEEP_MAIN_CONTENT)
                except Exception:  # noqa: BLE001 - print the page as it is
                    pass
                _print(page, dest, final_url)
            finally:
                page.close()
    except FetchError:
        raise
    except Exception as exc:  # noqa: BLE001 - browser errors come in many types
        raise FetchError(url, f"could not save the page as PDF: {_first_line(exc)}") from exc


def html_to_pdf(markup: str, dest: Path, source_url: str) -> None:
    """Save the HTML document *markup* as a PDF at *dest*. Raises FetchError."""
    try:
        with open_browser() as browser:
            progress.activity(f"Saving as PDF: {dest.name}")
            page = browser.new_page()
            try:
                page.set_content(markup, wait_until="load", timeout=PAGE_TIMEOUT_MS)
                _print(page, dest, source_url)
            finally:
                page.close()
    except FetchError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise FetchError(source_url, f"could not save as PDF: {_first_line(exc)}") from exc


def retire_page_copy(dest: Path, state: Optional["StateFile"]) -> None:
    """Remove the .html copy an older version saved next to *dest*.

    Only a copy RegRetriever itself recorded is removed; anything else is left alone.
    """
    old = dest.with_suffix(".html")
    if state is None or old == dest or not old.exists() or state.entry(old) is None:
        return
    old.unlink()
    state.forget(old)


def _first_line(exc: BaseException) -> str:
    text = str(exc).strip()
    return text.splitlines()[0] if text else type(exc).__name__
