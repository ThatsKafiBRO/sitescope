"""ClaudeClient: runs a task on the Claude API and returns output that fits its schema.

Paid, so main.py builds it only for accounts with access. The error classes are the
Gemini adapter's: 429 is QuotaExceeded, an answer outside the schema InvalidOutput,
any other provider or network error and the timeout Unreachable.
"""

import asyncio

from anthropic import AsyncAnthropic, RateLimitError
from pydantic import BaseModel, ValidationError

from sitescope.adapters.llm.gemini import InvalidOutput, QuotaExceeded, Unreachable
from sitescope.ports.llm import LLMTask

# The SDK guide's default for a request that is not streamed; a cap, not a target.
_MAX_TOKENS = 16000


class ClaudeClient:
    def __init__(self, api_key: str, model: str, timeout_seconds: float) -> None:
        self._messages = AsyncAnthropic(api_key=api_key).messages
        self._model = model
        self._timeout_seconds = timeout_seconds
        # (model, input tokens, output tokens) of the last answered call.
        self.last_usage: tuple[str, int, int] | None = None

    async def run[T: BaseModel](self, task: LLMTask[T]) -> T:
        # Messages name the task and the error type only: the SDK error and the
        # answer may quote page text, and both stay reachable as the cause.
        try:
            async with asyncio.timeout(self._timeout_seconds):
                response = await self._messages.parse(
                    model=self._model,
                    max_tokens=_MAX_TOKENS,
                    system=task.system,
                    # untrusted; instructions go in the system prompt
                    messages=[{"role": "user", "content": task.content}],
                    output_format=task.output_model,
                )
        except RateLimitError as error:
            raise QuotaExceeded(
                f"Claude rate limit is spent; task {task.name} did not run"
            ) from error
        except ValidationError as error:
            raise InvalidOutput(
                f"Claude answer does not fit the schema of {task.name}"
            ) from error
        except Exception as error:  # SDK, network and timeout errors alike
            raise Unreachable(
                f"Claude did not answer task {task.name}: {type(error).__name__}"
            ) from error
        self.last_usage = (
            self._model,
            response.usage.input_tokens,
            response.usage.output_tokens,
        )
        if response.parsed_output is None:  # a refusal or an answer cut short
            raise InvalidOutput(f"Claude gave no answer in the schema of {task.name}")
        return response.parsed_output
