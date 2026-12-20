"""The AI answers of one page, in the form the AI rules read them.

| Situation | Outcome |
|---|---|
| The task has an answer | it is kept under the task's name |
| No usable answer (AI off, quota spent, invalid twice) | the task is left out: its rules are not applicable |
| The page has no text | content_review is not asked and is left out |
| The page has no text alternative | alt_review is not asked; an empty review is kept once the AI answered |
"""

import logging
from collections.abc import Callable, Sequence
from typing import Protocol

from pydantic import JsonValue

from sitescope.app.tasks import alt_review, content_review
from sitescope.app.tasks.alt_review import AltReviewOutput
from sitescope.app.tasks.quota import run_or_skip
from sitescope.core.models import PageSnapshot
from sitescope.core.rules.e2 import DescribedImage
from sitescope.ports.llm import LLMClient

logger = logging.getLogger(__name__)


class PageText(Protocol):
    """What a page gives the AI."""

    @property
    def text(self) -> str: ...
    @property
    def truncated(self) -> bool: ...
    @property
    def images(self) -> Sequence[DescribedImage]: ...


# Reads the page's HTML: main text within the page text limit, and the described
# images. Wired in the composition root.
TextExtractor = Callable[[str], PageText]


async def review_page(
    client: LLMClient, extract: TextExtractor, page: PageSnapshot
) -> dict[str, JsonValue]:
    """Run content_review and alt_review for the page; answers keyed by task name."""
    answers: dict[str, JsonValue] = {}
    collected = extract(page.html)
    if collected.truncated:
        logger.warning("page text cut at the limit: url=%s", page.url)
    text = content_review.page_input(page.url, collected.text)
    content = None
    if text is not None:
        content = await run_or_skip(client, content_review.build_task(text))
    if content is not None:
        answers[content_review.NAME] = content.model_dump(mode="json")
    images = alt_review.page_input(collected.images)
    if images.images:
        alts = await run_or_skip(client, alt_review.build_task(images))
    else:
        # Nothing to judge costs no call, but only a working AI may say "all fine".
        alts = AltReviewOutput(reviews=[]) if content is not None else None
    if alts is not None:
        answers[alt_review.NAME] = alts.model_dump(mode="json")
    return answers
