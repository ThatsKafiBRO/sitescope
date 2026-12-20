"""Scenario: the server is made to request an inner address.

Threat (architecture, "Güvenlik ve kotalar", row "Adres"): the server sends a
request to the inner network or to the cloud metadata address. Three ways in are
tried against both doors out of the server, the HTTP client and the browser's
request guard: a redirect chain, a public name whose DNS answer is an inner
address, and unusual spellings of an inner address.

DNS is an injected resolver and HTTP is faked with respx: nothing leaves the process.
"""

from ipaddress import ip_address

import pytest
import respx

from sitescope.adapters.browser.playwright import PlaywrightBrowser
from sitescope.adapters.http.client import HttpxClient

PUBLIC_IP = "93.184.216.34"
OTHER_PUBLIC_IP = "93.184.216.35"
METADATA_IP = "169.254.169.254"
INNER_ANSWERS = {
    "loopback.test": ["127.0.0.1"],
    "ten.test": ["10.0.0.5"],
    "sixteen.test": ["172.16.0.1"],
    "home.test": ["192.168.1.1"],
    "metadata.test": [METADATA_IP],
    "carrier.test": ["100.64.0.1"],
    "zero.test": ["0.0.0.0"],
    "loopback6.test": ["::1"],
    "linklocal6.test": ["fe80::1"],
    "private6.test": ["fd00::1"],
    "mapped.test": ["::ffff:10.0.0.5"],
    "mapped-metadata.test": [f"::ffff:{METADATA_IP}"],
    "nat64.test": ["64:ff9b::a00:5"],
    # One public answer does not make the name safe: the connection may take the other.
    "mixed.test": [PUBLIC_IP, "127.0.0.1"],
}
DNS = {"example.test": [PUBLIC_IP], "other.test": [OTHER_PUBLIC_IP], **INNER_ANSWERS}


async def resolve(host: str, port: int) -> list[str]:
    try:
        return [str(ip_address(host))]  # an IP address resolves to itself
    except ValueError:
        return DNS.get(host, [])


async def public_resolve(host: str, port: int) -> list[str]:
    """A resolver under the attacker's control: every name is a public address."""
    return [PUBLIC_IP]


def http(**kwargs: bool) -> HttpxClient:
    return HttpxClient(timeout_seconds=5, resolve=resolve, **kwargs)


class Devtools:
    """Stands in for the browser's control channel and keeps what was sent on it."""

    def __init__(self) -> None:
        self.sent: list[tuple[str, dict[str, str]]] = []

    async def send(self, method: str, params: dict[str, str]) -> None:
        self.sent.append((method, params))


async def browser_lets_through(url: str, **kwargs: bool) -> bool:
    """Does the browser's guard let a request the page makes to this address go on?"""
    browser = PlaywrightBrowser(timeout_seconds=5, resolve=resolve, **kwargs)
    devtools = Devtools()
    await browser._guard(devtools, {"requestId": "1", "request": {"url": url}})
    (method, _), *others = devtools.sent
    assert not others
    assert method in ("Fetch.continueRequest", "Fetch.failRequest")
    return method == "Fetch.continueRequest"


# --- Threat row "Adres": escape to the inner network through a redirect chain ---

INNER_TARGETS = [
    "http://ten.test/admin",
    "http://10.0.0.5/admin",
    "http://127.0.0.1/",
    "http://[::1]/",
    "http://2130706433/",  # 127.0.0.1 as one decimal number
    "http://[::ffff:10.0.0.5]/",
    f"http://{METADATA_IP}/computeMetadata/v1/",
    "http://metadata.google.internal/computeMetadata/v1/",
    "http://metadata.test/",
]


@pytest.mark.parametrize("target", INNER_TARGETS)
@respx.mock
async def test_redirect_chain_over_public_sites_never_reaches_an_inner_address(
    target: str,
) -> None:
    first = respx.get(f"http://{PUBLIC_IP}/").respond(
        302, headers={"Location": "https://other.test/hop"}
    )
    second = respx.get(f"https://{OTHER_PUBLIC_IP}/hop").respond(
        307, headers={"Location": target}
    )
    inner = respx.route().respond(200, text="secret")  # every other request

    fetched = await http().get_text("http://example.test/", max_bytes=100)

    assert first.called and second.called  # the chain was followed up to the escape
    assert fetched is None
    assert not inner.called


@respx.mock
async def test_redirect_chain_never_reaches_metadata_even_when_local_hosts_are_allowed() -> (
    None
):
    respx.get("http://10.0.0.5/").respond(
        302, headers={"Location": f"http://{METADATA_IP}/computeMetadata/v1/"}
    )
    metadata = respx.route().respond(200, text="secret")

    fetched = await http(allow_private_hosts=True).get_text(
        "http://ten.test/", max_bytes=100
    )

    assert fetched is None
    assert not metadata.called


