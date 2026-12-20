"""A5: keyboard and focus, counted as three satisfied items.

Keyboard order and the way to skip to the content come from axe. axe has no
check for a visible focus indicator, so that item looks for styles in the page's
HTML that remove the outline.
"""

import re

from selectolax.lexbor import LexborHTMLParser

from sitescope.core.models import Category, Finding, PageSnapshot, RuleResult
from sitescope.core.rules.a1 import (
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
    # shortcut: external stylesheets are not in the snapshot, so only style
    # elements and style attributes are read; upgrade when stylesheets are collected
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
        return items_result(
            self.id,
            page,
            [
                ("klavye sırası", axe_findings(self.id, page, _ORDER)),
                ("odak göstergesi", _outline_removed(self.id, page)),
                ("içeriğe atlama yolu", axe_findings(self.id, page, _SKIP)),
            ],
        )
