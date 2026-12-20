"""What PlaywrightBrowser measures on the rendered page, in a real Chromium, and the
rules that read it through the audit line."""

import struct
import threading
import zlib
from collections.abc import AsyncIterator, Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from sitescope.adapters.browser.playwright import PlaywrightBrowser
from sitescope.adapters.http.fake import FakeHttp
from sitescope.app.pipeline import audit_site
from sitescope.core.models import Category, PageSnapshot, RuleResult, Viewport
from sitescope.core.profile import load_profile
from sitescope.core.rules.base import Need

pytestmark = pytest.mark.browser

HEAD = (
    '<!doctype html><html lang="tr"><head><title>Deneme</title>'
    '<meta name="viewport" content="width=device-width, initial-scale=1">'
)
# One file of the site: its content type and body.
File = tuple[str, bytes]
Serve = Callable[[dict[str, File]], str]


def html(body: str, head: str = "") -> File:
    page = f"{HEAD}{head}</head><body>{body}</body></html>"
    return "text/html; charset=utf-8", page.encode()


@pytest.fixture
def requested() -> list[str]:
    """The paths the local sites of the test were asked for."""
    return []


@pytest.fixture
def serve(requested: list[str]) -> Iterator[Serve]:
    """Serves the given files by path on a local port and gives the site's address."""
    servers: list[ThreadingHTTPServer] = []

    def start(files: dict[str, File]) -> str:
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:
                pass

            def do_GET(self) -> None:
                requested.append(self.path)
                kind, body = files.get(self.path, ("text/plain", b""))
                self.send_response(200 if self.path in files else 404)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        servers.append(server)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return f"http://127.0.0.1:{server.server_port}"

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


@pytest.fixture
async def browser() -> AsyncIterator[PlaywrightBrowser]:
    started = PlaywrightBrowser(timeout_seconds=10, allow_private_hosts=True)
    yield started
    await started.close()


async def snap(
    browser: PlaywrightBrowser, url: str, viewport: Viewport = "mobile"
) -> PageSnapshot:
    session = await browser.open_context(viewport)
    try:
        return await browser.snapshot(session, url)
    finally:
        await browser.close_context(session)


async def judged(
    browser: PlaywrightBrowser, url: str, category: Category, rule_id: str
) -> RuleResult:
    """The rule's result for the start page of a one-page audit in the real line."""
    audit = await audit_site(
        url,
        [category],
        browser=browser,
        http=FakeHttp({}),
        max_pages=1,
        max_text_bytes=100_000,
        params=load_profile().params,
    )
    [result] = [r for r in audit.pages[0].results if r.rule_id == rule_id]
    return result


TARGETS = html(
    '<div style="width: 900px">wide</div>'
    '<nav><a id="big" href="/a" style="display: inline-block; padding: 12px">Büyük</a>'
    '<a id="small" href="/b" style="display: inline-block; font-size: 10px">k</a></nav>'
    '<p>Bir cümlenin <a id="inline" href="/c">içindeki</a> bağlantı.</p>'
    '<button id="hidden" style="display: none">Gizli</button>'
    '<button id="clipped" style="position: absolute; width: 1px; height: 1px; '
    'overflow: hidden; padding: 0; border: 0">Okuyucu</button>'
    '<form><input id="field" style="height: 30px"><button style="height: 30px">Gönder</button></form>'
)


async def test_overflow_and_tap_targets_are_measured(
    browser: PlaywrightBrowser, serve: Serve
) -> None:
    page = await snap(browser, serve({"/": TARGETS}))

    assert page.overflow_px is not None and page.overflow_px > 400
    assert page.tap_targets is not None
    sizes = {target.selector: target for target in page.tap_targets}
    # Not the link inside the sentence, the hidden button or the clipped one.
    assert set(sizes) == {"#big", "#small", "#field", "html > body > form > button"}
    assert sizes["#big"].height >= 24 and sizes["#big"].width >= 24
    assert sizes["#small"].width < 24


