"""The three AI tasks run on MockClient recordings, with no network call."""

import re
from pathlib import Path
from typing import Any, NoReturn

import httpx2
import pytest
from pydantic import ValidationError

from sitescope.adapters.llm.mock import MissingRecording, MockClient, recording_path
from sitescope.app.tasks import alt_review, content_review, fix_plan
from sitescope.app.tasks.alt_review import AltReviewInput, AltReviewOutput, ImageAlt
from sitescope.app.tasks.content_review import ContentReviewInput, ContentReviewOutput
from sitescope.app.tasks.fix_plan import (
    FixPlanInput,
    FixPlanOutput,
    LostFinding,
    PageWithoutDescription,
)
from sitescope.ports.llm import LLMClient, LLMTask, LLMUnavailable

RECORDINGS = Path(__file__).parents[2] / "fixtures" / "llm"

CONTENT_INPUT = ContentReviewInput(
    url="http://flawed.test/",
    text=(
        "Firmamız müşterilerine en iyi hizmeti sunmak amacıyla kurulmuş olup sektördeki "
        "yenilikleri yakından takip ederek ve müşteri memnuniyetini ön planda tutarak "
        "faaliyetlerini sürdürmektedir. Our team is hazır. Hizmetlerimiz hakkında bilgi "
        "almak için bize ulaşabilrsiniz."
    ),
)
ALT_INPUT = AltReviewInput(
    images=[
        ImageAlt(
            file_name="logo.svg",
            alt="Örnek Atölye logosu",
            context="Örnek Atölye Ana sayfa Hizmetler İletişim",
        ),
        ImageAlt(
            file_name="IMG_0042.jpg",
            alt="resim",
            context="Atölyemizde el yapımı ahşap masalar üretiyoruz.",
        ),
    ]
)
FIX_INPUT = FixPlanInput(
    findings=[
        LostFinding(
            rule_id="A1",
            rule_title="Metin alternatifleri",
            points_lost=2.5,
            page_url="http://flawed.test/",
            message="Görselin alternatif metni yok",
            snippet='<img src="logo.svg">',
        ),
        LostFinding(
            rule_id="B1",
            rule_title="Başlık ve açıklama",
            points_lost=1.0,
            page_url="http://flawed.test/gizlilik.html",
            message="Meta açıklama yok",
        ),
    ],
    pages_without_description=[
        PageWithoutDescription(
            url="http://flawed.test/gizlilik.html",
            title="Gizlilik Politikası",
            text="Kişisel verilerinizi yalnızca sipariş işlemleri için kullanırız.",
        )
    ],
)
TASKS: list[LLMTask[Any]] = [
    content_review.build_task(CONTENT_INPUT),
    alt_review.build_task(ALT_INPUT),
    fix_plan.build_task(FIX_INPUT),
]


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every httpx2 request fails the test: a real model call cannot go unnoticed."""

    def refuse(*args: object, **kwargs: object) -> NoReturn:
        raise AssertionError("network call attempted in an AI task test")

    monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", refuse)
    monkeypatch.setattr(httpx2.HTTPTransport, "handle_request", refuse)


async def test_the_httpx2_block_is_active() -> None:
    with pytest.raises(AssertionError, match="network call attempted"):
        async with httpx2.AsyncClient() as http:
            await http.get("http://127.0.0.1:9/")


def test_mock_client_is_an_llm_client() -> None:
    assert isinstance(MockClient(RECORDINGS), LLMClient)


async def test_content_review_replays_a_readability_score_and_issues() -> None:
    review = await MockClient(RECORDINGS).run(content_review.build_task(CONTENT_INPUT))

    assert isinstance(review, ContentReviewOutput)
    assert 0 <= review.readability_score <= 3
    assert review.problem_sentences
    assert {issue.kind for issue in review.language_issues} == {
        "spelling",
        "mixed_language",
    }


async def test_alt_review_replays_one_verdict_per_image() -> None:
    review = await MockClient(RECORDINGS).run(alt_review.build_task(ALT_INPUT))

    assert isinstance(review, AltReviewOutput)
    assert [(r.index, r.adequate) for r in review.reviews] == [(0, True), (1, False)]
    assert review.reviews[1].suggestion


async def test_fix_plan_replays_an_ordered_plan_with_code_and_descriptions() -> None:
    plan = await MockClient(RECORDINGS).run(fix_plan.build_task(FIX_INPUT))

    assert isinstance(plan, FixPlanOutput)
    assert [item.priority for item in plan.items] == [1, 2]
    assert all(item.example_code for item in plan.items)
    assert [d.url for d in plan.meta_descriptions] == [
        "http://flawed.test/gizlilik.html"
    ]


@pytest.mark.parametrize("task", TASKS, ids=lambda task: task.name)
def test_every_prompt_is_versioned_and_marks_the_content_untrusted(
    task: LLMTask[Any],
) -> None:
    assert task.prompt_version == "v1"
    assert "untrusted" in task.system.lower()
    assert "ignore" in task.system.lower()


def test_task_content_is_the_input_as_json() -> None:
    task = content_review.build_task(CONTENT_INPUT)

    assert ContentReviewInput.model_validate_json(task.content) == CONTENT_INPUT


def test_recordings_are_filed_by_task_and_content_digest() -> None:
    task = content_review.build_task(CONTENT_INPUT)
    other = content_review.build_task(
        ContentReviewInput(url="http://good.test/", text="Kısa ve açık bir metin.")
    )

    path = recording_path(RECORDINGS, task)

    assert path.parent == RECORDINGS / "content_review"
    assert re.fullmatch(r"[0-9a-f]{16}\.json", path.name)
    assert recording_path(RECORDINGS, other) != path


async def test_a_missing_recording_is_a_clear_error_not_a_model_call() -> None:
    task = content_review.build_task(
        ContentReviewInput(url="http://good.test/", text="Kaydı olmayan bir metin.")
    )

    with pytest.raises(MissingRecording) as error:
        await MockClient(RECORDINGS).run(task)

    assert "content_review" in str(error.value)
    assert recording_path(RECORDINGS, task).name in str(error.value)


async def test_a_recording_that_breaks_the_schema_is_unavailable(
    tmp_path: Path,
) -> None:
    task = content_review.build_task(CONTENT_INPUT)
    path = recording_path(tmp_path, task)
    path.parent.mkdir()
    path.write_text('{"readability_score": 7}', encoding="utf-8")

    with pytest.raises(LLMUnavailable):
        await MockClient(tmp_path).run(task)


def test_output_models_reject_values_outside_the_schema() -> None:
    with pytest.raises(ValidationError):
        ContentReviewOutput(
            readability_score=4, problem_sentences=[], language_issues=[]
        )
