"""Audit pipeline: discovery, pages collected in order, page rules, site rules, then
the AI step.

| Situation | Outcome |
|---|---|
| The start page does not open | the audit fails (AuditFailed) |
| A sub page does not open | it is skipped and marked; the others go on |
| A page is a bot protection page | the audit stops with the explanation |
| robots.txt forbids every page | the audit stops with the explanation |
| One rule raises | that rule is marked "error"; the others go on |
| The audit time limit passes | the pages not yet opened are skipped and marked |
| No AI answer for a page | its AI rules are not applicable; the others go on |
| The AI step fails, or the time limit passed before it | every AI rule is not applicable |

The AI is asked once, after the site rules, about every collected page together: the
reviewer sends the pages in groups, so the calls of an audit do not grow with each
page and a free quota counted in requests lasts for more audits.

Scope narrows collection, because every rule declares the data it needs:

| Category left out | Work skipped |
|---|---|
| Accessibility | running axe on the pages, and the focus walk |
| SEO | reading the sitemap and the link check |
| Performance | the PageSpeed calls |
"""

import logging
import time
import traceback
import uuid
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Literal
from urllib.parse import urljoin

from pydantic import JsonValue

from sitescope.core import crawl
from sitescope.core.models import (
    AuditRequest,
    Category,
    CollectionNote,
    CrawlPlan,
    LinkCheck,
    PageSnapshot,
    PerfMetrics,
    Probes,
    RuleResult,
    SiteSnapshot,
    Viewport,
)
from sitescope.core.rules import registry
from sitescope.core.rules.base import Need, Rule, RuleContext
from sitescope.core.urlguard import normalize
from sitescope.ports.browser import Browser, BrowserSession
from sitescope.ports.http import Http
from sitescope.ports.perflab import PerfLab

logger = logging.getLogger(__name__)

_NO_PARAMS: Mapping[str, Mapping[str, JsonValue]] = {}

_START_PAGE_FAILED = "Başlangıç sayfası açılamadı."
_PAGE_SKIPPED = "Sayfa açılamadı; denetim dışında bırakıldı."
_OUT_OF_TIME = "Süre sınırı doldu; sayfa denetim dışında bırakıldı."
_NOTES: dict[CollectionNote, str] = {
    "partial_load": (
        "Sayfa süre sınırında tam yüklenmedi; o ana kadar toplanan veriyle puanlandı."
    ),
    "consent_not_dismissed": (
        "Çerez onay penceresi kapatılamadı; sayfa pencere açıkken toplandı."
    ),
}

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
    # What went short while the page was collected, as shown to the user.
    notes: tuple[str, ...] = ()


@dataclass(frozen=True)
class SiteAudit:
    plan: CrawlPlan
    snapshot: SiteSnapshot  # the pages that opened, in plan order
    pages: list[PageOutcome]  # every planned page, in plan order
    site_results: list[RuleResult]


OnPage = Callable[[PageOutcome], Awaitable[None]]
# Awaited with each site rule result and, later, each AI rule result of a page.
OnRule = Callable[[RuleResult], Awaitable[None]]
# Probes the internal links of the collected pages; wired in the composition root.
LinkChecker = Callable[[Sequence[PageSnapshot]], Awaitable[list[LinkCheck]]]

# Probes the site once over plain HTTP, from its start address; wired there too.
SiteProber = Callable[[str], Awaitable[Probes]]

# Asks the AI about the collected pages together: for each page, in the same order,
# its answers keyed by task name, a task without an answer left out. Wired in the
# composition root like the two above.
SiteReviewer = Callable[
    [Sequence[PageSnapshot]], Awaitable[Sequence[Mapping[str, JsonValue]]]
]

ViewportChoice = Literal["mobile", "desktop", "both"]


@dataclass(frozen=True)
class AuditGroup:
    """The audits one request starts; quotas count the whole group as one audit."""

    id: str | None  # shared by the two linked audits of "both"; None for a single one
    requests: list[AuditRequest]


def linked_audits(
    url: str, categories: Iterable[Category], viewport: ViewportChoice
) -> AuditGroup:
    """One audit per viewport: "both" is two linked audits, each with its own result."""
    categories = list(categories)
    if viewport != "both":
        request = AuditRequest(url=url, categories=categories, viewport=viewport)
        return AuditGroup(id=None, requests=[request])
    views: tuple[Viewport, ...] = ("mobile", "desktop")
    group_id = str(uuid.uuid4())
    return AuditGroup(
        id=group_id,
        requests=[
            AuditRequest(
                url=url, categories=categories, viewport=view, group_id=group_id
            )
            for view in views
        ],
    )


