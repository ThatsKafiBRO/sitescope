"""Shared helpers of the rule tests: evaluate one rule on one built page snapshot."""

from collections.abc import Mapping
from functools import partial
from pathlib import Path

from pydantic import JsonValue

from sitescope.adapters.browser.text_extract import extract_text
from sitescope.adapters.llm.mock import MockClient
from sitescope.app.tasks.page_review import review_page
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

FIXTURES = Path(__file__).parents[2] / "fixtures"
SITES_DIR = FIXTURES / "sites"
RECORDINGS = FIXTURES / "llm"
URL = "https://example.com/"
# The page text as the application reads it for the AI; no test page reaches the limit.
EXTRACT = partial(extract_text, max_chars=20_000)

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


def recorded_page(name: str) -> PageSnapshot:
    """A recorded snapshot of a sample site page, e.g. "good/index"."""
    file = FIXTURES / "snapshots" / f"{name}.json"
    return PageSnapshot.model_validate_json(file.read_text(encoding="utf-8"))


async def recorded_review(page: PageSnapshot) -> dict[str, JsonValue]:
    """The page's AI answers, replayed from the recordings; no model is called."""
    return await review_page(MockClient(RECORDINGS), EXTRACT, page)


async def evaluate_page(
    rule: Rule,
    html: str,
    axe: list[AxeViolation] | None,
    ai: Mapping[str, JsonValue] | None = None,
) -> RuleResult:
    """Run a rule on a page with the given HTML and axe result (None: axe did not run).

    Parameters come from the default profile, as in a real audit. ``ai`` holds the
    page's AI answers by task name (None: no AI).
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
    return await rule.evaluate(RuleContext(site=site, page=page, params=params, ai=ai))


async def evaluate_snapshot(
    rule: Rule, page: PageSnapshot, ai: Mapping[str, JsonValue] | None = None
) -> RuleResult:
    """Run a page rule on a ready snapshot with the default profile's parameters."""
    site = SiteSnapshot(site=SiteRef(host="example.com", start_url=URL), pages=[page])
    params = load_profile().params[rule.id]
    return await rule.evaluate(RuleContext(site=site, page=page, params=params, ai=ai))


# One heavy sentence, one misspelled word and one English phrase (33 words), then
# plain filler up to 400 words, so two mistakes are 5 in 1 000 words.
HEAVY_SENTENCE = (
    "Firmamız müşterilerine en iyi hizmeti sunmak amacıyla kurulmuş olup sektördeki "
    "yenilikleri yakından takip ederek ve müşteri memnuniyetini ön planda tutarak "
    "faaliyetlerini sürdürmektedir."
)
FLAWED_TEXT_WORDS = 400
FLAWED_TEXT_HTML = (
    f"<main><p>{HEAVY_SENTENCE} Our team is hazır. Hizmetlerimiz hakkında bilgi "
    "almak için bize ulaşabilrsiniz.</p><p>"
    + "Masalar meşe ağacından yapılır. " * 91
    + "Hepsi elde işlenir.</p></main>"
)
FLAWED_ALT_HTML = (
    '<header><img id="logo" src="/img/logo.svg" alt="Örnek Atölye logosu"> '
    "Örnek Atölye</header>"
    '<p><img id="masa" src="/img/IMG_0042.jpg" alt="resim"> '
    "Atölyemizde el yapımı ahşap masalar üretiyoruz.</p>"
)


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
