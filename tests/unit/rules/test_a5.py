"""A5: keyboard order, focus indicator and a way to skip to the content (3 items)."""

import pytest
from rule_pages import URL, evaluate_page, site_page, violation

from sitescope.core.rules import registry
from sitescope.core.rules.a5 import A5

FLAWED = """
<html lang="tr"><head><style>a:focus { outline: none; }</style></head>
<body><a href="/" tabindex="3">Ana sayfa</a><p>Merhaba</p></body></html>
"""
FLAWED_AXE = [violation("tabindex", "a"), violation("bypass", "html")]


def test_a5_registers_as_a_page_rule_of_the_accessibility_category() -> None:
    registry.load_rules()

    assert "A5" in [rule.id for rule in registry.select(["A"], "page")]


async def test_good_page_satisfies_all_three_items() -> None:
    result = await evaluate_page(A5(), site_page("good"), [])

    assert result.page_url == URL
    assert result.status == "scored"
    assert result.ratio == 1.0
    assert result.findings == []
    assert "3 maddeden 3 tanesi sağlandı" in result.explanation


async def test_flawed_page_satisfies_none() -> None:
    result = await evaluate_page(A5(), FLAWED, FLAWED_AXE)

    assert result.ratio == 0.0
    assert result.measured == {"items_satisfied": 0, "items_total": 3}
    assert [(f.page_url, f.selector) for f in result.findings] == [
        (URL, "a"),
        (URL, "style"),
        (URL, "html"),
    ]
    assert "3 maddeden 0 tanesi sağlandı" in result.explanation


async def test_inline_style_that_removes_the_outline_fails_the_focus_item() -> None:
    html = '<button id="ara" style="outline:0">Ara</button><a style="color:red">x</a>'

    result = await evaluate_page(A5(), html, [])

    assert result.ratio == pytest.approx(2 / 3)
    assert [f.selector for f in result.findings] == ["button#ara"]
    assert "odak göstergesi: sağlanmadı" in result.explanation


async def test_page_axe_did_not_check_is_not_applicable() -> None:
    result = await evaluate_page(A5(), FLAWED, None)

    assert result.status == "not_applicable"
    assert result.ratio is None
