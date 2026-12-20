"""The address guard on every request the browser makes: subrequests, redirects, sockets."""

import asyncio
import contextlib
import json
import threading
from collections import Counter
from collections.abc import AsyncIterator, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import IPv4Address, ip_address
from urllib.parse import urlsplit

import pytest
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Route

from sitescope.adapters.browser.playwright import PlaywrightBrowser

METADATA = "http://169.254.169.254/computeMetadata/v1/"
PUBLIC_IP = "93.184.216.34"
HOSTS = {
    "shop.test": [PUBLIC_IP],
    "intranet.test": ["10.0.0.5"],
    "rebound.test": ["169.254.169.254"],
    "inner.test": ["127.0.0.1"],
}


async def resolve(host: str, port: int) -> list[str]:
    try:
        return [str(ip_address(host))]  # an IP address resolves to itself
    except ValueError:
        pass
    if host not in HOSTS:
        raise OSError(f"{host} does not resolve")
    return HOSTS[host]


class Devtools:
    """Stands in for the browser's control channel and keeps what was sent on it."""

    def __init__(self) -> None:
        self.sent: list[tuple[str, dict[str, str]]] = []

    async def send(self, method: str, params: dict[str, str]) -> None:
        self.sent.append((method, params))


async def answer(browser: PlaywrightBrowser, url: str) -> tuple[str, dict[str, str]]:
    devtools = Devtools()
    await browser._guard(devtools, {"requestId": "7", "request": {"url": url}})
    assert len(devtools.sent) == 1
    return devtools.sent[0]


REFUSED = ("Fetch.failRequest", {"requestId": "7", "errorReason": "BlockedByClient"})
ALLOWED = ("Fetch.continueRequest", {"requestId": "7"})


@pytest.mark.parametrize(
    "url",
    [
        METADATA,
        "http://metadata.google.internal/computeMetadata/v1/",
        "http://rebound.test/",  # a public name that resolves to the metadata address
        "http://intranet.test/admin",  # a public name that resolves to a private address
        "http://10.0.0.5/admin",
        "http://127.0.0.1/",
        "http://[::1]/",
        "http://shop.test:8080/",
        "ftp://shop.test/file",
        "file:///etc/passwd",
        "chrome://settings/",
    ],
)
async def test_request_to_an_inner_address_or_another_scheme_is_cancelled(
    url: str,
) -> None:
    browser = PlaywrightBrowser(timeout_seconds=5, resolve=resolve)

    assert await answer(browser, url) == REFUSED


@pytest.mark.parametrize(
    "url",
    [
        "http://shop.test/",
        "https://shop.test/style.css?v=2",
        "data:image/gif;base64,R0lGODlhAQABAAAAACw=",
    ],
)
async def test_request_to_a_public_address_or_inline_data_goes_on(url: str) -> None:
    browser = PlaywrightBrowser(timeout_seconds=5, resolve=resolve)

    assert await answer(browser, url) == ALLOWED


@pytest.mark.parametrize(
    "url", [METADATA, "http://metadata.google.internal/", "http://rebound.test/"]
)
async def test_cloud_metadata_is_cancelled_even_when_private_hosts_are_allowed(
    url: str,
) -> None:
    browser = PlaywrightBrowser(
        timeout_seconds=5, allow_private_hosts=True, resolve=resolve
    )

    assert await answer(browser, "http://127.0.0.1:8000/") == ALLOWED
    assert await answer(browser, "http://intranet.test/") == ALLOWED
    assert await answer(browser, url) == REFUSED


async def test_request_to_a_name_that_does_not_resolve_is_cancelled() -> None:
    browser = PlaywrightBrowser(timeout_seconds=5, resolve=resolve)

    method, params = await answer(browser, "http://unknown.test/")

    assert method == "Fetch.failRequest"
    assert params["errorReason"] == "NameNotResolved"


