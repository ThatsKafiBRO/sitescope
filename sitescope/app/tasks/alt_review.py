"""alt_review: is each text alternative adequate, judged from the text around the image."""

from collections.abc import Sequence

from pydantic import Field

from sitescope.app.tasks import load_prompt
from sitescope.core.models import Model
from sitescope.core.rules.e2 import DescribedImage
from sitescope.ports.llm import LLMTask

NAME = "alt_review"
PROMPT_VERSION = "v1"


class ImageAlt(Model):
    file_name: str
    alt: str
    context: str  # text around the image; the image itself is never sent


class AltReviewInput(Model):
    images: list[ImageAlt]


class AltVerdict(Model):
    index: int = Field(ge=0)  # position of the image in the input list
    adequate: bool
    suggestion: str | None = None


class AltReviewOutput(Model):
    reviews: list[AltVerdict]


def page_input(images: Sequence[DescribedImage]) -> AltReviewInput:
    """What is sent for the page: its text alternatives in the order the rule reads."""
    return AltReviewInput(
        images=[
            ImageAlt(file_name=image.file_name, alt=image.alt, context=image.context)
            for image in images
        ]
    )


def build_task(review_input: AltReviewInput) -> LLMTask[AltReviewOutput]:
    return LLMTask(
        name=NAME,
        prompt_version=PROMPT_VERSION,
        system=load_prompt(NAME, PROMPT_VERSION),
        content=review_input.model_dump_json(),
        output_model=AltReviewOutput,
    )
