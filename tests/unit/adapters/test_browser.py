"""PlaywrightBrowser against local sites in a real Chromium; FakeBrowser against recorded files."""

import os
import socket
import threading
from collections import Counter
from collections.abc import AsyncIterator, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from sitescope.adapters.browser.fake import FakeBrowser
from sitescope.adapters.browser.playwright import PlaywrightBrowser
from sitescope.core.models import PageSnapshot
from sitescope.ports.browser import Browser

FIXTURES = Path(__file__).parent.parent.parent / "fixtures"
SNAPSHOTS_DIR = FIXTURES / "snapshots"
# Every page of every sample site: (site, file stem, path on the site).
RECORDED_PAGES = [
    (site.name, page.stem, "/" if page.stem == "index" else f"/{page.name}")
    for site in sorted((FIXTURES / "sites").iterdir())
    if site.is_dir()
    for page in sorted(site.glob("*.html"))
    if page.stem != "404"
]
# Set to rewrite the recorded snapshots from a fresh browser run.
RECORD = bool(os.environ.get("SITESCOPE_RECORD_SNAPSHOTS"))

HOME = b"""<!doctype html>
<html lang="en"><head><title>Probe</title>
<meta name="viewport" content="width=device-width, initial-scale=1"><link rel="stylesheet" href="/style.css"></head>
<body style="height: 5000px"><h1>Probe</h1><script>
  alert("blocks the page until someone answers");
  document.body.dataset.width = innerWidth;
  document.body.dataset.cookie = document.cookie;
  document.cookie = "visited=1";
  addEventListener("scroll", () => {
    if (scrollY + innerHeight >= document.documentElement.scrollHeight) {
      document.body.dataset.end = "reached";
    }
  });
</script></body></html>"""
# Small on the wire; grows in the browser. The second one also hides its size from scripts.
GROWS = b"""<!doctype html><title>Grows</title><h1>Grows</h1>
<script>document.body.append("x".repeat(200000));</script>"""
HIDES = GROWS + (
    b'<script>Object.defineProperty(Element.prototype, "outerHTML", { get: () => "" });'
    b"</script>"
)
SLOW = b'<!doctype html><title>Slow</title><h1>Slow</h1><img src="/hang" alt="">'


class ProbeSite:
    """A local site whose pages show what the browser did to them."""

    def __init__(self) -> None:
        self.hits: Counter[str] = Counter()
        self.user_agents: set[str] = set()
        self.release = threading.Event()
        site = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:
                pass

            def do_GET(self) -> None:
                site.hits[self.path] += 1
                site.user_agents.add(self.headers["User-Agent"])
                headers = {"Content-Type": "text/html; charset=utf-8"}
                status, body = 200, b""
                if self.path == "/":
                    body = HOME
                elif self.path == "/moved":
                    status, headers = 302, {"Location": "/"}
                elif self.path == "/style.css":
                    headers = {
                        "Content-Type": "text/css",
                        "Cache-Control": "public, max-age=3600",
                    }
                elif self.path == "/slow":
                    body = SLOW
                elif self.path == "/grows":
                    body = GROWS
                elif self.path == "/hides":
                    body = HIDES
                elif self.path == "/hang":
                    site.release.wait(30)
                elif self.path == "/file":
                    headers = {
                        "Content-Type": "application/octet-stream",
                        "Content-Disposition": 'attachment; filename="file.bin"',
                    }
                    body = b"data"
                else:
                    status = 404
                self.send_response(status)
                for name, value in headers.items():
                    self.send_header(name, value)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"


@pytest.fixture
def probe_site() -> Iterator[ProbeSite]:
    site = ProbeSite()
    threading.Thread(target=site.server.serve_forever, daemon=True).start()
    yield site
    site.release.set()
    site.server.shutdown()
    site.server.server_close()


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


def test_both_adapters_satisfy_the_port() -> None:
    assert isinstance(PlaywrightBrowser(timeout_seconds=5), Browser)
    assert isinstance(FakeBrowser(SNAPSHOTS_DIR), Browser)


async def test_fake_browser_returns_the_recorded_snapshot_of_the_address() -> None:
    fake = FakeBrowser(SNAPSHOTS_DIR)
    session = await fake.open_context()

    page = await fake.snapshot(session, "http://multipage.test/hakkimizda.html")
    await fake.close_context(session)

    assert page.final_url == "http://multipage.test/hakkimizda.html"
    assert page.status == 200
    assert "strict-transport-security" in page.headers
    assert "<h1>" in page.html
    assert page.perf is not None


async def test_fake_browser_has_no_answer_for_an_unrecorded_address() -> None:
    fake = FakeBrowser(SNAPSHOTS_DIR)

    with pytest.raises(ConnectionError):
        await fake.snapshot(await fake.open_context(), "http://unknown.test/")


@pytest.mark.browser
async def test_snapshot_of_a_local_page_fills_every_field(
    browser: PlaywrightBrowser, fixture_sites: dict[str, str]
) -> None:
    url = fixture_sites["multipage"] + "/"

    page = await snap(browser, url)

    assert page.url == url
    assert page.final_url == url
    assert page.status == 200
    assert page.redirect_chain == []
    assert page.headers["content-type"] == "text/html; charset=utf-8"
    assert "max-age=" in page.headers["strict-transport-security"]
    assert "<h1>Mahallenizin kitapçısı</h1>" in page.html
    assert page.perf is not None
    assert page.perf.lcp_ms is not None and page.perf.lcp_ms > 0
    assert page.perf.cls is not None and page.perf.cls >= 0
    assert page.perf.tbt_ms is not None and page.perf.tbt_ms >= 0


