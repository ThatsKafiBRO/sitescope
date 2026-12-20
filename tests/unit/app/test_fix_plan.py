"""fix_plan: the code ranks the fixes by the points they win back; the model only
writes them, and only for the selected categories."""

from pydantic import BaseModel

from sitescope.app.tasks import fix_plan
from sitescope.app.tasks.fix_plan import (
    FixItem,
    FixPlanInput,
    FixPlanOutput,
    MetaDescription,
)
from sitescope.core.models import (
    AuditRequest,
    AuditResult,
    Category,
    CrawlPlan,
    Finding,
    PageSnapshot,
    RuleScore,
    ScoreCard,
    SiteRef,
)
from sitescope.ports.llm import LLMTask, LLMUnavailable

HOME = "http://flawed.test/"
PRIVACY = "http://flawed.test/gizlilik.html"


def _score(rule_id: str, weight: float, score: float) -> RuleScore:
    return RuleScore(
        rule_id=rule_id,
        status="scored",
        ratio=score / weight,
        weight=weight,
        score=score,
    )


def _finding(rule_id: str, message: str, page_url: str = HOME) -> Finding:
    return Finding(
        rule_id=rule_id,
        severity="serious",
        page_url=page_url,
        message=message,
        selector="img",
        snippet="<img>",
    )


def _page(url: str, head: str) -> PageSnapshot:
    return PageSnapshot(
        url=url,
        final_url=url,
        status=200,
        redirect_chain=[],
        headers={},
        html=f"<html><head>{head}</head><body><p>Sayfa metni.</p></body></html>",
    )


# Points lost: D1 4.0, A1 2.5, B1 1.0, A2 0.5; B2 lost nothing.
CARD = ScoreCard(
    score=17.0,
    max_score=25.0,
    categories=[],
    rules=[
        _score("B1", 4.0, 3.0),
        _score("A2", 3.0, 2.5),
        _score("A1", 5.0, 2.5),
        _score("D1", 6.0, 2.0),
        _score("B2", 2.0, 2.0),
        RuleScore(
            rule_id="B3", status="not_applicable", ratio=None, weight=3.0, score=0
        ),
    ],
    pages=[],
)
FINDINGS = [
    _finding("B1", "Meta açıklaması eksik.", PRIVACY),
    _finding("A2", "Kontrast düşük."),
    _finding("A1", "Görselin alternatif metni yok."),
    _finding("D1", "Başlık eksik."),
]
PAGES = [
    _page(HOME, '<title>Ana sayfa</title><meta name="description" content="Var.">'),
    _page(PRIVACY, "<title>Gizlilik</title>"),
]


def _result(categories: list[Category]) -> AuditResult:
    return AuditResult(
        request=AuditRequest(url=HOME, categories=categories, viewport="mobile"),
        site=SiteRef(host="flawed.test", start_url=HOME),
        plan=CrawlPlan(pages=[HOME, PRIVACY]),
        scorecard=CARD,
        findings=FINDINGS,
        versions={},
    )


def _input(categories: list[Category]) -> FixPlanInput:
    return fix_plan.plan_input(CARD, FINDINGS, PAGES, categories)


class Writer:
    """Stands in for the model: answers with the given plan and keeps what it saw."""

    def __init__(self, plan: FixPlanOutput | Exception) -> None:
        self.plan = plan
        self.seen: list[FixPlanInput] = []

    async def run[T: BaseModel](self, task: LLMTask[T]) -> T:
        self.seen.append(FixPlanInput.model_validate_json(task.content))
        if isinstance(self.plan, Exception):
            raise self.plan
        return task.output_model.model_validate(self.plan.model_dump())


def _item(rule_id: str, priority: int = 1) -> FixItem:
    return FixItem(
        priority=priority,
        rule_id=rule_id,
        title=f"{rule_id} düzeltmesi",
        steps="Düzeltin.",
        example_code="<p>örnek</p>",
    )


