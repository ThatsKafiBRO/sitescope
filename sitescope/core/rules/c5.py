"""C5: caching and compression, as the share of static files that have both.

A static file (stylesheet, script, image, font) is fine when its headers let a
browser reuse it and, for a text format, when it was sent compressed.
"""

import re
from email.utils import parsedate_to_datetime

from sitescope.core.models import Category, Finding, Resource, RuleResult
from sitescope.core.rules.a1 import share_result
from sitescope.core.rules.base import Need, RuleContext, Scope
from sitescope.core.rules.c1 import measured_page, unmeasured
from sitescope.core.rules.c3 import NO_RESOURCES
from sitescope.core.rules.registry import register

_STATIC = {"stylesheet", "script", "image", "font"}
_TEXT = {"stylesheet", "script"}  # plus SVG images; other images and fonts are packed
_MAX_AGE = re.compile(r"(?<![\w-])max-age\s*=\s*(\d+)")
_NOT_STORED = ("no-store", "no-cache")
_NOT_COMPRESSED = ("", "identity")


def _cacheable(headers: dict[str, str]) -> bool:
    control = headers.get("cache-control", "").lower()
    if any(directive in control for directive in _NOT_STORED):
        return False
    if age := _MAX_AGE.search(control):
        return int(age.group(1)) > 0
    try:
        # shortcut: a past date still passes, the snapshot has no fetch time to
        # compare with; compare once resources carry their Date header.
        parsedate_to_datetime(headers["expires"])
    except (KeyError, ValueError):
        return False
    return True


def _compressed(resource: Resource) -> bool:
    content_type = resource.headers.get("content-type", "").lower()
    encoding = resource.headers.get("content-encoding", "").strip().lower()
    is_text = resource.type in _TEXT or "svg" in content_type
    return not is_text or encoding not in _NOT_COMPRESSED


@register
class C5:
    id = "C5"
    title = "Önbellek ve sıkıştırma"
    category: Category = "C"
    scope: Scope = "page"
    needs = frozenset({Need.RESOURCES})

    async def evaluate(self, ctx: RuleContext) -> RuleResult:
        page = measured_page(ctx)
        if page.resources is None:
            return unmeasured(self.id, page, NO_RESOURCES)
        files = [r for r in page.resources if r.type in _STATIC]
        findings = []
        for file in files:
            # (header that is the evidence, what is wrong)
            problems = []
            if not _cacheable(file.headers):
                problems.append(("cache-control", "önbellek süresi yok"))
            if not _compressed(file):
                problems.append(("content-encoding", "sıkıştırılmadan gönderiliyor"))
            if problems:
                findings.append(
                    Finding(
                        rule_id=self.id,
                        severity="minor",
                        page_url=page.url,
                        message=f"Dosya: {' ve '.join(text for _, text in problems)}.",
                        resource_url=file.url,
                        header=problems[0][0],
                    )
                )
        return share_result(
            self.id,
            page,
            ctx.params,
            total=len(files),
            findings=findings,
            noun="statik dosyadan",
            problem="önbellek başlığı ya da sıkıştırma eksik",
        )