async def test_request_to_an_address_that_cannot_be_read_is_cancelled() -> None:
    browser = PlaywrightBrowser(timeout_seconds=5, resolve=resolve)

    assert await answer(browser, "http://[not-an-address/") == REFUSED


async def test_guard_survives_a_page_that_closed_while_its_request_was_checked() -> (
    None
):
    class GoneDevtools:
        async def send(self, method: str, params: dict[str, str]) -> None:
            raise PlaywrightError("Target page, context or browser has been closed")

    browser = PlaywrightBrowser(timeout_seconds=5, resolve=resolve)

    await browser._guard(
        GoneDevtools(), {"requestId": "7", "request": {"url": "http://shop.test/"}}
    )


async def test_page_address_that_does_not_resolve_is_a_connection_error() -> None:
    browser = PlaywrightBrowser(timeout_seconds=5, resolve=resolve)

    with pytest.raises(ConnectionError, match="does not resolve"):
        await browser._checked("http://unknown.test/")


@pytest.mark.parametrize(
    ("url", "reason"),
    [("http://intranet.test/", "private_ip"), (METADATA, "metadata")],
)
async def test_page_address_the_guard_refuses_is_a_value_error(
    url: str, reason: str
) -> None:
    browser = PlaywrightBrowser(timeout_seconds=5, resolve=resolve)

    with pytest.raises(ValueError, match=reason):
        await browser._checked(url)


class InnerSite:
    """A local server that plays the inner network: it counts every request it gets."""

    def __init__(self) -> None:
        self.hits: Counter[str] = Counter()
        site = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:
                pass

            def do_GET(self) -> None:
                site.hits[self.path] += 1
                page = site.pages.get(self.path)
                self.send_response(302 if self.path == "/to-metadata" else 200)
                if self.path == "/to-metadata":
                    self.send_header("Location", METADATA)
                kind = "text/javascript" if self.path.endswith(".js") else "text/html"
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(page or b"")))
                self.end_headers()
                self.wfile.write(page or b"")

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        self.pages: dict[str, bytes] = {}


@pytest.fixture
def inner_site() -> Iterator[InnerSite]:
    site = InnerSite()
    threading.Thread(target=site.server.serve_forever, daemon=True).start()
    yield site
    site.server.shutdown()
    site.server.server_close()


def blocked(url: str) -> str:
    return f"blocked request: {url}"


@pytest.mark.browser
async def test_subrequests_to_metadata_and_a_private_address_are_blocked_and_recorded(
    inner_site: InnerSite,
) -> None:
    secret = inner_site.url + "/secret"
    html = f"""<!doctype html><html lang="en"><head><title>Shop</title></head><body>
      <h1>Shop</h1><img src="{METADATA}" alt=""><img src="{secret}" alt="">
      <img src="http://intranet.test/logo.png" alt=""></body></html>"""
    browser = PlaywrightBrowser(timeout_seconds=10, resolve=resolve)
    session = await browser.open_context()
    try:
        # The page itself is answered here, so only its subrequests reach the network.
        await session.context.route(
            "http://shop.test/",
            lambda route: route.fulfill(body=html, content_type="text/html"),
        )
        page = await browser.snapshot(session, "http://shop.test/")
    finally:
        await browser.close()

    assert page.status == 200
    assert "<h1>Shop</h1>" in page.html
    assert page.console_errors is not None
    assert sorted(page.console_errors) == sorted(
        [blocked(METADATA), blocked(secret), blocked("http://intranet.test/logo.png")]
    )
    assert not inner_site.hits


