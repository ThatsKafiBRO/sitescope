"""OffClient: the AI-free mode; every task is unavailable."""

from pydantic import BaseModel

from sitescope.ports.llm import LLMTask, LLMUnavailable


class OffClient:
    async def run[T: BaseModel](self, task: LLMTask[T]) -> T:
        raise LLMUnavailable(f"AI is off; task {task.name} did not run")
