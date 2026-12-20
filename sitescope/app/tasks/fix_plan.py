"""fix_plan: a priority-ordered fix plan with example code and meta descriptions."""

from pydantic import Field

from sitescope.app.tasks import load_prompt
from sitescope.core.models import Model
from sitescope.ports.llm import LLMTask

NAME = "fix_plan"
PROMPT_VERSION = "v1"


class LostFinding(Model):
    rule_id: str
    rule_title: str
    points_lost: float = Field(ge=0)
    page_url: str
    message: str
    snippet: str | None = None


class PageWithoutDescription(Model):
    url: str
    title: str
    text: str


class FixPlanInput(Model):
    findings: list[LostFinding]  # the findings that cost the most points
    pages_without_description: list[PageWithoutDescription]


class FixItem(Model):
    priority: int = Field(ge=1)  # 1 is fixed first
    rule_id: str
    title: str
    steps: str
    example_code: str


class MetaDescription(Model):
    url: str
    description: str


class FixPlanOutput(Model):
    items: list[FixItem]
    meta_descriptions: list[MetaDescription]


def build_task(plan_input: FixPlanInput) -> LLMTask[FixPlanOutput]:
    return LLMTask(
        name=NAME,
        prompt_version=PROMPT_VERSION,
        system=load_prompt(NAME, PROMPT_VERSION),
        content=plan_input.model_dump_json(),
        output_model=FixPlanOutput,
    )
