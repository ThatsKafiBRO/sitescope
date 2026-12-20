"""A2: share of text elements with enough colour contrast."""

import pytest
from rule_pages import FLAWED_AXE, URL, evaluate_page, site_page

from sitescope.core.rules import registry
from sitescope.core.rules.a2 import A2


def test_a2_registers_as_a_page_rule_of_the_accessibility_category() -> None:
    registry.load_rules()

    assert "A2" in [rule.id for rule in registry.select(["A"], "page")]


async def test_good_page_has_enough_contrast() -> None:
    result = await evaluate_page(A2(), site_page("good"), [])

    assert result.status == "scored"
    assert result.ratio == 1.0
    assert result.findings == []


async def test_flawed_page_reports_the_low_contrast_paragraph() -> None:
    result = await evaluate_page(A2(), site_page("flawed"), FLAWED_AXE)

    # Text elements of the page: skip link, 2 menu links, h1, 2 p, h2, footer p + link.
    assert result.measured["total"] == 9
    assert result.measured["failed"] == 1
    # 8 of 9 correct, scaled between 70 % (zero) and 100 % (full).
    assert result.ratio == pytest.approx((8 / 9 - 0.7) / 0.3)
    assert [(f.page_url, f.selector, f.severity) for f in result.findings] == [
        (URL, ".low-contrast", "serious")
    ]
    assert "9 metin öğesinden 1 tanesinde kontrast yetersiz" in result.explanation
    assert "%70" in result.explanation


async def test_script_and_style_text_is_not_counted() -> None:
    html = (
        "<body><style>p{}</style><script>x()</script><p>Merhaba</p><div> </div></body>"
    )

    result = await evaluate_page(A2(), html, [])

    assert result.measured["total"] == 1


async def test_page_axe_did_not_check_is_not_applicable() -> None:
    result = await evaluate_page(A2(), site_page("flawed"), None)

    assert result.status == "not_applicable"
    assert result.ratio is None
