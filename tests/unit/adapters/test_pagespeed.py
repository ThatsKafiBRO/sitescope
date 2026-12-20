"""PageSpeedClient against respx routes that replay stored answers; no real call."""

import json
from pathlib import Path
from typing import Any

import httpx2
import respx

from sitescope.adapters.perflab.none import NoPerfLab
from sitescope.adapters.perflab.pagespeed import ENDPOINT, PageSpeedClient
from sitescope.core.models import PerfMetrics
from sitescope.ports.perflab import PerfLab

FIXTURES = Path(__file__).parents[2] / "fixtures" / "pagespeed"
START = "https://example.test/"
PRODUCTS = "https://example.test/urunler"
CONTACT = "https://example.test/iletisim"


def stored(name: str) -> Any:
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


def answer(name: str, status: int = 200) -> httpx2.Response:
    return httpx2.Response(status, json=stored(name))


START_RUNS = ["start_run1", "start_run2", "start_run3"]


def client(api_key: str = "test-key") -> PageSpeedClient:
    return PageSpeedClient(api_key=api_key, timeout_seconds=5)


def test_both_adapters_satisfy_the_port() -> None:
    assert isinstance(client(), PerfLab)
    assert isinstance(NoPerfLab(), PerfLab)


@respx.mock
async def test_start_page_is_measured_three_times_and_the_median_is_kept() -> None:
    route = respx.get(ENDPOINT, params={"url": START}).mock(
        side_effect=[answer(name) for name in START_RUNS]
    )

    measured = await client().measure([START], "mobile")

    assert route.call_count == 3
    # Each metric takes its own median: 2400/3100/2600, 0.02/0.11/0.05, 150/90/310.
    assert measured == {START: PerfMetrics(lcp_ms=2600.0, cls=0.05, tbt_ms=150.0)}


@respx.mock
async def test_other_pages_are_measured_once() -> None:
    respx.get(ENDPOINT, params={"url": START}).mock(
        side_effect=[answer(name) for name in START_RUNS]
    )
    products = respx.get(ENDPOINT, params={"url": PRODUCTS}).mock(
        return_value=answer("page_with_field_data")
    )

    measured = await client().measure([START, PRODUCTS], "mobile")

    assert products.call_count == 1
    assert measured[PRODUCTS] == PerfMetrics(lcp_ms=1800.0, cls=0.0, tbt_ms=40.0)


@respx.mock
async def test_only_the_first_three_pages_are_measured() -> None:
    route = respx.get(ENDPOINT).mock(return_value=answer("start_run1"))

    measured = await client().measure(
        [START, PRODUCTS, CONTACT, "https://example.test/hakkimizda"], "mobile"
    )

    assert list(measured) == [START, PRODUCTS, CONTACT]
    assert route.call_count == 5  # three runs of the start page, one of each other


@respx.mock
async def test_request_carries_the_viewport_and_the_key() -> None:
    route = respx.get(ENDPOINT).mock(return_value=answer("start_run1"))

    await client(api_key="secret").measure([START], "desktop")

    params = route.calls.last.request.url.params
    assert params["strategy"] == "desktop"
    assert params["category"] == "performance"
    assert params["url"] == START
    assert params["key"] == "secret"


@respx.mock
async def test_empty_key_is_not_sent() -> None:
    route = respx.get(ENDPOINT).mock(return_value=answer("start_run1"))

    await client(api_key="").measure([START], "mobile")

    assert "key" not in route.calls.last.request.url.params


@respx.mock
async def test_real_user_data_is_reported_when_the_service_has_it() -> None:
    respx.get(ENDPOINT, params={"url": START}).mock(
        side_effect=[answer(name) for name in START_RUNS]
    )
    respx.get(ENDPOINT, params={"url": PRODUCTS}).mock(
        return_value=answer("page_with_field_data")
    )

    readings = await client().read([START, PRODUCTS], "mobile")

    assert readings[START].field is None
    assert readings[PRODUCTS].field == {
        "LARGEST_CONTENTFUL_PAINT_MS": 2100,
        "CUMULATIVE_LAYOUT_SHIFT_SCORE": 4,
        "INTERACTION_TO_NEXT_PAINT": 180,
    }
    assert readings[PRODUCTS].lab == PerfMetrics(lcp_ms=1800.0, cls=0.0, tbt_ms=40.0)


@respx.mock
async def test_error_answer_leaves_the_page_unmeasured() -> None:
    # No entry for the page is what makes C1 and C2 not applicable for it.
    respx.get(ENDPOINT).mock(return_value=answer("error", status=500))

    assert await client().measure([START, PRODUCTS], "mobile") == {}


@respx.mock
async def test_timeout_leaves_the_page_unmeasured() -> None:
    respx.get(ENDPOINT).mock(side_effect=httpx2.ReadTimeout("slow"))

    assert await client().measure([START], "mobile") == {}


@respx.mock
async def test_answer_without_lab_values_leaves_the_page_unmeasured() -> None:
    respx.get(ENDPOINT).mock(
        side_effect=[
            httpx2.Response(200, text="not json"),
            httpx2.Response(200, json={"lighthouseResult": {"audits": {}}}),
            httpx2.Response(200, json=["unexpected"]),
        ]
    )

    assert await client().measure([START], "mobile") == {}


@respx.mock
async def test_one_failed_page_does_not_drop_the_others() -> None:
    respx.get(ENDPOINT, params={"url": START}).mock(
        return_value=answer("error", status=500)
    )
    respx.get(ENDPOINT, params={"url": PRODUCTS}).mock(
        return_value=answer("page_with_field_data")
    )

    measured = await client().measure([START, PRODUCTS], "mobile")

    assert list(measured) == [PRODUCTS]


@respx.mock
async def test_start_page_median_uses_the_runs_that_answered() -> None:
    respx.get(ENDPOINT).mock(
        side_effect=[
            answer("start_run1"),
            answer("error", status=500),
            answer("start_run2"),
        ]
    )

    measured = await client().measure([START], "mobile")

    assert measured[START].lcp_ms == 2750.0  # the middle of 2400 and 3100


async def test_no_perf_lab_measures_nothing() -> None:
    assert await NoPerfLab().measure([START, PRODUCTS], "mobile") == {}
