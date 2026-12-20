"""D2: the four security headers of a page, counted as four items.

Content security policy, a framing limit (X-Frame-Options or the policy's
frame-ancestors), X-Content-Type-Options and Referrer-Policy. Passive only: the
rule reads the response headers and does not judge how strict the policy is.
"""

from collections.abc import Callable

from sitescope.core.models import Category, Finding, PageSnapshot, RuleResult
from sitescope.core.rules.base import Need, RuleContext, Scope
from sitescope.core.rules.registry import register

_CSP = "content-security-policy"
_SATISFIED = {0: "0'ı", 1: "1'i", 2: "2'si", 3: "3'ü", 4: "4'ü"}  # suffix by number

type _Headers = dict[str, str]


def security_page(ctx: RuleContext) -> PageSnapshot:
    if ctx.page is None:
        raise ValueError("page-scoped security rules need a page")
    return ctx.page


def lowered(headers: dict[str, str]) -> _Headers:
    """Header names in lower case, values trimmed; servers write them either way."""
    return {name.lower(): value.strip() for name, value in headers.items()}


def _values(sent: _Headers, name: str) -> list[str]:
    """The header's values; one sent twice arrives joined with commas."""
    return [v.strip().lower() for v in sent.get(name, "").split(",") if v.strip()]


def _framing_limited(sent: _Headers) -> bool:
    options = _values(sent, "x-frame-options")
    return (
        bool(options) and set(options) <= {"deny", "sameorigin"}
    ) or "frame-ancestors" in sent.get(_CSP, "").lower()


def _referrer_limited(sent: _Headers) -> bool:
    # In a list of policies the browser uses the last one.
    return _values(sent, "referrer-policy")[-1:] not in ([], ["unsafe-url"])


# (label, evidence header, check, what is wrong)
_ITEMS: list[tuple[str, str, Callable[[_Headers], bool], str]] = [
    (
        "Content-Security-Policy",
        _CSP,
        lambda sent: bool(sent.get(_CSP)),
        "Content-Security-Policy başlığı yok.",
    ),
    (
        "çerçeveleme sınırı",
        "x-frame-options",
        _framing_limited,
        (
            "Sayfanın çerçeve içinde açılması sınırlanmamış: X-Frame-Options ya da "
            "Content-Security-Policy frame-ancestors yok."
        ),
    ),
    (
        "X-Content-Type-Options",
        "x-content-type-options",
        lambda sent: set(_values(sent, "x-content-type-options")) == {"nosniff"},
        "X-Content-Type-Options: nosniff başlığı yok.",
    ),
    (
        "Referrer-Policy",
        "referrer-policy",
        _referrer_limited,
        "Referrer-Policy başlığı yok ya da adresin tamamını her siteye gönderiyor.",
    ),
]


@register
class D2:
    id = "D2"
    title = "Güvenlik başlıkları"
    category: Category = "D"
    scope: Scope = "page"
    needs = frozenset({Need.HEADERS})

    async def evaluate(self, ctx: RuleContext) -> RuleResult:
        page = security_page(ctx)
        sent = lowered(page.headers)
        parts: list[str] = []
        findings: list[Finding] = []
        for label, header, satisfied, message in _ITEMS:
            if satisfied(sent):
                parts.append(f"{label} var")
                continue
            parts.append(f"{label} yok")
            findings.append(
                Finding(
                    rule_id=self.id,
                    severity="moderate",
                    page_url=page.url,
                    message=message,
                    header=header,
                )
            )
        count = len(_ITEMS) - len(findings)
        ratio = count / len(_ITEMS)
        return RuleResult(
            rule_id=self.id,
            page_url=page.url,
            status="scored",
            ratio=ratio,
            measured={"items_satisfied": count, "items_total": len(_ITEMS)},
            explanation=(
                f"{len(_ITEMS)} başlıktan {_SATISFIED[count]} var "
                f"(oran {ratio:.2f}): {', '.join(parts)}."
            ),
            findings=findings,
        )
