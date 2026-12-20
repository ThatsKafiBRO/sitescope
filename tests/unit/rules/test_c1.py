"""C1: largest contentful paint from PageSpeed, linear between two thresholds."""

import pytest
from perf_pages import evaluate_perf
from rule_pages import URL

from sitescope.core.models import PerfMetrics
from sitescope.core.rules import registry
from sitescope.core.rules.base import Need
from sitescope.core.rules.c1 import C1


def test_c1_registers_as_a_page_rule_of_the_performance_category() -> None:
    registry.load_rules()

    assert "C1" in [rule.id for rule in registry.select(["C"], "page")]
    assert C1().needs == frozenset({Need.PERF})


@pytest.mark.parametrize(
    ("lcp_ms", "ratio"),
    [
        (1200, 1.0),
        (2500, 1.0),  # the full threshold itself
        (3250, 0.5),  # halfway
        (3625, 0.25),
        (4000, 0.0),  # the zero threshold itself
        (9000, 0.0),
    ],
)
async def test_ratio_is_linear_between_the_thresholds(
    lcp_ms: float, ratio: float
) -> None:
    result = await evaluate_perf(C1(), pagespeed=PerfMetrics(lcp_ms=lcp_ms))

    assert result.rule_id == "C1"
    assert result.page_url == URL
    assert result.status == "scored"
    assert result.ratio == pytest.approx(ratio)
    assert result.measured["lcp_ms"] == lcp_ms
    assert result.findings == []


async def test_explanation_shows_the_value_the_thresholds_and_the_ratio() -> None:
    result = await evaluate_perf(C1(), pagespeed=PerfMetrics(lcp_ms=3250))

    assert "3.25 sn" in result.explanation
    assert "2.5 sn" in result.explanation
    assert "4 sn" in result.explanation
    assert "0.50" in result.explanation


async def test_page_pagespeed_did_not_measure_is_not_applicable() -> None:
    result = await evaluate_perf(C1(), browser=PerfMetrics(lcp_ms=9000))

    # The browser's own slow timing must not turn into a score.
    assert result.status == "not_applicable"
    assert result.ratio is None
    assert result.findings == []


async def test_reading_without_the_paint_time_is_not_applicable() -> None:
    result = await evaluate_perf(C1(), pagespeed=PerfMetrics(cls=0.0, tbt_ms=0.0))

    assert result.status == "not_applicable"


async def test_browser_timing_is_shown_as_information_only() -> None:
    result = await evaluate_perf(
        C1(), pagespeed=PerfMetrics(lcp_ms=2000), browser=PerfMetrics(lcp_ms=9000)
    )

    assert result.ratio == 1.0
    assert result.measured["browser_lcp_ms"] == 9000
    assert "9 sn" in result.explanation
    assert "bilgi" in result.explanation
