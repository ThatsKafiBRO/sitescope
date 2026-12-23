"""OffClient: the AI-free mode; every task is unavailable."""

from pydantic import BaseModel

from sitescope.ports.llm import LLMTask, LLMUnavailable


class OffClient:
    def __init__(self, skip_reason: str = "off") -> None:
        # Read by the review step, which tells the AI rules why they have no answer.
        self.skip_reason = skip_reason

    async def run[T: BaseModel](self, task: LLMTask[T]) -> T:
        raise LLMUnavailable(f"AI is off; task {task.name} did not run")
