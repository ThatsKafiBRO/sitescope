"""D5: information leakage, the count of headers that disclose a version.

A header counts when its value carries a version number: "nginx/1.18.0" does,
the bare product name "nginx" does not. Each header is counted once for the
site, on the first page that sent it. Passive only: the rule does not probe for
versions the server keeps to itself.
"""

import re

from sitescope.core.models import Category, Finding, RuleResult
from sitescope.core.rules.a1 import _number
from sitescope.core.rules.base import Need, RuleContext, Scope
from sitescope.core.rules.c1 import linear
from sitescope.core.rules.d2 import lowered
from sitescope.core.rules.registry import register

_HEADERS = (
    "server",
    "x-powered-by",
    "x-aspnet-version",
    "x-aspnetmvc-version",
    "x-generator",
)
# A number standing on its own: "nginx/1.18.0", "Drupal 10"; not "AmazonS3".
_VERSION = re.compile(r"(?:^|[/\s])v?\d+(?:\.\d+)*\b")


@register
class D5:
    id = "D5"
    title = "Bilgi sızıntısı"
    category: Category = "D"
    scope: Scope = "site"
    needs = frozenset({Need.HEADERS})

    async def evaluate(self, ctx: RuleContext) -> RuleResult:
        pages = [(page.url, lowered(page.headers)) for page in ctx.site.pages]
        if not pages:
            return RuleResult(
                rule_id=self.id,
                page_url=None,
                status="not_applicable",
                ratio=None,
                measured={},
                explanation="Hiç sayfa toplanamadı; başlıklar ölçülemedi.",
                findings=[],
            )
        findings: list[Finding] = []
        for header in _HEADERS:
            for url, sent in pages:
                value = sent.get(header, "")
                if _VERSION.search(value):
                    findings.append(
                        Finding(
                            rule_id=self.id,
                            severity="minor",
                            page_url=url,
                            message=f"Başlık sürüm açıklıyor: {header}: {value}",
                            header=header,
                        )
                    )
                    break
        count = len(findings)
        full = _number(ctx.params, "headers_full")
        zero = _number(ctx.params, "headers_zero")
        ratio = linear(count, full, zero)
        return RuleResult(
            rule_id=self.id,
            page_url=None,
            status="scored",
            ratio=ratio,
            measured={"headers": count},
            explanation=(
                f"Sürüm açıklayan {count} başlık ({full:g} başlık tam, {zero:g} "
                f"başlık ve üstü sıfır puan; oran {ratio:.2f})."
            ),
            findings=findings,
        )
