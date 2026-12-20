"""D3: cookies, as the share that carries Secure, HttpOnly and SameSite."""

import pytest
from rule_pages import URL, evaluate_snapshot, page_snapshot

from sitescope.core.models import Cookie, RuleResult
from sitescope.core.rules import registry
from sitescope.core.rules.base import Need
from sitescope.core.rules.d3 import D3

SAFE = Cookie(name="session", secure=True, http_only=True, same_site="Lax")


async def _evaluate(cookies: list[Cookie] | None) -> RuleResult:
    page = page_snapshot(URL, "").model_copy(update={"cookies": cookies})
    return await evaluate_snapshot(D3(), page)


def test_d3_registers_as_a_page_rule_of_the_security_category() -> None:
    registry.load_rules()

    assert "D3" in [rule.id for rule in registry.select(["D"], "page")]
    assert D3.needs == frozenset({Need.HEADERS})


async def test_cookies_with_all_three_flags_score_full() -> None:
    strict = Cookie(name="csrf", secure=True, http_only=True, same_site="Strict")

    result = await _evaluate([SAFE, strict])

    assert result.rule_id == "D3"
    assert result.status == "scored"
    assert result.ratio == 1.0
    assert result.findings == []


async def test_cookie_missing_flags_is_a_finding_naming_them() -> None:
    bare = Cookie(name="tracker", secure=False, http_only=False)

    result = await _evaluate([SAFE, bare])

    assert result.ratio == pytest.approx(0.5)
    assert result.measured["total"] == 2
    assert result.measured["failed"] == 1
    assert [(f.page_url, f.header) for f in result.findings] == [(URL, "set-cookie")]
    message = result.findings[0].message
    assert "tracker" in message
    assert "Secure, HttpOnly, SameSite" in message
    assert "2 çerezden 1 tanesinde" in result.explanation
    assert "%50" in result.explanation
    assert "oran 0.50" in result.explanation


@pytest.mark.parametrize(
    ("cookie", "missing"),
    [
        (Cookie(name="c", secure=False, http_only=True, same_site="Lax"), "Secure"),
        (Cookie(name="c", secure=True, http_only=False, same_site="Lax"), "HttpOnly"),
        (Cookie(name="c", secure=True, http_only=True), "SameSite"),
        # SameSite=None asks the browser to send the cookie from every site.
        (Cookie(name="c", secure=True, http_only=True, same_site="None"), "SameSite"),
    ],
)
async def test_one_missing_flag_fails_the_cookie(cookie: Cookie, missing: str) -> None:
    result = await _evaluate([cookie])

    assert result.ratio == 0.0
    assert result.findings[0].message.endswith(f": {missing}.")


async def test_page_without_cookies_is_not_applicable() -> None:
    result = await _evaluate([])

    assert result.status == "not_applicable"
    assert result.ratio is None
    assert result.findings == []
    assert "çerez yok" in result.explanation


async def test_page_whose_cookies_were_not_read_is_not_applicable() -> None:
    result = await _evaluate(None)

    assert result.status == "not_applicable"
    assert "okunamadı" in result.explanation
