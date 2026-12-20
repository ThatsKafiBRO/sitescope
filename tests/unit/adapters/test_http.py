"""HttpxClient against respx routes; DNS comes from an injected resolver, never the network."""

import asyncio
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx2
import pytest
import respx

from sitescope.adapters.http.client import HttpxClient
from sitescope.adapters.http.fake import FakeHttp
from sitescope.ports.http import Http, HttpText

PUBLIC_IP = "93.184.216.34"
OTHER_PUBLIC_IP = "93.184.216.35"
DNS = {
    "example.test": [PUBLIC_IP],
    "other.test": [OTHER_PUBLIC_IP],
    "internal.test": ["10.0.0.5"],
    "mixed.test": [PUBLIC_IP, "127.0.0.1"],
    "metadata.test": ["169.254.169.254"],
}


async def resolve(host: str, port: int) -> list[str]:
    return DNS.get(host, [])


def client(**kwargs: object) -> HttpxClient:
    return HttpxClient(timeout_seconds=5, resolve=resolve, **kwargs)  # type: ignore[arg-type]


def test_both_adapters_satisfy_the_port() -> None:
    assert isinstance(client(), Http)
    assert isinstance(FakeHttp({}), Http)


@respx.mock
async def test_get_text_returns_html_and_response_headers() -> None:
    route = respx.get(f"http://{PUBLIC_IP}/").respond(
        200,
        html="<html><title>Merhaba</title></html>",
        headers={"Strict-Transport-Security": "max-age=31536000"},
    )

    fetched = await client().get_text("http://example.test/", max_bytes=10_000)

    assert fetched is not None
    assert fetched.status == 200
    assert fetched.final_url == "http://example.test/"
    assert fetched.redirect_chain == []
    assert fetched.text == "<html><title>Merhaba</title></html>"
    assert fetched.headers["content-type"].startswith("text/html")
    assert fetched.headers["strict-transport-security"] == "max-age=31536000"
    sent = route.calls.last.request
    # The connection goes to the checked IP; the site still sees its own name.
    assert sent.headers["host"] == "example.test"
    assert sent.extensions["sni_hostname"] == "example.test"
    assert "SiteScope" in sent.headers["user-agent"]


@respx.mock
async def test_get_text_follows_redirects_and_records_the_chain() -> None:
    respx.get(f"http://{PUBLIC_IP}/").respond(
        301, headers={"Location": "https://other.test/home"}
    )
    respx.get(f"https://{OTHER_PUBLIC_IP}/home").respond(302, headers={"Location": "/"})
    respx.get(f"https://{OTHER_PUBLIC_IP}/").respond(200, text="son")

    fetched = await client().get_text("http://example.test/", max_bytes=100)

    assert fetched is not None
    assert fetched.final_url == "https://other.test/"
    assert fetched.redirect_chain == ["http://example.test/", "https://other.test/home"]
    assert fetched.text == "son"


@pytest.mark.parametrize(
    "location",
    [
        "http://internal.test/",
        "http://10.0.0.5/",
        "http://169.254.169.254/latest/meta-data/",
        "http://metadata.google.internal/",
        "http://user@other.test/",
        "http://other.test:8080/",
        "ftp://other.test/",
    ],
)
@respx.mock
async def test_get_text_refuses_a_redirect_to_a_forbidden_address(
    location: str,
) -> None:
    respx.get(f"http://{PUBLIC_IP}/").respond(302, headers={"Location": location})
    forbidden = respx.route().respond(200, text="secret")  # every other request

    assert await client().get_text("http://example.test/", max_bytes=100) is None
    assert not forbidden.called


@pytest.mark.parametrize("host", ["internal.test", "mixed.test", "unknown.test"])
@respx.mock
async def test_get_text_refuses_a_host_with_any_forbidden_or_no_address(
    host: str,
) -> None:
    anything = respx.route().respond(200, text="secret")

    assert await client().get_text(f"http://{host}/", max_bytes=100) is None
    assert not anything.called


@respx.mock
async def test_private_hosts_setting_allows_local_addresses_but_never_metadata() -> (
    None
):
    respx.get("http://10.0.0.5/").respond(200, text="local")
    metadata = respx.get("http://169.254.169.254/").respond(200, text="secret")
    local = client(allow_private_hosts=True)

    fetched = await local.get_text("http://internal.test/", max_bytes=100)

    assert fetched is not None and fetched.text == "local"
    assert await local.get_text("http://metadata.test/", max_bytes=100) is None
    assert not metadata.called


@respx.mock
async def test_get_text_stops_after_five_redirects() -> None:
    for step in range(6):
        respx.get(f"http://{PUBLIC_IP}/{step}").respond(
            302, headers={"Location": f"/{step + 1}"}
        )
    respx.get(f"http://{PUBLIC_IP}/6").respond(200, text="too far")
    http = client()

    assert await http.get_text("http://example.test/0", max_bytes=100) is None
    fetched = await http.get_text("http://example.test/1", max_bytes=100)
    assert fetched is not None and len(fetched.redirect_chain) == 5


@respx.mock
async def test_get_text_reads_no_more_than_max_bytes() -> None:
    read: list[int] = []

    async def body() -> httpx2._types.AsyncByteStream:  # type: ignore[misc]
        for _ in range(1000):
            read.append(1)
            yield b"x" * 1000

    respx.get(f"http://{PUBLIC_IP}/").respond(200, stream=body())  # type: ignore[arg-type]

    fetched = await client().get_text("http://example.test/", max_bytes=2500)

    assert fetched is not None
    assert len(fetched.text) == 2500
    assert len(read) < 10  # the stream is abandoned, not drained


