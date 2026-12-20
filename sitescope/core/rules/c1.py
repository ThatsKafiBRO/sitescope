"""C1: loading, the largest contentful paint on a linear scale between two thresholds.

The time comes from the PageSpeed reading of the page; a page PageSpeed did not
measure is not applicable. The browser's own timing depends on the machine it
ran on, so it is shown as information and never scored. The helpers the
performance rules share live here too.
"""

from sitescope.core.models import Category, PageSnapshot, PerfMetrics, RuleResult
from sitescope.core.rules.a1 import _number
from sitescope.core.rules.base import Need, RuleContext, Scope
from sitescope.core.rules.registry import register

_MS_PER_SECOND = 1000


def measured_page(ctx: RuleContext) -> PageSnapshot:
    if ctx.page is None:
        raise ValueError("performance rules need a page")
    return ctx.page


def linear(value: float, full: float, zero: float) -> float:
    """1.0 at the full threshold and better, 0.0 at the zero one and worse."""
    return min(1.0, max(0.0, (zero - value) / (zero - full)))


def unmeasured(
    rule_id: str,
    page: PageSnapshot,
    explanation: str,
    measured: dict[str, float] | None = None,
) -> RuleResult:
    """The result for a page the rule's data was not collected for."""
    return RuleResult(
        rule_id=rule_id,
        page_url=page.url,
        status="not_applicable",
        ratio=None,
        measured=measured or {},
        explanation=explanation,
        findings=[],
    )


def pagespeed_reading(ctx: RuleContext, page: PageSnapshot) -> PerfMetrics:
    """The page's PageSpeed reading; an unmeasured page gives an empty one."""
    return ctx.site.pagespeed.get(page.url) or PerfMetrics()


@register
class C1:
    id = "C1"
    title = "Yüklenme"
    category: Category = "C"
    scope: Scope = "page"
    needs = frozenset({Need.PERF})

    async def evaluate(self, ctx: RuleContext) -> RuleResult:
        page = measured_page(ctx)
        measured: dict[str, float] = {}
        note = ""
        if page.perf is not None and page.perf.lcp_ms is not None:
            measured["browser_lcp_ms"] = page.perf.lcp_ms
            note = (
                " Kendi tarayıcımızın ölçtüğü süre "
                f"{page.perf.lcp_ms / _MS_PER_SECOND:g} sn; yalnızca bilgidir, "
                "puana katılmaz."
            )
        lcp_ms = pagespeed_reading(ctx, page).lcp_ms
        if lcp_ms is None:
            return unmeasured(
                self.id,
                page,
                "Bu sayfanın yüklenme süresi PageSpeed ile ölçülmedi." + note,
                measured,
            )
        full = _number(ctx.params, "lcp_full_ms")
        zero = _number(ctx.params, "lcp_zero_ms")
        ratio = linear(lcp_ms, full, zero)
        return RuleResult(
            rule_id=self.id,
            page_url=page.url,
            status="scored",
            ratio=ratio,
            measured={"lcp_ms": lcp_ms, **measured},
            explanation=(
                "En büyük içeriğin çizilme süresi "
                f"{lcp_ms / _MS_PER_SECOND:g} sn ({full / _MS_PER_SECOND:g} sn ve "
                f"altı tam, {zero / _MS_PER_SECOND:g} sn ve üstü sıfır puan; "
                f"oran {ratio:.2f})." + note
            ),
            findings=[],
        )
