"""The result cache, and scope and viewport in the audit line."""

from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from sitescope.adapters.http.fake import FakeHttp
from sitescope.app.cache import AuditCache, CacheKey
from sitescope.app.pipeline import audit_site, linked_audits
from sitescope.core.models import (
    AuditRequest,
    AuditResult,
    Category,
    CrawlPlan,
    Finding,
    LinkCheck,
    PageSnapshot,
    PerfMetrics,
    RuleExplanation,
    RuleResult,
    SiteRef,
    Viewport,
)
from sitescope.core.profile import load_profile
from sitescope.core.rules import registry
from sitescope.core.rules.base import Need, RuleContext, Scope
from sitescope.core.scoring import build_scorecard
from sitescope.ports.browser import BrowserSession

HOME = "https://example.com/"
ABOUT = "https://example.com/hakkinda"
SITE = SiteRef(host="example.com", start_url=HOME)
PROFILE = load_profile()
VERSIONS = {"engine": "1.0.0", "profile": "default"}
START = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


def _rule_result(rule_id: str, page_url: str | None, ratio: float) -> RuleResult:
    finding = Finding(
        rule_id=rule_id,
        severity="minor",
        page_url=page_url or HOME,
        message="fake",
        selector="img",
    )
    return RuleResult(
        rule_id=rule_id,
        page_url=page_url,
        status="scored",
        ratio=ratio,
        measured={},
        explanation="fake",
        findings=[finding],
    )


RESULTS = [
    _rule_result("A1", HOME, 1.0),
    _rule_result("B1", HOME, 0.5),
    _rule_result("A1", ABOUT, 0.0),
    _rule_result("D1", None, 1.0),
]


def _audit(categories: list[Category]) -> tuple[AuditResult, list[RuleResult]]:
    results = [r for r in RESULTS if r.rule_id[0] in categories]
    result = AuditResult(
        request=AuditRequest(url=HOME, categories=categories, viewport="mobile"),
        site=SITE,
        plan=CrawlPlan(pages=[HOME, ABOUT]),
        scorecard=build_scorecard(results, PROFILE, HOME),
        findings=[f for r in results for f in r.findings],
        explanations=[
            RuleExplanation(
                rule_id=r.rule_id, page_url=r.page_url, explanation=r.explanation
            )
            for r in results
        ],
        versions=VERSIONS,
    )
    return result, results


def _key(
    categories: Sequence[Category],
    *,
    pages: Sequence[str] = (HOME, ABOUT),
    viewport: Viewport = "mobile",
    profile: str = "default",
    engine: str = "1.0.0",
) -> CacheKey:
    return CacheKey(
        host="example.com",
        pages=tuple(pages),
        categories=frozenset(categories),
        viewport=viewport,
        profile=profile,
        engine=engine,
    )


class Clock:
    def __init__(self) -> None:
        self.now = START

    def __call__(self) -> datetime:
        return self.now


def _cache_with(categories: list[Category]) -> tuple[AuditCache, Clock]:
    clock = Clock()
    cache = AuditCache(PROFILE, clock=clock)
    cache.put(*_audit(categories))
    return cache, clock


def test_a_narrow_request_is_served_from_a_wider_result() -> None:
    cache, _ = _cache_with(["A", "B", "D"])

    served = cache.get(_key(["A"]))

    # Exactly what an audit of category A alone would have stored.
    assert served == _audit(["A"])[0]
    assert served.scorecard.max_score == PROFILE.rules["A1"].weight
    assert {f.rule_id for f in served.findings} == {"A1"}
    assert {e.rule_id for e in served.explanations} == {"A1"}


def test_a_wider_request_is_not_served_from_a_narrow_result() -> None:
    cache, _ = _cache_with(["A"])

    assert cache.get(_key(["A", "B"])) is None


def test_the_same_scope_gets_the_stored_result_back() -> None:
    cache, _ = _cache_with(["A", "B", "D"])
    wanted: list[Category] = ["A", "B", "D"]

    assert cache.get(_key(wanted)) == _audit(wanted)[0]


def test_a_result_is_served_for_one_hour() -> None:
    cache, clock = _cache_with(["A"])

    clock.now = START + timedelta(minutes=59)
    assert cache.get(_key(["A"])) is not None
    clock.now = START + timedelta(hours=1)
    assert cache.get(_key(["A"])) is None


@pytest.mark.parametrize(
    "other",
    [
        _key(["A"], viewport="desktop"),
        _key(["A"], pages=[HOME]),
        _key(["A"], profile="strict"),
        _key(
            ["A"], engine="1.0.1"
        ),  # a new engine may judge the same pages differently
    ],
)
def test_any_other_part_of_the_key_is_a_miss(other: CacheKey) -> None:
    cache, _ = _cache_with(["A", "B", "D"])

    assert cache.get(other) is None


def test_the_key_of_a_result_names_what_it_was_made_from() -> None:
    result, _ = _audit(["A", "B"])

    assert CacheKey.of(result) == _key(["A", "B"])


