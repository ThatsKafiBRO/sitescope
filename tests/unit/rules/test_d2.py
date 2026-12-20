"""D2: the four security headers of a page, counted as four items."""

import json

import pytest
from rule_pages import SITES_DIR, URL, evaluate_snapshot, page_snapshot

from sitescope.core.models import RuleResult
from sitescope.core.rules import registry
from sitescope.core.rules.base import Need
from sitescope.core.rules.d2 import D2

ALL_FOUR = {
    "content-security-policy": "default-src 'self'",
    "x-frame-options": "DENY",
    "x-content-type-options": "nosniff",
    "referrer-policy": "strict-origin-when-cross-origin",
}


async def _evaluate(headers: dict[str, str]) -> RuleResult:
    return await evaluate_snapshot(D2(), page_snapshot(URL, "", headers))


def _without(name: str) -> dict[str, str]:
    return {key: value for key, value in ALL_FOUR.items() if key != name}


def test_d2_registers_as_a_page_rule_of_the_security_category() -> None:
    registry.load_rules()

    assert "D2" in [rule.id for rule in registry.select(["D"], "page")]
    assert D2.needs == frozenset({Need.HEADERS})


async def test_good_site_sends_all_four_headers() -> None:
    # The sample site's headers are written in title case, a browser lowers them.
    text = (SITES_DIR / "good" / "headers.json").read_text(encoding="utf-8")

    result = await _evaluate(json.loads(text))

    assert result.rule_id == "D2"
    assert result.page_url == URL
    assert result.status == "scored"
    assert result.ratio == 1.0
    assert result.findings == []
    assert "4 başlıktan 4'ü var" in result.explanation


async def test_page_without_security_headers_scores_zero() -> None:
    result = await _evaluate({"content-type": "text/html"})

    assert result.status == "scored"
    assert result.ratio == 0.0
    assert [f.header for f in result.findings] == [
        "content-security-policy",
        "x-frame-options",
        "x-content-type-options",
        "referrer-policy",
    ]
    assert result.measured == {"items_satisfied": 0, "items_total": 4}


async def test_each_missing_header_costs_a_quarter() -> None:
    result = await _evaluate(_without("referrer-policy"))

    assert result.ratio == pytest.approx(0.75)
    assert [(f.page_url, f.header) for f in result.findings] == [
        (URL, "referrer-policy")
    ]
    assert "4 başlıktan 3'ü var" in result.explanation
    assert "oran 0.75" in result.explanation
    assert "Referrer-Policy yok" in result.explanation


@pytest.mark.parametrize(
    ("headers", "framing_ok"),
    [
        ({"x-frame-options": "SAMEORIGIN"}, True),
        ({"x-frame-options": "deny"}, True),
        ({"x-frame-options": "ALLOWALL"}, False),  # not a value browsers know
        ({"content-security-policy": "default-src 'self'"}, False),
        ({"content-security-policy": "img-src *; frame-ancestors 'none'"}, True),
        ({"content-security-policy": "FRAME-ANCESTORS 'self'"}, True),
    ],
)
async def test_framing_is_limited_by_either_header(
    headers: dict[str, str], framing_ok: bool
) -> None:
    result = await _evaluate(headers)

    assert ("x-frame-options" not in [f.header for f in result.findings]) is framing_ok


async def test_report_only_policy_is_not_a_policy() -> None:
    headers = _without("content-security-policy") | {
        "content-security-policy-report-only": "default-src 'self'"
    }

    result = await _evaluate(headers)

    assert [f.header for f in result.findings] == ["content-security-policy"]


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("x-content-type-options", "sniff"),
        ("referrer-policy", "unsafe-url"),  # sends the full address everywhere
        ("referrer-policy", " "),
    ],
)
async def test_header_with_a_value_that_protects_nothing_does_not_count(
    name: str, value: str
) -> None:
    result = await _evaluate(ALL_FOUR | {name: value})

    assert [f.header for f in result.findings] == [name]


async def test_header_sent_twice_arrives_joined_and_still_counts() -> None:
    # A proxy and the application both adding a header is common.
    repeated = {
        "x-frame-options": "SAMEORIGIN, SAMEORIGIN",
        "x-content-type-options": "nosniff, nosniff",
        "referrer-policy": "no-referrer, strict-origin,",
    }

    result = await _evaluate(ALL_FOUR | repeated)

    assert result.ratio == 1.0
