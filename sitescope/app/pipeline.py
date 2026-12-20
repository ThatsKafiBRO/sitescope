"""Audit pipeline: discovery, pages collected in order, page rules, then site rules.

| Situation | Outcome |
|---|---|
| The start page does not open | the audit fails (AuditFailed) |
| A sub page does not open | it is skipped and marked; the others go on |
| A page is a bot protection page | the audit stops with the explanation |
| robots.txt forbids every page | the audit stops with the explanation |
| One rule raises | that rule is marked "error"; the others go on |
"""

import logging
import traceback
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass
from urllib.parse import urljoin

from pydantic import JsonValue

from sitescope.core import crawl
from sitescope.core.models import (
    Category,
    CrawlPlan,
    PageSnapshot,
    RuleResult,
    SiteSnapshot,
)
from sitescope.core.rules import registry
from sitescope.core.rules.base import Need, Rule, RuleContext
from sitescope.core.urlguard import normalize
from sitescope.ports.browser import Browser, BrowserSession
from sitescope.ports.http import Http

logger = logging.getLogger(__name__)

_NO_PARAMS: Mapping[str, Mapping[str, JsonValue]] = {}

_START_PAGE_FAILED = "Başlangıç sayfası açılamadı."
_PAGE_SKIPPED = "Sayfa açılamadı; denetim dışında bırakıldı."

# Snapshot fields that only the rules declaring the need read.
_NEEDED_FOR = {
    "axe_violations": Need.AXE,
    "perf": Need.PERF,
    "resources": Need.RESOURCES,
}


class AuditFailed(Exception):
    """The audit cannot go on; the message is the explanation shown to the user."""


@dataclass(frozen=True)
class PageOutcome:
    """One planned page: its page rule results, or why it was skipped."""

    url: str
    results: list[RuleResult]
    skipped: str | None = None


@dataclass(frozen=True)
class SiteAudit:
    plan: CrawlPlan
    snapshot: SiteSnapshot  # the pages that opened, in plan order
    pages: list[PageOutcome]  # every planned page, in plan order
    site_results: list[RuleResult]


OnPage = Callable[[PageOutcome], Awaitable[None]]


async def audit_site(
    start_url: str,
    categories: Iterable[Category],
    *,
    browser: Browser,
    http: Http,
    max_pages: int,
    max_text_bytes: int,
    params: Mapping[str, Mapping[str, JsonValue]] = _NO_PARAMS,
    on_page: OnPage | None = None,
) -> SiteAudit:
    """Discover the pages, open them one by one and judge each as it arrives.

    Page rules run right after their page is collected and ``on_page`` is awaited with
    the outcome; site rules run once after the last page. Only what the rules of the
    selected categories need is collected. ``max_text_bytes`` bounds robots.txt and each
    sitemap. ValueError when the address is not plain http(s); AuditFailed as in the
    module table.
    """
    registry.load_rules()
    categories = list(categories)
    needs = registry.needs_for(categories)
    page_rules = registry.select(categories, "page")
    site_rules = registry.select(categories, "site")
    site = normalize(start_url)

    robots = await http.get_text(urljoin(site.start_url, "/robots.txt"), max_text_bytes)
    robots_txt = robots.text if robots and robots.status == 200 else None
    # Scope narrows collection: without a rule that needs links the sitemap is not read.
    sitemap_urls = (
        await _read_sitemaps(http, robots_txt, site.start_url, max_text_bytes)
        if Need.LINKS in needs
        else None
    )

    session = await browser.open_context()
    try:
        start = None
        if crawl.robots_allows(robots_txt, site.start_url):
            start = await _open(browser, session, site.start_url, needs, start=True)
        # shortcut: links are followed from the start page only, because a deeper level
        # means opening pages before the plan exists; upgrade if menus prove too shallow.
        plan, note = crawl.build_plan(
            site.start_url,
            robots_txt=robots_txt,
            pages_html={start.url: start.html} if start else {},
            sitemap_urls=sitemap_urls or [],
            max_pages=max_pages,
        )
        if note:
            raise AuditFailed(note)

        collected: list[PageSnapshot] = []
        outcomes: list[PageOutcome] = []
        snapshot = SiteSnapshot(site=site, pages=[], sitemap_urls=sitemap_urls)
        for url in plan.pages:  # one at a time: parallel visits would skew measurements
            if start and url == site.start_url:
                page: PageSnapshot | None = start
            else:
                page = await _open(browser, session, url, needs, start=False)
            if page is None:
                outcome = PageOutcome(url=url, results=[], skipped=_PAGE_SKIPPED)
            else:
                collected.append(page)
                snapshot = SiteSnapshot(
                    site=site, pages=collected, sitemap_urls=sitemap_urls
                )
                outcome = PageOutcome(
                    url=url,
                    results=[
                        await _evaluate(rule, snapshot, page, params)
                        for rule in page_rules
                    ],
                )
            outcomes.append(outcome)
            if on_page:
                await on_page(outcome)
    finally:
        await browser.close_context(session)

    if not collected:
        raise AuditFailed(_START_PAGE_FAILED)
    return SiteAudit(
        plan=plan,
        snapshot=snapshot,
        pages=outcomes,
        site_results=[
            await _evaluate(rule, snapshot, None, params) for rule in site_rules
        ],
    )


