"""B2: crawlability as five items: robots.txt, sitemap, canonical, noindex, broken links.

The first four are satisfied or not; the fifth scales with the share of broken
internal links between the profile's two thresholds. An item nothing was
collected for leaves the count, so a gap in collection never lowers the score.
The helpers the SEO rules with unmeasured items share live here too.
"""

import re
from collections.abc import Mapping
from urllib.parse import urljoin

from pydantic import JsonValue
from selectolax.lexbor import LexborHTMLParser

from sitescope.core.models import Category, Finding, LinkCheck, PageSnapshot, RuleResult
from sitescope.core.rules.base import Need, RuleContext, Scope
from sitescope.core.rules.registry import register

_ROBOTS_HEADER = "X-Robots-Tag"
_ROBOTS_META = "meta[name=robots i], meta[name=googlebot i]"
# "none" means noindex, nofollow; "max-image-preview:none" is another directive.
_NO_INDEX = re.compile(r"(?<![\w:-])(?:noindex|none)(?![\w-])", re.IGNORECASE)

# (label, value, findings): value 0.0-1.0, or None when nothing was collected.
Item = tuple[str, float | None, list[Finding]]


def measured_items_result(
    rule_id: str,
    page_url: str | None,
    items: list[Item],
    measured: dict[str, float] | None = None,
) -> RuleResult:
    """Score the mean of the measured items; unmeasured ones leave the count."""
    values = [value for _, value, _ in items if value is not None]
    counts: dict[str, float] = {
        "items_total": len(items),
        "items_measured": len(values),
        **(measured or {}),
    }
    if not values:
        return RuleResult(
            rule_id=rule_id,
            page_url=page_url,
            status="not_applicable",
            ratio=None,
            measured=counts,
            explanation=f"{len(items)} maddenin hiçbiri ölçülemedi.",
            findings=[],
        )
    ratio = sum(values) / len(values)
    parts = ", ".join(f"{label}: {_state(value)}" for label, value, _ in items)
    return RuleResult(
        rule_id=rule_id,
        page_url=page_url,
        status="scored",
        ratio=ratio,
        measured=counts,
        explanation=(
            f"{len(items)} maddeden {len(values)} tanesi ölçüldü; ölçülenlerin "
            f"ortalaması oran {ratio:.2f}: {parts}."
        ),
        findings=[finding for _, _, findings in items for finding in findings],
    )


def _state(value: float | None) -> str:
    if value is None:
        return "ölçülemedi"
    if value == 1.0:
        return "sağlandı"
    return "sağlanmadı" if value == 0.0 else f"kısmen ({value:.2f})"


def _number(params: Mapping[str, JsonValue], name: str) -> float:
    value = params[name]
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise TypeError(f"rule parameter {name} must be a number")
    return value


def _robots_txt(rule_id: str, start_url: str, found: bool | None) -> Item:
    if found is None:
        return ("robots.txt", None, [])
    if found:
        return ("robots.txt", 1.0, [])
    finding = Finding(
        rule_id=rule_id,
        severity="moderate",
        page_url=start_url,
        message="robots.txt dosyası yok.",
        resource_url=urljoin(start_url, "/robots.txt"),
    )
    return ("robots.txt", 0.0, [finding])


def _sitemap(rule_id: str, start_url: str, urls: list[str] | None) -> Item:
    if urls is None:
        return ("site haritası", None, [])
    if urls:
        return ("site haritası", 1.0, [])
    finding = Finding(
        rule_id=rule_id,
        severity="moderate",
        page_url=start_url,
        message="Site haritası yok ya da içinde adres yok.",
        resource_url=urljoin(start_url, "/sitemap.xml"),
    )
    return ("site haritası", 0.0, [finding])


