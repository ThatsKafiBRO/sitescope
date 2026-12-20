"""D1: redirect to HTTPS, valid certificate and the HSTS header, as three items."""

import json
from pathlib import Path

import pytest

from sitescope.core.models import (
    PageSnapshot,
    Probes,
    RuleResult,
    SiteRef,
    SiteSnapshot,
)
from sitescope.core.rules import registry
from sitescope.core.rules.base import Need, RuleContext
from sitescope.core.rules.d1 import D1

SITES_DIR = Path(__file__).parents[2] / "fixtures" / "sites"
URL = "https://example.com/"
HSTS = {"Strict-Transport-Security": "max-age=31536000"}
# The local fixture server speaks plain HTTP, so the probe results are recorded here.
HTTPS_OK = Probes(https_redirect=True, certificate_valid=True)


async def _evaluate(
    headers: dict[str, str] | None, probes: Probes | None
) -> RuleResult:
    """headers None means no page was collected."""
    pages = (
        []
        if headers is None
        else [
            PageSnapshot(
                url=URL,
                final_url=URL,
                status=200,
                redirect_chain=[],
                headers=headers,
                html="",
            )
        ]
    )
    site = SiteSnapshot(
        site=SiteRef(host="example.com", start_url=URL), pages=pages, probes=probes
    )
    return await D1().evaluate(RuleContext(site=site, page=None, params={}))


def _site_headers(site: str) -> dict[str, str]:
    text = (SITES_DIR / site / "headers.json").read_text(encoding="utf-8")
    headers: dict[str, str] = json.loads(text)
    return headers


def test_d1_registers_as_a_site_rule_of_the_security_category() -> None:
    registry.load_rules()

    assert "D1" in [rule.id for rule in registry.select(["D"], "site")]
    assert D1.needs == frozenset({Need.HEADERS, Need.PROBES})


async def test_good_site_satisfies_all_three_items() -> None:
    result = await _evaluate(_site_headers("good"), HTTPS_OK)

    assert result.rule_id == "D1"
    assert result.page_url is None
    assert result.status == "scored"
    assert result.ratio == 1.0
    assert result.findings == []
    assert "3 maddeden 3'ü sağlandı" in result.explanation


async def test_flawed_site_only_lacks_the_hsts_header() -> None:
    result = await _evaluate(_site_headers("flawed"), HTTPS_OK)

    assert result.ratio == pytest.approx(2 / 3)
    assert [(f.page_url, f.header) for f in result.findings] == [
        (URL, "Strict-Transport-Security")
    ]
    assert "3 maddeden 2'si sağlandı" in result.explanation
    assert "oran 0.67" in result.explanation


async def test_failed_probes_are_findings_with_the_probed_address() -> None:
    probes = Probes(https_redirect=False, certificate_valid=False)

    result = await _evaluate(HSTS, probes)

    assert result.ratio == pytest.approx(1 / 3)
    assert [f.resource_url for f in result.findings] == ["http://example.com/", URL]


async def test_unmeasured_item_counts_as_unsatisfied_without_a_finding() -> None:
    result = await _evaluate(HSTS, Probes(https_redirect=True))

    assert result.status == "scored"
    assert result.ratio == pytest.approx(2 / 3)
    assert result.findings == []
    assert result.measured["items_unmeasured"] == 1
    assert "sertifika ölçülemedi" in result.explanation


async def test_missing_probes_still_score_the_hsts_header() -> None:
    result = await _evaluate(HSTS, None)

    assert result.status == "scored"
    assert result.ratio == pytest.approx(1 / 3)
    assert result.findings == []
    assert result.measured["items_unmeasured"] == 2


async def test_rule_is_not_applicable_when_nothing_was_measured() -> None:
    result = await _evaluate(None, None)

    assert result.status == "not_applicable"
    assert result.ratio is None
    assert result.findings == []
    assert "ölçülemedi" in result.explanation


@pytest.mark.parametrize(
    ("headers", "satisfied"),
    [
        ({"strict-transport-security": "max-age=31536000"}, True),  # any letter case
        ({"Strict-Transport-Security": "includeSubDomains; max-age=600"}, True),
        ({"Strict-Transport-Security": "max-age=0"}, False),  # switches HSTS off
        ({"Strict-Transport-Security": "includeSubDomains"}, False),
        ({}, False),
    ],
)
async def test_hsts_needs_a_positive_max_age(
    headers: dict[str, str], satisfied: bool
) -> None:
    result = await _evaluate(headers, HTTPS_OK)

    assert (result.ratio == 1.0) is satisfied
    assert len(result.findings) == (0 if satisfied else 1)
