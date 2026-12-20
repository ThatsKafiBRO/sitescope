"""content_review: readability, problem sentences and language issues of one page.

An audit sends its pages a group a call: the same review of each page, one answer.
"""

from typing import Literal

from pydantic import Field

from sitescope.app.tasks import load_prompt
from sitescope.core.models import Model
from sitescope.ports.llm import LLMTask

NAME = "content_review"
PROMPT_VERSION = "v1"


class ContentReviewInput(Model):
    url: str
    text: str  # main text of the page, within the page text limit


class ProblemSentence(Model):
    sentence: str
    reason: str


class LanguageIssue(Model):
    kind: Literal["spelling", "mixed_language"]
    text: str
    suggestion: str | None = None


class ContentReviewOutput(Model):
    readability_score: int = Field(ge=0, le=3)
    problem_sentences: list[ProblemSentence]
    language_issues: list[LanguageIssue]


class ContentReviewGroupInput(Model):
    pages: list[ContentReviewInput]


class ContentReviewGroupOutput(Model):
    reviews: list[ContentReviewOutput]  # one for each page, in the input order


# Added to the one-page prompt, so a group is judged by the same scale.
_GROUP = """

## Several pages

In this request the user message is a JSON object with a list `pages`; each entry has
the fields `url` and `text` described above. Review each page on its own, as described
above, and never let one page change the review of another. Return `reviews`: exactly
one entry for each page, in the input order, each with the three fields above.
"""


def page_input(url: str, text: str) -> ContentReviewInput | None:
    """What is sent for the page: its extracted main text; None without text."""
    return ContentReviewInput(url=url, text=text) if text else None


def build_task(review_input: ContentReviewInput) -> LLMTask[ContentReviewOutput]:
    return LLMTask(
        name=NAME,
        prompt_version=PROMPT_VERSION,
        system=load_prompt(NAME, PROMPT_VERSION),
        content=review_input.model_dump_json(),
        output_model=ContentReviewOutput,
    )


def build_group_task(
    group: ContentReviewGroupInput,
) -> LLMTask[ContentReviewGroupOutput]:
    return LLMTask(
        name=NAME,
        prompt_version=PROMPT_VERSION,
        system=load_prompt(NAME, PROMPT_VERSION) + _GROUP,
        content=group.model_dump_json(),
        output_model=ContentReviewGroupOutput,
    )
