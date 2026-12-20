"""D4: mixed content, the count of violations on a linear scale down to zero.

A violation is a file an HTTPS page loads over HTTP or a form it sends to an
HTTP address. The browser blocks or upgrades most such loads, so they never
reach the resource list; the addresses written in the markup are counted too.
A page served over HTTP is not applicable: D1 already covers it.
"""

from selectolax.lexbor import LexborHTMLParser, LexborNode

from sitescope.core.models import Category, Finding, RuleResult
from sitescope.core.rules.a1 import _number, node_selector
from sitescope.core.rules.base import Need, RuleContext, Scope
from sitescope.core.rules.c1 import linear, unmeasured
from sitescope.core.rules.d2 import security_page
from sitescope.core.rules.registry import register

# shortcut: srcset and CSS url() are not read; add them if real sites show the need.
_LOADS = (
    "script[src], img[src], iframe[src], audio[src], video[src], source[src], "
    'embed[src], track[src], input[type="image" i][src], '
    'link[rel~="stylesheet" i][href], object[data]'
)
_FORMS = "form[action], [formaction]"


def _is_http(address: str | None) -> bool:
    return (address or "").strip().lower().startswith("http://")


def _in_noscript(node: LexborNode) -> bool:
    parent = node.parent
    while parent is not None:
        if parent.tag == "noscript":
            return True
        parent = parent.parent
    return False


@register
class D4:
    id = "D4"
    title = "Karışık içerik"
    category: Category = "D"
    scope: Scope = "page"
    needs = frozenset({Need.DOM, Need.RESOURCES})

    async def evaluate(self, ctx: RuleContext) -> RuleResult:
        page = security_page(ctx)
        if not page.final_url.lower().startswith("https://"):
            return unmeasured(
                self.id,
                page,
                "Sayfa HTTPS ile sunulmuyor; karışık içerik yalnızca HTTPS "
                "sayfalarda ölçülür.",
            )
        tree = LexborHTMLParser(page.html)
        # Keyed by address: one written in the markup and also loaded counts once.
        loads: dict[str, None] = {}
        for node in tree.css(_LOADS):
            attributes = node.attributes
            address = (
                attributes.get("src")
                or attributes.get("href")
                or attributes.get("data")
            )
            # The audit browser runs scripts, so a noscript fallback is never loaded.
            if address and _is_http(address) and not _in_noscript(node):
                loads[address.strip()] = None
        for resource in page.resources or []:
            if _is_http(resource.url):
                loads[resource.url] = None
        findings = [
            Finding(
                rule_id=self.id,
                severity="serious",
                page_url=page.url,
                message="HTTPS sayfa bu kaynağı HTTP üzerinden yüklüyor.",
                resource_url=address,
            )
            for address in loads
        ]
        forms = 0
        for node in tree.css(_FORMS):
            target = node.attributes.get("formaction") or node.attributes.get("action")
            if target and _is_http(target):
                forms += 1
                findings.append(
                    Finding(
                        rule_id=self.id,
                        severity="serious",
                        page_url=page.url,
                        message="Form güvensiz (HTTP) bir adrese gönderiliyor.",
                        selector=node_selector(node),
                        resource_url=target.strip(),
                    )
                )
        violations = len(findings)
        full = _number(ctx.params, "violations_full")
        zero = _number(ctx.params, "violations_zero")
        ratio = linear(violations, full, zero)
        note = (
            " Sayfanın kaynak listesi toplanamadı; yalnızca HTML'deki adreslere bakıldı."
            if page.resources is None
            else ""
        )
        return RuleResult(
            rule_id=self.id,
            page_url=page.url,
            status="scored",
            ratio=ratio,
            measured={
                "violations": violations,
                "http_resources": len(loads),
                "insecure_forms": forms,
            },
            explanation=(
                f"{violations} ihlal: {len(loads)} HTTP kaynak, {forms} güvensiz form "
                f"hedefi ({full:g} ihlal tam, {zero:g} ihlal ve üstü sıfır puan; "
                f"oran {ratio:.2f})." + note
            ),
            findings=findings,
        )
