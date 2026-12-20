"""A4: one main heading, heading order, main landmark, document language (4 items)."""

from rule_pages import URL, evaluate_page, site_page, violation

from sitescope.core.rules import registry
from sitescope.core.rules.a4 import A4

FLAWED = "<html><body><h1>Bir</h1><h1>İki</h1><h3>Üç</h3></body></html>"
FLAWED_AXE = [
    violation("html-has-lang", "html"),
    violation("heading-order", "h3"),
    violation("landmark-one-main", "html"),
]


def test_a4_registers_as_a_page_rule_of_the_accessibility_category() -> None:
    registry.load_rules()

    assert "A4" in [rule.id for rule in registry.select(["A"], "page")]


async def test_good_page_satisfies_all_four_items() -> None:
    result = await evaluate_page(A4(), site_page("good"), [])

    assert result.page_url == URL
    assert result.status == "scored"
    assert result.ratio == 1.0
    assert result.findings == []
    assert "4 maddeden 4 tanesi sağlandı" in result.explanation


async def test_flawed_page_satisfies_none() -> None:
    result = await evaluate_page(A4(), FLAWED, FLAWED_AXE)

    assert result.ratio == 0.0
    assert result.measured == {"items_satisfied": 0, "items_total": 4}
    assert [(f.page_url, f.selector) for f in result.findings] == [
        (URL, "h1"),
        (URL, "h3"),
        (URL, "html"),
        (URL, "html"),
    ]
    assert "2 ana başlık" in result.findings[0].message
    assert "4 maddeden 0 tanesi sağlandı" in result.explanation


async def test_each_failed_item_costs_a_quarter() -> None:
    result = await evaluate_page(
        A4(), site_page("good"), [violation("heading-order", "h4")]
    )

    assert result.ratio == 0.75
    assert "başlık sırası: sağlanmadı" in result.explanation
    assert "belge dili: sağlandı" in result.explanation


async def test_page_without_a_main_heading_fails_that_item() -> None:
    result = await evaluate_page(A4(), "<html lang='tr'><main>x</main></html>", [])

    assert result.ratio == 0.75
    assert [f.selector for f in result.findings] == ["h1"]


async def test_page_axe_did_not_check_is_not_applicable() -> None:
    result = await evaluate_page(A4(), FLAWED, None)

    assert result.status == "not_applicable"
    assert result.ratio is None
