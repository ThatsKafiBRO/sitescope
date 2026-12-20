"""B4: mobile friendliness as three items: viewport tag, overflow, tap targets.

Only the viewport tag is in the page snapshot today. Horizontal overflow and tap
target sizes are not collected, so those two items are unmeasured and leave the
count instead of being guessed from the HTML.

In a desktop audit those two items do not apply at all: only the viewport tag is
scored. The audit's viewport reaches the rule as the ``viewport`` parameter.
"""

import re

from selectolax.lexbor import LexborHTMLParser

from sitescope.core.models import Category, Finding, RuleResult
from sitescope.core.rules.b2 import measured_items_result
from sitescope.core.rules.base import Need, RuleContext, Scope
from sitescope.core.rules.registry import register

_DEVICE_WIDTH = re.compile(r"width\s*=\s*device-width", re.IGNORECASE)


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
        return measured_items_result(
            self.id,
            page.url,
            [
                tag,
                # shortcut: the snapshot has no overflow or target size data, so these
                # are unmeasured; score them (tap targets between the profile's
                # tap_targets thresholds) once the browser collects them.
                ("yatay taşma", None, []),
                ("dokunma hedefleri", None, []),
            ],
        )
