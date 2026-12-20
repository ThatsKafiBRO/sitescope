"""D1: redirect to HTTPS, valid certificate and HSTS header, counted as three items.

Passive only: the rule reads the probe results and the start page's response
headers from the snapshot. An item nothing measured stays in the count as
unsatisfied, says so in the explanation and produces no finding. The helper
the site rules with such items share lives here too.
"""

import re

from sitescope.core.models import Category, Finding, RuleResult, Severity
from sitescope.core.rules.base import Need, RuleContext, Scope
from sitescope.core.rules.registry import register

_HSTS = "Strict-Transport-Security"
_MAX_AGE = re.compile(r"max-age\s*=\s*\"?(\d+)", re.IGNORECASE)
_SATISFIED = {0: "0'ı", 1: "1'i", 2: "2'si", 3: "3'ü"}  # suffix follows the number

# (label, value, passed, failed, severity, finding message, evidence); the value
# is None when nothing measured the item.
CheckedItem = tuple[str, bool | None, str, str, Severity, str, dict[str, str]]


def _hsts_enabled(headers: dict[str, str]) -> bool:
    """True when the header is sent with a positive max-age (0 switches HSTS off)."""
    for name, value in headers.items():
        if name.lower() == _HSTS.lower():
            match = _MAX_AGE.search(value)
            return match is not None and int(match.group(1)) > 0
    return False


def checked_items_result(
    rule_id: str, start_url: str, items: list[CheckedItem]
) -> RuleResult:
    """Score site items that are each satisfied, failed (a finding) or unmeasured."""
    satisfied = 0
    unmeasured = 0
    parts: list[str] = []
    findings: list[Finding] = []
    for label, value, passed, failed, severity, message, evidence in items:
        if value is None:
            unmeasured += 1
            parts.append(f"{label} ölçülemedi")
        elif value:
            satisfied += 1
            parts.append(f"{label} {passed}")
        else:
            parts.append(f"{label} {failed}")
            findings.append(
                Finding(
                    rule_id=rule_id,
                    severity=severity,
                    page_url=start_url,
                    message=message,
                    **evidence,
                )
            )

    measured: dict[str, float] = {
        "items_satisfied": satisfied,
        "items_total": len(items),
        "items_unmeasured": unmeasured,
    }
    if unmeasured == len(items):
        return RuleResult(
            rule_id=rule_id,
            page_url=None,
            status="not_applicable",
            ratio=None,
            measured=measured,
            explanation=f"{len(items)} maddenin hiçbiri ölçülemedi.",
            findings=[],
        )

    ratio = satisfied / len(items)
    return RuleResult(
        rule_id=rule_id,
        page_url=None,
        status="scored",
        ratio=ratio,
        measured=measured,
        explanation=(
            f"{len(items)} maddeden {_SATISFIED[satisfied]} sağlandı "
            f"(oran {ratio:.2f}): {', '.join(parts)}."
        ),
        findings=findings,
    )


@register
class D1:
    id = "D1"
    title = "HTTPS"
    category: Category = "D"
    scope: Scope = "site"
    needs = frozenset({Need.HEADERS, Need.PROBES})

    async def evaluate(self, ctx: RuleContext) -> RuleResult:
        site = ctx.site
        start_url = site.site.start_url
        probes = site.probes
        # The start page is visited first; without a page HSTS is unmeasured.
        hsts = _hsts_enabled(site.pages[0].headers) if site.pages else None
        http_url = f"http://{site.site.host}/"
        items: list[CheckedItem] = [
            (
                "HTTPS'e yönlendirme",
                probes.https_redirect if probes else None,
                "var",
                "yok",
                "serious",
                "http adresi HTTPS'e yönlendirilmiyor.",
                {"resource_url": http_url},
            ),
            (
                "sertifika",
                probes.certificate_valid if probes else None,
                "geçerli",
                "geçersiz",
                "critical",
                "Sitenin sertifikası geçerli değil.",
                {"resource_url": start_url},
            ),
            (
                "HSTS başlığı",
                hsts,
                "var",
                "yok",
                "moderate",
                f"{_HSTS} başlığı yok ya da max-age değeri 0.",
                {"header": _HSTS},
            ),
        ]
        return checked_items_result(self.id, start_url, items)
