"""The AI answers of one page, in the form the AI rules read them.

| Situation | Outcome |
|---|---|
| The task has an answer | it is kept under the task's name |
| No usable answer (AI off, quota spent, invalid twice) | the task is left out: its rules are not applicable |
| The page has no text | content_review is not asked and is left out |
| The page has no text alternative | alt_review is not asked; an empty review is kept once the AI answered |
"""

from pydantic import JsonValue

from sitescope.app.tasks import alt_review, content_review
from sitescope.app.tasks.alt_review import AltReviewOutput
from sitescope.app.tasks.quota import run_or_skip
from sitescope.core.models import PageSnapshot
from sitescope.ports.llm import LLMClient


async def review_page(client: LLMClient, page: PageSnapshot) -> dict[str, JsonValue]:
    """Run content_review and alt_review for the page; answers keyed by task name."""
    answers: dict[str, JsonValue] = {}
    text = content_review.page_input(page)
    content = None
    if text is not None:
        content = await run_or_skip(client, content_review.build_task(text))
    if content is not None:
        answers[content_review.NAME] = content.model_dump(mode="json")
    images = alt_review.page_input(page)
    if images.images:
        alts = await run_or_skip(client, alt_review.build_task(images))
    else:
        # Nothing to judge costs no call, but only a working AI may say "all fine".
        alts = AltReviewOutput(reviews=[]) if content is not None else None
    if alts is not None:
        answers[alt_review.NAME] = alts.model_dump(mode="json")
    return answers
