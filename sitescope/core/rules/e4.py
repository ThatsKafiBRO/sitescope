"""E4: language consistency, the mistakes in every 1 000 words on a linear scale.

A mistake is a misspelled word or a phrase in another language, as listed in the
page's content_review answer; the rule calls nothing. A mistake counts only when
the page really contains the quoted text as whole words, and once however often
it is listed, so made-up or repeated entries cannot lower the score. Without an answer, or on a page without text, the rule is not applicable.
"""

from sitescope.core.models import Category, Finding, RuleResult
from sitescope.core.rules.a1 import _number
from sitescope.core.rules.base import Need, RuleContext, Scope
from sitescope.core.rules.c1 import linear
from sitescope.core.rules.e1 import (
    CONTENT_REVIEW,
    TEXT_SELECTOR,
    ai_answer,
    ai_page,
    answer_items,
    no_answer,
    quoted,
    visible_text,
)
from sitescope.core.rules.registry import register

_PER_WORDS = 1000
_KINDS = {"spelling": "Yazım hatası", "mixed_language": "Başka dilde ifade"}


@register
class E4:
    id = "E4"
    title = "Dil tutarlılığı"
    category: Category = "E"
    scope: Scope = "page"
    needs = frozenset({Need.DOM, Need.LLM})

    async def evaluate(self, ctx: RuleContext) -> RuleResult:
        page = ai_page(ctx)
        answer = ai_answer(ctx, CONTENT_REVIEW)
        text = visible_text(page.html)
        words = len(text.split())
        if answer is None or words == 0:
            return no_answer(self.id, page)
        findings: list[Finding] = []
        for item in answer_items(answer, "language_issues"):
            mistake = quoted(text, item.get("text"))
            # shortcut: a mistake counts once however often the page repeats it, so
            # an answer listing it many times cannot lower the score.
            if mistake is None or any(f.snippet == mistake for f in findings):
                continue
            kind = _KINDS.get(str(item.get("kind")), "Dil hatası")
            suggestion = item.get("suggestion")
            findings.append(
                Finding(
                    rule_id=self.id,
                    severity="minor",
                    page_url=page.url,
                    message=f'{kind}: "{mistake}".'
                    + (f" Öneri: {suggestion}" if suggestion else ""),
                    selector=TEXT_SELECTOR,
                    snippet=mistake,
                )
            )
        errors = len(findings)
        rate = errors * _PER_WORDS / words
        full = _number(ctx.params, "errors_per_1000_words_full")
        zero = _number(ctx.params, "errors_per_1000_words_zero")
        ratio = linear(rate, full, zero)
        return RuleResult(
            rule_id=self.id,
            page_url=page.url,
            status="scored",
            ratio=ratio,
            measured={
                "errors": errors,
                "words": words,
                "errors_per_1000_words": rate,
            },
            explanation=(
                f"{words} kelimede {errors} yazım ya da dil hatası; 1.000 kelimede "
                f"{rate:.3g} ({full:g} ve altı tam, {zero:g} ve üstü sıfır puan; "
                f"oran {ratio:.2f})."
            ),
            findings=findings,
        )
