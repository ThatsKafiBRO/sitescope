"""Discovery: robots.txt rules, sitemap parsing and the crawl plan. Pure: texts in, plan out.

The caller fetches robots.txt, the sitemaps and the pages; nothing here touches the network.
"""

import re
from collections.abc import Iterable, Mapping
from html import unescape
from urllib.parse import urljoin
from urllib.robotparser import RobotFileParser

from selectolax.lexbor import LexborHTMLParser

from sitescope.core.models import CrawlPlan, SiteRef
from sitescope.core.urlguard import normalize

USER_AGENT = "SiteScope"
MAX_DEPTH = 2  # links followed from the start page, from the architecture document
# Starting values, not measured: enough for a small site, small enough to bound the work.
MAX_SITEMAP_DOCUMENTS = 10
MAX_SITEMAP_URLS = 1000

_MENU = "nav a[href], header a[href], [role=navigation] a[href]"
# Sitemaps are untrusted XML: a linear pattern instead of an XML parser, so entities never expand.
_LOC = re.compile(
    r"<loc>\s*(?:<!\[CDATA\[)?\s*([^<>\s]+?)\s*(?:\]\]>)?\s*</loc>", re.IGNORECASE
)
_ROBOTS_NOTE = "robots.txt bu sitedeki hiçbir sayfanın denetlenmesine izin vermiyor."


def _robots(robots_txt: str | None) -> RobotFileParser | None:
    if robots_txt is None:
        return None
    parser = RobotFileParser()
    parser.parse(robots_txt.splitlines())
    return parser


def robots_allows(robots_txt: str | None, url: str) -> bool:
    """Whether robots.txt lets SiteScope visit the address; a missing file allows everything."""
    parser = _robots(robots_txt)
    return parser is None or parser.can_fetch(USER_AGENT, url)


def robots_sitemaps(robots_txt: str | None, start_url: str) -> list[str]:
    """Sitemap addresses robots.txt declares, or the default location when it names none."""
    parser = _robots(robots_txt)
    declared = parser.site_maps() if parser else None
    return declared or [urljoin(start_url, "/sitemap.xml")]


def _canonical(url: str, base: str | None = None) -> SiteRef | None:
    try:
        return normalize(urljoin(base, url) if base else url)
    except ValueError:
        return None


def _unique(urls: Iterable[str]) -> list[str]:
    return list(dict.fromkeys(urls))


def menu_links(html: str, base_url: str) -> list[str]:
    """Same-site links of the page's navigation, in document order, without fragments.

    A page without a navigation area gives all of its same-site links.
    """
    host = normalize(base_url).host
    tree = LexborHTMLParser(html)
    anchors = tree.css(_MENU) or tree.css("a[href]")
    links = (_canonical(a.attributes.get("href") or "", base_url) for a in anchors)
    return _unique(link.start_url for link in links if link and link.host == host)


def parse_sitemap(xml: str) -> tuple[list[str], list[str]]:
    """Return (page addresses, child sitemap addresses) of one sitemap or sitemap index."""
    locs = [unescape(loc) for loc in _LOC.findall(xml)]
    return ([], locs) if "<sitemapindex" in xml.lower() else (locs, [])


def sitemap_pages(
    roots: list[str],
    documents: Mapping[str, str],
    *,
    max_documents: int = MAX_SITEMAP_DOCUMENTS,
    max_urls: int = MAX_SITEMAP_URLS,
) -> list[str]:
    """Page addresses of the fetched sitemaps, following nested indexes within the limits.

    ``documents`` maps a sitemap address to its text; addresses that are missing are skipped.
    """
    pages: list[str] = []
    queue = list(roots)
    seen: set[str] = set()
    while queue and len(seen) < max_documents:
        url = queue.pop(0)
        if url in seen or url not in documents:
            continue
        seen.add(url)
        found, children = parse_sitemap(documents[url])
        pages += found
        queue += children
    return _unique(pages)[:max_urls]


def build_plan(
    start_url: str,
    *,
    robots_txt: str | None,
    pages_html: Mapping[str, str],
    sitemap_urls: list[str],
    max_pages: int | None,
    previous: list[str] | None = None,
    rediscover: bool = False,
) -> tuple[CrawlPlan, str | None]:
    """Build the ordered page list: start page, menu links, then sitemap pages.

    ``pages_html`` holds the HTML of the pages fetched so far, keyed by address; links are
    followed from the start page to MAX_DEPTH through the pages present in it. A ``previous``
    list is reused as is (the page list of a site stays fixed) unless ``rediscover`` is set.
    Pages robots.txt forbids are dropped and the list is cut at ``max_pages``, the page
    limit of the account; None is an account without one. The second value explains an
    empty plan.
    """
    site = normalize(start_url)
    if previous and not rediscover:
        candidates = previous
    else:
        html = {
            c.start_url: text
            for url, text in pages_html.items()
            if (c := _canonical(url))
        }
        candidates = frontier = [site.start_url]
        for _ in range(MAX_DEPTH):
            found = (
                link
                for page in frontier
                if page in html
                for link in menu_links(html[page], page)
            )
            frontier = [link for link in _unique(found) if link not in candidates]
            candidates = candidates + frontier
        in_sitemap = (_canonical(url) for url in sitemap_urls)
        candidates = candidates + [
            c.start_url for c in in_sitemap if c and c.host == site.host
        ]
    robots = _robots(robots_txt)
    allowed = [
        url
        for url in _unique(candidates)
        if robots is None or robots.can_fetch(USER_AGENT, url)
    ]
    plan = CrawlPlan(pages=allowed[:max_pages], robots_txt=robots_txt)
    return plan, None if allowed else _ROBOTS_NOTE


def plan_time_limit(
    plan: CrawlPlan, *, page_timeout: float, cap: float | None
) -> float:
    """Seconds one audit of the plan may take: the page limit for every planned page.

    The page limit of the account bounds the plan, so it bounds the time as well; ``cap``
    is the account's upper limit and None for an account without one. "Both viewports"
    is two audits, each with this limit.
    """
    limit = len(plan.pages) * page_timeout
    return limit if cap is None else min(limit, cap)
