"""C2: stability and responsiveness, the mean of two linear scales.

Layout shift and blocking time come from the PageSpeed reading of the page; a
page PageSpeed did not measure is not applicable. The browser's own values are
shown as information and never scored.
"""

from sitescope.core.models import Category, RuleResult
from sitescope.core.rules.a1 import _number
from sitescope.core.rules.base import Need, RuleContext, Scope
from sitescope.core.rules.c1 import linear, measured_page, pagespeed_reading, unmeasured
from sitescope.core.rules.registry import register

# (PerfMetrics field, label, unit, full parameter, zero parameter, ratio key)
_SCALES = [
    ("cls", "düzen kayması", "", "cls_full", "cls_zero", "cls_ratio"),
    ("tbt_ms", "engelleme süresi", " ms", "tbt_full_ms", "tbt_zero_ms", "tbt_ratio"),
]


@register
class C2:
    id = "C2"
    title = "Kararlılık ve tepki"
    category: Category = "C"
    scope: Scope = "page"
    needs = frozenset({Need.PERF})

    async def evaluate(self, ctx: RuleContext) -> RuleResult:
        page = measured_page(ctx)
        reading = pagespeed_reading(ctx, page)
        measured: dict[str, float] = {}
        ratios: list[float] = []
        parts: list[str] = []
        own: list[str] = []
        for field, label, unit, full_name, zero_name, ratio_key in _SCALES:
            browser: float | None = getattr(page.perf, field, None)
            if browser is not None:
                measured[f"browser_{field}"] = browser
                own.append(f"{label} {browser:g}{unit}")
            value: float | None = getattr(reading, field)
            if value is None:
                continue
            full = _number(ctx.params, full_name)
            zero = _number(ctx.params, zero_name)
            ratio = linear(value, full, zero)
            measured[field] = value
            measured[ratio_key] = ratio
            ratios.append(ratio)
            parts.append(
                f"{label} {value:g}{unit} ({full:g}{unit} ve altı tam, "
                f"{zero:g}{unit} ve üstü sıfır; oran {ratio:.2f})"
            )
        note = (
            f" Kendi tarayıcımızın ölçümü ({', '.join(own)}) yalnızca bilgidir, "
            "puana katılmaz."
            if own
            else ""
        )
        if not ratios:
            return unmeasured(
                self.id,
                page,
                "Bu sayfanın düzen kayması ve engelleme süresi PageSpeed ile "
                "ölçülmedi." + note,
                measured,
            )
        mean = sum(ratios) / len(ratios)
        return RuleResult(
            rule_id=self.id,
            page_url=page.url,
            status="scored",
            ratio=mean,
            measured=measured,
            explanation=(
                f"Ölçülen: {'; '.join(parts)}. Ölçeklerin ortalaması: "
                f"oran {mean:.2f}." + note
            ),
            findings=[],
        )