@pytest.mark.browser
async def test_metadata_is_blocked_on_a_local_page_behind_a_redirect_and_in_a_frame(
    inner_site: InnerSite,
) -> None:
    inner_site.pages[
        "/"
    ] = b"""<!doctype html><html lang="en"><head><title>Local</title>
      <link rel="stylesheet" href="/style.css"></head><body><h1>Local</h1>
      <img src="/to-metadata" alt=""><iframe src="/frame" title="frame"></iframe>
      <img src="data:image/gif;base64,R0lGODlhAQABAAAAACw=" alt=""></body></html>"""
    inner_site.pages["/frame"] = (
        b'<!doctype html><title>Frame</title><script src="http://metadata.google.internal/x.js"></script>'
    )
    browser = PlaywrightBrowser(
        timeout_seconds=10, allow_private_hosts=True, resolve=resolve
    )
    session = await browser.open_context()
    try:
        page = await browser.snapshot(session, inner_site.url + "/")
    finally:
        await browser.close()

    assert page.console_errors is not None
    assert sorted(page.console_errors) == sorted(
        [blocked(METADATA), blocked("http://metadata.google.internal/x.js")]
    )
    # Local requests still pass in the test setting, the redirect's first hop included.
    assert inner_site.hits["/style.css"] == 1
    assert inner_site.hits["/to-metadata"] == 1
    assert inner_site.hits["/frame"] == 1


@pytest.mark.browser
async def test_page_whose_address_redirects_to_metadata_is_refused(
    inner_site: InnerSite,
) -> None:
    browser = PlaywrightBrowser(timeout_seconds=10, allow_private_hosts=True)
    session = await browser.open_context()
    try:
        with pytest.raises(ValueError):
            await browser.snapshot(session, inner_site.url + "/to-metadata")
    finally:
        await browser.close()


@pytest.mark.browser
async def test_websockets_and_service_workers_are_off(inner_site: InnerSite) -> None:
    socket_url = inner_site.url.replace("http", "ws") + "/socket"
    inner_site.pages[
        "/"
    ] = b"""<!doctype html><html lang="en"><head><title>Local</title>
      </head><body><h1>Local</h1><script>
        const socket = new WebSocket("%s");
        socket.onclose = () => { document.body.dataset.socket = "closed"; };
        navigator.serviceWorker.register("/worker.js");
      </script></body></html>""" % socket_url.encode()
    browser = PlaywrightBrowser(timeout_seconds=10, allow_private_hosts=True)
    session = await browser.open_context()
    try:
        page = await browser.snapshot(session, inner_site.url + "/")
    finally:
        await browser.close()

    assert 'data-socket="closed"' in page.html
    assert page.console_errors == [blocked(socket_url)]
    assert inner_site.hits["/socket"] == 0
    assert inner_site.hits["/worker.js"] == 0


@pytest.mark.browser
async def test_page_with_nothing_blocked_records_no_blocked_request(
    inner_site: InnerSite,
) -> None:
    inner_site.pages[
        "/"
    ] = b"""<!doctype html><html lang="en"><head><title>Local</title>
      </head><body><h1>Local</h1><script>
        fetch(URL.createObjectURL(new Blob(["ok"])))
          .then((answer) => answer.text())
          .then((text) => { document.body.dataset.blob = text; });
      </script></body></html>"""
    browser = PlaywrightBrowser(timeout_seconds=10, allow_private_hosts=True)
    session = await browser.open_context()
    try:
        page = await browser.snapshot(session, inner_site.url + "/")
    finally:
        await browser.close()

    assert 'data-blob="ok"' in page.html
    assert page.console_errors is None


@contextlib.asynccontextmanager
async def through_relay(
    browser: PlaywrightBrowser, host: str, port: int
) -> AsyncIterator[tuple[int, asyncio.StreamReader, asyncio.StreamWriter]]:
    """Ask the browser's relay for a connection, the way Chromium does (SOCKS5)."""
    server = await asyncio.start_server(browser._relay, "127.0.0.1", 0)
    relay_port = server.sockets[0].getsockname()[1]
    reader, writer = await asyncio.open_connection("127.0.0.1", relay_port)
    try:
        address = b"\x01" + IPv4Address(host).packed
    except ValueError:
        address = b"\x03" + bytes([len(host)]) + host.encode()
    writer.write(b"\x05\x01\x00" + b"\x05\x01\x00" + address + port.to_bytes(2))
    assert await reader.readexactly(2) == b"\x05\x00"
    try:
        yield (await reader.readexactly(10))[1], reader, writer
    finally:
        writer.close()
        server.close()