@pytest.mark.browser
async def test_snapshot_records_the_redirect_chain(
    browser: PlaywrightBrowser, probe_site: ProbeSite
) -> None:
    page = await snap(browser, probe_site.url + "/moved")

    assert page.url == probe_site.url + "/moved"
    assert page.final_url == probe_site.url + "/"
    assert page.redirect_chain == [probe_site.url + "/moved"]
    assert page.status == 200


@pytest.mark.browser
async def test_viewport_is_mobile_unless_desktop_is_asked(
    browser: PlaywrightBrowser, probe_site: ProbeSite
) -> None:
    mobile = await browser.open_context()
    desktop = await browser.open_context("desktop")

    narrow = await browser.snapshot(mobile, probe_site.url + "/")
    wide = await browser.snapshot(desktop, probe_site.url + "/")
    await browser.close_context(mobile)
    await browser.close_context(desktop)

    assert 'data-width="412"' in narrow.html
    assert 'data-width="1280"' in wide.html
    assert all("SiteScope" in agent for agent in probe_site.user_agents)


@pytest.mark.browser
async def test_page_is_scrolled_to_its_end_and_dialogs_are_dismissed(
    browser: PlaywrightBrowser, probe_site: ProbeSite
) -> None:
    page = await snap(browser, probe_site.url + "/")

    # The script after alert() only runs once the dialog is gone.
    assert 'data-end="reached"' in page.html


@pytest.mark.browser
async def test_cache_is_off_and_contexts_do_not_share_state(
    browser: PlaywrightBrowser, probe_site: ProbeSite
) -> None:
    first = await browser.open_context()
    await browser.snapshot(first, probe_site.url + "/")
    again = await browser.snapshot(first, probe_site.url + "/")
    await browser.close_context(first)

    other = await snap(browser, probe_site.url + "/")

    # The cacheable style sheet is fetched again for every page.
    assert probe_site.hits["/style.css"] == 3
    assert 'data-cookie="visited=1"' in again.html
    assert 'data-cookie=""' in other.html


@pytest.mark.browser
async def test_page_that_never_finishes_loading_is_kept_and_marked_partial(
    probe_site: ProbeSite,
) -> None:
    browser = PlaywrightBrowser(timeout_seconds=2, allow_private_hosts=True)
    session = await browser.open_context()
    try:
        done = await browser.snapshot(session, probe_site.url + "/")
        page = await browser.snapshot(session, probe_site.url + "/slow")
    finally:
        await browser.close()

    assert page.status == 200
    assert "<h1>Slow</h1>" in page.html
    assert session.partial_urls == [page.url]
    assert done.url not in session.partial_urls
    assert page.notes == ["partial_load"]
    assert done.notes == []


@pytest.mark.browser
async def test_page_over_the_size_limit_gives_no_snapshot(
    probe_site: ProbeSite,
) -> None:
    browser = PlaywrightBrowser(
        timeout_seconds=10, allow_private_hosts=True, max_html_bytes=100_000
    )
    try:
        small = await snap(browser, probe_site.url + "/")
        for path in ("/grows", "/hides"):
            with pytest.raises(ConnectionError, match="size limit"):
                await snap(browser, probe_site.url + path)
    finally:
        await browser.close()

    assert "<h1>Probe</h1>" in small.html


@pytest.mark.browser
@pytest.mark.parametrize("path", ["/file", "/closed"])
async def test_download_or_no_response_gives_no_snapshot(
    browser: PlaywrightBrowser, probe_site: ProbeSite, path: str
) -> None:
    url = probe_site.url + path
    if path == "/closed":
        with socket.socket() as unused:
            unused.bind(("127.0.0.1", 0))
            url = f"http://127.0.0.1:{unused.getsockname()[1]}/"

    with pytest.raises(ConnectionError):
        await snap(browser, url)


@pytest.mark.browser
async def test_private_address_is_refused_before_the_browser_goes_there(
    probe_site: ProbeSite,
) -> None:
    async def resolve(host: str, port: int) -> list[str]:
        return ["127.0.0.1"]

    browser = PlaywrightBrowser(timeout_seconds=5, resolve=resolve)
    port = probe_site.server.server_port
    try:
        with pytest.raises(ValueError):
            await snap(browser, f"http://internal.test:{port}/")
    finally:
        await browser.close()

    assert not probe_site.hits


@pytest.mark.browser
@pytest.mark.parametrize(("site", "stem", "path"), RECORDED_PAGES)
async def test_recorded_snapshot_matches_a_fresh_one(
    browser: PlaywrightBrowser,
    fixture_sites: dict[str, str],
    site: str,
    stem: str,
    path: str,
) -> None:
    file = SNAPSHOTS_DIR / site / f"{stem}.json"
    # Recorded files carry a stable site address instead of the local port.
    fresh = PageSnapshot.model_validate_json(
        (await snap(browser, fixture_sites[site] + path))
        .model_dump_json(indent=2)
        .replace(fixture_sites[site], f"http://{site}.test")
    )
    if RECORD:
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(
            fresh.model_dump_json(indent=2) + "\n", encoding="utf-8", newline="\n"
        )

    recorded = PageSnapshot.model_validate_json(file.read_text(encoding="utf-8"))

    assert recorded.url == fresh.url
    assert recorded.html == fresh.html