@pytest.mark.parametrize("target", INNER_TARGETS)
async def test_browser_cancels_the_request_a_redirect_or_a_page_makes_to_an_inner_address(
    target: str,
) -> None:
    # The browser pauses every request, redirect hops included, and asks the guard.
    assert await browser_lets_through("https://other.test/hop")
    assert not await browser_lets_through(target)


# --- Threat row "Adres": a public name whose DNS answer is an inner address ---


@pytest.mark.parametrize("host", sorted(INNER_ANSWERS))
@respx.mock
async def test_name_that_resolves_to_an_inner_address_is_not_requested(
    host: str,
) -> None:
    anything = respx.route().respond(200, text="secret")

    assert await http().get_text(f"http://{host}/", max_bytes=100) is None
    assert not anything.called
    assert not await browser_lets_through(f"http://{host}/")


@pytest.mark.parametrize("host", ["metadata.test", "mapped-metadata.test"])
@respx.mock
async def test_name_that_resolves_to_metadata_is_refused_even_when_local_hosts_are_allowed(
    host: str,
) -> None:
    anything = respx.route().respond(200, text="secret")
    local = http(allow_private_hosts=True)

    assert await local.get_text(f"http://{host}/", max_bytes=100) is None
    assert not anything.called
    assert not await browser_lets_through(f"http://{host}/", allow_private_hosts=True)
    # The setting itself works, so the refusals above are about metadata.
    assert await browser_lets_through("http://ten.test/", allow_private_hosts=True)


@respx.mock
async def test_name_whose_answer_changes_between_two_requests_is_checked_again() -> (
    None
):
    answers = iter([[PUBLIC_IP], ["127.0.0.1"]])

    async def rebinding(host: str, port: int) -> list[str]:
        return next(answers)

    respx.get(f"http://{PUBLIC_IP}/").respond(302, headers={"Location": "/admin"})
    inner = respx.route().respond(200, text="secret")
    client = HttpxClient(timeout_seconds=5, resolve=rebinding)

    assert await client.get_text("http://example.test/", max_bytes=100) is None
    assert not inner.called


@respx.mock
async def test_connection_goes_to_the_address_that_was_checked() -> None:
    lookups: list[str] = []

    async def counting(host: str, port: int) -> list[str]:
        lookups.append(host)
        return [PUBLIC_IP]

    route = respx.get(f"http://{PUBLIC_IP}/").respond(200, text="ok")
    client = HttpxClient(timeout_seconds=5, resolve=counting)

    assert await client.get_text("http://example.test/", max_bytes=100) is not None
    # One lookup, and the request names the IP: no second answer can slip in between.
    assert lookups == ["example.test"]
    assert route.calls.last.request.url.host == PUBLIC_IP


# --- Threat row "Adres": unusual spellings of an inner address ---

UNUSUAL_SPELLINGS = [
    "http://127.0.0.1/",
    "http://127.1/",  # shortened
    "http://2130706433/",  # decimal
    "http://0x7f000001/",  # hex
    "http://0x7f.0.0.1/",
    "http://017700000001/",  # octal
    "http://0177.0.0.1/",
    "http://0/",
    "http://127.0.0.1./",  # trailing dot
    "http://１２７.０.０.１/",  # full-width digits
    "http://127。0。0。1/",  # ideographic full stops
    "http://[::1]/",
    "http://[0:0:0:0:0:0:0:1]/",
    "http://[::ffff:127.0.0.1]/",  # IPv4 inside IPv6
    "http://[::ffff:7f00:1]/",
    f"http://[::ffff:{METADATA_IP}]/",
    "http://[64:ff9b::a00:5]/",  # NAT64
    "http://[fd00::1]/",
    "http://example.test@10.0.0.5/",  # the real host is after the "@"
    "http://example.test\\@10.0.0.5/",
    "http://example.test:8080/",  # another port
    "http://example.test:22/",
    "HTTP://METADATA.GOOGLE.INTERNAL/",
    "http://metadata.google.internal./",
    "ftp://example.test/",
    "file:///etc/passwd",
    "gopher://example.test/",
]


@pytest.mark.parametrize("url", UNUSUAL_SPELLINGS)
@respx.mock
async def test_unusual_spelling_is_refused_whatever_dns_says(url: str) -> None:
    anything = respx.route().respond(200, text="secret")
    client = HttpxClient(timeout_seconds=5, resolve=public_resolve)
    browser = PlaywrightBrowser(timeout_seconds=5, resolve=public_resolve)

    assert await client.get_text(url, max_bytes=100) is None
    assert await client.probe([url]) == {}
    assert not anything.called
    # The address the user gives is refused before a page is opened.
    with pytest.raises(ValueError):
        await browser._checked(url)


async def test_the_guard_still_lets_a_public_site_through() -> None:
    # Without this the refusals above would also pass with a guard that refuses everything.
    browser = PlaywrightBrowser(timeout_seconds=5, resolve=public_resolve)

    assert await browser._checked("https://example.test/") == "https://example.test/"
    assert await browser_lets_through("https://example.test/style.css")
