"""A2: text with enough colour contrast, as the share of text elements that pass.

axe measures the contrast and reports the failing elements; the number of text
elements is counted in the page's HTML.
"""

from selectolax.lexbor import LexborHTMLParser

from sitescope.core.models import Category, RuleResult
from sitescope.core.rules.a1 import axe_findings, checked_page, share_result, unchecked
from sitescope.core.rules.base import Need, RuleContext, Scope
from sitescope.core.rules.registry import register

_AXE = {
    "color-contrast": "Metin ile arka plan arasındaki kontrast yetersiz.",
}
_NOT_TEXT = {"script", "style", "noscript", "template"}


def _text_elements(html: str) -> int:
    """Elements of the body that directly hold text."""
    body = LexborHTMLParser(html).body
    if body is None:
        return 0
    return sum(
        1
        for node in body.traverse()
        if node.tag not in _NOT_TEXT
        and any(
            child.tag == "-text" and (child.text() or "").strip()
            for child in node.iter(include_text=True)
        )
    )


@register
class A2:
    id = "A2"
    title = "Renk kontrastı"
    category: Category = "A"
    scope: Scope = "page"
    needs = frozenset({Need.AXE, Need.DOM})

    async def evaluate(self, ctx: RuleContext) -> RuleResult:
        page = checked_page(ctx)
        if page.axe_violations is None:
            return unchecked(self.id, page)
        return share_result(
            self.id,
            page,
            ctx.params,
            total=_text_elements(page.html),
            findings=axe_findings(self.id, page, _AXE),
            noun="metin öğesinden",
            problem="kontrast yetersiz",
        )
