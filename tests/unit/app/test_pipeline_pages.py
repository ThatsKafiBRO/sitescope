"""The audit line over the recorded multipage site: discovery, pages in order, scope."""

from pathlib import Path
from typing import ClassVar

import pytest

from sitescope.adapters.browser.fake import FakeBrowser
from sitescope.adapters.http.fake import FakeHttp
from sitescope.app.pipeline import AuditFailed, PageOutcome, audit_site
from sitescope.core.models import Category, PageSnapshot, RuleResult
from sitescope.core.rules import registry
from sitescope.core.rules.base import Need, RuleContext, Scope
from sitescope.ports.browser import BrowserSession
from sitescope.ports.http import HttpText

FIXTURES = Path(__file__).parents[2] / "fixtures"
BASE = "http://multipage.test"
HOME = f"{BASE}/"
PAGES = [
    HOME,
    f"{BASE}/hakkimizda.html",
    f"{BASE}/hizmetler.html",
    f"{BASE}/iletisim.html",
    f"{BASE}/gizlilik.html",
]
BROKEN = PAGES[2]
MAX_BYTES = 100_000


@pytest.fixture(autouse=True)
def empty_registry(monkeypatch: pytest.MonkeyPatch) -> None:
    registry.load_rules()  # real rules import now, not into the patched dict
    monkeypatch.setattr(registry, "_rules", {})


def _text(url: str, text: str) -> HttpText:
    return HttpText(final_url=url, status=200, redirect_chain=[], headers={}, text=text)


def _site_file(name: str) -> HttpText:
    text = (FIXTURES / "sites" / "multipage" / name).read_text(encoding="utf-8")
    return _text(f"{BASE}/{name}", text.replace("{{BASE_URL}}", BASE))


def _http(robots: HttpText | None = None) -> FakeHttp:
    return FakeHttp(
        {
            f"{BASE}/robots.txt": robots or _site_file("robots.txt"),
            f"{BASE}/sitemap.xml": _site_file("sitemap.xml"),
        }
    )


class Recorded(FakeBrowser):
    """The recorded sites; the given addresses fail, and visits are noted in order."""

    def __init__(self, failing: dict[str, Exception] | None = None) -> None:
        super().__init__(FIXTURES / "snapshots")
        self.failing = failing or {}
        self.visited: list[str] = []
        self.closed = 0

    async def snapshot(self, session: BrowserSession, url: str) -> PageSnapshot:
        self.visited.append(url)
        if url in self.failing:
            raise self.failing[url]
        return await super().snapshot(session, url)

    async def close_context(self, session: BrowserSession) -> None:
        self.closed += 1


def _result(rule_id: str, ctx: RuleContext) -> RuleResult:
    return RuleResult(
        rule_id=rule_id,
        page_url=ctx.page.url if ctx.page else None,
        status="scored",
        ratio=1.0,
        measured={"pages_so_far": len(ctx.site.pages)},
        explanation="fake",
        findings=[],
    )


class PageRule:
    id = "X1"
    title = "Fake page rule"
    category: Category = "A"
    scope: Scope = "page"
    needs: frozenset[Need] = frozenset({Need.DOM})

    async def evaluate(self, ctx: RuleContext) -> RuleResult:
        return _result(self.id, ctx)


class SiteRule(PageRule):
    id = "X2"
    scope: Scope = "site"


class PerfRule(PageRule):
    id = "X3"
    category: Category = "C"
    needs: frozenset[Need] = frozenset({Need.PERF})


class LinksRule(SiteRule):
    id = "X4"
    category: Category = "B"
    needs: frozenset[Need] = frozenset({Need.LINKS})


async def test_every_page_of_the_site_gets_its_own_results_in_plan_order() -> None:
    registry.register(PageRule)
    registry.register(SiteRule)
    browser = Recorded()

    audit = await audit_site(
        HOME,
        ["A"],
        browser=browser,
        http=_http(),
        max_pages=10,
        max_text_bytes=MAX_BYTES,
    )

    assert audit.plan.pages == PAGES
    assert browser.visited == PAGES  # one visit each, in order
    assert [
        (p.url, p.skipped, [r.rule_id for r in p.results]) for p in audit.pages
    ] == [(url, None, ["X1"]) for url in PAGES]
    assert [r.page_url for p in audit.pages for r in p.results] == PAGES
    assert [p.url for p in audit.snapshot.pages] == PAGES
    assert [(r.rule_id, r.page_url) for r in audit.site_results] == [("X2", None)]
    assert browser.closed == 1