def test_findings_go_to_the_model_ordered_by_the_points_their_rule_wins_back() -> None:
    given = _input(["A", "B", "D"])

    assert [(f.rule_id, f.points_lost) for f in given.findings] == [
        ("D1", 4.0),
        ("A1", 2.5),
        ("B1", 1.0),
        ("A2", 0.5),
    ]
    assert given.findings[2].rule_title == "Başlık ve açıklama"
    assert given.findings[1].snippet == "<img>"


def test_only_the_selected_categories_are_planned() -> None:
    given = _input(["A"])

    assert [f.rule_id for f in given.findings] == ["A1", "A2"]
    assert given.pages_without_description == []  # descriptions belong to SEO


def test_pages_without_a_meta_description_are_listed_when_seo_is_selected() -> None:
    [page] = _input(["B"]).pages_without_description

    assert (page.url, page.title, page.text) == (PRIVACY, "Gizlilik", "Sayfa metni.")


def test_each_rule_sends_a_bounded_number_of_findings() -> None:
    many = [
        _finding("A1", f"Görsel {n}") for n in range(fix_plan.MAX_FINDINGS_PER_RULE + 2)
    ]

    given = fix_plan.plan_input(CARD, many, PAGES, ["A"])

    assert len(given.findings) == fix_plan.MAX_FINDINGS_PER_RULE


async def test_the_answer_is_put_back_in_the_computed_order() -> None:
    answer = FixPlanOutput(
        items=[_item("A2", 1), _item("C1", 2), _item("B1", 3), _item("A1", 4)],
        meta_descriptions=[
            MetaDescription(url=PRIVACY, description="Gizlilik özeti."),
            MetaDescription(url="http://other.test/", description="Uydurma."),
        ],
    )

    plan = await fix_plan.make_plan(Writer(answer), _input(["A", "B"]))

    assert plan is not None
    # C1 was not in the input: the model may not add a rule or a page of its own.
    assert [(i.priority, i.rule_id) for i in plan.items] == [
        (1, "A1"),
        (2, "B1"),
        (3, "A2"),
    ]
    assert [d.url for d in plan.meta_descriptions] == [PRIVACY]


async def test_nothing_to_fix_asks_no_model() -> None:
    writer = Writer(FixPlanOutput(items=[], meta_descriptions=[]))

    plan = await fix_plan.make_plan(
        writer, FixPlanInput(findings=[], pages_without_description=[])
    )

    assert plan is None
    assert writer.seen == []


async def test_the_plan_is_kept_with_the_result_under_the_task_name() -> None:
    writer = Writer(FixPlanOutput(items=[_item("A1")], meta_descriptions=[]))

    result = await fix_plan.add_plan(writer, _result(["A"]), PAGES)

    assert [f.rule_id for f in writer.seen[0].findings] == ["A1", "A2"]
    kept = FixPlanOutput.model_validate(result.ai_outputs["fix_plan"])
    assert [i.rule_id for i in kept.items] == ["A1"]


async def test_a_failing_model_of_any_kind_leaves_the_result_without_a_plan() -> None:
    for error in (LLMUnavailable("off"), RuntimeError("unexpected")):
        result = await fix_plan.add_plan(Writer(error), _result(["A"]), PAGES)

        assert "fix_plan" not in result.ai_outputs


def test_a_stored_plan_narrows_to_fewer_categories() -> None:
    plan = FixPlanOutput(
        items=[_item("A1", 1), _item("B1", 2), _item("A2", 3)],
        meta_descriptions=[MetaDescription(url=PRIVACY, description="Özet.")],
    )
    result = _result(["A", "B"]).model_copy(
        update={"ai_outputs": {"fix_plan": plan.model_dump(mode="json"), "usage": {}}}
    )

    narrowed = fix_plan.narrowed(result, ["A"])

    kept = FixPlanOutput.model_validate(narrowed.ai_outputs["fix_plan"])
    assert [(i.priority, i.rule_id) for i in kept.items] == [(1, "A1"), (2, "A2")]
    assert kept.meta_descriptions == []
    assert narrowed.ai_outputs["usage"] == {}
    assert fix_plan.narrowed(_result(["A"]), ["A"]).ai_outputs == {}
