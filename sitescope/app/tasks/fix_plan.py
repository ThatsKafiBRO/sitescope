"""fix_plan: a priority-ordered fix plan with example code and meta descriptions.

The order is worked out here, not by the model: a rule wins back its weight minus
its score, the findings go out in that order and the answer is put back in it.

| Situation | Outcome |
|---|---|
| A category is not selected | its rules and findings are not sent |
| SEO is not selected | no meta description is asked for |
| Nothing lost points and no description is missing | the model is not asked |
| The answer names a rule or a page that was not sent | that entry is dropped |
| No usable answer, or the call fails | the result is kept without a plan |
"""

import logging
from collections.abc import Iterable, Sequence

from pydantic import Field
from selectolax.lexbor import LexborHTMLParser

from sitescope.app.tasks import load_prompt
from sitescope.app.tasks.quota import run_or_skip
from sitescope.core.models import (
    AuditResult,
    Category,
    Finding,
    Model,
    PageSnapshot,
    ScoreCard,
)
from sitescope.core.rules import registry
from sitescope.core.rules.e1 import visible_text
from sitescope.ports.llm import LLMClient, LLMTask

logger = logging.getLogger(__name__)

NAME = "fix_plan"
PROMPT_VERSION = "v1"

# Bounds of one prompt. The architecture document names no value for them.
# TODO: move to the settings once the limits are decided.
MAX_RULES = 10
MAX_FINDINGS_PER_RULE = 3

_DESCRIPTION_CATEGORY: Category = "B"  # the meta description is scored by B1


class LostFinding(Model):
    rule_id: str
    rule_title: str
    points_lost: float = Field(ge=0)  # what fixing the whole rule wins back
    page_url: str
    message: str
    snippet: str | None = None


class PageWithoutDescription(Model):
    url: str
    title: str
    text: str


class FixPlanInput(Model):
    findings: list[LostFinding]  # most points won back first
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


def plan_input(
    card: ScoreCard,
    findings: Sequence[Finding],
    pages: Sequence[PageSnapshot],
    categories: Iterable[Category],
) -> FixPlanInput:
    """What the model is given: the selected categories only, biggest gain first."""
    wanted = set(categories)
    # A catalogue rule id starts with its category letter.
    lost = {
        rule.rule_id: rule.weight - rule.score
        for rule in card.rules
        if rule.status == "scored" and rule.rule_id[0] in wanted
    }
    # Ties keep the order of the score card.
    ranked = sorted(lost, key=lambda rule_id: -lost[rule_id])[:MAX_RULES]
    registry.load_rules()
    titles = {rule.id: rule.title for rule in registry.select()}
    without_description = []
    for page in pages if _DESCRIPTION_CATEGORY in wanted else []:
        tree = LexborHTMLParser(page.html)
        description = tree.css_first("meta[name=description i]")
        if description and (description.attributes.get("content") or "").strip():
            continue
        title = tree.css_first("title")
        without_description.append(
            PageWithoutDescription(
                url=page.url,
                title=title.text().strip() if title else "",
                text=visible_text(page.html),
            )
        )
    return FixPlanInput(
        findings=[
            LostFinding(
                rule_id=rule_id,
                rule_title=titles.get(rule_id, rule_id),
                points_lost=round(lost[rule_id], 2),
                page_url=finding.page_url,
                message=finding.message,
                snippet=finding.snippet,
            )
            for rule_id in ranked
            if lost[rule_id] > 0
            for finding in [f for f in findings if f.rule_id == rule_id][
                :MAX_FINDINGS_PER_RULE
            ]
        ],
        pages_without_description=without_description,
    )


def _renumbered(items: Iterable[FixItem]) -> list[FixItem]:
    return [
        item.model_copy(update={"priority": priority})
        for priority, item in enumerate(items, start=1)
    ]


async def make_plan(client: LLMClient, given: FixPlanInput) -> FixPlanOutput | None:
    """The model's plan in the order of the input; None without a usable answer."""
    if not given.findings and not given.pages_without_description:
        return None
    plan = await run_or_skip(client, build_task(given))
    if plan is None:
        return None
    rank = {f.rule_id: n for n, f in reversed(list(enumerate(given.findings)))}
    urls = {page.url for page in given.pages_without_description}
    return FixPlanOutput(
        items=_renumbered(
            sorted(
                (item for item in plan.items if item.rule_id in rank),
                key=lambda item: rank[item.rule_id],
            )
        ),
        meta_descriptions=[d for d in plan.meta_descriptions if d.url in urls],
    )


async def add_plan(
    client: LLMClient, result: AuditResult, pages: Sequence[PageSnapshot]
) -> AuditResult:
    """The result with its fix plan under the task name; unchanged without one."""
    try:
        plan = await make_plan(
            client,
            plan_input(
                result.scorecard, result.findings, pages, result.request.categories
            ),
        )
    except Exception as exc:  # noqa: BLE001 - a failing AI step must not stop the audit
        # The type only: the message may quote page text.
        logger.error("fix plan failed with %s", type(exc).__name__)
        return result
    if plan is None:
        return result
    outputs = {**result.ai_outputs, NAME: plan.model_dump(mode="json")}
    return result.model_copy(update={"ai_outputs": outputs})


def narrowed(result: AuditResult, categories: Iterable[Category]) -> AuditResult:
    """A stored result's plan cut down to the categories, for a narrower request."""
    if NAME not in result.ai_outputs:
        return result
    wanted = set(categories)
    plan = FixPlanOutput.model_validate(result.ai_outputs[NAME])
    kept = FixPlanOutput(
        items=_renumbered(item for item in plan.items if item.rule_id[0] in wanted),
        meta_descriptions=(
            plan.meta_descriptions if _DESCRIPTION_CATEGORY in wanted else []
        ),
    )
    outputs = {**result.ai_outputs, NAME: kept.model_dump(mode="json")}
    return result.model_copy(update={"ai_outputs": outputs})
