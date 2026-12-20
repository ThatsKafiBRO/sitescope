"""Shared helpers of the rule tests: evaluate one rule on one built page snapshot."""

from pathlib import Path

from sitescope.core.models import (
    AxeViolation,
    LinkCheck,
    PageSnapshot,
    Probes,
    RuleResult,
    SiteRef,
    SiteSnapshot,
)
from sitescope.core.profile import load_profile
from sitescope.core.rules.base import Rule, RuleContext

SITES_DIR = Path(__file__).parents[2] / "fixtures" / "sites"
URL = "https://example.com/"

# What a real Chromium run of axe reports for the flawed sample site's start page;
# the browser test of the axe collection asserts exactly these two entries.
FLAWED_AXE = [
    AxeViolation(
        rule="image-alt",
        impact="critical",
        selector="img",
        snippet='<img src="/logo.svg" width="120" height="120">',
    ),
    AxeViolation(
        rule="color-contrast",
        impact="serious",
        selector=".low-contrast",
        snippet='<p class="low-contrast">Atölyemizde</p>',
    ),
]


def site_page(site: str) -> str:
    return (SITES_DIR / site / "index.html").read_text(encoding="utf-8")


def violation(rule: str, selector: str) -> AxeViolation:
    return AxeViolation(rule=rule, impact="serious", selector=selector)


async def evaluate_page(
    rule: Rule, html: str, axe: list[AxeViolation] | None
) -> RuleResult:
    """Run a rule on a page with the given HTML and axe result (None: axe did not run).

    Parameters come from the default profile, as in a real audit.
    """
    page = PageSnapshot(
        url=URL,
        final_url=URL,
        status=200,
        redirect_chain=[],
        headers={},
        html=html,
        axe_violations=axe,
    )
    site = SiteSnapshot(site=SiteRef(host="example.com", start_url=URL), pages=[page])
    params = load_profile().params[rule.id]
    return await rule.evaluate(RuleContext(site=site, page=page, params=params))


async def evaluate_snapshot(rule: Rule, page: PageSnapshot) -> RuleResult:
    """Run a page rule on a ready snapshot with the default profile's parameters."""
    site = SiteSnapshot(site=SiteRef(host="example.com", start_url=URL), pages=[page])
    params = load_profile().params[rule.id]
    return await rule.evaluate(RuleContext(site=site, page=page, params=params))


def page_snapshot(
    url: str, html: str, headers: dict[str, str] | None = None
) -> PageSnapshot:
    return PageSnapshot(
        url=url,
        final_url=url,
        status=200,
        redirect_chain=[],
        headers=headers or {},
        html=html,
    )


async def evaluate_site(
    rule: Rule,
    pages: list[PageSnapshot],
    sitemap_urls: list[str] | None = None,
    link_checks: list[LinkCheck] | None = None,
    probes: Probes | None = None,
    robots_txt_found: bool | None = None,
) -> RuleResult:
    """Run a site rule on the given pages with the default profile's parameters."""
    site = SiteSnapshot(
        site=SiteRef(host="example.com", start_url=URL),
        pages=pages,
        sitemap_urls=sitemap_urls,
        link_checks=link_checks,
        probes=probes,
        robots_txt_found=robots_txt_found,
    )
    params = load_profile().params[rule.id]
    return await rule.evaluate(RuleContext(site=site, page=None, params=params))