SOCKS_GRANTED, SOCKS_NOT_ALLOWED = 0, 2


@pytest.mark.parametrize(
    "host", ["127.0.0.1", "inner.test", "169.254.169.254", "rebound.test"]
)
async def test_relay_refuses_a_connection_to_an_inner_address(
    inner_site: InnerSite, host: str
) -> None:
    browser = PlaywrightBrowser(timeout_seconds=5, resolve=resolve)
    port = inner_site.server.server_port

    async with through_relay(browser, host, port) as (reply, _, _):
        assert reply == SOCKS_NOT_ALLOWED

    assert not inner_site.hits


@pytest.mark.parametrize("host", ["169.254.169.254", "rebound.test"])
async def test_relay_refuses_cloud_metadata_even_when_private_hosts_are_allowed(
    host: str,
) -> None:
    browser = PlaywrightBrowser(
        timeout_seconds=5, allow_private_hosts=True, resolve=resolve
    )

    async with through_relay(browser, host, 80) as (reply, _, _):
        assert reply == SOCKS_NOT_ALLOWED


@pytest.mark.parametrize("host", ["127.0.0.1", "inner.test"])
async def test_relay_carries_an_allowed_connection_to_the_checked_address(
    inner_site: InnerSite, host: str
) -> None:
    inner_site.pages["/"] = b"<h1>Inner</h1>"
    browser = PlaywrightBrowser(
        timeout_seconds=5, allow_private_hosts=True, resolve=resolve
    )
    port = inner_site.server.server_port

    async with through_relay(browser, host, port) as (reply, reader, writer):
        assert reply == SOCKS_GRANTED
        writer.write(b"GET / HTTP/1.0\r\n\r\n")
        answer = await reader.read()

    assert answer.endswith(b"<h1>Inner</h1>")


async def relay_answer(browser: PlaywrightBrowser, request: bytes) -> bytes:
    """Everything the relay sends back for the bytes of one SOCKS5 client."""
    server = await asyncio.start_server(browser._relay, "127.0.0.1", 0)
    reader, writer = await asyncio.open_connection(*server.sockets[0].getsockname())
    try:
        writer.write(b"\x05\x01\x00" + request)
        writer.write_eof()
        async with asyncio.timeout(5):
            return await reader.read()
    finally:
        writer.close()
        server.close()


SOCKS_GREETING_ANSWER = b"\x05\x00"


async def test_relay_grants_nothing_when_nobody_listens_at_the_address() -> None:
    browser = PlaywrightBrowser(
        timeout_seconds=5, allow_private_hosts=True, resolve=resolve
    )
    closed = await asyncio.start_server(lambda r, w: None, "127.0.0.1", 0)
    port = closed.sockets[0].getsockname()[1]
    closed.close()
    await closed.wait_closed()
    connect = b"\x05\x01\x00\x01" + IPv4Address("127.0.0.1").packed

    answer = await relay_answer(browser, connect + port.to_bytes(2))

    assert answer == SOCKS_GREETING_ANSWER


async def test_relay_hangs_up_on_a_client_that_stops_mid_request() -> None:
    browser = PlaywrightBrowser(timeout_seconds=5, resolve=resolve)

    # A name of nine bytes is announced, three arrive.
    answer = await relay_answer(browser, b"\x05\x01\x00\x03\x09sho")

    assert answer == SOCKS_GREETING_ANSWER


