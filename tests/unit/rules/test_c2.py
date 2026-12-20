"""C2: layout shift and blocking time from PageSpeed, the mean of two scales."""

import pytest
from perf_pages import evaluate_perf

from sitescope.core.models import PerfMetrics
from sitescope.core.rules import registry
from sitescope.core.rules.base import Need
from sitescope.core.rules.c2 import C2


def test_c2_registers_as_a_page_rule_of_the_performance_category() -> None:
    registry.load_rules()

    assert "C2" in [rule.id for rule in registry.select(["C"], "page")]
    assert C2().needs == frozenset({Need.PERF})


@pytest.mark.parametrize(
    ("cls", "tbt_ms", "ratio"),
    [
        (0.0, 0, 1.0),
        (0.1, 200, 1.0),  # both full thresholds
        (0.175, 400, 0.5),  # both halfway
        (0.25, 600, 0.0),  # both zero thresholds
        (0.9, 5000, 0.0),
        (0.1, 600, 0.5),  # stable but blocked: the mean of 1 and 0
        (0.25, 200, 0.5),
        (0.175, 200, 0.75),
    ],
)
async def test_ratio_is_the_mean_of_the_two_linear_scales(
    cls: float, tbt_ms: float, ratio: float
) -> None:
    result = await evaluate_perf(C2(), pagespeed=PerfMetrics(cls=cls, tbt_ms=tbt_ms))

    assert result.rule_id == "C2"
    assert result.status == "scored"
    assert result.ratio == pytest.approx(ratio)
    assert result.measured["cls"] == cls
    assert result.measured["tbt_ms"] == tbt_ms
    assert result.findings == []


async def test_explanation_shows_both_values_their_thresholds_and_the_ratio() -> None:
    result = await evaluate_perf(C2(), pagespeed=PerfMetrics(cls=0.175, tbt_ms=600))

    for part in ("0.175", "0.1", "0.25", "600 ms", "200 ms", "0.25"):
        assert part in result.explanation
    assert result.measured["cls_ratio"] == pytest.approx(0.5)
    assert result.measured["tbt_ratio"] == 0.0


async def test_only_the_measured_scale_counts() -> None:
    result = await evaluate_perf(C2(), pagespeed=PerfMetrics(lcp_ms=1000, tbt_ms=400))

    assert result.status == "scored"
    assert result.ratio == pytest.approx(0.5)
    assert "cls" not in result.measured


async def test_page_pagespeed_did_not_measure_is_not_applicable() -> None:
    result = await evaluate_perf(C2(), browser=PerfMetrics(cls=0.9, tbt_ms=5000))

    assert result.status == "not_applicable"
    assert result.ratio is None


async def test_reading_without_either_value_is_not_applicable() -> None:
    result = await evaluate_perf(C2(), pagespeed=PerfMetrics(lcp_ms=1000))

    assert result.status == "not_applicable"


async def test_browser_timings_are_shown_as_information_only() -> None:
    result = await evaluate_perf(
        C2(),
        pagespeed=PerfMetrics(cls=0.0, tbt_ms=0),
        browser=PerfMetrics(cls=0.9, tbt_ms=5000),
    )

    assert result.ratio == 1.0
    assert result.measured["browser_cls"] == 0.9
    assert result.measured["browser_tbt_ms"] == 5000
    assert "bilgi" in result.explanation
