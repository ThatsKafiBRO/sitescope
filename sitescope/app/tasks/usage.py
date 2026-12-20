"""Model, token and cost bookkeeping for the AI calls of one audit."""

from pathlib import Path

import yaml
from pydantic import BaseModel, Field, TypeAdapter

from sitescope.core.models import AuditResult, Model
from sitescope.ports.llm import LLMClient, LLMTask

PRICES_FILE = Path(__file__).parent / "llm_prices.yaml"
USAGE_KEY = "usage"  # where the summary sits in AuditResult.ai_outputs
TOKENS_PER_PRICE_UNIT = 1_000_000


class ModelPrice(Model):
    """USD per million tokens."""

    input: float = Field(ge=0)
    output: float = Field(ge=0)


class AuditUsage(Model):
    models: list[str]  # in the order they were first used
    calls: int
    input_tokens: int
    output_tokens: int
    cost_usd: float | None  # None: a used model has no price, so no guess


def load_prices(path: Path = PRICES_FILE) -> dict[str, ModelPrice]:
    return TypeAdapter(dict[str, ModelPrice]).validate_python(
        yaml.safe_load(path.read_text(encoding="utf-8"))
    )


class MeteredClient:
    """Wraps an LLMClient for one audit and adds up what its calls used.

    The wrapped client reports a call through a `last_usage` attribute holding
    (model, input tokens, output tokens); a client without it counts as no call.
    """

    # shortcut: last_usage is read right after the call, which is only safe while
    # one audit runs its AI calls in turn; return usage from the port when calls
    # run concurrently. Tokens of a call that fails are not counted.

    def __init__(self, client: LLMClient, prices: dict[str, ModelPrice]) -> None:
        self._client = client
        self._prices = prices
        self._calls: list[tuple[str, int, int]] = []

    async def run[T: BaseModel](self, task: LLMTask[T]) -> T:
        answer = await self._client.run(task)
        used: tuple[str, int, int] | None = getattr(self._client, "last_usage", None)
        if used is not None:
            self._calls.append(used)
        return answer

    def usage(self) -> AuditUsage:
        models = list(dict.fromkeys(model for model, _, _ in self._calls))
        cost = None
        if all(model in self._prices for model in models):
            cost = (
                sum(
                    tokens_in * self._prices[model].input
                    + tokens_out * self._prices[model].output
                    for model, tokens_in, tokens_out in self._calls
                )
                / TOKENS_PER_PRICE_UNIT
            )
        return AuditUsage(
            models=models,
            calls=len(self._calls),
            input_tokens=sum(tokens_in for _, tokens_in, _ in self._calls),
            output_tokens=sum(tokens_out for _, _, tokens_out in self._calls),
            cost_usd=cost,
        )


def with_usage(result: AuditResult, usage: AuditUsage) -> AuditResult:
    """The result with the usage summary added, so it is stored with the audit."""
    outputs = {**result.ai_outputs, USAGE_KEY: usage.model_dump(mode="json")}
    return result.model_copy(update={"ai_outputs": outputs})