def audit_time_limit(pages: int, *, page_timeout: float, cap: float | None) -> float:
    """Time limit of one audit: the page limit for every page, up to the cap.

    ``cap`` is None for an account without an upper limit. "Both viewports" is two
    audits, each with this limit, so its total is double.
    """
    limit = pages * page_timeout
    return limit if cap is None else min(limit, cap)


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
    on_rule: OnRule | None = None,
    viewport: Viewport = "mobile",
    perflab: PerfLab | None = None,
    check_links: LinkChecker | None = None,
    probe: SiteProber | None = None,
    review: SiteReviewer | None = None,
    time_limit_seconds: float | None = None,
    clock: Callable[[], float] = time.monotonic,
    previous: list[str] | None = None,
) -> SiteAudit:
    """Discover the pages, open them one by one and judge each as it arrives.

    Page rules run right after their page is collected and ``on_page`` is awaited with
    the outcome; site rules run once after the last page and ``on_rule`` is awaited
    with each result. Only what the rules of the
    selected categories need is collected, as in the module table: ``perflab`` measures
    the planned pages in the chosen viewport, which is also the screen the pages open
    in and what the mobile rule is told, and ``check_links`` probes the internal
    links and ``probe`` asks the site its three questions only when a selected rule
    reads them. ``review`` asks the AI about the collected pages once the site rules
    are done, again only when a selected rule reads the answers; they reach the AI
    rules in the context, and ``on_rule`` is awaited with each of their results,
    which join the page's outcome. ``max_text_bytes`` bounds robots.txt and
    each sitemap. Once ``time_limit_seconds`` have passed no further page is opened.
    ``previous`` is the page list kept from the site's first audit; it is audited
    again instead of a newly discovered one.
    ValueError when the address is not plain http(s); AuditFailed as in the
    module table.
    """
    registry.load_rules()
    categories = list(categories)
    needs = registry.needs_for(categories)
    page_rules = registry.select(categories, "page")
    # The AI rules wait for the answers; a page is first judged by its code rules.
    ai_rules = [rule for rule in page_rules if Need.LLM in rule.needs]
    code_rules = [rule for rule in page_rules if Need.LLM not in rule.needs]
    site_rules = registry.select(categories, "site")
    site = normalize(start_url)
    started = clock()
    # The mobile rule scores only its tag in a desktop audit.
    params = {**params, "B4": {**params.get("B4", {}), "viewport": viewport}}

    robots = await http.get_text(urljoin(site.start_url, "/robots.txt"), max_text_bytes)
    robots_txt = robots.text if robots and robots.status == 200 else None
    robots_txt_found = robots.status == 200 if robots else None
    # Scope narrows collection: without a rule that needs links the sitemap is not read.
    sitemap_urls = (
        await _read_sitemaps(http, robots_txt, site.start_url, max_text_bytes)
        if Need.LINKS in needs
        else None
    )

    session = await browser.open_context(viewport, needs)
    try:
        start = None
        if crawl.robots_allows(robots_txt, site.start_url):
            start = await _open(browser, session, site.start_url, needs, start=True)
        html = {start.url: start.html} if start else {}
        # The second level is read from the first level's pages. They are opened here
        # only when the limit leaves room for more, and reused below: one visit each.
        early: dict[str, PageSnapshot | None] = {}
        if start and not previous:
            menu, _ = crawl.build_plan(
                site.start_url,
                robots_txt=robots_txt,
                pages_html=html,
                sitemap_urls=[],
                max_pages=max_pages,
            )
            for url in menu.pages if len(menu.pages) < max_pages else []:
                if url == site.start_url or _out_of_time(
                    time_limit_seconds, clock() - started
                ):
                    continue
                early[url] = opened = await _open(
                    browser, session, url, needs, start=False
                )
                if opened:
                    html[url] = opened.html
        plan, note = crawl.build_plan(
            site.start_url,
            robots_txt=robots_txt,
            pages_html=html,
            sitemap_urls=sitemap_urls or [],
            max_pages=max_pages,
            previous=previous,
        )
        if note:
            raise AuditFailed(note)

        # shortcut: measured before the pages, not beside them, so the timing rules
        # score together with their page; run both at once when late results can be
        # published.
        pagespeed: dict[str, PerfMetrics] = {}
        if perflab and Need.PERF in needs:
            before = clock()
            pagespeed = await perflab.measure(plan.pages, viewport)
            # The limit is for opening pages; the service's time is not theirs.
            started += clock() - before

        collected: list[PageSnapshot] = []
        outcomes: list[PageOutcome] = []
        snapshot = SiteSnapshot(
            site=site,
            pages=[],
            sitemap_urls=sitemap_urls,
            robots_txt_found=robots_txt_found,
        )
        for url in plan.pages:  # one at a time: parallel visits would skew measurements
            skipped = _PAGE_SKIPPED
            if start and url == site.start_url:
                page: PageSnapshot | None = start
            elif url in early:
                page = early[url]
            elif _out_of_time(time_limit_seconds, clock() - started):
                page, skipped = None, _OUT_OF_TIME
            else:
                page = await _open(browser, session, url, needs, start=False)
            if page is None:
                outcome = PageOutcome(url=url, results=[], skipped=skipped)
            else:
                collected.append(page)
                snapshot = SiteSnapshot(
                    site=site,
                    pages=collected,
                    sitemap_urls=sitemap_urls,
                    robots_txt_found=robots_txt_found,
                    pagespeed=pagespeed,
                )
                outcome = PageOutcome(
                    url=url,
                    results=[
                        await _evaluate(rule, snapshot, page, params)
                        for rule in code_rules
                    ],
                    notes=tuple(_NOTES[note] for note in page.notes),
                )
            outcomes.append(outcome)
            if on_page:
                await on_page(outcome)
    finally:
        await browser.close_context(session)

    if not collected:
        raise AuditFailed(_START_PAGE_FAILED)
    if check_links and Need.LINKS in needs:
        snapshot = snapshot.model_copy(
            update={"link_checks": await check_links(collected)}
        )
    if probe and Need.PROBES in needs:
        snapshot = snapshot.model_copy(update={"probes": await probe(site.start_url)})
    site_results = []
    for rule in site_rules:
        site_results.append(result := await _evaluate(rule, snapshot, None, params))
        if on_rule:
            await on_rule(result)

    if ai_rules:
        answers = None
        # Out of time, the pages keep their code rules and no model is asked.
        if review and not _out_of_time(time_limit_seconds, clock() - started):
            answers = await _review(review, collected)
        ai = dict(zip((page.url for page in collected), answers or [], strict=False))
        by_url = {page.url: page for page in collected}
        order = [rule.id for rule in page_rules]
        for number, outcome in enumerate(outcomes):
            if outcome.url not in by_url:
                continue
            results = list(outcome.results)
            for rule in ai_rules:
                result = await _evaluate(
                    rule, snapshot, by_url[outcome.url], params, ai.get(outcome.url)
                )
                results.append(result)
                if on_rule:
                    await on_rule(result)
            results.sort(key=lambda result: order.index(result.rule_id))
            outcomes[number] = replace(outcome, results=results)
    return SiteAudit(
        plan=plan, snapshot=snapshot, pages=outcomes, site_results=site_results
    )


def _out_of_time(limit: float | None, elapsed: float) -> bool:
    return limit is not None and elapsed >= limit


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
    # The browser was told the needs and leaves out the accessibility scan on its own;
    # what it collects all the same is dropped here.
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


async def _review(
    review: SiteReviewer, pages: Sequence[PageSnapshot]
) -> Sequence[Mapping[str, JsonValue]] | None:
    try:
        return await review(pages)
    except Exception as exc:  # noqa: BLE001 - a failing AI step must not stop the audit
        # The type only: the message may quote page text.
        logger.error("AI review failed with %s", type(exc).__name__)
        return None


async def _evaluate(
    rule: Rule,
    snapshot: SiteSnapshot,
    page: PageSnapshot | None,
    params: Mapping[str, Mapping[str, JsonValue]],
    ai: Mapping[str, JsonValue] | None = None,
) -> RuleResult:
    try:
        return await rule.evaluate(
            RuleContext(site=snapshot, page=page, params=params.get(rule.id, {}), ai=ai)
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
