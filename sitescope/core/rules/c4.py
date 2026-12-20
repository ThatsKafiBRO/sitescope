"""C4: images, as the share that is suitable between the profile's two thresholds.

An img element is suitable when it meets every criterion that applies to it: a
modern format (from the content type of its file), a file no wider than the
profile's factor times the width it is shown at, and lazy loading when it is
below the first screen. Lazy loading on the first screen is not a fault, and
CSS background images are not counted. A snapshot without the shown images is
judged by the format of every image the page loaded, and says so.
"""

from collections.abc import Mapping

from pydantic import JsonValue

from sitescope.core.models import (
    Category,
    Finding,
    PageSnapshot,
    RuleResult,
    ShownImage,
)
from sitescope.core.rules.a1 import _number, share_result
from sitescope.core.rules.base import Need, RuleContext, Scope
from sitescope.core.rules.c1 import measured_page, unmeasured
from sitescope.core.rules.c3 import NO_RESOURCES
from sitescope.core.rules.registry import register

# Raster formats a modern one (WebP, AVIF) replaces; vector and icon files stay.
_LEGACY = {"image/jpeg", "image/png", "image/gif", "image/bmp"}


_VECTOR = "image/svg+xml"  # has no pixel width of its own to compare


def _media_type(headers: dict[str, str]) -> str:
    return headers.get("content-type", "").split(";")[0].strip().lower()


def _faults(image: ShownImage, kind: str, factor: float) -> list[str]:
    faults = []
    if kind in _LEGACY:
        faults.append(f"biçim modern değil ({kind})")
    if (
        kind != _VECTOR
        and image.shown_width > 0
        and image.natural_width > factor * image.shown_width
    ):
        faults.append(
            f"doğal genişlik {image.natural_width:g} piksel, gösterilen "
            f"{image.shown_width:g} piksel ({factor:g} katından büyük)"
        )
    if image.below_first_screen and not image.lazy:
        faults.append("ilk ekranın altında ama gecikmeli yüklenmiyor")
    return faults


def _shown_images(
    rule_id: str,
    page: PageSnapshot,
    images: list[ShownImage],
    params: Mapping[str, JsonValue],
) -> RuleResult:
    factor = _number(params, "oversize_factor")
    kinds = {r.url: _media_type(r.headers) for r in page.resources or []}
    findings = [
        Finding(
            rule_id=rule_id,
            severity="minor",
            page_url=page.url,
            message=f"Görsel uygun değil: {'; '.join(faults)}.",
            resource_url=image.url,
        )
        for image in images
        if (faults := _faults(image, kinds.get(image.url, ""), factor))
    ]
    result = share_result(
        rule_id,
        page,
        params,
        total=len(images),
        findings=findings,
        noun="görselden",
        problem="ölçütlerden en az biri sağlanmıyor",
    )
    return result.model_copy(
        update={
            "explanation": result.explanation
            + f" Ölçütler: modern biçim; doğal genişlik gösterilenin en çok {factor:g}"
            " katı; ilk ekranın altındaysa gecikmeli yükleme."
        }
    )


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
        if page.images is not None:
            return _shown_images(self.id, page, page.images, ctx.params)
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
        # A snapshot taken without the shown images: only the format can be judged.
        return result.model_copy(
            update={
                "explanation": result.explanation
                + " Boyut uygunluğu ve gecikmeli yükleme ölçülemedi."
            }
        )
