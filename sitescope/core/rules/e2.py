"""E2: text alternative quality, as the share of alternatives the AI finds adequate.

Only images that have a text alternative are judged: a missing one is the text
alternative rule's finding and an empty one marks a decorative image. The
verdicts are in the page's alt_review answer, handed over in the context; the
rule calls nothing. Without an answer, or with one that skips an image or judges
it twice, the rule is not applicable.
"""

from dataclasses import dataclass
from urllib.parse import urlsplit

from selectolax.lexbor import LexborHTMLParser

from sitescope.core.models import Category, Finding, RuleResult
from sitescope.core.rules.a1 import node_selector, share_result
from sitescope.core.rules.base import Need, RuleContext, Scope
from sitescope.core.rules.e1 import ai_answer, ai_page, answer_items, no_answer
from sitescope.core.rules.registry import register

ALT_REVIEW = "alt_review"  # the task whose answer this rule reads
# Enough to recognise the element or its surroundings, short enough to show and send.
_SNIPPET_LENGTH = 200
_CONTEXT_LENGTH = 200
_FILE_NAME_LENGTH = 100  # an inline data: address has no name, only its content


@dataclass(frozen=True)
class DescribedImage:
    """An image with a text alternative, and what the AI is told about it."""

    selector: str
    snippet: str
    file_name: str
    alt: str
    context: str  # the text of the element around the image


def described_images(html: str) -> list[DescribedImage]:
    """The images of the page that have a text alternative, in document order."""
    # shortcut: every such image of the page is listed, however many there are;
    # cap the list once the page collection sets a limit for what the AI is sent.
    images = []
    for node in LexborHTMLParser(html).css("img[alt]"):
        alt = " ".join((node.attributes.get("alt") or "").split())
        if not alt:
            continue
        try:
            path = urlsplit(node.attributes.get("src") or "").path
        except ValueError:  # an address that cannot be read has no file name
            path = ""
        parent = node.parent
        around = parent.text(separator=" ") if parent is not None else ""
        images.append(
            DescribedImage(
                selector=node_selector(node),
                snippet=(node.html or "")[:_SNIPPET_LENGTH],
                file_name=path.rsplit("/", 1)[-1][:_FILE_NAME_LENGTH],
                alt=alt,
                context=" ".join(around.split())[:_CONTEXT_LENGTH],
            )
        )
    return images


@register
class E2:
    id = "E2"
    title = "Alternatif metin kalitesi"
    category: Category = "E"
    scope: Scope = "page"
    needs = frozenset({Need.DOM, Need.LLM})

    async def evaluate(self, ctx: RuleContext) -> RuleResult:
        page = ai_page(ctx)
        answer = ai_answer(ctx, ALT_REVIEW)
        if answer is None:
            return no_answer(self.id, page)
        images = described_images(page.html)
        reviews = answer_items(answer, "reviews")
        indexes = [review.get("index") for review in reviews]
        # Exactly one verdict for each image, or the answer does not describe the page.
        if any(indexes.count(index) != 1 for index in range(len(images))):
            return no_answer(self.id, page)
        findings = []
        for index, image in enumerate(images):
            verdict = reviews[indexes.index(index)]
            if verdict.get("adequate") is True:
                continue
            suggestion = verdict.get("suggestion")
            findings.append(
                Finding(
                    rule_id=self.id,
                    severity="moderate",
                    page_url=page.url,
                    message=f'Alternatif metin görseli anlatmıyor: "{image.alt}".'
                    + (f" Öneri: {suggestion}" if suggestion else ""),
                    selector=image.selector,
                    snippet=image.snippet,
                )
            )
        return share_result(
            self.id,
            page,
            ctx.params,
            total=len(images),
            findings=findings,
            noun="alternatif metinden",
            problem="metin görseli anlatmıyor",
        )
