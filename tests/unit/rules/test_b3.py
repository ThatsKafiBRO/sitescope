"""B3: share title, description, image and JSON-LD, counted as four items."""

from rule_pages import URL, evaluate_page, site_page

from sitescope.core.rules import registry
from sitescope.core.rules.b3 import B3

OG = (
    '<meta property="og:title" content="Başlık">'
    '<meta property="og:description" content="Açıklama">'
    '<meta property="og:image" content="/logo.svg">'
)
JSON_LD = '<script type="application/ld+json">{"@type": "Organization"}</script>'


def test_b3_registers_as_a_page_rule_of_the_seo_category() -> None:
    registry.load_rules()

    assert "B3" in [rule.id for rule in registry.select(["B"], "page")]


async def test_good_page_satisfies_all_four_items() -> None:
    result = await evaluate_page(B3(), site_page("good"), None)

    assert result.rule_id == "B3"
    assert result.page_url == URL
    assert result.status == "scored"
    assert result.ratio == 1.0
    assert result.findings == []


async def test_flawed_page_lacks_the_share_description() -> None:
    result = await evaluate_page(B3(), site_page("flawed"), None)

    assert result.ratio == 0.75
    assert [f.selector for f in result.findings] == ['meta[property="og:description"]']
    assert "4 maddeden 3 tanesi sağlandı" in result.explanation


async def test_page_without_any_of_them_scores_zero() -> None:
    result = await evaluate_page(B3(), "<p>Merhaba</p>", None)

    assert result.ratio == 0.0
    assert len(result.findings) == 4


async def test_an_empty_share_tag_does_not_count() -> None:
    html = OG.replace("Başlık", " ") + JSON_LD

    result = await evaluate_page(B3(), html, None)

    assert [f.selector for f in result.findings] == ['meta[property="og:title"]']


async def test_json_ld_that_does_not_parse_does_not_count() -> None:
    html = OG + '<script type="application/ld+json">{"@type": </script>'

    result = await evaluate_page(B3(), html, None)

    assert result.ratio == 0.75
    assert [f.selector for f in result.findings] == [
        'script[type="application/ld+json"]'
    ]
    assert "geçerli JSON değil" in result.findings[0].message
