"""Crawl planning from fake robots.txt, sitemap and page texts; no network."""

from sitescope.core.crawl import (
    build_plan,
    menu_links,
    parse_sitemap,
    robots_allows,
    robots_sitemaps,
    sitemap_pages,
)

BASE = "https://example.test"
START = f"{BASE}/"

HOME = """
<html><body>
  <header><nav>
    <a href="/">Ana sayfa</a>
    <a href="/hakkimizda">Hakkımızda</a>
    <a href="iletisim#form">İletişim</a>
    <a href="https://www.example.test/ozel/panel">Panel</a>
    <a href="https://other.test/">Ortak</a>
    <a href="mailto:bilgi@example.test">E-posta</a>
  </nav></header>
  <main><a href="/blog/yazi-1">Yazı</a></main>
</body></html>
"""

ABOUT = '<nav><a href="/">Ana sayfa</a><a href="/ekip">Ekip</a></nav>'
TEAM = '<nav><a href="/ekip/kurucu">Kurucu</a></nav>'

ROBOTS = f"""
User-agent: *
Disallow: /ozel/

Sitemap: {BASE}/harita.xml
"""

URLSET = f"""<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>{BASE}/</loc></url>
  <url><loc> {BASE}/urunler?a=1&amp;b=2 </loc><lastmod>2020-01-01</lastmod></url>
  <url><loc><![CDATA[{BASE}/ozel/rapor]]></loc></url>
  <url><loc>https://other.test/yabanci</loc></url>
</urlset>
"""

INDEX = f"""<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <sitemap><loc>{BASE}/harita-1.xml</loc></sitemap>
  <sitemap><loc>{BASE}/harita-2.xml</loc></sitemap>
</sitemapindex>
"""


def urlset(*paths: str) -> str:
    return (
        "<urlset>"
        + "".join(f"<url><loc>{BASE}{p}</loc></url>" for p in paths)
        + "</urlset>"
    )


# robots.txt


def test_robots_applies_the_wildcard_group() -> None:
    assert robots_allows(ROBOTS, f"{BASE}/hakkimizda")
    assert not robots_allows(ROBOTS, f"{BASE}/ozel/panel")


def test_robots_prefers_the_sitescope_group_over_the_wildcard() -> None:
    robots = "User-agent: *\nDisallow: /\n\nUser-agent: SiteScope\nDisallow: /gizli\n"
    assert robots_allows(robots, f"{BASE}/hakkimizda")
    assert not robots_allows(robots, f"{BASE}/gizli")


def test_missing_or_empty_robots_allows_everything() -> None:
    assert robots_allows(None, START)
    assert robots_allows("", START)


def test_robots_sitemaps_lists_declared_sitemaps() -> None:
    assert robots_sitemaps(ROBOTS, START) == [f"{BASE}/harita.xml"]


def test_robots_sitemaps_falls_back_to_the_default_location() -> None:
    assert robots_sitemaps(None, f"{BASE}/blog/") == [f"{BASE}/sitemap.xml"]
    assert robots_sitemaps("User-agent: *\nAllow: /\n", START) == [
        f"{BASE}/sitemap.xml"
    ]


# menu links


def test_menu_links_are_same_site_navigation_links_in_document_order() -> None:
    assert menu_links(HOME, START) == [
        START,
        f"{BASE}/hakkimizda",
        f"{BASE}/iletisim",
        "https://www.example.test/ozel/panel",
    ]


def test_menu_links_fall_back_to_all_links_without_navigation() -> None:
    html = '<p><a href="/a">A</a> <a href="/a#ust">A</a> <a href="/b">B</a></p>'
    assert menu_links(html, START) == [f"{BASE}/a", f"{BASE}/b"]


# sitemaps


def test_parse_sitemap_reads_pages_from_a_urlset() -> None:
    pages, children = parse_sitemap(URLSET)
    assert pages == [
        f"{BASE}/",
        f"{BASE}/urunler?a=1&b=2",
        f"{BASE}/ozel/rapor",
        "https://other.test/yabanci",
    ]
    assert children == []


def test_parse_sitemap_reads_children_from_an_index() -> None:
    assert parse_sitemap(INDEX) == (
        [],
        [f"{BASE}/harita-1.xml", f"{BASE}/harita-2.xml"],
    )


def test_parse_sitemap_ignores_text_that_is_not_a_sitemap() -> None:
    assert parse_sitemap("<html><body>404</body></html>") == ([], [])


def test_sitemap_pages_follows_a_nested_index() -> None:
    documents = {
        f"{BASE}/harita.xml": INDEX,
        f"{BASE}/harita-1.xml": urlset("/a", "/b"),
        f"{BASE}/harita-2.xml": urlset("/b", "/c"),
    }
    assert sitemap_pages([f"{BASE}/harita.xml"], documents) == [
        f"{BASE}/a",
        f"{BASE}/b",
        f"{BASE}/c",
    ]


def test_sitemap_pages_skips_documents_that_were_not_fetched() -> None:
    documents = {f"{BASE}/harita.xml": INDEX, f"{BASE}/harita-2.xml": urlset("/c")}
    assert sitemap_pages([f"{BASE}/harita.xml"], documents) == [f"{BASE}/c"]