async def snapshot_of_shop(browser: PlaywrightBrowser, pages: dict[str, str]) -> str:
    """The HTML of http://shop.test/ with its own files answered here, not by a server."""
    session = await browser.open_context()

    async def serve(route: Route) -> None:
        path = urlsplit(route.request.url).path
        kind = "text/javascript" if path.endswith(".js") else "text/html"
        await route.fulfill(body=pages[path], content_type=kind)

    try:
        await session.context.route("http://shop.test/**", serve)
        return (await browser.snapshot(session, "http://shop.test/")).html
    finally:
        await browser.close()


@pytest.mark.browser
async def test_prefetch_the_page_asks_for_does_not_reach_a_private_address(
    inner_site: InnerSite,
) -> None:
    rules = json.dumps({"prefetch": [{"urls": [inner_site.url + "/secret"]}]})
    html = f"""<!doctype html><html lang="en"><head><title>Shop</title>
      <script type="speculationrules">{rules}</script></head><body><h1>Shop</h1>
      <script>fetch("/slow.js");</script></body></html>"""
    browser = PlaywrightBrowser(timeout_seconds=10, resolve=resolve)

    await snapshot_of_shop(browser, {"/": html, "/slow.js": ""})

    assert not inner_site.hits


@pytest.mark.browser
async def test_socket_opened_in_a_worker_connects_through_the_relay(
    inner_site: InnerSite,
) -> None:
    # Only the resolver given to the adapter knows this name, so the socket arrives
    # only when the relay made the connection, where the address is checked.
    socket_url = f"ws://inner.test:{inner_site.server.server_port}/socket"
    inner_site.pages[
        "/"
    ] = b"""<!doctype html><html lang="en"><head><title>Local</title>
      </head><body><h1>Local</h1><script>
        new Worker("/worker.js").onmessage = () => { document.body.dataset.socket = "closed"; };
      </script></body></html>"""
    inner_site.pages["/worker.js"] = (
        b'new WebSocket("%s").onclose = () => postMessage("closed");'
        % socket_url.encode()
    )
    browser = PlaywrightBrowser(
        timeout_seconds=10, allow_private_hosts=True, resolve=resolve
    )
    session = await browser.open_context()
    try:
        page = await browser.snapshot(session, inner_site.url + "/")
    finally:
        await browser.close()

    assert 'data-socket="closed"' in page.html
    assert inner_site.hits["/socket"] == 1


@pytest.mark.browser
async def test_socket_opened_through_a_popup_is_closed_and_recorded(
    inner_site: InnerSite,
) -> None:
    socket_url = inner_site.url.replace("http", "ws") + "/socket"
    inner_site.pages[
        "/"
    ] = b"""<!doctype html><html lang="en"><head><title>Local</title>
      </head><body><h1>Local</h1><script>
        const popup = window.open("about:blank");
        new popup.WebSocket("%s").onclose = () => { document.body.dataset.socket = "closed"; };
      </script></body></html>""" % socket_url.encode()
    browser = PlaywrightBrowser(timeout_seconds=10, allow_private_hosts=True)
    session = await browser.open_context()
    try:
        page = await browser.snapshot(session, inner_site.url + "/")
    finally:
        await browser.close()

    assert 'data-socket="closed"' in page.html
    assert page.console_errors == [blocked(socket_url)]
    assert inner_site.hits["/socket"] == 0


@pytest.mark.browser
async def test_page_cannot_open_peer_connections(inner_site: InnerSite) -> None:
    inner_site.pages[
        "/"
    ] = b"""<!doctype html><html lang="en"><head><title>Local</title>
      </head><body><h1>Local</h1><script>
        document.body.dataset.peer = typeof RTCPeerConnection + typeof webkitRTCPeerConnection;
      </script></body></html>"""
    browser = PlaywrightBrowser(timeout_seconds=10, allow_private_hosts=True)
    session = await browser.open_context()
    try:
        page = await browser.snapshot(session, inner_site.url + "/")
    finally:
        await browser.close()

    assert 'data-peer="undefinedundefined"' in page.html
