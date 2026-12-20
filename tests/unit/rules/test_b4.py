"""B4: viewport tag, horizontal overflow and tap targets."""

import pytest
from rule_pages import URL, evaluate_page, site_page

from sitescope.core.rules import registry
from sitescope.core.rules.b4 import B4


def _html(viewport: str | None) -> str:
    meta = f'<meta name="viewport" content="{viewport}">' if viewport else ""
    return f"<html><head>{meta}</head></html>"


def test_b4_registers_as_a_page_rule_of_the_seo_category() -> None:
    registry.load_rules()

    assert "B4" in [rule.id for rule in registry.select(["B"], "page")]


async def test_good_page_has_the_viewport_tag() -> None:
    result = await evaluate_page(B4(), site_page("good"), None)

    assert result.rule_id == "B4"
    assert result.page_url == URL
    assert result.status == "scored"
    assert result.ratio == 1.0
    assert result.findings == []


async def test_page_without_the_viewport_tag_scores_zero() -> None:
    result = await evaluate_page(B4(), _html(None), None)

    assert result.ratio == 0.0
    assert [(f.page_url, f.selector) for f in result.findings] == [
        (URL, "meta[name=viewport]")
    ]


@pytest.mark.parametrize(
    ("viewport", "ratio"),
    [
        ("width=device-width, initial-scale=1", 1.0),
        ("initial-scale=1, WIDTH = Device-Width", 1.0),
        ("width=1024", 0.0),  # a fixed width is not a mobile layout
        ("initial-scale=1", 0.0),
    ],
)
async def test_viewport_tag_must_follow_the_device_width(
    viewport: str, ratio: float
) -> None:
    result = await evaluate_page(B4(), _html(viewport), None)

    assert result.ratio == ratio


async def test_overflow_and_tap_targets_are_unmeasured_and_cost_nothing() -> None:
    result = await evaluate_page(B4(), _html("width=device-width"), None)

    assert result.ratio == 1.0
    assert result.measured["items_total"] == 3
    assert result.measured["items_measured"] == 1
    assert "yatay taşma: ölçülemedi" in result.explanation
    assert "dokunma hedefleri: ölçülemedi" in result.explanation
