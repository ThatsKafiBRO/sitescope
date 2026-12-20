"""A3: form fields with a label and a linked error message, as the share that pass.

axe reports the fields without a usable label. A field marked invalid must also
point to its error message; that is read from the page's HTML. A page without
form fields is not applicable.
"""

from selectolax.lexbor import LexborHTMLParser

from sitescope.core.models import Category, Finding, RuleResult
from sitescope.core.rules.a1 import (
    axe_findings,
    checked_page,
    node_selector,
    share_result,
    unchecked,
)
from sitescope.core.rules.base import Need, RuleContext, Scope
from sitescope.core.rules.registry import register

_AXE = {
    "label": "Form alanının etiketi yok.",
    "select-name": "Seçim alanının etiketi yok.",
    "aria-input-field-name": "Giriş alanının erişilebilir adı yok.",
    "label-title-only": "Form alanı yalnızca title ile adlandırılmış; görünür etiket yok.",
    "form-field-multiple-labels": "Form alanının birden fazla etiketi var.",
}
_FIELDS = (
    "input:not([type=hidden i]):not([type=submit i]):not([type=button i])"
    ":not([type=reset i]):not([type=image i]), select, textarea"
)
_ERROR_LINKS = ("aria-describedby", "aria-errormessage")


@register
class A3:
    id = "A3"
    title = "Formlar"
    category: Category = "A"
    scope: Scope = "page"
    needs = frozenset({Need.AXE, Need.DOM})

    async def evaluate(self, ctx: RuleContext) -> RuleResult:
        page = checked_page(ctx)
        if page.axe_violations is None:
            return unchecked(self.id, page)
        fields = LexborHTMLParser(page.html).css(_FIELDS)
        if not fields:
            return RuleResult(
                rule_id=self.id,
                page_url=page.url,
                status="not_applicable",
                ratio=None,
                measured={"total": 0},
                explanation="Sayfada form alanı yok.",
                findings=[],
            )
        # shortcut: a field failing both checks counts twice, dedupe if it shows up
        findings = axe_findings(self.id, page, _AXE) + [
            Finding(
                rule_id=self.id,
                severity="serious",
                page_url=page.url,
                message="Hatalı işaretlenen alan bir hata mesajına bağlanmamış.",
                selector=node_selector(field),
                snippet=field.html,
            )
            for field in fields
            if (field.attributes.get("aria-invalid") or "").lower() == "true"
            and not any(field.attributes.get(link) for link in _ERROR_LINKS)
        ]
        return share_result(
            self.id,
            page,
            ctx.params,
            total=len(fields),
            findings=findings,
            noun="alandan",
            problem="etiket ya da hata mesajı eksik",
        )
