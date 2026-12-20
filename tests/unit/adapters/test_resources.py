"""Resources, cookies and console messages PlaywrightBrowser collects, in a real Chromium."""

import gzip
import threading
from collections.abc import AsyncIterator, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from sitescope.adapters.browser.playwright import PlaywrightBrowser
from sitescope.core.models import Cookie, PageSnapshot

SITES_DIR = Path(__file__).parent.parent.parent / "fixtures" / "sites"

HOME = b"""<!doctype html>
<html lang="en"><head><title>Probe</title><script src="/app.js"></script></head>
<body><h1>Probe</h1><script>
  console.log("not a problem");
  console.warn("old widget");
  console.error("broken widget");
  throw new Error("nobody caught this");
</script></body></html>"""
NOISY = b"""<!doctype html>
<html lang="en"><head><title>Noisy</title></head>
<body><h1>Noisy</h1><script>
  for (let i = 0; i < 60; i++) console.error("problem " + i);
</script></body></html>"""
APP_JS = b"// the same line over and over compresses well\n" * 200


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        pass

    def do_GET(self) -> None:
        headers = [("Content-Type", "text/html; charset=utf-8")]
        status, body = 200, b""
        if self.path == "/":
            body = HOME
            headers += [
                ("Set-Cookie", "session=1; HttpOnly; SameSite=Strict"),
                ("Set-Cookie", "plain=1"),
            ]
        elif self.path == "/noisy":
            body = NOISY
        elif self.path == "/app.js":
            body = gzip.compress(APP_JS)
            headers = [
                ("Content-Type", "text/javascript"),
                ("Content-Encoding", "gzip"),
                ("Cache-Control", "no-store"),
            ]
        else:
            status = 404
        self.send_response(status)
        for name, value in headers:
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture
def site() -> Iterator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


@pytest.fixture
async def browser() -> AsyncIterator[PlaywrightBrowser]:
    started = PlaywrightBrowser(timeout_seconds=10, allow_private_hosts=True)
    yield started
    await started.close()


async def snap(browser: PlaywrightBrowser, url: str) -> PageSnapshot:
    session = await browser.open_context()
    try:
        return await browser.snapshot(session, url)
    finally:
        await browser.close_context(session)


@pytest.mark.browser
async def test_resources_carry_type_transfer_size_and_cache_headers(
    browser: PlaywrightBrowser, fixture_sites: dict[str, str]
) -> None:
    base = fixture_sites["good"]

    page = await snap(browser, base + "/")

    assert page.resources is not None
    found = {resource.url: resource for resource in page.resources}
    assert {url: resource.type for url, resource in found.items()} == {
        base + "/": "document",
        base + "/style.css": "stylesheet",
        base + "/logo.svg": "image",
    }
    for name in ("style.css", "logo.svg"):
        resource = found[f"{base}/{name}"]
        # Nothing is compressed here, so the transfer is the file plus its headers.
        body = len((SITES_DIR / "good" / name).read_bytes())
        assert resource.size_bytes is not None
        assert body < resource.size_bytes < body + 2000
        assert resource.headers["cache-control"] == "public, max-age=3600"
    assert found[base + "/style.css"].headers["content-type"].startswith("text/css")


@pytest.mark.browser
async def test_compressed_resource_reports_its_encoding_and_the_size_on_the_wire(
    browser: PlaywrightBrowser, site: str
) -> None:
    page = await snap(browser, site + "/")

    assert page.resources is not None
    script = next(r for r in page.resources if r.url == site + "/app.js")
    assert script.type == "script"
    assert script.headers == {
        "content-type": "text/javascript",
        "content-encoding": "gzip",
        "cache-control": "no-store",
    }
    assert script.size_bytes is not None
    assert len(gzip.compress(APP_JS)) < script.size_bytes < len(APP_JS)


@pytest.mark.browser
async def test_cookies_carry_their_flags(browser: PlaywrightBrowser, site: str) -> None:
    page = await snap(browser, site + "/")

    assert page.cookies is not None
    assert sorted(page.cookies, key=lambda cookie: cookie.name) == [
        Cookie(name="plain", secure=False, http_only=False, same_site=None),
        Cookie(name="session", secure=False, http_only=True, same_site="Strict"),
    ]


@pytest.mark.browser
async def test_page_without_cookies_has_an_empty_cookie_list(
    browser: PlaywrightBrowser, site: str
) -> None:
    page = await snap(browser, site + "/noisy")

    assert page.cookies == []


@pytest.mark.browser
async def test_console_warnings_errors_and_uncaught_exceptions_are_kept_with_their_level(
    browser: PlaywrightBrowser, site: str
) -> None:
    page = await snap(browser, site + "/")

    assert page.console_errors is not None
    assert page.console_errors[:2] == ["warning: old widget", "error: broken widget"]
    assert len(page.console_errors) == 3
    assert page.console_errors[2].startswith("error: ")
    assert "nobody caught this" in page.console_errors[2]


@pytest.mark.browser
async def test_only_the_first_fifty_console_messages_are_kept(
    browser: PlaywrightBrowser, site: str
) -> None:
    page = await snap(browser, site + "/noisy")

    assert page.console_errors == [f"error: problem {i}" for i in range(50)]
