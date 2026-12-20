"""B4: mobile friendliness as three items: viewport tag, overflow, tap targets.

The page overflows when it is wider than the screen. A tap target is a visible
link, button or form field; it is large enough at the profile's size on both
sides, and the item scales with the share of such targets between the profile's
two thresholds. A snapshot without the two measurements leaves those items
unmeasured, and they leave the count instead of being guessed from the HTML.

In a desktop audit those two items do not apply at all: only the viewport tag is
scored. The audit's viewport reaches the rule as the ``viewport`` parameter.
"""

import re
from collections.abc import Mapping

from pydantic import JsonValue
from selectolax.lexbor import LexborHTMLParser

from sitescope.core.models import Category, Finding, PageSnapshot, RuleResult
from sitescope.core.rules.b2 import Item, _number, measured_items_result
from sitescope.core.rules.base import Need, RuleContext, Scope
from sitescope.core.rules.registry import register

_DEVICE_WIDTH = re.compile(r"width\s*=\s*device-width", re.IGNORECASE)


def _overflow(rule_id: str, page: PageSnapshot) -> tuple[Item, dict[str, float]]:
    if page.overflow_px is None:
        return ("yatay taşma", None, []), {}
    label = f"yatay taşma ({page.overflow_px:.0f} piksel)"
    measured = {"overflow_px": page.overflow_px}
    if page.overflow_px <= 0:
        return (label, 1.0, []), measured
    finding = Finding(
        rule_id=rule_id,
        severity="serious",
        page_url=page.url,
        message=(
            f"Sayfa görünüm alanından {page.overflow_px:.0f} piksel geniş; "
            "yatay kaydırma gerekiyor."
        ),
        selector="html",
    )
    return (label, 0.0, [finding]), measured


def _targets(
    rule_id: str, page: PageSnapshot, params: Mapping[str, JsonValue]
) -> tuple[Item, dict[str, float]]:
    targets = page.tap_targets
    if targets is None:
        return ("dokunma hedefleri", None, []), {}
    side = _number(params, "tap_target_min_px")
    full = _number(params, "tap_targets_full_ratio")
    zero = _number(params, "tap_targets_zero_ratio")
    small = [t for t in targets if t.width < side or t.height < side]
    share = (len(targets) - len(small)) / len(targets) if targets else 1.0
    value = min(1.0, max(0.0, (share - zero) / (full - zero)))
    findings = [
        Finding(
            rule_id=rule_id,
            severity="moderate",
            page_url=page.url,
            message=(
                f"Dokunma hedefi {target.width:.0f}×{target.height:.0f} piksel; "
                f"en az {side:g}×{side:g} olmalı."
            ),
            selector=target.selector,
        )
        for target in small
    ]
    label = (
        f"dokunma hedefleri ({len(targets)} hedefin {len(small)} tanesi "
        f"{side:g}×{side:g} pikselden küçük; yeterli olanlar %{share * 100:.0f}, "
        f"%{full * 100:.0f} tam puan, %{zero * 100:.0f} ve altı sıfır)"
    )
    return (label, value, findings), {
        "tap_targets": len(targets),
        "small_tap_targets": len(small),
        "tap_targets_share": share,
    }


@register
class B4:
    id = "B4"
    title = "Mobil uyum"
    category: Category = "B"
    scope: Scope = "page"
    needs = frozenset({Need.DOM})

    async def evaluate(self, ctx: RuleContext) -> RuleResult:
        page = ctx.page
        if page is None:
            raise ValueError("B4 needs a page")
        tags = LexborHTMLParser(page.html).css("meta[name=viewport i]")
        follows_device = any(
            _DEVICE_WIDTH.search(tag.attributes.get("content") or "") for tag in tags
        )
        viewport = (
            []
            if follows_device
            else [
                Finding(
                    rule_id=self.id,
                    severity="serious",
                    page_url=page.url,
                    message=(
                        "Görünüm alanı etiketi cihaz genişliğini izlemiyor "
                        "(width=device-width yok)."
                        if tags
                        else "Sayfada görünüm alanı (viewport) etiketi yok."
                    ),
                    selector="meta[name=viewport]",
                )
            ]
        )
        tag = ("görünüm alanı etiketi", 0.0 if viewport else 1.0, viewport)
        if ctx.params.get("viewport") == "desktop":
            result = measured_items_result(self.id, page.url, [tag])
            return result.model_copy(
                update={
                    "explanation": result.explanation
                    + " Masaüstü görünümünde yatay taşma: uygulanamaz, "
                    "dokunma hedefleri: uygulanamaz."
                }
            )
        overflow, overflow_measured = _overflow(self.id, page)
        targets, targets_measured = _targets(self.id, page, ctx.params)
        return measured_items_result(
            self.id,
            page.url,
            [tag, overflow, targets],
            {**overflow_measured, **targets_measured},
        )
