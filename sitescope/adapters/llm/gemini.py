"""GeminiClient: runs a task on the Gemini API and returns JSON that fits its schema.

| Failure | Raised |
|---|---|
| 429 / RESOURCE_EXHAUSTED | QuotaExceeded |
| Empty answer or one outside the schema | InvalidOutput |
| Any other provider or network error, or the timeout | Unreachable |

All three are LLMUnavailable: the AI rules turn not applicable, the audit goes on.
"""

import asyncio

from google import genai
from google.genai import errors, types
from pydantic import BaseModel, ValidationError

from sitescope.ports.llm import LLMTask, LLMUnavailable

_QUOTA_CODE = 429


class QuotaExceeded(LLMUnavailable):
    """The provider refused the call because the quota is spent."""


class InvalidOutput(LLMUnavailable):
    """The model answered, but not with JSON that fits the task's schema."""


class Unreachable(LLMUnavailable):
    """The provider did not answer: network, server or key error, or the timeout."""


class GeminiClient:
    def __init__(self, api_key: str, model: str, timeout_seconds: float) -> None:
        self._models = genai.Client(api_key=api_key).aio.models
        self._model = model
        self._timeout_seconds = timeout_seconds
        # (model, input tokens, output tokens) of the last answered call.
        self.last_usage: tuple[str, int, int] | None = None

    async def run[T: BaseModel](self, task: LLMTask[T]) -> T:
        # Messages name the task and the error type only: the SDK error and the
        # answer may quote page text, and both stay reachable as the cause.
        try:
            async with asyncio.timeout(self._timeout_seconds):
                response = await self._models.generate_content(
                    model=self._model,
                    contents=task.content,  # untrusted; instructions go in the config
                    config=types.GenerateContentConfig(
                        system_instruction=task.system,
                        response_mime_type="application/json",
                        # As JSON Schema: the SDK's own conversion of a model
                        # that forbids extra keys is refused by the API with 400.
                        response_json_schema=task.output_model.model_json_schema(),
                    ),
                )
        except errors.APIError as error:
            if error.code == _QUOTA_CODE:
                raise QuotaExceeded(
                    f"Gemini quota is spent; task {task.name} did not run"
                ) from error
            raise Unreachable(
                f"Gemini answered {error.code} to task {task.name}"
            ) from error
        except Exception as error:  # the SDK's network errors have no common base
            raise Unreachable(
                f"Gemini did not answer task {task.name}: {type(error).__name__}"
            ) from error
        used = response.usage_metadata
        self.last_usage = (
            self._model,
            (used.prompt_token_count or 0) if used else 0,
            (used.candidates_token_count or 0) if used else 0,
        )
        try:
            return task.output_model.model_validate_json(response.text or "")
        except ValidationError as error:
            raise InvalidOutput(
                f"Gemini answer does not fit the schema of {task.name}"
            ) from error