async def test_a_page_that_fits_has_no_overflow(
    browser: PlaywrightBrowser, serve: Serve
) -> None:
    page = await snap(browser, serve({"/": html("<p>Sığar.</p>")}))

    assert page.overflow_px == 0
    assert page.tap_targets == []


async def test_the_mobile_rule_scores_what_the_browser_measured(
    browser: PlaywrightBrowser, serve: Serve
) -> None:
    result = await judged(browser, serve({"/": TARGETS}), "B", "B4")

    assert result.measured["items_measured"] == 3
    assert result.measured["tap_targets"] == 4
    assert result.measured["small_tap_targets"] == 1
    # The tag is there, the page overflows, 3 of 4 targets (75 %) are large enough.
    assert result.ratio == pytest.approx((1 + 0 + (0.75 - 0.7) / 0.3) / 3)
    assert {finding.selector for finding in result.findings} == {"html", "#small"}


def png(width: int) -> File:
    """A one-row grey PNG of the given width."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    header = struct.pack(">IIBBBBB", width, 1, 8, 0, 0, 0, 0)
    row = zlib.compress(b"\x00" + bytes(width))
    return "image/png", (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", row)
        + chunk(b"IEND", b"")
    )


IMAGES = {
    "/": html(
        '<img id="fits" src="/small.png" width="100" height="10" alt="">'
        '<img id="oversized" src="/big.png" width="100" height="10" alt="">'
        '<img id="unshown" src="/big.png" width="100" style="display: none" alt="">'
        '<div style="height: 3000px; background: url(/background.png)"></div>'
        '<img id="late" src="/small.png" width="100" height="10" alt="">'
        '<img id="lazy" src="/lazy.png" width="100" height="10" loading="lazy" alt="">'
    ),
    "/small.png": png(200),
    "/big.png": png(900),
    "/lazy.png": png(100),
    "/background.png": png(50),
}


async def test_images_are_measured_as_the_page_shows_them(
    browser: PlaywrightBrowser, serve: Serve
) -> None:
    base = serve(IMAGES)

    page = await snap(browser, base)

    assert page.images is not None
    seen = [
        (i.url.removeprefix(base), i.natural_width, i.shown_width, i.lazy)
        for i in page.images
    ]
    # In the order of the page; the stylesheet's background image is not among them.
    assert seen == [
        ("/small.png", 200, 100, False),
        ("/big.png", 900, 100, False),
        ("/big.png", 900, 0, False),
        ("/small.png", 200, 100, False),
        ("/lazy.png", 100, 100, True),
    ]
    assert [i.below_first_screen for i in page.images] == [
        False,
        False,
        False,
        True,
        True,
    ]


async def test_the_image_rule_scores_what_the_browser_measured(
    browser: PlaywrightBrowser, serve: Serve
) -> None:
    base = serve(IMAGES)

    result = await judged(browser, base, "C", "C4")

    assert result.measured["total"] == 5
    # Every file is a PNG, so none of the five is suitable.
    assert result.measured["failed"] == 5
    messages = {f.resource_url: [] for f in result.findings}
    for finding in result.findings:
        messages[finding.resource_url].append(finding.message)
    assert any("2 katından büyük" in m for m in messages[f"{base}/big.png"])
    assert not any("2 katından büyük" in m for m in messages[f"{base}/small.png"])
    assert [("gecikmeli yüklenmiyor" in f.message) for f in result.findings] == [
        False,
        False,
        False,
        True,
        False,
    ]


# The stylesheet takes the outline away from every element; two of them put
# something else in its place.
FOCUS_STYLES = (
    b":focus { outline: none; } a, button { transition: all 5s; }"
    b"#shadow:focus { box-shadow: 0 0 0 3px blue; }"
    b"#filled:focus { background: yellow; }"
)
FOCUS = {
    "/": html(
        '<a id="plain" href="/a">Bir</a> <a id="shadow" href="/b">İki</a> '
        '<button id="filled">Üç</button> <input id="field"> '
        '<span id="skipped">odaklanamaz</span>',
        head='<link rel="stylesheet" href="/site.css">',
    ),
    "/site.css": ("text/css", FOCUS_STYLES),
}


async def test_the_tab_key_walks_the_focusable_elements_and_notes_the_indicator(
    browser: PlaywrightBrowser, serve: Serve
) -> None:
    page = await snap(browser, serve(FOCUS))

    assert page.focus_checks is not None
    assert [(check.selector, check.indicator) for check in page.focus_checks] == [
        ("#plain", False),
        ("#shadow", True),
        ("#filled", True),
        ("#field", False),
    ]
    # Nothing was added to the page for the walk: the console stayed quiet.
    assert page.console_errors is None


async def test_the_browser_default_outline_is_an_indicator(
    browser: PlaywrightBrowser, serve: Serve
) -> None:
    links = "".join(f'<a href="/{n}">Bağlantı {n}</a> ' for n in range(12))

    page = await snap(browser, serve({"/": html(links)}))

    assert page.focus_checks is not None
    assert len(page.focus_checks) == 10  # the first ten, not all twelve
    assert all(check.indicator for check in page.focus_checks)


async def test_a_page_without_focusable_elements_is_walked_to_nothing(
    browser: PlaywrightBrowser, serve: Serve
) -> None:
    page = await snap(browser, serve({"/": html("<p>Yalnızca metin.</p>")}))

    assert page.focus_checks == []


async def test_the_keyboard_rule_fails_a_page_whose_stylesheet_removes_the_outline(
    browser: PlaywrightBrowser, serve: Serve
) -> None:
    removed = {
        "/": html(
            '<main><h1>Başlık</h1><a id="one" href="/a">Bir</a> '
            '<a id="two" href="/b">İki</a></main>',
            head='<link rel="stylesheet" href="/site.css">',
        ),
        "/site.css": ("text/css", b":focus { outline: none; }"),
    }

    result = await judged(browser, serve(removed), "A", "A5")

    assert "odak göstergesi: sağlanmadı" in result.explanation
    assert "2 öğenin 0 tanesinde var" in result.explanation
    assert {"#one", "#two"} <= {finding.selector for finding in result.findings}


# Tells its server once axe is on the page: the collected document cannot show it,
# since the document is read before the scan.
WATCHED = html(
    '<a href="/a">Bir</a><script>const timer = setInterval(() => {'
    'if (window.axe) { clearInterval(timer); fetch("/axe-seen"); } }, 5);</script>'
)


async def test_axe_is_put_on_the_page_when_everything_is_collected(
    browser: PlaywrightBrowser, serve: Serve, requested: list[str]
) -> None:
    page = await snap(browser, serve({"/": WATCHED}))

    assert page.axe_violations is not None
    assert page.focus_checks is not None
    assert "/axe-seen" in requested


async def test_without_the_accessibility_need_axe_never_reaches_the_page(
    browser: PlaywrightBrowser, serve: Serve, requested: list[str]
) -> None:
    session = await browser.open_context(collect=frozenset({Need.DOM, Need.HEADERS}))
    try:
        page = await browser.snapshot(session, serve({"/": WATCHED}))
    finally:
        await browser.close_context(session)

    assert page.axe_violations is None
    assert page.focus_checks is None
    assert "/axe-seen" not in requested
    assert page.tap_targets is not None  # the rest is collected as before


async def test_an_audit_without_the_accessibility_category_skips_the_scan(
    browser: PlaywrightBrowser, serve: Serve, requested: list[str]
) -> None:
    result = await judged(browser, serve({"/": WATCHED}), "B", "B4")

    assert result.status == "scored"
    assert "/axe-seen" not in requested