def test_both_viewports_are_two_linked_audits_under_one_group() -> None:
    group = linked_audits(HOME, ["A"], "both")

    assert [r.viewport for r in group.requests] == ["mobile", "desktop"]
    assert all(r.url == HOME and r.categories == ["A"] for r in group.requests)
    assert group.id  # one id for both, and one unit for the quota
    assert [r.group_id for r in group.requests] == [group.id, group.id]
    assert linked_audits(HOME, ["A"], "both").id != group.id


def test_one_viewport_is_a_single_audit_without_a_group() -> None:
    group = linked_audits(HOME, ["A"], "desktop")

    assert [r.viewport for r in group.requests] == ["desktop"]
    assert group.id is None


# Scope and viewport in the line.

PAGE = PageSnapshot(
    url=HOME,
    final_url=HOME,
    status=200,
    redirect_chain=[],
    headers={},
    html="<html><body><p>Merhaba</p></body></html>",
)


class OnePage:
    async def open_context(
        self, viewport: Viewport = "mobile", collect: frozenset[Need] | None = None
    ) -> BrowserSession:
        return object()

    async def snapshot(self, session: BrowserSession, url: str) -> PageSnapshot:
        return PAGE

    async def close_context(self, session: BrowserSession) -> None:
        return None

    async def render_pdf(self, html: str) -> bytes:
        raise NotImplementedError


class Lab:
    def __init__(self) -> None:
        self.calls: list[tuple[list[str], Viewport]] = []

    async def measure(
        self, urls: list[str], viewport: Viewport
    ) -> dict[str, PerfMetrics]:
        self.calls.append((urls, viewport))
        return {url: PerfMetrics(lcp_ms=1200) for url in urls}


class Links:
    def __init__(self) -> None:
        self.calls = 0

    async def __call__(self, pages: Sequence[PageSnapshot]) -> list[LinkCheck]:
        self.calls += 1
        return [LinkCheck(url=page.url, status=200) for page in pages]


class Seen:
    """What the fake rules found on the snapshot they were given."""

    lcp_ms: float | None = None
    link_checks: list[LinkCheck] | None = None


class PageRule:
    id = "X1"
    title = "Fake page rule"
    category: Category = "A"
    scope: Scope = "page"
    needs: frozenset[Need] = frozenset({Need.DOM})

    async def evaluate(self, ctx: RuleContext) -> RuleResult:
        assert ctx.page is not None
        Seen.lcp_ms = ctx.site.pagespeed.get(ctx.page.url, PerfMetrics()).lcp_ms
        return _rule_result(self.id, ctx.page.url, 1.0)


class PerfRule(PageRule):
    id = "X2"
    category: Category = "C"
    needs: frozenset[Need] = frozenset({Need.PERF})


class LinksRule:
    id = "X3"
    title = "Fake site rule"
    category: Category = "B"
    scope: Scope = "site"
    needs: frozenset[Need] = frozenset({Need.LINKS})

    async def evaluate(self, ctx: RuleContext) -> RuleResult:
        Seen.link_checks = ctx.site.link_checks
        return _rule_result(self.id, None, 1.0)


@pytest.fixture
def fake_rules(monkeypatch: pytest.MonkeyPatch) -> None:
    registry.load_rules()  # real rules import now, not into the patched dict
    monkeypatch.setattr(registry, "_rules", {})
    monkeypatch.setattr(Seen, "lcp_ms", None)
    monkeypatch.setattr(Seen, "link_checks", None)
    for rule in (PageRule, PerfRule, LinksRule):
        registry.register(rule)


async def _run(categories: list[Category], lab: Lab, links: Links) -> None:
    await audit_site(
        HOME,
        categories,
        browser=OnePage(),
        http=FakeHttp({}),
        max_pages=5,
        max_text_bytes=1000,
        viewport="desktop",
        perflab=lab,
        check_links=links,
    )


@pytest.mark.usefixtures("fake_rules")
async def test_an_unselected_category_skips_its_collection_work() -> None:
    lab, links = Lab(), Links()

    await _run(["A"], lab, links)

    assert lab.calls == []  # no performance rule: PageSpeed is not asked
    assert links.calls == 0  # no SEO rule: no link is probed


@pytest.mark.usefixtures("fake_rules")
async def test_pagespeed_measures_the_chosen_viewport_before_the_page_rules() -> None:
    lab, links = Lab(), Links()

    await _run(["C"], lab, links)

    assert lab.calls == [([HOME], "desktop")]
    assert Seen.lcp_ms == 1200
    assert links.calls == 0


@pytest.mark.usefixtures("fake_rules")
async def test_links_are_checked_before_the_site_rules() -> None:
    lab, links = Lab(), Links()

    await _run(["B"], lab, links)

    assert Seen.link_checks == [LinkCheck(url=HOME, status=200)]
    assert lab.calls == []


def test_a_result_without_ai_does_not_answer_an_audit_with_ai() -> None:
    cache = AuditCache(PROFILE, clock=Clock())
    result, rule_results = _audit(["A"])
    cache.put(result, rule_results)  # a visitor's audit

    assert cache.get(replace(_key(["A"]), ai="model-a")) is None

    cache.put(result, rule_results, "model-a")
    assert cache.get(replace(_key(["A"]), ai="model-a")) == result
    assert cache.get(replace(_key(["A"]), ai="model-b")) is None
    assert cache.get(_key(["A"])) == result