async def _read_sitemaps(
    http: Http, robots_txt: str | None, start_url: str, max_bytes: int
) -> list[str]:
    roots = crawl.robots_sitemaps(robots_txt, start_url)
    documents: dict[str, str] = {}
    queue = list(roots)
    while queue and len(documents) < crawl.MAX_SITEMAP_DOCUMENTS:
        url = queue.pop(0)
        if url in documents:
            continue
        fetched = await http.get_text(url, max_bytes)
        documents[url] = fetched.text if fetched and fetched.status == 200 else ""
        queue += crawl.parse_sitemap(documents[url])[1]
    return crawl.sitemap_pages(roots, documents)


async def _open(
    browser: Browser,
    session: BrowserSession,
    url: str,
    needs: frozenset[Need],
    *,
    start: bool,
) -> PageSnapshot | None:
    """The page's snapshot narrowed to the needs; None for a sub page that did not open."""
    try:
        page = await browser.snapshot(session, url)
    except PermissionError as error:  # bot protection: the site said no to audits
        raise AuditFailed(str(error)) from error
    except Exception as error:  # one broken page must not stop the audit
        logger.warning("page did not open: url=%s error=%s", url, type(error).__name__)
        if start:
            raise AuditFailed(_START_PAGE_FAILED) from error
        return None
    # shortcut: the Browser port takes no needs, so the adapter still collects these and
    # they are dropped here; pass the needs down once the port accepts them.
    unneeded = {field: None for field, need in _NEEDED_FOR.items() if need not in needs}
    return page.model_copy(update=unneeded)


async def run_rules(
    snapshot: SiteSnapshot,
    categories: Iterable[Category],
    params: Mapping[str, Mapping[str, JsonValue]] = _NO_PARAMS,
) -> list[RuleResult]:
    """Page rules on every page in order, then site rules once.

    `params` holds the profile's rule parameters keyed by rule id.
    """
    registry.load_rules()
    categories = list(categories)
    page_rules = registry.select(categories, "page")
    site_rules = registry.select(categories, "site")

    results = [
        await _evaluate(rule, snapshot, page, params)
        for page in snapshot.pages
        for rule in page_rules
    ]
    results += [await _evaluate(rule, snapshot, None, params) for rule in site_rules]
    return results


async def _evaluate(
    rule: Rule,
    snapshot: SiteSnapshot,
    page: PageSnapshot | None,
    params: Mapping[str, Mapping[str, JsonValue]],
) -> RuleResult:
    try:
        return await rule.evaluate(
            RuleContext(site=snapshot, page=page, params=params.get(rule.id, {}))
        )
    except Exception as exc:  # noqa: BLE001 - one broken rule must not stop the audit
        # Frames only: the exception message may quote page text.
        logger.error(
            "rule %s failed with %s\n%s",
            rule.id,
            type(exc).__name__,
            "".join(traceback.format_tb(exc.__traceback__)),
        )
        return RuleResult(
            rule_id=rule.id,
            page_url=page.url if page else None,
            status="error",
            ratio=None,
            measured={},
            explanation=f"Kural çalışırken hata oluştu ({type(exc).__name__}).",
            findings=[],
        )