def _canonical(rule_id: str, pages: list[PageSnapshot]) -> Item:
    findings = [
        Finding(
            rule_id=rule_id,
            severity="moderate",
            page_url=page.url,
            message="Sayfada canonical adresi belirtilmemiş.",
            selector="link[rel=canonical]",
        )
        for page in pages
        if not any(
            (node.attributes.get("href") or "").strip()
            for node in LexborHTMLParser(page.html).css("link[rel~=canonical i]")
        )
    ]
    return ("canonical", (0.0 if findings else 1.0) if pages else None, findings)


def _noindex(rule_id: str, pages: list[PageSnapshot]) -> Item:
    """Audited pages come from the menu and the sitemap, so noindex there is a slip."""
    findings: list[Finding] = []
    for page in pages:
        for node in LexborHTMLParser(page.html).css(_ROBOTS_META):
            if _NO_INDEX.search(node.attributes.get("content") or ""):
                name = (node.attributes.get("name") or "").lower()
                findings.append(
                    Finding(
                        rule_id=rule_id,
                        severity="serious",
                        page_url=page.url,
                        message="Sayfa meta etiketiyle dizine eklenmeye kapatılmış.",
                        selector=f"meta[name={name}]",
                        snippet=node.html,
                    )
                )
        for header, value in page.headers.items():
            if header.lower() == _ROBOTS_HEADER.lower() and _NO_INDEX.search(value):
                findings.append(
                    Finding(
                        rule_id=rule_id,
                        severity="serious",
                        page_url=page.url,
                        message="Sayfa yanıt başlığıyla dizine eklenmeye kapatılmış.",
                        header=_ROBOTS_HEADER,
                        snippet=value,
                    )
                )
    label = "dizine eklenmeye açık"
    return (label, (0.0 if findings else 1.0) if pages else None, findings)


def _links(
    rule_id: str,
    start_url: str,
    checks: list[LinkCheck] | None,
    params: Mapping[str, JsonValue],
) -> tuple[Item, dict[str, float]]:
    label = "kırık iç bağlantı"
    if checks is None:
        return (label, None, []), {}
    broken_from = _number(params, "broken_status_from")
    broken = [c for c in checks if c.status is None or c.status >= broken_from]
    share = len(broken) / len(checks) if checks else 0.0
    full = _number(params, "broken_links_full_ratio")
    zero = _number(params, "broken_links_zero_ratio")
    value = min(1.0, max(0.0, (zero - share) / (zero - full)))
    findings = [
        Finding(
            rule_id=rule_id,
            severity="moderate",
            page_url=start_url,  # the check keeps the link, not the page it was on
            message=(
                "İç bağlantı kırık: yanıt yok."
                if check.status is None
                else f"İç bağlantı kırık: durum kodu {check.status}."
            ),
            resource_url=check.url,
        )
        for check in broken
    ]
    detail = (
        f"{len(checks)} bağlantının {len(broken)} tanesi kırık "
        f"(%{share * 100:.0f}; %{full * 100:.0f} tam puan, "
        f"%{zero * 100:.0f} ve üstü sıfır; durum kodu {broken_from:g} ve üstü "
        "kırık sayılır)"
    )
    return (f"{label} {detail}", value, findings), {
        "links_checked": len(checks),
        "broken_links": len(broken),
        "broken_share": share,
    }


@register
class B2:
    id = "B2"
    title = "Taranabilirlik"
    category: Category = "B"
    scope: Scope = "site"
    needs = frozenset({Need.DOM, Need.HEADERS, Need.LINKS})

    async def evaluate(self, ctx: RuleContext) -> RuleResult:
        site = ctx.site
        start_url = site.site.start_url
        links, measured = _links(self.id, start_url, site.link_checks, ctx.params)
        return measured_items_result(
            self.id,
            None,
            [
                _robots_txt(self.id, start_url, site.robots_txt_found),
                _sitemap(self.id, start_url, site.sitemap_urls),
                _canonical(self.id, site.pages),
                _noindex(self.id, site.pages),
                links,
            ],
            measured,
        )
