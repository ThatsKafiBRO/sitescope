"""D4: mixed content, the count of HTTP loads and insecure form targets."""

import pytest
from perf_pages import resource
from rule_pages import URL, evaluate_snapshot, page_snapshot, site_page

from sitescope.core.models import Resource, RuleResult
from sitescope.core.rules import registry
from sitescope.core.rules.base import Need
from sitescope.core.rules.d4 import D4

HTTP = "http://cdn.example.net/"


async def _evaluate(
    html: str, resources: list[Resource] | None = None, url: str = URL
) -> RuleResult:
    page = page_snapshot(url, html).model_copy(update={"resources": resources})
    return await evaluate_snapshot(D4(), page)


def _http(path: str) -> Resource:
    return Resource(url=HTTP + path, type="image")


def test_d4_registers_as_a_page_rule_of_the_security_category() -> None:
    registry.load_rules()

    assert "D4" in [rule.id for rule in registry.select(["D"], "page")]
    assert D4.needs == frozenset({Need.DOM, Need.RESOURCES})


async def test_good_page_served_over_https_has_no_violation() -> None:
    resources = [resource("", "document"), resource("style.css", "stylesheet")]

    result = await _evaluate(site_page("good"), resources)

    assert result.rule_id == "D4"
    assert result.status == "scored"
    assert result.ratio == 1.0
    assert result.findings == []
    assert "0 ihlal" in result.explanation


@pytest.mark.parametrize(
    ("count", "ratio"),
    [(1, 2 / 3), (2, 1 / 3), (3, 0.0), (5, 0.0)],
)
async def test_three_violations_score_zero(count: int, ratio: float) -> None:
    result = await _evaluate("", [_http(f"{n}.png") for n in range(count)])

    assert result.ratio == pytest.approx(ratio)
    assert result.measured["violations"] == count
    assert len(result.findings) == count


async def test_explanation_shows_the_count_the_thresholds_and_the_ratio() -> None:
    result = await _evaluate("", [_http("a.png")])

    assert "1 ihlal" in result.explanation
    assert "0 ihlal tam" in result.explanation
    assert "3 ihlal ve üstü sıfır" in result.explanation
    assert "oran 0.67" in result.explanation


async def test_http_load_is_a_finding_with_its_address() -> None:
    result = await _evaluate("", [resource("app.js", "script"), _http("a.png")])

    assert [(f.page_url, f.resource_url) for f in result.findings] == [
        (URL, HTTP + "a.png")
    ]
    assert result.measured["http_resources"] == 1


async def test_http_address_in_the_markup_counts_even_if_the_browser_blocked_it() -> (
    None
):
    html = f"""
      <link rel="stylesheet" href="{HTTP}site.css">
      <script src="{HTTP}app.js"></script>
      <img src="/logo.svg"><img src="//cdn.example.net/x.png">
      <a href="{HTTP}page">a link is not a load</a>
    """

    result = await _evaluate(html, [resource("logo.svg", "image")])

    assert [f.resource_url for f in result.findings] == [
        HTTP + "site.css",
        HTTP + "app.js",
    ]


async def test_markup_the_browser_never_loads_is_not_counted() -> None:
    html = f"""
      <body><noscript><img src="{HTTP}pixel.gif"></noscript>
      <input type="text" src="{HTTP}ignored">
    """

    result = await _evaluate(html, [])

    assert result.measured["violations"] == 0


async def test_address_in_the_markup_and_in_the_resource_list_counts_once() -> None:
    result = await _evaluate(f'<img src="{HTTP}a.png">', [_http("a.png")])

    assert result.measured["violations"] == 1


async def test_form_sent_to_an_http_address_is_a_violation() -> None:
    html = f"""
      <form id="ok" action="/search"><button>Ara</button></form>
      <form id="login" action="{HTTP}login"><button>Gir</button></form>
      <form id="pay" action="/pay"><button formaction="{HTTP}pay">Öde</button></form>
    """

    result = await _evaluate(html, [])

    assert result.measured["insecure_forms"] == 2
    assert [(f.selector, f.resource_url) for f in result.findings] == [
        ("form#login", HTTP + "login"),
        ("button", HTTP + "pay"),
    ]


async def test_page_without_a_resource_list_is_still_checked_by_its_markup() -> None:
    result = await _evaluate(f'<img src="{HTTP}a.png">', None)

    assert result.status == "scored"
    assert result.measured["violations"] == 1
    assert "kaynak listesi toplanamadı" in result.explanation


async def test_page_served_over_http_is_not_applicable() -> None:
    url = "http://example.com/"

    result = await _evaluate(f'<img src="{HTTP}a.png">', [], url)

    assert result.status == "not_applicable"
    assert result.ratio is None
    assert result.findings == []
