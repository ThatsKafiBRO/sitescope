"""The suite-wide guard: a test cannot look up or connect to another machine."""

import asyncio
import socket

import httpx2
import pytest

# TEST-NET-1 (RFC 5737): never routed, so even a missing guard would reach nobody.
OUTSIDE_IP = "192.0.2.1"
REFUSED = "over the real network"


def test_a_connection_to_an_outside_address_fails_the_test() -> None:
    with pytest.raises(pytest.fail.Exception, match=REFUSED):
        socket.create_connection((OUTSIDE_IP, 80), timeout=1)


def test_a_name_lookup_fails_the_test() -> None:
    with pytest.raises(pytest.fail.Exception, match=REFUSED):
        socket.getaddrinfo("example.com", 443)


def test_a_plain_http_request_to_an_outside_address_fails_the_test() -> None:
    with pytest.raises(pytest.fail.Exception, match=REFUSED):
        httpx2.get(f"http://{OUTSIDE_IP}/", trust_env=False, timeout=1)


async def test_an_async_http_request_to_an_outside_address_fails_the_test() -> None:
    # The client connects inside a task group, so the failure arrives in a group.
    refused = pytest.RaisesExc(pytest.fail.Exception, match=REFUSED)
    with pytest.RaisesGroup(refused, flatten_subgroups=True):
        async with httpx2.AsyncClient(trust_env=False, timeout=1) as http:
            await http.get(f"http://{OUTSIDE_IP}/")


async def test_an_async_connection_to_an_outside_address_fails_the_test() -> None:
    with pytest.raises(pytest.fail.Exception, match=REFUSED):
        await asyncio.open_connection(OUTSIDE_IP, 80)


def test_this_machine_stays_reachable(fixture_sites: dict[str, str]) -> None:
    response = httpx2.get(fixture_sites["good"] + "/", trust_env=False)

    assert response.status_code == 200
