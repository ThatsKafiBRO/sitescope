"""A5: keyboard and focus, counted as three satisfied items.

Keyboard order and the way to skip to the content come from axe. axe has no
check for a visible focus indicator: the browser walks the first focusable
elements with the Tab key and notes which of them then look different (outline,
shadow, border or background). The item is satisfied when at least the
profile's share of them do. A snapshot without that walk falls back to looking
for styles in the page's HTML that remove the outline.
"""

import re
from collections.abc import Mapping

from pydantic import JsonValue
from selectolax.lexbor import LexborHTMLParser

from sitescope.core.models import Category, Finding, PageSnapshot, RuleResult
from sitescope.core.rules.a1 import (
    _number,
    axe_findings,
    checked_page,
    node_selector,
    unchecked,
)
from sitescope.core.rules.a4 import items_result
from sitescope.core.rules.base import Need, RuleContext, Scope
from sitescope.core.rules.registry import register

_ORDER = {
    "tabindex": "Pozitif tabindex klavye sırasını bozuyor.",
    "scrollable-region-focusable": "Kaydırılabilir bölgeye klavyeyle ulaşılamıyor.",
    "nested-interactive": "İç içe etkileşimli öğeye klavyeyle ulaşılamıyor.",
    "frame-focusable-content": "Çerçevenin içeriğine klavyeyle ulaşılamıyor.",
}
_SKIP = {
    "bypass": "Yinelenen bölümleri atlayıp içeriğe geçmenin bir yolu yok.",
    "skip-link": "İçeriğe atlama bağlantısının hedefi yok.",
}
_NO_OUTLINE = re.compile(
    r"outline(?:-style|-width)?\s*:\s*(?:none|0)(?![.\d])", re.IGNORECASE
)


def _outline_removed(rule_id: str, page: PageSnapshot) -> list[Finding]:
    # Only for a snapshot without the focus walk: external stylesheets are not in
    # it, so only style elements and style attributes are read.
    tree = LexborHTMLParser(page.html)
    sources = [("style", node.text()) for node in tree.css("style")] + [
        (node_selector(node), node.attributes.get("style") or "")
        for node in tree.css("[style]")
    ]
    return [
        Finding(
            rule_id=rule_id,
            severity="serious",
            page_url=page.url,
            message="Stil odak çerçevesini kaldırıyor; odak göstergesi görünmeyebilir.",
            selector=selector,
            snippet=match.group(0),
        )
        for selector, css in sources
        if (match := _NO_OUTLINE.search(css))
    ]


def _focus_indicator(
    rule_id: str, page: PageSnapshot, params: Mapping[str, JsonValue]
) -> tuple[list[Finding], str, dict[str, float]]:
    """The item's findings, its sentence for the explanation and what was counted."""
    checks = page.focus_checks
    if checks is None:
        return _outline_removed(rule_id, page), "", {}
    needed = _number(params, "focus_indicator_min_ratio")
    marked = sum(1 for check in checks if check.indicator)
    share = marked / len(checks) if checks else 1.0
    findings = [
        Finding(
            rule_id=rule_id,
            severity="serious",
            page_url=page.url,
            message=(
                "Öğe klavyeyle odaklanınca görünür bir gösterge yok (çerçeve, "
                "gölge, kenarlık ya da arka plan değişmiyor)."
            ),
            selector=check.selector,
        )
        for check in checks
        if not check.indicator and share < needed
    ]
    detail = (
        f" Odak göstergesi: Tab ile gezilen {len(checks)} öğenin {marked} tanesinde "
        f"var (%{share * 100:.0f}; en az %{needed * 100:.0f} olmalı)."
    )
    return findings, detail, {"focus_checked": len(checks), "focus_marked": marked}


@register
class A5:
    id = "A5"
    title = "Klavye ve odak"
    category: Category = "A"
    scope: Scope = "page"
    needs = frozenset({Need.AXE, Need.DOM})

    async def evaluate(self, ctx: RuleContext) -> RuleResult:
        page = checked_page(ctx)
        if page.axe_violations is None:
            return unchecked(self.id, page)
        focus, detail, counted = _focus_indicator(self.id, page, ctx.params)
        result = items_result(
            self.id,
            page,
            [
                ("klavye sırası", axe_findings(self.id, page, _ORDER)),
                ("odak göstergesi", focus),
                ("içeriğe atlama yolu", axe_findings(self.id, page, _SKIP)),
            ],
        )
        return result.model_copy(
            update={
                "explanation": result.explanation + detail,
                "measured": {**result.measured, **counted},
            }
        )
