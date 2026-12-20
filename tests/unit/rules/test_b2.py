"""B2: crawlability as five items; the fifth is the broken internal link ratio."""

import pytest
from rule_pages import URL, evaluate_site, page_snapshot, site_page

from sitescope.core.models import LinkCheck
from sitescope.core.rules import registry
from sitescope.core.rules.b2 import B2
from sitescope.core.rules.base import Need

SITEMAP = [URL]
CANONICAL = f'<html><head><link rel="canonical" href="{URL}"></head></html>'
GOOD = page_snapshot(URL, CANONICAL)


def _links(total: int, broken: int) -> list[LinkCheck]:
    return [
        LinkCheck(url=f"{URL}{n}", status=404 if n < broken else 200)
        for n in range(total)
    ]


def test_b2_registers_as_a_site_rule_of_the_seo_category() -> None:
    registry.load_rules()

    assert "B2" in [rule.id for rule in registry.select(["B"], "site")]
    assert B2.needs == frozenset({Need.DOM, Need.HEADERS, Need.LINKS})


async def test_good_site_satisfies_every_measured_item() -> None:
    page = page_snapshot(URL, site_page("good"))

    result = await evaluate_site(
        B2(), [page], SITEMAP, _links(4, 0), robots_txt_found=True
    )

    assert result.rule_id == "B2"
    assert result.page_url is None
    assert result.status == "scored"
    assert result.ratio == 1.0
    assert result.findings == []
    assert result.measured["items_total"] == 5
    assert result.measured["items_measured"] == 5
    assert "robots.txt: sağlandı" in result.explanation


async def test_a_site_without_robots_txt_loses_that_item_with_evidence() -> None:
    result = await evaluate_site(
        B2(), [GOOD], SITEMAP, _links(4, 0), robots_txt_found=False
    )

    assert result.ratio == pytest.approx(4 / 5)
    assert "robots.txt: sağlanmadı" in result.explanation
    assert [(f.page_url, f.resource_url) for f in result.findings] == [
        (URL, f"{URL}robots.txt")
    ]


async def test_robots_txt_that_was_not_asked_for_leaves_the_count() -> None:
    result = await evaluate_site(B2(), [GOOD], SITEMAP, _links(4, 0))

    assert result.ratio == 1.0
    assert result.measured["items_measured"] == 4
    assert "robots.txt: ölçülemedi" in result.explanation


async def test_flawed_site_fails_each_item_with_evidence() -> None:
    pages = [
        page_snapshot(URL, "<html><head></head></html>"),
        page_snapshot(
            f"{URL}gizli",
            '<head><link rel="canonical" href="/gizli">'
            '<meta name="robots" content="NOINDEX, follow"></head>',
        ),
    ]

    result = await evaluate_site(B2(), pages, [], _links(20, 1))

    # sitemap 0, canonical 0, noindex 0, links 5 % broken = 0.5; four measured items
    assert result.ratio == pytest.approx(0.125)
    assert result.measured["broken_links"] == 1
    assert result.measured["links_checked"] == 20
    assert [
        (f.page_url, f.selector, f.header, f.resource_url) for f in result.findings
    ] == [
        (URL, None, None, f"{URL}sitemap.xml"),
        (URL, "link[rel=canonical]", None, None),
        (f"{URL}gizli", "meta[name=robots]", None, None),
        (URL, None, None, f"{URL}0"),
    ]
    # The calculation shows the measured value next to its limits.
    assert "20 bağlantının 1 tanesi kırık (%5" in result.explanation
    assert "%0 tam puan, %10 ve üstü sıfır" in result.explanation


@pytest.mark.parametrize(
    ("total", "broken", "value"),
    [(50, 0, 1.0), (50, 1, 0.8), (50, 5, 0.0), (50, 25, 0.0), (0, 0, 1.0)],
)
async def test_broken_link_ratio_scales_between_the_profile_thresholds(
    total: int, broken: int, value: float
) -> None:
    result = await evaluate_site(B2(), [GOOD], SITEMAP, _links(total, broken))

    assert result.ratio == pytest.approx((3 + value) / 4)


async def test_a_link_without_a_response_is_broken() -> None:
    links = [
        LinkCheck(url=f"{URL}a", status=None),
        LinkCheck(url=f"{URL}b", status=301),
    ]

    result = await evaluate_site(B2(), [GOOD], SITEMAP, links)

    assert [f.resource_url for f in result.findings] == [f"{URL}a"]
    assert "yanıt yok" in result.findings[0].message


async def test_noindex_in_the_response_header_counts() -> None:
    page = page_snapshot(URL, CANONICAL, {"x-robots-tag": "noindex"})

    result = await evaluate_site(B2(), [page], SITEMAP, [])

    assert result.ratio == pytest.approx(3 / 4)
    assert [f.header for f in result.findings] == ["X-Robots-Tag"]


@pytest.mark.parametrize(
    ("content", "blocked"),
    [
        ("noindex", True),
        ("none", True),  # noindex and nofollow
        ("index, follow", False),
        ("max-image-preview:none", False),  # a preview limit, not noindex
    ],
)
async def test_only_noindex_directives_close_a_page(
    content: str, blocked: bool
) -> None:
    html = CANONICAL.replace(
        "<head>", f'<head><meta name="robots" content="{content}">'
    )

    result = await evaluate_site(B2(), [page_snapshot(URL, html)], SITEMAP, [])

    assert (result.ratio != 1.0) is blocked


async def test_items_nothing_collected_for_leave_the_count() -> None:
    result = await evaluate_site(B2(), [GOOD])  # no sitemap read, no links checked

    assert result.status == "scored"
    assert result.ratio == 1.0
    assert result.measured["items_measured"] == 2
    assert "site haritası: ölçülemedi" in result.explanation
    assert "kırık iç bağlantı: ölçülemedi" in result.explanation


async def test_rule_is_not_applicable_when_nothing_was_measured() -> None:
    result = await evaluate_site(B2(), [])

    assert result.status == "not_applicable"
    assert result.ratio is None
    assert result.findings == []
