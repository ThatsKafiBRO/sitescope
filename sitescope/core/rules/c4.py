"""C4: images, as the share that is suitable between the profile's two thresholds.

Only the format is judged today, from the content type of each image the page
loaded. Whether an image fits the size it is shown at and whether images below
the first screen load lazily need the rendered size and position of each image,
which the snapshot does not carry; they are left unmeasured instead of guessed.
"""

from sitescope.core.models import Category, Finding, RuleResult
from sitescope.core.rules.a1 import share_result
from sitescope.core.rules.base import Need, RuleContext, Scope
from sitescope.core.rules.c1 import measured_page, unmeasured
from sitescope.core.rules.c3 import NO_RESOURCES
from sitescope.core.rules.registry import register

# Raster formats a modern one (WebP, AVIF) replaces; vector and icon files stay.
_LEGACY = {"image/jpeg", "image/png", "image/gif", "image/bmp"}


def _media_type(headers: dict[str, str]) -> str:
    return headers.get("content-type", "").split(";")[0].strip().lower()


@register
class C4:
    id = "C4"
    title = "Görseller"
    category: Category = "C"
    scope: Scope = "page"
    needs = frozenset({Need.RESOURCES})

    async def evaluate(self, ctx: RuleContext) -> RuleResult:
        page = measured_page(ctx)
        if page.resources is None:
            return unmeasured(self.id, page, NO_RESOURCES)
        images = [r for r in page.resources if r.type == "image"]
        findings = [
            Finding(
                rule_id=self.id,
                severity="minor",
                page_url=page.url,
                message=f"Görsel modern bir biçimde (WebP, AVIF) değil: {kind}.",
                resource_url=image.url,
            )
            for image in images
            if (kind := _media_type(image.headers)) in _LEGACY
        ]
        result = share_result(
            self.id,
            page,
            ctx.params,
            total=len(images),
            findings=findings,
            noun="görselden",
            problem="biçim modern değil",
        )
        # shortcut: size fit and lazy loading are unmeasured because the snapshot
        # has no rendered image size or position; judge them once it does.
        return result.model_copy(
            update={
                "explanation": result.explanation
                + " Boyut uygunluğu ve gecikmeli yükleme ölçülemedi."
            }
        )
