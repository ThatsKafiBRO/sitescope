"""Model selection and FallbackClient: Gemini first, Claude when its quota is out.

| Choice | Standard member | Account with access |
|---|---|---|
| auto (default) | Gemini alone | Gemini; on a quota error the same request goes to Claude |
| gemini | Gemini alone | Gemini alone |
| claude | no AI | Claude alone |

Claude is paid, so only an account with access ever reaches it; for anyone else a
spent Gemini quota leaves the AI rules not applicable.
"""

from collections.abc import Callable
from typing import Literal

from pydantic import BaseModel

from sitescope.adapters.llm.gemini import QuotaExceeded
from sitescope.adapters.llm.off import OffClient
from sitescope.ports.llm import LLMClient, LLMTask, LLMUnavailable

ModelChoice = Literal["auto", "gemini", "claude"]


class FallbackClient:
    def __init__(
        self,
        primary: LLMClient,
        fallback: LLMClient,
        *,
        quota_errors: tuple[type[LLMUnavailable], ...] = (QuotaExceeded,),
    ) -> None:
        """``quota_errors``: what the primary client raises when its quota is out;
        a wrapper around the adapter may raise its own."""
        self._primary = primary
        self._fallback = fallback
        self._quota_errors = quota_errors
        self._answered = primary

    @property
    def last_usage(self) -> tuple[str, int, int] | None:
        """Usage of the client that answered last, so the result names its model."""
        return getattr(self._answered, "last_usage", None)

    async def run[T: BaseModel](self, task: LLMTask[T]) -> T:
        try:
            answer = await self._primary.run(task)
            self._answered = self._primary
        except self._quota_errors:
            answer = await self._fallback.run(task)
            self._answered = self._fallback
        return answer


def select_client(
    choice: ModelChoice,
    *,
    privileged: bool,
    gemini: Callable[[], LLMClient],
    claude: Callable[[], LLMClient],
    quota_errors: tuple[type[LLMUnavailable], ...] = (QuotaExceeded,),
) -> LLMClient:
    """The client of the table above; a provider's client is built only if used."""
    if choice == "gemini" or (choice == "auto" and not privileged):
        return gemini()
    if not privileged:
        return OffClient()
    return (
        claude()
        if choice == "claude"
        else (FallbackClient(gemini(), claude(), quota_errors=quota_errors))
    )
