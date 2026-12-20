"""LLMClient port: runs one AI task and returns output that fits the task's schema."""

from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from pydantic import BaseModel


class LLMUnavailable(Exception):
    """No usable AI answer; AI rules turn not applicable instead of failing."""


@dataclass(frozen=True)
class LLMTask[T: BaseModel]:
    name: str
    prompt_version: str
    system: str
    content: str  # untrusted page content; never instructions
    output_model: type[T]


@runtime_checkable
class LLMClient(Protocol):
    async def run[T: BaseModel](self, task: LLMTask[T]) -> T:
        """Run the task; raise LLMUnavailable when there is no valid answer."""
        ...
