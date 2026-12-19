"""B1 page part: title and description length, counted as two items."""

from pathlib import Path

import pytest
from pydantic import JsonValue

from sitescope.core.models import PageSnapshot, RuleResult, SiteRef, SiteSnapshot
from sitescope.core.profile import load_profile
from sitescope.core.rules import registry
from sitescope.core.rules.b1 import B1Page
from sitescope.core.rules.base import RuleContext

SITES_DIR = Path(__file__).parents[2] / "fixtures" / "sites"
URL = "https://example.com/"
PROFILE_PARAMS = load_profile().params["B1"]
SMALL_LIMITS: dict[str, JsonValue] = {
    "title_min": 3,
    "title_max": 5,
    "description_min": 6,
    "description_max": 8,
}


async def _evaluate(html: str, params: dict[str, JsonValue]) -> RuleResult:
    page = PageSnapshot(
        url=URL, final_url=URL, status=200, redirect_chain=[], headers={}, html=html
    )
    site = SiteSnapshot(site=SiteRef(host="example.com", start_url=URL), pages=[page])
    return await B1Page().evaluate(RuleContext(site=site, page=page, params=params))


def _site_page(site: str) -> str:
    return (SITES_DIR / site / "index.html").read_text(encoding="utf-8")


def _html(title: str, description: str) -> str:
    return (
        f"<html><head><title>{title}</title>"
        f'<meta name="description" content="{description}"></head></html>'
    )


def test_b1_registers_as_a_page_rule_of_the_seo_category() -> None:
    registry.load_rules()

    assert "B1" in [rule.id for rule in registry.select(["B"], "page")]


async def test_good_page_satisfies_both_items() -> None:
    result = await _evaluate(_site_page("good"), PROFILE_PARAMS)

    assert result.rule_id == "B1"
    assert result.page_url == URL
    assert result.status == "scored"
    assert result.ratio == 1.0
    assert result.findings == []
    assert "2 maddeden 2'si sağlandı" in result.explanation


async def test_flawed_page_has_a_long_title_and_no_description() -> None:
    result = await _evaluate(_site_page("flawed"), PROFILE_PARAMS)

    assert result.ratio == 0.0
    assert result.measured["title_length"] == 95
    assert result.measured["description_length"] == 0
    assert [(f.page_url, f.selector) for f in result.findings] == [
        (URL, "title"),
        (URL, "meta[name=description]"),
    ]
    assert "2 maddeden 0'ı sağlandı" in result.explanation
    # The calculation shows the measured value next to its limits.
    assert "95" in result.explanation
    assert "10–60" in result.explanation
    assert "50–160" in result.explanation


async def test_one_satisfied_item_is_half_the_ratio() -> None:
    result = await _evaluate(_html("abcd", ""), SMALL_LIMITS)

    assert result.ratio == 0.5
    assert [f.selector for f in result.findings] == ["meta[name=description]"]
    assert "2 maddeden 1'i sağlandı" in result.explanation


@pytest.mark.parametrize(
    ("title", "description", "ratio"),
    [
        ("ab", "abcdefg", 0.5),  # title below the minimum
        ("abc", "abcdefg", 1.0),  # title at the minimum
        ("abcde", "abcdefg", 1.0),  # title at the maximum
        ("abcdef", "abcdefg", 0.5),  # title above the maximum
        ("abcd", "abcde", 0.5),  # description below the minimum
        ("abcd", "abcdef", 1.0),  # description at the minimum
        ("abcd", "abcdefgh", 1.0),  # description at the maximum
        ("abcd", "abcdefghi", 0.5),  # description above the maximum
    ],
)
async def test_limits_come_from_the_params_and_are_inclusive(
    title: str, description: str, ratio: float
) -> None:
    result = await _evaluate(_html(title, description), SMALL_LIMITS)

    assert result.ratio == ratio


async def test_surrounding_whitespace_does_not_count() -> None:
    result = await _evaluate(_html("  abcde \n", "  abcdefgh  "), SMALL_LIMITS)

    assert result.ratio == 1.0
    assert result.measured["title_length"] == 5
    assert result.measured["description_length"] == 8


async def test_page_without_a_head_scores_zero_with_both_findings() -> None:
    result = await _evaluate("<p>Merhaba</p>", SMALL_LIMITS)

    assert result.ratio == 0.0
    assert len(result.findings) == 2
