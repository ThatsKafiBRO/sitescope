"""B3: structured data, counted as four satisfied items.

Share title, share description and share image are the Open Graph tags; the
fourth item is a JSON-LD block that parses.
"""

import json

from selectolax.lexbor import LexborHTMLParser

from sitescope.core.models import Category, Finding, PageSnapshot, RuleResult
from sitescope.core.rules.a4 import items_result
from sitescope.core.rules.base import Need, RuleContext, Scope
from sitescope.core.rules.registry import register

_JSON_LD = 'script[type="application/ld+json"]'
# (item label, Open Graph property)
_SHARE_TAGS = [
    ("paylaşım başlığı", "og:title"),
    ("paylaşım açıklaması", "og:description"),
    ("paylaşım görseli", "og:image"),
]


def _finding(rule_id: str, page: PageSnapshot, message: str, selector: str) -> Finding:
    return Finding(
        rule_id=rule_id,
        severity="minor",
        page_url=page.url,
        message=message,
        selector=selector,
    )


def _json_ld(rule_id: str, page: PageSnapshot, tree: LexborHTMLParser) -> list[Finding]:
    blocks = tree.css(_JSON_LD)
    if not blocks:
        return [
            _finding(rule_id, page, "Sayfada JSON-LD yapısal verisi yok.", _JSON_LD)
        ]
    for block in blocks:
        try:
            if json.loads(block.text()):
                return []
        except ValueError:
            continue
    return [_finding(rule_id, page, "JSON-LD bloğu geçerli JSON değil.", _JSON_LD)]


@register
class B3:
    id = "B3"
    title = "Yapısal veri"
    category: Category = "B"
    scope: Scope = "page"
    needs = frozenset({Need.DOM})

    async def evaluate(self, ctx: RuleContext) -> RuleResult:
        page = ctx.page
        if page is None:
            raise ValueError("B3 needs a page")
        tree = LexborHTMLParser(page.html)
        items = [
            (
                label,
                []
                if any(
                    (node.attributes.get("content") or "").strip()
                    for node in tree.css(f'meta[property="{name}" i]')
                )
                else [
                    _finding(
                        self.id,
                        page,
                        f"Sayfada {name} etiketi yok ya da boş.",
                        f'meta[property="{name}"]',
                    )
                ],
            )
            for label, name in _SHARE_TAGS
        ]
        items.append(("JSON-LD", _json_ld(self.id, page, tree)))
        return items_result(self.id, page, items)