def test_sitemap_pages_survives_an_index_that_points_at_itself() -> None:
    loop = (
        f"<sitemapindex><sitemap><loc>{BASE}/harita.xml</loc></sitemap></sitemapindex>"
    )
    assert sitemap_pages([f"{BASE}/harita.xml"], {f"{BASE}/harita.xml": loop}) == []


def test_sitemap_pages_stops_at_the_document_limit() -> None:
    documents = {
        f"{BASE}/harita.xml": INDEX,
        f"{BASE}/harita-1.xml": urlset("/a"),
        f"{BASE}/harita-2.xml": urlset("/c"),
    }
    assert sitemap_pages([f"{BASE}/harita.xml"], documents, max_documents=2) == [
        f"{BASE}/a"
    ]


def test_sitemap_pages_stops_at_the_address_limit() -> None:
    documents = {f"{BASE}/harita.xml": urlset("/a", "/b", "/c")}
    assert sitemap_pages([f"{BASE}/harita.xml"], documents, max_urls=2) == [
        f"{BASE}/a",
        f"{BASE}/b",
    ]


# crawl plan


def test_plan_orders_start_then_menu_then_sitemap_and_obeys_robots() -> None:
    plan, note = build_plan(
        START,
        robots_txt=ROBOTS,
        pages_html={START: HOME},
        sitemap_urls=parse_sitemap(URLSET)[0],
        max_pages=10,
    )
    assert plan.pages == [
        START,
        f"{BASE}/hakkimizda",
        f"{BASE}/iletisim",
        f"{BASE}/urunler?a=1&b=2",
    ]
    assert plan.robots_txt == ROBOTS
    assert note is None


def test_plan_follows_menu_links_to_depth_two_only() -> None:
    plan, _ = build_plan(
        START,
        robots_txt=None,
        pages_html={
            START: '<nav><a href="/hakkimizda">Hakkımızda</a></nav>',
            f"{BASE}/hakkimizda": ABOUT,
            f"{BASE}/ekip": TEAM,
        },
        sitemap_urls=[f"{BASE}/harita-sayfasi"],
        max_pages=10,
    )
    assert plan.pages == [
        START,
        f"{BASE}/hakkimizda",
        f"{BASE}/ekip",
        f"{BASE}/harita-sayfasi",
    ]


def test_plan_is_cut_at_the_page_limit() -> None:
    plan, note = build_plan(
        START,
        robots_txt=None,
        pages_html={START: HOME},
        sitemap_urls=[f"{BASE}/urunler"],
        max_pages=2,
    )
    assert plan.pages == [START, f"{BASE}/hakkimizda"]
    assert note is None


def test_plan_normalises_the_start_address() -> None:
    plan, _ = build_plan(
        "https://example.test",
        robots_txt=None,
        pages_html={},
        sitemap_urls=[],
        max_pages=5,
    )
    assert plan.pages == [START]


def test_plan_is_empty_with_a_note_when_robots_forbids_everything() -> None:
    robots = "User-agent: *\nDisallow: /\n"
    plan, note = build_plan(
        START,
        robots_txt=robots,
        pages_html={START: HOME},
        sitemap_urls=[f"{BASE}/urunler"],
        max_pages=10,
    )
    assert plan.pages == []
    assert plan.robots_txt == robots
    assert note is not None
    assert "robots.txt" in note


def test_plan_skips_a_forbidden_start_page_but_keeps_allowed_pages() -> None:
    plan, note = build_plan(
        START,
        robots_txt="User-agent: *\nAllow: /hakkimizda\nDisallow: /\n",
        pages_html={START: HOME},
        sitemap_urls=[],
        max_pages=10,
    )
    assert plan.pages == [f"{BASE}/hakkimizda"]
    assert note is None


# fixed page list


def test_previous_list_is_reused_instead_of_discovering() -> None:
    previous = [START, f"{BASE}/eski-sayfa"]
    plan, note = build_plan(
        START,
        robots_txt=None,
        pages_html={START: HOME},
        sitemap_urls=[f"{BASE}/urunler"],
        max_pages=10,
        previous=previous,
    )
    assert plan.pages == previous
    assert note is None


def test_rediscover_ignores_the_previous_list() -> None:
    plan, _ = build_plan(
        START,
        robots_txt=None,
        pages_html={START: HOME},
        sitemap_urls=[],
        max_pages=2,
        previous=[START, f"{BASE}/eski-sayfa"],
        rediscover=True,
    )
    assert plan.pages == [START, f"{BASE}/hakkimizda"]


def test_previous_list_still_obeys_robots_and_the_page_limit() -> None:
    plan, _ = build_plan(
        START,
        robots_txt=ROBOTS,
        pages_html={},
        sitemap_urls=[],
        max_pages=2,
        previous=[START, f"{BASE}/ozel/panel", f"{BASE}/a", f"{BASE}/b"],
    )
    assert plan.pages == [START, f"{BASE}/a"]
