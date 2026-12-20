"""content_review: readability, problem sentences and language issues of one page."""

from typing import Literal

from pydantic import Field

from sitescope.app.tasks import load_prompt
from sitescope.core.models import Model, PageSnapshot
from sitescope.core.rules.e1 import visible_text
from sitescope.ports.llm import LLMTask

NAME = "content_review"
PROMPT_VERSION = "v1"


class ContentReviewInput(Model):
    url: str
    text: str  # visible text of the page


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


def page_input(page: PageSnapshot) -> ContentReviewInput | None:
    """What is sent for the page: the text the rules count too; None without text."""
    text = visible_text(page.html)
    return ContentReviewInput(url=page.url, text=text) if text else None


def build_task(review_input: ContentReviewInput) -> LLMTask[ContentReviewOutput]:
    return LLMTask(
        name=NAME,
        prompt_version=PROMPT_VERSION,
        system=load_prompt(NAME, PROMPT_VERSION),
        content=review_input.model_dump_json(),
        output_model=ContentReviewOutput,
    )
