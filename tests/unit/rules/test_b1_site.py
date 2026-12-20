"""B1 site part: page titles are unique across the audited pages."""

from rule_pages import URL, evaluate_site, page_snapshot

from sitescope.core.models import PageSnapshot
from sitescope.core.rules import registry
from sitescope.core.rules.b1 import B1Site


def _page(path: str, title: str | None) -> PageSnapshot:
    head = f"<title>{title}</title>" if title is not None else ""
    return page_snapshot(f"{URL}{path}", f"<html><head>{head}</head></html>")


def test_b1_registers_a_page_part_and_a_site_part_under_one_id() -> None:
    registry.load_rules()

    assert "B1" in [rule.id for rule in registry.select(["B"], "page")]
    assert "B1" in [rule.id for rule in registry.select(["B"], "site")]


async def test_distinct_titles_satisfy_the_item() -> None:
    result = await evaluate_site(
        B1Site(), [_page("", "Ana sayfa"), _page("hakkimizda", "Hakkımızda")]
    )

    assert result.rule_id == "B1"
    assert result.page_url is None
    assert result.status == "scored"
    assert result.ratio == 1.0
    assert result.findings == []
    assert "2 sayfanın başlıkları benzersiz" in result.explanation


async def test_a_repeated_title_fails_the_item_with_a_finding_per_page() -> None:
    result = await evaluate_site(
        B1Site(),
        [
            _page("", "Çınar Atölyesi"),
            _page("urunler", "Ürünler"),
            _page("iletisim", "  çınar atölyesi "),  # case and spaces do not count
        ],
    )

    assert result.ratio == 0.0
    assert result.measured == {"pages": 3, "duplicate_pages": 2}
    assert [(f.page_url, f.selector) for f in result.findings] == [
        (URL, "title"),
        (f"{URL}iletisim", "title"),
    ]
    assert "3 sayfanın 2 tanesinde başlık başka bir sayfayla aynı" in (
        result.explanation
    )


async def test_pages_without_a_title_are_left_to_the_page_part() -> None:
    result = await evaluate_site(
        B1Site(), [_page("", "Ana sayfa"), _page("a", None), _page("b", None)]
    )

    assert result.status == "not_applicable"


async def test_a_single_page_has_nothing_to_compare() -> None:
    result = await evaluate_site(B1Site(), [_page("", "Ana sayfa")])

    assert result.status == "not_applicable"
    assert result.ratio is None
    assert result.findings == []
