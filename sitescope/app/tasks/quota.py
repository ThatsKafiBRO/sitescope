"""Gemini free-tier quota: counters of what is left and the switch to "no AI".

| Situation | Outcome |
|---|---|
| A limit is set and spent | the call is refused before it is sent |
| The provider answers 429 / RESOURCE_EXHAUSTED | no call is sent for a minute |
| No limit is set | nothing is refused up front; only the error code counts |

In each case the task raises QuotaExhausted, an LLMUnavailable: the AI rules turn
not applicable and the audit completes without them.
"""

import logging
import time
from collections.abc import Callable

from pydantic import BaseModel, Field

from sitescope.core.models import Model
from sitescope.ports.llm import LLMClient, LLMTask, LLMUnavailable

logger = logging.getLogger(__name__)

MINUTE = 60.0
DAY = 24 * 60 * MINUTE

_QUOTA_CODE = 429
_QUOTA_STATUS = "RESOURCE_EXHAUSTED"

# The message of QuotaExhausted; the AI rules say the same to the user.
QUOTA_EXPLANATION = (
    "Gemini'nin ücretsiz kotası doldu; AI kuralları bu denetimde uygulanamadı."
)


class GeminiLimits(Model):
    """Limits of the project's free tier, read from AI Studio and set by hand.

    None means unknown: that window is not counted and only the provider's quota
    error is trusted. The same shape reports what is left (see remaining()).
    """

    requests_per_minute: int | None = Field(default=None, ge=0)
    tokens_per_minute: int | None = Field(default=None, ge=0)
    requests_per_day: int | None = Field(default=None, ge=0)


class QuotaExhausted(LLMUnavailable):
    """The free quota is spent; the message is the explanation shown to the user."""


def is_quota_error(error: BaseException) -> bool:
    """True for a 429 / RESOURCE_EXHAUSTED provider error, also when it is the cause
    of another error (an adapter wraps the SDK error in LLMUnavailable)."""
    # Told by attributes, not by type: this layer does not import a provider SDK.
    seen: BaseException | None = error
    while seen is not None:
        if (
            getattr(seen, "code", None) == _QUOTA_CODE
            or getattr(seen, "status", None) == _QUOTA_STATUS
        ):
            return True
        seen = seen.__cause__
    return False


class QuotaTrackedClient:
    """Wraps the Gemini client, counts its calls and stops calling once quota is out.

    Tokens come from the wrapped client's `last_usage` attribute, (model, input
    tokens, output tokens), the same one the cost bookkeeping reads.
    """

    # shortcut: the counters live in memory, so a restart forgets them and the error
    # code is the safety net; keep them in storage once the port has a place for them.
    # shortcut: the day is a rolling 24 hours, not the provider's reset hour, so a
    # known daily limit may refuse a little longer than needed; never shorter.

    def __init__(
        self,
        client: LLMClient,
        limits: GeminiLimits | None = None,
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._client = client
        self._limits = limits or GeminiLimits()
        self._clock = clock
        self._calls: list[list[float]] = []  # [time sent, tokens used]
        self._blocked_until = 0.0

    @property
    def last_usage(self) -> tuple[str, int, int] | None:
        return getattr(self._client, "last_usage", None)

    def remaining(self) -> GeminiLimits:
        """What is left in each window right now; None where no limit is set."""
        now = self._clock()
        self._calls = [call for call in self._calls if now - call[0] < DAY]
        minute = [call for call in self._calls if now - call[0] < MINUTE]

        def left(limit: int | None, used: float) -> int | None:
            return None if limit is None else max(0, limit - int(used))

        return GeminiLimits(
            requests_per_minute=left(self._limits.requests_per_minute, len(minute)),
            tokens_per_minute=left(
                self._limits.tokens_per_minute, sum(tokens for _, tokens in minute)
            ),
            requests_per_day=left(self._limits.requests_per_day, len(self._calls)),
        )

    async def run[T: BaseModel](self, task: LLMTask[T]) -> T:
        now = self._clock()
        if now < self._blocked_until or 0 in self.remaining().model_dump().values():
            raise QuotaExhausted(QUOTA_EXPLANATION)
        call = [now, 0.0]
        self._calls.append(call)  # a refused or failed request still counts as sent
        try:
            answer = await self._client.run(task)
        except Exception as error:
            if not is_quota_error(error):
                raise
            # Which window ran out is unknown, so wait out the shortest one; a spent
            # day then costs one refused probe a minute.
            self._blocked_until = now + MINUTE
            raise QuotaExhausted(QUOTA_EXPLANATION) from error
        used = self.last_usage
        if used is not None:
            call[1] = used[1] + used[2]
        return answer


async def run_or_skip[T: BaseModel](
    client: LLMClient, task: LLMTask[T], why: list[str] | None = None
) -> T | None:
    """The task's answer, or None when there is no AI answer.

    ``why`` collects the reason of each skipped call: "quota" or "no_service".

    None leaves the task's rules without a result, which scores as not applicable, so
    the audit goes on with the code rules.
    """
    try:
        return await client.run(task)
    except LLMUnavailable as error:
        if why is not None:
            spent = isinstance(error, QuotaExhausted) or is_quota_error(error)
            why.append("quota" if spent else "no_service")
        # Class names and the provider's error code only: the messages may quote
        # page text.
        cause = error.__cause__
        code = getattr(cause, "code", None)
        logger.warning(
            "AI task skipped: task=%s reason=%s cause=%s code=%s",
            task.name,
            type(error).__name__,
            type(cause).__name__ if cause else None,
            code if isinstance(code, int) else None,
        )
        return None
