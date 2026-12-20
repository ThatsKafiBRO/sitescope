"""C3: transfer size and request count, the mean of two linear scales."""

import pytest
from perf_pages import evaluate_perf, resource
from rule_pages import URL

from sitescope.core.models import Resource
from sitescope.core.rules import registry
from sitescope.core.rules.base import Need
from sitescope.core.rules.c3 import C3


def _page(total_bytes: int, requests: int) -> list[Resource]:
    """Requests of one byte each, the first one carrying the rest of the weight."""
    first = resource("big.js", "script", total_bytes - (requests - 1))
    return [first, *(resource(f"{n}.js", "script", 1) for n in range(1, requests))]


def test_c3_registers_as_a_page_rule_of_the_performance_category() -> None:
    registry.load_rules()

    assert "C3" in [rule.id for rule in registry.select(["C"], "page")]
    assert C3().needs == frozenset({Need.RESOURCES})


@pytest.mark.parametrize(
    ("total_bytes", "requests", "ratio"),
    [
        (200_000, 10, 1.0),
        (1_500_000, 50, 1.0),  # both full thresholds
        (3_250_000, 100, 0.5),  # both halfway
        (5_000_000, 150, 0.0),  # both zero thresholds
        (9_000_000, 400, 0.0),
        (1_500_000, 150, 0.5),  # light but chatty: the mean of 1 and 0
        (5_000_000, 50, 0.5),
        (3_250_000, 50, 0.75),
    ],
)
async def test_ratio_is_the_mean_of_the_two_linear_scales(
    total_bytes: int, requests: int, ratio: float
) -> None:
    result = await evaluate_perf(C3(), resources=_page(total_bytes, requests))

    assert result.rule_id == "C3"
    assert result.page_url == URL
    assert result.status == "scored"
    assert result.ratio == pytest.approx(ratio)
    assert result.measured["bytes"] == total_bytes
    assert result.measured["requests"] == requests


async def test_explanation_shows_both_values_their_thresholds_and_the_ratio() -> None:
    result = await evaluate_perf(C3(), resources=_page(3_250_000, 150))

    for part in ("3.25 MB", "1.5 MB", "5 MB", "150 istek", "50 istek", "0.25"):
        assert part in result.explanation


async def test_heavy_page_points_at_its_heaviest_resource() -> None:
    resources = [
        resource("a.js", "script", 100_000),
        resource("hero.png", "image", 3_000_000),
        resource("b.css", "stylesheet", 150_000),
    ]

    result = await evaluate_perf(C3(), resources=resources)

    assert [(f.page_url, f.resource_url) for f in result.findings] == [
        (URL, URL + "hero.png")
    ]


async def test_light_page_has_no_findings() -> None:
    result = await evaluate_perf(C3(), resources=_page(1_500_000, 50))

    assert result.findings == []


async def test_resource_of_unknown_size_counts_as_a_request_only() -> None:
    resources = [resource("a.js", "script", 500), resource("b.js", "script", None)]

    result = await evaluate_perf(C3(), resources=resources)

    assert result.measured["bytes"] == 500
    assert result.measured["requests"] == 2


async def test_page_without_a_resource_list_is_not_applicable() -> None:
    result = await evaluate_perf(C3(), resources=None)

    assert result.status == "not_applicable"
    assert result.ratio is None
    assert result.findings == []