async def test_page_rules_run_as_each_page_arrives_and_site_rules_at_the_end() -> None:
    registry.register(PageRule)
    registry.register(SiteRule)
    seen: list[PageOutcome] = []

    async def on_page(outcome: PageOutcome) -> None:
        seen.append(outcome)

    audit = await audit_site(
        HOME,
        ["A"],
        browser=Recorded(),
        http=_http(),
        max_pages=10,
        max_text_bytes=MAX_BYTES,
        on_page=on_page,
    )

    assert seen == audit.pages
    # Each page was judged when only the pages before it had been collected.
    assert [p.results[0].measured["pages_so_far"] for p in seen] == [1, 2, 3, 4, 5]
    assert audit.site_results[0].measured["pages_so_far"] == 5


async def test_the_plan_is_cut_at_the_page_limit() -> None:
    registry.register(PageRule)
    browser = Recorded()

    audit = await audit_site(
        HOME,
        ["A"],
        browser=browser,
        http=_http(),
        max_pages=2,
        max_text_bytes=MAX_BYTES,
    )

    assert browser.visited == PAGES[:2]
    assert [p.url for p in audit.pages] == PAGES[:2]


async def test_a_failing_sub_page_is_skipped_and_marked_while_the_rest_go_on() -> None:
    registry.register(PageRule)
    registry.register(SiteRule)
    seen: list[PageOutcome] = []

    async def on_page(outcome: PageOutcome) -> None:
        seen.append(outcome)

    audit = await audit_site(
        HOME,
        ["A"],
        browser=Recorded({BROKEN: ConnectionError("no document")}),
        http=_http(),
        max_pages=10,
        max_text_bytes=MAX_BYTES,
        on_page=on_page,
    )

    assert [p.url for p in audit.pages] == PAGES
    skipped = audit.pages[2]
    assert skipped.url == BROKEN
    assert skipped.skipped
    assert skipped.results == []
    assert seen[2] == skipped
    assert all(p.skipped is None and p.results for p in audit.pages if p.url != BROKEN)
    assert [p.url for p in audit.snapshot.pages] == [u for u in PAGES if u != BROKEN]
    assert [r.rule_id for r in audit.site_results] == ["X2"]


async def test_the_audit_fails_when_the_start_page_does_not_open() -> None:
    registry.register(PageRule)
    browser = Recorded({HOME: ConnectionError("no document")})

    with pytest.raises(AuditFailed):
        await audit_site(
            HOME,
            ["A"],
            browser=browser,
            http=_http(),
            max_pages=10,
            max_text_bytes=MAX_BYTES,
        )

    assert browser.visited == [HOME]
    assert browser.closed == 1


async def test_a_bot_protection_page_stops_the_audit_with_its_explanation() -> None:
    registry.register(PageRule)
    browser = Recorded({PAGES[1]: PermissionError("otomatik denetime izin yok")})

    with pytest.raises(AuditFailed, match="otomatik denetime izin yok"):
        await audit_site(
            HOME,
            ["A"],
            browser=browser,
            http=_http(),
            max_pages=10,
            max_text_bytes=MAX_BYTES,
        )

    assert browser.visited == PAGES[:2]


async def test_robots_rules_keep_forbidden_pages_out_of_the_visit() -> None:
    registry.register(PageRule)
    robots = _text(f"{BASE}/robots.txt", "User-agent: *\nDisallow: /iletisim.html\n")
    browser = Recorded()

    await audit_site(
        HOME,
        ["A"],
        browser=browser,
        http=_http(robots),
        max_pages=10,
        max_text_bytes=MAX_BYTES,
    )

    assert browser.visited == [u for u in PAGES if "iletisim" not in u]


async def test_the_audit_stops_unvisited_when_robots_forbids_every_page() -> None:
    registry.register(PageRule)
    robots = _text(f"{BASE}/robots.txt", "User-agent: *\nDisallow: /\n")
    browser = Recorded()

    with pytest.raises(AuditFailed, match="robots.txt"):
        await audit_site(
            HOME,
            ["A"],
            browser=browser,
            http=_http(robots),
            max_pages=10,
            max_text_bytes=MAX_BYTES,
        )

    assert browser.visited == []


async def test_data_no_selected_rule_needs_is_left_out_of_the_snapshot() -> None:
    registry.register(PageRule)
    registry.register(PerfRule)
    registry.register(LinksRule)

    narrow = await audit_site(
        HOME,
        ["A"],
        browser=Recorded(),
        http=_http(),
        max_pages=10,
        max_text_bytes=MAX_BYTES,
    )
    full = await audit_site(
        HOME,
        ["A", "B", "C"],
        browser=Recorded(),
        http=_http(),
        max_pages=10,
        max_text_bytes=MAX_BYTES,
    )

    assert all(page.perf is None for page in narrow.snapshot.pages)
    assert narrow.snapshot.sitemap_urls is None  # the sitemap was not read
    assert all(page.perf is not None for page in full.snapshot.pages)
    assert full.snapshot.sitemap_urls == PAGES