@respx.mock
async def test_get_text_decodes_with_the_declared_charset() -> None:
    respx.get(f"http://{PUBLIC_IP}/").respond(
        200,
        content="şğı".encode("iso-8859-9"),
        headers={"Content-Type": "text/html; charset=iso-8859-9"},
    )

    fetched = await client().get_text("http://example.test/", max_bytes=100)

    assert fetched is not None and fetched.text == "şğı"


@respx.mock
async def test_get_text_reads_a_charset_python_does_not_know_as_utf8() -> None:
    respx.get(f"http://{PUBLIC_IP}/").respond(
        200,
        content="şğı".encode(),
        headers={"Content-Type": "text/html; charset=x-no-such-charset"},
    )

    fetched = await client().get_text("http://example.test/", max_bytes=100)

    assert fetched is not None and fetched.text == "şğı"


async def test_certificate_valid_is_unknown_when_the_name_lookup_fails() -> None:
    async def broken(host: str, port: int) -> list[str]:
        raise OSError("name or service not known")

    offline = HttpxClient(timeout_seconds=5, resolve=broken)

    assert await offline.certificate_valid("https://example.test/") is None


@respx.mock
async def test_get_text_returns_none_when_the_site_does_not_answer() -> None:
    respx.get(f"http://{PUBLIC_IP}/").mock(side_effect=httpx2.ConnectError("refused"))

    assert await client().get_text("http://example.test/", max_bytes=100) is None


async def test_get_text_gives_up_at_the_time_limit() -> None:
    async def never(host: str, port: int) -> list[str]:
        await asyncio.Event().wait()
        return []

    slow = HttpxClient(timeout_seconds=0.01, resolve=never)

    assert await slow.get_text("http://example.test/", max_bytes=100) is None


@respx.mock
async def test_probe_maps_answering_addresses_to_status_codes() -> None:
    respx.head(f"http://{PUBLIC_IP}/ok").respond(200)
    respx.head(f"http://{PUBLIC_IP}/moved").respond(
        301, headers={"Location": "/missing"}
    )
    respx.get(f"http://{PUBLIC_IP}/moved").respond(
        301, headers={"Location": "/missing"}
    )
    respx.head(f"http://{PUBLIC_IP}/missing").respond(404)
    get_missing = respx.get(f"http://{PUBLIC_IP}/missing").respond(404)
    respx.head(f"http://{PUBLIC_IP}/no-head").respond(405)
    respx.get(f"http://{PUBLIC_IP}/no-head").respond(200)
    respx.route(url=f"http://{PUBLIC_IP}/down").mock(
        side_effect=httpx2.ConnectError("refused")
    )
    urls = [
        f"http://example.test/{path}"
        for path in ("ok", "moved", "no-head", "down", "missing")
    ] + ["http://internal.test/"]

    statuses = await client().probe(urls)

    assert statuses == {
        "http://example.test/ok": 200,
        "http://example.test/moved": 404,
        "http://example.test/no-head": 200,
        "http://example.test/missing": 404,
    }
    assert get_missing.called  # a failing HEAD is confirmed with GET


@respx.mock
async def test_probe_limits_concurrent_requests() -> None:
    running = peak = 0

    async def handler(request: httpx2.Request) -> httpx2.Response:
        nonlocal running, peak
        running += 1
        peak = max(peak, running)
        await asyncio.sleep(0)
        running -= 1
        return httpx2.Response(200)

    respx.head(host=PUBLIC_IP).mock(side_effect=handler)
    urls = [f"http://example.test/{n}" for n in range(10)]

    statuses = await client(probe_concurrency=2).probe(urls)

    assert len(statuses) == 10
    assert peak == 2


@pytest.fixture
def local_site() -> Iterator[str]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            body = f"<html>{self.headers['Host']}</html>".encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:
            return None

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://localhost:{server.server_port}/"
    server.shutdown()
    server.server_close()


async def test_get_text_fetches_html_and_headers_from_a_local_site(
    local_site: str,
) -> None:
    """No mock: the real resolver and a real socket, pinned to the resolved IP."""
    http = HttpxClient(timeout_seconds=5, allow_private_hosts=True)

    fetched = await http.get_text(local_site, max_bytes=10_000)

    assert fetched is not None
    assert fetched.status == 200
    assert fetched.text == f"<html>{local_site[7:-1]}</html>"
    assert fetched.headers["x-frame-options"] == "DENY"
    assert await HttpxClient(timeout_seconds=5).get_text(local_site, 100) is None


async def test_fake_http_answers_from_its_dictionary() -> None:
    page = HttpText(
        final_url="https://example.test/",
        status=200,
        redirect_chain=[],
        headers={"content-type": "text/html"},
        text="<html></html>",
    )
    fake = FakeHttp({"https://example.test/": page})

    assert await fake.get_text("https://example.test/", max_bytes=100) == page
    short = await fake.get_text("https://example.test/", max_bytes=6)
    assert short is not None and short.text == "<html>"
    assert await fake.get_text("https://example.test/none", max_bytes=100) is None
    assert await fake.probe(["https://example.test/", "https://gone.test/"]) == {
        "https://example.test/": 200
    }
