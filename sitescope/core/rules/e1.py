"""E1: readability, the AI's score of the page text between the profile's two ends.

The score is in the page's content_review answer, asked before the rule runs and
handed over in the context; the rule itself calls nothing. Without an answer the
rule is not applicable. A problem sentence becomes a finding only when the page
really contains it, so a made-up quote is never shown as evidence. The helpers
the AI rules share live here too.
"""

import re
from collections.abc import Mapping

from pydantic import JsonValue
from selectolax.lexbor import LexborHTMLParser

from sitescope.core.models import Category, Finding, PageSnapshot, RuleResult
from sitescope.core.rules.a1 import _number
from sitescope.core.rules.base import Need, RuleContext, Scope
from sitescope.core.rules.c1 import linear, unmeasured
from sitescope.core.rules.registry import register

CONTENT_REVIEW = "content_review"  # the task whose answer E1 and E4 read
# The reviewed text has no element of its own; the finding quotes it in the snippet.
TEXT_SELECTOR = "body"
# A line break hint holds no text and sits inside a word.
_NOT_TEXT = ["script", "style", "noscript", "template", "wbr"]
_INLINE = [
    "a",
    "abbr",
    "b",
    "bdi",
    "bdo",
    "cite",
    "code",
    "data",
    "del",
    "dfn",
    "em",
    "font",
    "i",
    "ins",
    "kbd",
    "mark",
    "q",
    "s",
    "samp",
    "small",
    "span",
    "strong",
    "sub",
    "sup",
    "time",
    "u",
    "var",
]


def visible_text(html: str) -> str:
    """The text of the page body with single spaces.

    The AI reviews the main part of it; what the AI quotes is looked up in all of it.
    """
    tree = LexborHTMLParser(html)
    tree.strip_tags(_NOT_TEXT)
    # An inline element must not split the word or the sentence it sits in.
    tree.unwrap_tags(_INLINE)
    body = tree.body
    if body is None:
        return ""
    body.merge_text_nodes()
    return " ".join(body.text(separator=" ").split())


def ai_page(ctx: RuleContext) -> PageSnapshot:
    if ctx.page is None:
        raise ValueError("AI rules need a page")
    return ctx.page


def ai_answer(ctx: RuleContext, task: str) -> Mapping[str, JsonValue] | None:
    """The page's answer of one AI task; None when the AI gave none."""
    answer = (ctx.ai or {}).get(task)
    return answer if isinstance(answer, dict) else None


def answer_items(
    answer: Mapping[str, JsonValue], name: str
) -> list[Mapping[str, JsonValue]]:
    items = answer.get(name)
    if not isinstance(items, list):
        return []
    return [item for item in items if isinstance(item, dict)]


def quoted(text: str, quote: JsonValue) -> str | None:
    """The quote with single spaces when the text contains it as whole words, else None."""
    cleaned = " ".join(quote.split()) if isinstance(quote, str) else ""
    whole = rf"(?<!\w){re.escape(cleaned)}(?!\w)"
    return cleaned if cleaned and re.search(whole, text) else None


# Beside a page's answers: why the step that asked the AI got none.
NO_ANSWER = "no_answer"
_WHY_NO_ANSWER = {
    "signed_out": (
        "Yapay zekâ kuralları giriş yapan kullanıcılar için çalışır; "
        "bu denetimde uygulanmadı."
    ),
    "quota": "Gemini'nin ücretsiz kotası doldu; kural bu denetimde uygulanamadı.",
    "no_service": (
        "Yapay zekâ servisi yanıt vermedi; kural bu denetimde uygulanamadı."
    ),
}


def no_answer(rule_id: str, ctx: RuleContext) -> RuleResult:
    why = (ctx.ai or {}).get(NO_ANSWER)
    explanation = _WHY_NO_ANSWER.get(
        why if isinstance(why, str) else "",
        "Bu sayfa için AI yanıtı yok; kural uygulanamadı.",
    )
    return unmeasured(rule_id, ai_page(ctx), explanation)


@register
class E1:
    id = "E1"
    title = "Okunabilirlik"
    category: Category = "E"
    scope: Scope = "page"
    needs = frozenset({Need.DOM, Need.LLM})

    async def evaluate(self, ctx: RuleContext) -> RuleResult:
        page = ai_page(ctx)
        answer = ai_answer(ctx, CONTENT_REVIEW)
        if answer is None:
            return no_answer(self.id, ctx)
        score = _number(answer, "readability_score")
        full = _number(ctx.params, "ai_score_full")
        zero = _number(ctx.params, "ai_score_zero")
        ratio = linear(score, full, zero)
        text = visible_text(page.html)
        findings = []
        for item in answer_items(answer, "problem_sentences"):
            sentence = quoted(text, item.get("sentence"))
            if sentence is None:
                continue
            findings.append(
                Finding(
                    rule_id=self.id,
                    severity="minor",
                    page_url=page.url,
                    message=f"Okunması zor cümle: {item.get('reason') or ''}".strip(),
                    selector=TEXT_SELECTOR,
                    snippet=sentence,
                )
            )
        return RuleResult(
            rule_id=self.id,
            page_url=page.url,
            status="scored",
            ratio=ratio,
            measured={"ai_score": score},
            explanation=(
                f"AI okunabilirlik puanı {score:g} ({zero:g} sıfır, {full:g} tam "
                f"puan; oran {ratio:.2f})."
            ),
            findings=findings,
        )
