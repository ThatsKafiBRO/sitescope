"""C3: page weight, the mean of two linear scales: transfer size and request count.

Both are read from the page's resource list; a page without one is not applicable.
"""

from sitescope.core.models import Category, Finding, RuleResult
from sitescope.core.rules.a1 import _number
from sitescope.core.rules.base import Need, RuleContext, Scope
from sitescope.core.rules.c1 import linear, measured_page, unmeasured
from sitescope.core.rules.registry import register

_BYTES_PER_MB = 1_000_000  # as the profile counts it
NO_RESOURCES = "Bu sayfanın kaynak listesi toplanamadı."


@register
class C3:
    id = "C3"
    title = "Sayfa ağırlığı"
    category: Category = "C"
    scope: Scope = "page"
    needs = frozenset({Need.RESOURCES})

    async def evaluate(self, ctx: RuleContext) -> RuleResult:
        page = measured_page(ctx)
        if page.resources is None:
            return unmeasured(self.id, page, NO_RESOURCES)
        total = sum(resource.size_bytes or 0 for resource in page.resources)
        requests = len(page.resources)
        bytes_full = _number(ctx.params, "bytes_full")
        bytes_zero = _number(ctx.params, "bytes_zero")
        requests_full = _number(ctx.params, "requests_full")
        requests_zero = _number(ctx.params, "requests_zero")
        bytes_ratio = linear(total, bytes_full, bytes_zero)
        requests_ratio = linear(requests, requests_full, requests_zero)
        ratio = (bytes_ratio + requests_ratio) / 2
        findings = []
        if total > bytes_full:
            heaviest = max(page.resources, key=lambda r: r.size_bytes or 0)
            findings.append(
                Finding(
                    rule_id=self.id,
                    severity="moderate",
                    page_url=page.url,
                    message=(
                        "Sayfanın en ağır kaynağı: "
                        f"{(heaviest.size_bytes or 0) / _BYTES_PER_MB:.2f} MB."
                    ),
                    resource_url=heaviest.url,
                )
            )
        return RuleResult(
            rule_id=self.id,
            page_url=page.url,
            status="scored",
            ratio=ratio,
            measured={
                "bytes": total,
                "requests": requests,
                "bytes_ratio": bytes_ratio,
                "requests_ratio": requests_ratio,
            },
            explanation=(
                f"Toplam aktarım {total / _BYTES_PER_MB:g} MB "
                f"({bytes_full / _BYTES_PER_MB:g} MB ve altı tam, "
                f"{bytes_zero / _BYTES_PER_MB:g} MB ve üstü sıfır; oran "
                f"{bytes_ratio:.2f}); {requests} istek ({requests_full:g} istek ve "
                f"altı tam, {requests_zero:g} istek ve üstü sıfır; oran "
                f"{requests_ratio:.2f}). İki ölçeğin ortalaması: oran {ratio:.2f}."
            ),
            findings=findings,
        )
