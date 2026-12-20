"""B1, page part: title and meta description length, counted as satisfied items.

B1 is two rule objects; the site part checks that titles are unique across pages.
"""

from collections.abc import Mapping

from pydantic import JsonValue
from selectolax.lexbor import LexborHTMLParser

from sitescope.core.models import Category, Finding, RuleResult
from sitescope.core.rules.base import Need, RuleContext, Scope
from sitescope.core.rules.registry import register

_SATISFIED = {0: "0'ı", 1: "1'i", 2: "2'si"}  # Turkish suffix follows the number


def _limit(params: Mapping[str, JsonValue], name: str) -> int:
    value = params[name]
    if not isinstance(value, int):
        raise TypeError(f"B1 parameter {name} must be an integer")
    return value


@register
class B1Page:
    id = "B1"
    title = "Başlık ve açıklama"
    category: Category = "B"
    scope: Scope = "page"
    needs = frozenset({Need.DOM})

    async def evaluate(self, ctx: RuleContext) -> RuleResult:
        page = ctx.page
        if page is None:
            raise ValueError("B1 page part needs a page")

        tree = LexborHTMLParser(page.html)
        title = tree.css_first("title")
        description = tree.css_first("meta[name=description i]")
        # (label, finding subject, selector, text, minimum, maximum)
        items = [
            (
                "başlık",
                "Sayfa başlığı",
                "title",
                title.text().strip() if title else "",
                _limit(ctx.params, "title_min"),
                _limit(ctx.params, "title_max"),
            ),
            (
                "açıklama",
                "Meta açıklaması",
                "meta[name=description]",
                (description.attributes.get("content") or "").strip()
                if description
                else "",
                _limit(ctx.params, "description_min"),
                _limit(ctx.params, "description_max"),
            ),
        ]

        satisfied = 0
        parts: list[str] = []
        findings: list[Finding] = []
        for label, subject, selector, text, minimum, maximum in items:
            length = len(text)
            measured = f"{length} karakter" if text else "yok"
            parts.append(f"{label} {measured} ({minimum}–{maximum} olmalı)")
            if minimum <= length <= maximum:
                satisfied += 1
                continue
            if not text:
                problem = "eksik"
            elif length < minimum:
                problem = f"kısa: {length} karakter, en az {minimum} olmalı"
            else:
                problem = f"uzun: {length} karakter, en çok {maximum} olmalı"
            findings.append(
                Finding(
                    rule_id=self.id,
                    severity="moderate" if text else "serious",
                    page_url=page.url,
                    message=f"{subject} {problem}.",
                    selector=selector,
                )
            )

        ratio = satisfied / len(items)
        return RuleResult(
            rule_id=self.id,
            page_url=page.url,
            status="scored",
            ratio=ratio,
            measured={
                "title_length": len(items[0][3]),
                "description_length": len(items[1][3]),
                "items_satisfied": satisfied,
                "items_total": len(items),
            },
            explanation=(
                f"{len(items)} maddeden {_SATISFIED[satisfied]} sağlandı "
                f"(oran {ratio:.2f}): {', '.join(parts)}."
            ),
            findings=findings,
        )


@register
class B1Site:
    # shortcut: the profile has one B1 weight, so this result shares the id and is
    # averaged with the page results; give it its own weight once the profile has one.
    id = "B1"
    title = "Başlık ve açıklama"
    category: Category = "B"
    scope: Scope = "site"
    needs = frozenset({Need.DOM})

    async def evaluate(self, ctx: RuleContext) -> RuleResult:
        # Pages without a title are the page part's finding, not a duplicate.
        titled: dict[str, list[tuple[str, str]]] = {}
        for page in ctx.site.pages:
            node = LexborHTMLParser(page.html).css_first("title")
            text = node.text().strip() if node else ""
            if text:
                titled.setdefault(text.casefold(), []).append((page.url, text))
        total = sum(len(group) for group in titled.values())
        if total < 2:
            return RuleResult(
                rule_id=self.id,
                page_url=None,
                status="not_applicable",
                ratio=None,
                measured={"pages": total},
                explanation="Başlıkları karşılaştırmak için en az iki sayfa gerekir.",
                findings=[],
            )

        findings = [
            Finding(
                rule_id=self.id,
                severity="moderate",
                page_url=url,
                message=f"Bu başlık {len(group)} sayfada aynı.",
                selector="title",
                snippet=text,
            )
            for group in titled.values()
            if len(group) > 1
            for url, text in group
        ]
        ratio = 0.0 if findings else 1.0
        return RuleResult(
            rule_id=self.id,
            page_url=None,
            status="scored",
            ratio=ratio,
            measured={"pages": total, "duplicate_pages": len(findings)},
            explanation=(
                f"{total} sayfanın {len(findings)} tanesinde başlık başka bir "
                f"sayfayla aynı (hepsi benzersiz olmalı; oran {ratio:.2f})."
                if findings
                else f"{total} sayfanın başlıkları benzersiz (oran {ratio:.2f})."
            ),
            findings=findings,
        )
