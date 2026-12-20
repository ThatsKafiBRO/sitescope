"""A1: images and icon buttons with a text alternative, as the share that is correct.

axe reports the failing elements; the number of elements checked is counted in
the page's HTML, because the snapshot keeps only the violations. The helpers the
share rules A1-A3 have in common live here too.
"""

from collections.abc import Mapping

from pydantic import JsonValue
from selectolax.lexbor import LexborHTMLParser, LexborNode

from sitescope.core.models import Category, Finding, PageSnapshot, RuleResult
from sitescope.core.rules.base import Need, RuleContext, Scope
from sitescope.core.rules.registry import register

# axe rule -> what is wrong, shown with the finding
_AXE = {
    "image-alt": "Görselin alternatif metni yok.",
    "input-image-alt": "Görsel düğmenin alternatif metni yok.",
    "role-img-alt": "Görsel rolündeki öğenin alternatif metni yok.",
    "svg-img-alt": "SVG görselin alternatif metni yok.",
    "area-alt": "Görsel haritası alanının alternatif metni yok.",
    "object-alt": "Gömülü nesnenin alternatif metni yok.",
    "button-name": "Düğmenin erişilebilir adı yok.",
}
_IMAGES = "img, input[type=image i], area, object, [role=img]"
_BUTTONS = "button, [role=button]"


def checked_page(ctx: RuleContext) -> PageSnapshot:
    if ctx.page is None:
        raise ValueError("accessibility rules need a page")
    return ctx.page


def unchecked(rule_id: str, page: PageSnapshot) -> RuleResult:
    """The result for a page axe did not finish on: nothing was measured."""
    return RuleResult(
        rule_id=rule_id,
        page_url=page.url,
        status="not_applicable",
        ratio=None,
        measured={},
        explanation="Bu sayfada erişilebilirlik taraması tamamlanamadı.",
        findings=[],
    )


def axe_findings(
    rule_id: str, page: PageSnapshot, messages: Mapping[str, str]
) -> list[Finding]:
    """One finding for each axe violation of the given axe rules."""
    return [
        Finding(
            rule_id=rule_id,
            severity=violation.impact or "moderate",
            page_url=page.url,
            message=messages[violation.rule],
            selector=violation.selector,
            snippet=violation.snippet,
        )
        for violation in page.axe_violations or []
        if violation.rule in messages
    ]


def node_selector(node: LexborNode) -> str:
    """Evidence for an element found in the HTML, as precise as its id allows."""
    identifier = node.attributes.get("id")
    return f"{node.tag}#{identifier}" if identifier else str(node.tag)


def _number(params: Mapping[str, JsonValue], name: str) -> float:
    value = params[name]
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise TypeError(f"rule parameter {name} must be a number")
    return value


def share_result(
    rule_id: str,
    page: PageSnapshot,
    params: Mapping[str, JsonValue],
    total: int,
    findings: list[Finding],
    noun: str,
    problem: str,
) -> RuleResult:
    """Score the share of correct elements between the profile's two thresholds."""
    failed = len(findings)
    # axe also looks inside frames and shadow roots, which the HTML count misses.
    total = max(total, failed)
    if total == 0:
        return RuleResult(
            rule_id=rule_id,
            page_url=page.url,
            status="scored",
            ratio=1.0,
            measured={"total": 0, "failed": 0},
            explanation="Sayfada bu kuralın denetlediği öğe yok (oran 1.00).",
            findings=[],
        )
    share = (total - failed) / total
    full = _number(params, "full_ratio")
    zero = _number(params, "zero_ratio")
    ratio = min(1.0, max(0.0, (share - zero) / (full - zero)))
    return RuleResult(
        rule_id=rule_id,
        page_url=page.url,
        status="scored",
        ratio=ratio,
        measured={"total": total, "failed": failed, "share": share},
        explanation=(
            f"{total} {noun} {failed} tanesinde {problem}; doğru olanların oranı "
            f"%{share * 100:.0f} (%{zero * 100:.0f} ve altı sıfır, "
            f"%{full * 100:.0f} tam puan; oran {ratio:.2f})."
        ),
        findings=findings,
    )


@register
class A1:
    id = "A1"
    title = "Metin alternatifleri"
    category: Category = "A"
    scope: Scope = "page"
    needs = frozenset({Need.AXE, Need.DOM})

    async def evaluate(self, ctx: RuleContext) -> RuleResult:
        page = checked_page(ctx)
        if page.axe_violations is None:
            return unchecked(self.id, page)
        tree = LexborHTMLParser(page.html)
        # An icon button is a button without text of its own.
        icon_buttons = [b for b in tree.css(_BUTTONS) if not b.text().strip()]
        return share_result(
            self.id,
            page,
            ctx.params,
            total=len(tree.css(_IMAGES)) + len(icon_buttons),
            findings=axe_findings(self.id, page, _AXE),
            noun="öğeden",
            problem="alternatif metin yok",
        )