async def test_the_snapshot_says_whether_robots_txt_was_found() -> None:
    missing = HttpText(
        final_url=f"{BASE}/robots.txt",
        status=404,
        redirect_chain=[],
        headers={},
        text="",
    )
    silent = FakeHttp({f"{BASE}/sitemap.xml": _site_file("sitemap.xml")})

    found = [
        (
            await audit_site(
                HOME,
                ["B"],
                browser=Recorded(),
                http=http,
                max_pages=10,
                max_text_bytes=MAX_BYTES,
            )
        ).snapshot.robots_txt_found
        for http in (_http(), _http(missing), silent)
    ]

    assert found == [True, False, None]  # no response: not judged


class Nested(Recorded):
    """A chain of pages, each reachable only from the menu of the one before it."""

    CHAIN: ClassVar[list[str]] = [
        HOME,
        f"{BASE}/bir.html",
        f"{BASE}/iki.html",
        f"{BASE}/uc.html",
    ]

    async def snapshot(self, session: BrowserSession, url: str) -> PageSnapshot:
        recorded = await super().snapshot(session, HOME)
        self.visited[-1] = url
        following = self.CHAIN[self.CHAIN.index(url) + 1 :][:1]
        menu = "".join(f'<a href="{link}">next</a>' for link in following)
        html = f"<html><body><nav>{menu}</nav></body></html>"
        return recorded.model_copy(update={"url": url, "html": html})


async def test_a_second_level_page_enters_the_plan_when_the_limit_allows() -> None:
    registry.register(PageRule)
    browser = Nested()

    audit = await audit_site(
        HOME,
        ["A"],
        browser=browser,
        http=_http(),
        max_pages=10,
        max_text_bytes=MAX_BYTES,
    )

    assert audit.plan.pages == Nested.CHAIN[:3]  # depth 2: the third level stays out
    assert browser.visited == Nested.CHAIN[:3]  # one visit each, in order
    assert [(p.url, p.skipped) for p in audit.pages] == [
        (url, None) for url in Nested.CHAIN[:3]
    ]


async def test_the_first_level_is_not_opened_early_when_it_fills_the_limit() -> None:
    registry.register(PageRule)
    browser = Nested()
    seen: list[list[str]] = []

    async def on_page(outcome: PageOutcome) -> None:
        seen.append(list(browser.visited))

    await audit_site(
        HOME,
        ["A"],
        browser=browser,
        http=_http(),
        max_pages=2,
        max_text_bytes=MAX_BYTES,
        on_page=on_page,
    )

    assert seen == [Nested.CHAIN[:1], Nested.CHAIN[:2]]


class Counting(FakeHttp):
    def __init__(self, responses: dict[str, HttpText]) -> None:
        super().__init__(responses)
        self.fetched: list[str] = []

    async def get_text(self, url: str, max_bytes: int) -> HttpText | None:
        self.fetched.append(url)
        return await super().get_text(url, max_bytes)


async def test_a_sitemap_index_that_lists_itself_is_read_once() -> None:
    registry.register(LinksRule)
    index, child = f"{BASE}/sitemap.xml", f"{BASE}/pages.xml"
    listed = "".join(f"<sitemap><loc>{url}</loc></sitemap>" for url in (index, child))
    http = Counting(
        {
            index: _text(
                index,
                '<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                f"{listed}</sitemapindex>",
            ),
            child: _site_file("sitemap.xml"),
        }
    )

    audit = await audit_site(
        HOME,
        ["B"],
        browser=Recorded(),
        http=http,
        max_pages=10,
        max_text_bytes=MAX_BYTES,
    )

    assert audit.snapshot.sitemap_urls == PAGES
    assert http.fetched == [f"{BASE}/robots.txt", index, child]


async def test_a_kept_page_list_whose_pages_no_longer_open_fails_the_audit() -> None:
    registry.register(PageRule)
    browser = Recorded({BROKEN: ConnectionError("gone")})

    with pytest.raises(AuditFailed, match="Başlangıç sayfası açılamadı"):
        await audit_site(
            HOME,
            ["A"],
            browser=browser,
            http=_http(),
            max_pages=10,
            max_text_bytes=MAX_BYTES,
            previous=[BROKEN],
        )

    assert browser.closed == 1
