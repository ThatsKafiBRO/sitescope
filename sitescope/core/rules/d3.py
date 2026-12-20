"""D3: cookies, as the share that carries Secure, HttpOnly and SameSite.

SameSite counts when it is Lax or Strict; None switches the protection off. A
page without cookies is not applicable. Passive only: the rule sees the flags
the browser holds, not what a cookie is used for.
"""

from sitescope.core.models import Category, Cookie, Finding, RuleResult
from sitescope.core.rules.a1 import share_result
from sitescope.core.rules.base import Need, RuleContext, Scope
from sitescope.core.rules.c1 import unmeasured
from sitescope.core.rules.d2 import security_page
from sitescope.core.rules.registry import register


def _missing_flags(cookie: Cookie) -> list[str]:
    flags = [
        ("Secure", cookie.secure),
        ("HttpOnly", cookie.http_only),
        ("SameSite", (cookie.same_site or "").lower() in ("lax", "strict")),
    ]
    return [name for name, present in flags if not present]


@register
class D3:
    id = "D3"
    title = "Çerezler"
    category: Category = "D"
    scope: Scope = "page"
    needs = frozenset({Need.HEADERS})  # cookies are collected with the headers

    async def evaluate(self, ctx: RuleContext) -> RuleResult:
        page = security_page(ctx)
        if page.cookies is None:
            return unmeasured(self.id, page, "Bu sayfanın çerezleri okunamadı.")
        if not page.cookies:
            return unmeasured(self.id, page, "Bu sayfada çerez yok.")
        findings = [
            Finding(
                rule_id=self.id,
                severity="moderate",
                page_url=page.url,
                message=f"{cookie.name} çerezinde eksik bayrak: {', '.join(missing)}.",
                header="set-cookie",
            )
            for cookie in page.cookies
            if (missing := _missing_flags(cookie))
        ]
        return share_result(
            self.id,
            page,
            ctx.params,
            total=len(page.cookies),
            findings=findings,
            noun="çerezden",
            problem="güvenlik bayrağı eksik",
        )
