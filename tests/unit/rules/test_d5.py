"""D5: information leakage, the count of headers that disclose a version."""

import json

import pytest
from rule_pages import SITES_DIR, URL, evaluate_site, page_snapshot

from sitescope.core.models import RuleResult
from sitescope.core.rules import registry
from sitescope.core.rules.base import Need
from sitescope.core.rules.d5 import D5


async def _evaluate(*headers: dict[str, str]) -> RuleResult:
    """One page for each header set, the first at the start address."""
    pages = [
        page_snapshot(URL + ("" if n == 0 else f"page{n}"), "", sent)
        for n, sent in enumerate(headers)
    ]
    return await evaluate_site(D5(), pages)


def test_d5_registers_as_a_site_rule_of_the_security_category() -> None:
    registry.load_rules()

    assert "D5" in [rule.id for rule in registry.select(["D"], "site")]
    assert D5.needs == frozenset({Need.HEADERS})


async def test_good_site_discloses_no_version() -> None:
    text = (SITES_DIR / "good" / "headers.json").read_text(encoding="utf-8")

    result = await _evaluate(json.loads(text))

    assert result.rule_id == "D5"
    assert result.page_url is None
    assert result.status == "scored"
    assert result.ratio == 1.0
    assert result.findings == []


async def test_one_disclosing_header_scores_half() -> None:
    result = await _evaluate({"Server": "nginx/1.18.0 (Ubuntu)"})

    assert result.ratio == pytest.approx(0.5)
    assert result.measured == {"headers": 1}
    assert [(f.page_url, f.header) for f in result.findings] == [(URL, "server")]
    assert "nginx/1.18.0 (Ubuntu)" in result.findings[0].message
    assert "1 başlık" in result.explanation
    assert "2 başlık ve üstü sıfır" in result.explanation
    assert "oran 0.50" in result.explanation


async def test_two_disclosing_headers_score_zero() -> None:
    headers = {"server": "Apache/2.4.57", "x-powered-by": "PHP/8.2.1"}

    result = await _evaluate(headers)

    assert result.ratio == 0.0
    assert [f.header for f in result.findings] == ["server", "x-powered-by"]


@pytest.mark.parametrize(
    ("headers", "disclosed"),
    [
        ({"server": "nginx"}, False),  # the product alone is not a version
        ({"server": "cloudflare"}, False),
        ({"x-powered-by": "Express"}, False),
        ({"x-powered-by": "ASP.NET"}, False),
        ({"server": "AmazonS3"}, False),  # a digit in a name is not a version
        ({"server": "BunnyCDN-DE1-1054"}, False),
        ({"server": "ECS (dcb/7F84)"}, False),
        ({"server": "Microsoft-IIS/10.0"}, True),
        ({"x-aspnet-version": "4.0.30319"}, True),
        ({"x-aspnetmvc-version": "5.2"}, True),
        ({"x-generator": "Drupal 10 (https://www.drupal.org)"}, True),
        ({"etag": '"12345"'}, False),  # digits elsewhere say nothing
    ],
)
async def test_header_counts_only_when_it_names_a_version(
    headers: dict[str, str], disclosed: bool
) -> None:
    result = await _evaluate(headers)

    assert (len(result.findings) == 1) is disclosed


async def test_header_repeated_on_every_page_counts_once() -> None:
    sent = {"server": "nginx/1.18.0"}

    result = await _evaluate(sent, sent, sent)

    assert result.measured == {"headers": 1}
    assert [f.page_url for f in result.findings] == [URL]


async def test_header_sent_only_by_an_inner_page_is_found_there() -> None:
    result = await _evaluate({}, {"x-powered-by": "PHP/8.2.1"})

    assert [(f.page_url, f.header) for f in result.findings] == [
        (URL + "page1", "x-powered-by")
    ]


async def test_site_without_pages_is_not_applicable() -> None:
    result = await _evaluate()

    assert result.status == "not_applicable"
    assert result.ratio is None
