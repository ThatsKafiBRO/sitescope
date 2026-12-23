"""The AI answers of one page, in the form the AI rules read them.

| Situation | Outcome |
|---|---|
| The task has an answer | it is kept under the task's name |
| No usable answer (AI off, quota spent, invalid twice) | the task is left out: its rules are not applicable |
| The page has no text | content_review is not asked and is left out |
| The page has no text alternative | alt_review is not asked; an empty review is kept once the AI answered |

An audit asks for all of its pages together (review_pages), so its calls do not grow
with every page:

| Task | Calls |
|---|---|
| content_review | one for each group of pages that have text |
| alt_review | one for the text alternatives of every page |

| Situation | Outcome |
|---|---|
| A group's answer does not hold one review for each page | the group is left out |
| No page has a text alternative | alt_review is not asked; empty reviews are kept once the AI answered |
| A call got no answer | every page is told why: the client's own reason, or "no_service" |
"""

import logging
from collections.abc import Callable, Sequence
from typing import Protocol

from pydantic import JsonValue

from sitescope.app.tasks import alt_review, content_review
from sitescope.app.tasks.alt_review import AltReviewInput, AltReviewOutput
from sitescope.app.tasks.content_review import ContentReviewGroupInput
from sitescope.app.tasks.quota import run_or_skip
from sitescope.core.models import PageSnapshot
from sitescope.core.rules.e1 import NO_ANSWER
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


async def review_pages(
    client: LLMClient,
    extract: TextExtractor,
    pages: Sequence[PageSnapshot],
    *,
    group_pages: int,
) -> list[dict[str, JsonValue]]:
    """Run both tasks for the pages of one audit, ``group_pages`` pages a content
    call; the answers of each page keyed by task name, in the order of the pages."""
    answers: list[dict[str, JsonValue]] = [{} for _ in pages]
    collected = [extract(page.html) for page in pages]
    texts = []
    for number, (page, read) in enumerate(zip(pages, collected, strict=True)):
        if read.truncated:
            logger.warning("page text cut at the limit: url=%s", page.url)
        text = content_review.page_input(page.url, read.text)
        if text is not None:
            texts.append((number, text))
    answered = False
    skipped = False  # a call was made and came back without an answer
    for start in range(0, len(texts), group_pages):
        group = texts[start : start + group_pages]
        task = content_review.build_group_task(
            ContentReviewGroupInput(pages=[text for _, text in group])
        )
        content = await run_or_skip(client, task)
        skipped = skipped or content is None
        # Told apart by position only: a review too few or too many fits no page.
        if content is None or len(content.reviews) != len(group):
            continue
        answered = True
        for (number, _), review in zip(group, content.reviews, strict=True):
            answers[number][content_review.NAME] = review.model_dump(mode="json")
    images = [alt_review.page_input(read.images).images for read in collected]
    every = [image for of_page in images for image in of_page]
    if every:
        alts = await run_or_skip(
            client, alt_review.build_task(AltReviewInput(images=every))
        )
        skipped = skipped or alts is None
    else:
        # Nothing to judge costs no call, but only a working AI may say "all fine".
        alts = AltReviewOutput(reviews=[]) if answered else None
    if skipped:
        # A client that is off says why itself; any other was asked and failed.
        why = getattr(client, "skip_reason", "no_service")
        for answer in answers:
            answer[NO_ANSWER] = why
    if alts is None:
        return answers
    first = 0  # place of the page's first image in the list that was sent
    for number, of_page in enumerate(images):
        own = AltReviewOutput(
            reviews=[
                verdict.model_copy(update={"index": verdict.index - first})
                for verdict in alts.reviews
                if first <= verdict.index < first + len(of_page)
            ]
        )
        answers[number][alt_review.NAME] = own.model_dump(mode="json")
        first += len(of_page)
    return answers
