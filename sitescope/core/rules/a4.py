"""A4: page structure, counted as four satisfied items.

One main heading is counted in the page's HTML; heading order, the main landmark
and the document language come from axe. The helper the item rules A4 and A5
share lives here too.
"""

from selectolax.lexbor import LexborHTMLParser

from sitescope.core.models import Category, Finding, PageSnapshot, RuleResult
from sitescope.core.rules.a1 import axe_findings, checked_page, unchecked
from sitescope.core.rules.base import Need, RuleContext, Scope
from sitescope.core.rules.registry import register

_MAIN_HEADING = 'h1, [role=heading][aria-level="1"]'
_ORDER = {"heading-order": "Başlık düzeyi atlıyor."}
_LANDMARK = {
    "landmark-one-main": "Sayfada ana bölge (main) yok.",
    "landmark-no-duplicate-main": "Sayfada birden fazla ana bölge (main) var.",
}
_LANGUAGE = {
    "html-has-lang": "Belgenin dili belirtilmemiş (html lang).",
    "html-lang-valid": "Belgenin dil kodu geçerli değil.",
}


def items_result(
    rule_id: str, page: PageSnapshot, items: list[tuple[str, list[Finding]]]
) -> RuleResult:
    """Score (label, findings) items: an item without findings is satisfied."""
    satisfied = sum(1 for _, findings in items if not findings)
    ratio = satisfied / len(items)
    parts = ", ".join(
        f"{label}: {'sağlanmadı' if findings else 'sağlandı'}"
        for label, findings in items
    )
    return RuleResult(
        rule_id=rule_id,
        page_url=page.url,
        status="scored",
        ratio=ratio,
        measured={"items_satisfied": satisfied, "items_total": len(items)},
        explanation=(
            f"{len(items)} maddeden {satisfied} tanesi sağlandı "
            f"(oran {ratio:.2f}): {parts}."
        ),
        findings=[finding for _, findings in items for finding in findings],
    )


@register
class A4:
    id = "A4"
    title = "Yapı"
    category: Category = "A"
    scope: Scope = "page"
    needs = frozenset({Need.AXE, Need.DOM})

    async def evaluate(self, ctx: RuleContext) -> RuleResult:
        page = checked_page(ctx)
        if page.axe_violations is None:
            return unchecked(self.id, page)
        headings = len(LexborHTMLParser(page.html).css(_MAIN_HEADING))
        main_heading = (
            []
            if headings == 1
            else [
                Finding(
                    rule_id=self.id,
                    severity="moderate",
                    page_url=page.url,
                    message=(
                        f"Sayfada {headings} ana başlık (h1) var; tek olmalı."
                        if headings
                        else "Sayfada ana başlık (h1) yok."
                    ),
                    selector="h1",
                )
            ]
        )
        return items_result(
            self.id,
            page,
            [
                ("tek ana başlık", main_heading),
                ("başlık sırası", axe_findings(self.id, page, _ORDER)),
                ("ana bölge", axe_findings(self.id, page, _LANDMARK)),
                ("belge dili", axe_findings(self.id, page, _LANGUAGE)),
            ],
        )
