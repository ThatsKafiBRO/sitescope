import pytest

from sitescope.adapters.http.fake import FakeHttp
from sitescope.app.pipeline import audit_site, run_rules
from sitescope.core.models import (
    Category,
    PageSnapshot,
    RuleResult,
    SiteRef,
    SiteSnapshot,
    Viewport,
)
from sitescope.core.rules import registry
from sitescope.core.rules.a5 import A5
from sitescope.core.rules.b4 import B4
from sitescope.core.rules.base import Need, RuleContext, Scope
from sitescope.ports.browser import BrowserSession

HOME = "https://example.com/"
ABOUT = "https://example.com/about"


@pytest.fixture(autouse=True)
def empty_registry(monkeypatch: pytest.MonkeyPatch) -> None:
    registry.load_rules()  # real rules import now, not into the patched dict
    monkeypatch.setattr(registry, "_rules", {})


def _page(url: str) -> PageSnapshot:
    return PageSnapshot(
        url=url, final_url=url, status=200, redirect_chain=[], headers={}, html=""
    )


SNAPSHOT = SiteSnapshot(
    site=SiteRef(host="example.com", start_url=HOME),
    pages=[_page(HOME), _page(ABOUT)],
)


def _result(rule_id: str, ctx: RuleContext, ratio: float = 1.0) -> RuleResult:
    return RuleResult(
        rule_id=rule_id,
        page_url=ctx.page.url if ctx.page else None,
        status="scored",
        ratio=ratio,
        measured={},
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


class SiteRule:
    id = "X2"
    title = "Fake site rule"
    category: Category = "B"
    scope: Scope = "site"
    needs: frozenset[Need] = frozenset()

    async def evaluate(self, ctx: RuleContext) -> RuleResult:
        assert ctx.site is SNAPSHOT
        return _result(self.id, ctx)


class BrokenRule(PageRule):
    id = "X3"

    async def evaluate(self, ctx: RuleContext) -> RuleResult:
        raise RuntimeError("boom")


class ParamRule(PageRule):
    id = "X4"

    async def evaluate(self, ctx: RuleContext) -> RuleResult:
        ratio = ctx.params["ratio"]
        assert isinstance(ratio, float)
        return _result(self.id, ctx, ratio)


async def test_a_registered_rule_goes_through_the_pipeline() -> None:
    registry.register(PageRule)

    results = await run_rules(SNAPSHOT, ["A"])

    assert [(r.rule_id, r.page_url, r.status) for r in results] == [
        ("X1", HOME, "scored"),
        ("X1", ABOUT, "scored"),
    ]


async def test_page_rules_run_per_page_and_site_rules_once_afterwards() -> None:
    registry.register(SiteRule)
    registry.register(PageRule)

    results = await run_rules(SNAPSHOT, ["A", "B"])

    assert [(r.rule_id, r.page_url) for r in results] == [
        ("X1", HOME),
        ("X1", ABOUT),
        ("X2", None),
    ]


async def test_rules_outside_the_selected_categories_do_not_run() -> None:
    registry.register(PageRule)
    registry.register(SiteRule)

    results = await run_rules(SNAPSHOT, ["B"])

    assert [r.rule_id for r in results] == ["X2"]


async def test_a_raising_rule_is_marked_error_and_the_rest_still_run() -> None:
    registry.register(BrokenRule)
    registry.register(PageRule)

    results = await run_rules(SNAPSHOT, ["A"])

    assert [(r.rule_id, r.page_url, r.status, r.ratio) for r in results] == [
        ("X3", HOME, "error", None),
        ("X1", HOME, "scored", 1.0),
        ("X3", ABOUT, "error", None),
        ("X1", ABOUT, "scored", 1.0),
    ]
    assert "RuntimeError" in results[0].explanation
    assert results[0].findings == []


async def test_each_rule_gets_its_own_profile_parameters() -> None:
    registry.register(ParamRule)

    results = await run_rules(SNAPSHOT, ["A"], {"X4": {"ratio": 0.5}, "X1": {}})

    assert [r.ratio for r in results] == [0.5, 0.5]


class ViewportBrowser:
    """One page; remembers the viewport every context was opened in."""

    def __init__(self) -> None:
        self.opened: list[Viewport] = []
        self.collect: frozenset[Need] | None = None

    async def open_context(
        self, viewport: Viewport = "mobile", collect: frozenset[Need] | None = None
    ) -> BrowserSession:
        self.opened.append(viewport)
        self.collect = collect
        return object()

    async def snapshot(self, session: BrowserSession, url: str) -> PageSnapshot:
        return _page(url)

    async def close_context(self, session: BrowserSession) -> None:
        return None

    async def render_pdf(self, html: str) -> bytes:
        raise NotImplementedError


async def test_the_chosen_viewport_reaches_the_browser_and_the_mobile_rule() -> None:
    registry.register(B4)
    browser = ViewportBrowser()

    audit = await audit_site(
        HOME,
        ["B"],
        browser=browser,
        http=FakeHttp({}),
        max_pages=1,
        max_text_bytes=1000,
        params={"B4": {"tap_targets": 1}},
        viewport="desktop",
    )

    assert browser.opened == ["desktop"]
    [result] = audit.pages[0].results
    assert "Masaüstü görünümünde" in result.explanation


@pytest.mark.parametrize(("category", "scanned"), [("A", True), ("B", False)])
async def test_the_browser_is_told_what_the_selected_rules_read(
    category: Category, scanned: bool
) -> None:
    registry.register(A5)  # reads the accessibility scan
    registry.register(B4)  # reads the document only
    browser = ViewportBrowser()

    await audit_site(
        HOME,
        [category],
        browser=browser,
        http=FakeHttp({}),
        max_pages=1,
        max_text_bytes=1000,
    )

    assert browser.collect is not None
    assert (Need.AXE in browser.collect) is scanned


class ChangedMenuBrowser(ViewportBrowser):
    """Every page links to a page the site did not have at its first audit."""

    async def snapshot(self, session: BrowserSession, url: str) -> PageSnapshot:
        page = _page(url)
        return page.model_copy(update={"html": '<nav><a href="/new">Yeni</a></nav>'})


async def test_a_previous_page_list_is_audited_again_after_the_menu_changed() -> None:
    registry.register(PageRule)

    async def audit(previous: list[str] | None) -> list[str]:
        result = await audit_site(
            HOME,
            ["A"],
            browser=ChangedMenuBrowser(),
            http=FakeHttp({}),
            max_pages=5,
            max_text_bytes=1000,
            previous=previous,
        )
        assert [page.url for page in result.pages] == result.plan.pages
        return result.plan.pages

    assert await audit(None) == [HOME, "https://example.com/new"]
    assert await audit([HOME, ABOUT]) == [HOME, ABOUT]


class HalfLoadedBrowser(ViewportBrowser):
    """The page hit the time limit while loading, behind a consent dialog that stayed."""

    async def snapshot(self, session: BrowserSession, url: str) -> PageSnapshot:
        return _page(url).model_copy(
            update={"notes": ["partial_load", "consent_not_dismissed"]}
        )


async def test_what_the_browser_notes_about_a_page_is_kept_with_its_outcome() -> None:
    registry.register(PageRule)

    audit = await audit_site(
        HOME,
        ["A"],
        browser=HalfLoadedBrowser(),
        http=FakeHttp({}),
        max_pages=1,
        max_text_bytes=1000,
    )

    [page] = audit.pages
    assert page.results and page.skipped is None
    assert len(page.notes) == 2
    assert "tam yüklenmedi" in page.notes[0]
    assert "onay penceresi kapatılamadı" in page.notes[1]
