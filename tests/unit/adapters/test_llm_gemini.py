"""GeminiClient: schema-fitting answers and error classes, with the SDK client faked.

The tests that call the real model are marked live and never run in CI.
"""

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from google.genai import errors

from sitescope.adapters.llm import gemini
from sitescope.adapters.llm.gemini import (
    GeminiClient,
    InvalidOutput,
    QuotaExceeded,
    Unreachable,
)
from sitescope.app.tasks import alt_review, content_review, fix_plan
from sitescope.app.tasks.content_review import (
    ContentReviewInput,
    ContentReviewOutput,
    build_task,
)
from sitescope.app.tasks.quota import is_quota_error
from sitescope.config import Settings
from sitescope.ports.llm import LLMClient, LLMTask, LLMUnavailable

# A hand-written recorded answer of the content_review task.
RECORDED = Path("tests/fixtures/llm/content_review/af133ef525bf1a97.json").read_text(
    encoding="utf-8"
)
TASK = build_task(ContentReviewInput(url="https://example.com/", text="Merhaba."))


def _answer(text: str | None) -> SimpleNamespace:
    return SimpleNamespace(
        text=text,
        usage_metadata=SimpleNamespace(
            prompt_token_count=120, candidates_token_count=40
        ),
    )


class FakeSdk:
    """Stands in for genai.Client: replays one answer or raises one error."""

    answer: Any = None  # a response, an exception, or "hang"
    calls: list[dict[str, Any]]

    def __init__(self, *, api_key: str) -> None:
        self.api_key = api_key
        self.aio = SimpleNamespace(
            models=SimpleNamespace(generate_content=self._generate)
        )

    async def _generate(self, **kwargs: Any) -> Any:
        FakeSdk.calls.append(kwargs)
        if FakeSdk.answer == "hang":
            await asyncio.Event().wait()
        if isinstance(FakeSdk.answer, Exception):
            raise FakeSdk.answer
        return FakeSdk.answer


@pytest.fixture(autouse=True)
def fake_sdk(monkeypatch: pytest.MonkeyPatch) -> None:
    FakeSdk.answer = _answer(RECORDED)
    FakeSdk.calls = []
    monkeypatch.setattr(gemini.genai, "Client", FakeSdk)


def _client(timeout_seconds: float = 5) -> GeminiClient:
    return GeminiClient("key", "gemini-test", timeout_seconds)


def test_gemini_client_is_an_llm_client() -> None:
    assert isinstance(_client(), LLMClient)


async def test_recorded_answer_comes_back_as_the_task_model() -> None:
    review = await _client().run(TASK)

    assert review == ContentReviewOutput.model_validate_json(RECORDED)


async def test_request_asks_for_json_in_the_task_schema() -> None:
    await _client().run(TASK)

    (call,) = FakeSdk.calls
    assert call["model"] == "gemini-test"
    assert call["contents"] == TASK.content  # page content is never the instruction
    config = call["config"]
    assert config.system_instruction == TASK.system
    assert config.response_mime_type == "application/json"
    # Plain JSON Schema: the API refuses the SDK's conversion of these models.
    assert config.response_json_schema == ContentReviewOutput.model_json_schema()
    assert config.response_schema is None


async def test_usage_is_reported_for_the_cost_and_quota_bookkeeping() -> None:
    client = _client()
    assert client.last_usage is None

    await client.run(TASK)

    assert client.last_usage == ("gemini-test", 120, 40)


async def test_quota_error_is_told_apart() -> None:
    FakeSdk.answer = errors.ClientError(
        429, {"error": {"status": "RESOURCE_EXHAUSTED", "message": "quota"}}
    )

    with pytest.raises(QuotaExceeded) as raised:
        await _client().run(TASK)

    assert isinstance(raised.value, LLMUnavailable)
    assert is_quota_error(raised.value)  # the quota tracker sees it through the cause


@pytest.mark.parametrize("text", [None, "", "not json", '{"readability_score": 9}'])
async def test_answer_outside_the_schema_is_invalid_output(text: str | None) -> None:
    FakeSdk.answer = _answer(text)

    with pytest.raises(InvalidOutput) as raised:
        await _client().run(TASK)

    assert isinstance(raised.value, LLMUnavailable)
    assert not is_quota_error(raised.value)


@pytest.mark.parametrize(
    "error",
    [
        errors.ServerError(503, {"error": {"status": "UNAVAILABLE"}}),
        errors.ClientError(403, {"error": {"status": "PERMISSION_DENIED"}}),
        OSError("connection refused"),
    ],
)
async def test_provider_failure_is_unreachable(error: Exception) -> None:
    FakeSdk.answer = error

    with pytest.raises(Unreachable) as raised:
        await _client().run(TASK)

    assert isinstance(raised.value, LLMUnavailable)
    assert not is_quota_error(raised.value)


async def test_call_that_outlasts_the_timeout_is_unreachable() -> None:
    FakeSdk.answer = "hang"

    with pytest.raises(Unreachable):
        await _client(timeout_seconds=0.01).run(TASK)


async def test_error_message_does_not_quote_page_content() -> None:
    FakeSdk.answer = _answer("not json")

    with pytest.raises(InvalidOutput) as raised:
        await _client().run(TASK)

    assert "Merhaba" not in str(raised.value)
    assert "not json" not in str(raised.value)


# The three calls an audit makes, with the product's own output models.
LIVE_TASKS: list[LLMTask[Any]] = [
    content_review.build_group_task(
        content_review.ContentReviewGroupInput(
            pages=[
                ContentReviewInput(
                    url="https://example.com/",
                    text="Bu sayfa ürünlerimizi tanıtır. Teslimat iki iş günü sürer.",
                ),
                ContentReviewInput(
                    url="https://example.com/iletisim",
                    text="Bize hafta içi 09.00 ile 18.00 arasında ulaşabilirsiniz.",
                ),
            ]
        )
    ),
    alt_review.build_task(
        alt_review.AltReviewInput(
            images=[
                alt_review.ImageAlt(
                    file_name="ekip.jpg",
                    alt="resim",
                    context="Ekibimiz beş kişiden oluşur.",
                )
            ]
        )
    ),
    fix_plan.build_task(
        fix_plan.FixPlanInput(
            findings=[
                fix_plan.LostFinding(
                    rule_id="A1",
                    rule_title="Metin alternatifi",
                    points_lost=2,
                    page_url="https://example.com/",
                    message="Görselin metin alternatifi yok.",
                    snippet='<img src="ekip.jpg">',
                )
            ],
            pages_without_description=[],
        )
    ),
]


@pytest.mark.live
@pytest.mark.parametrize("task", LIVE_TASKS, ids=["content_group", "alt", "fix_plan"])
async def test_live_gemini_answers_each_task_of_an_audit(
    task: LLMTask[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = Settings()
    key = settings.gemini_api_key.get_secret_value()
    if not key:
        pytest.skip("SITESCOPE_GEMINI_API_KEY is not set")
    monkeypatch.undo()  # the real SDK client
    client = GeminiClient(key, settings.gemini_model, settings.llm_timeout_seconds)

    answer = await client.run(task)

    assert isinstance(answer, task.output_model)
    assert client.last_usage is not None
    assert client.last_usage[0] == settings.gemini_model
