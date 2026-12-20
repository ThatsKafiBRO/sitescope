"""MockClient: replays recorded answers from disk; it never calls a model."""

from hashlib import sha256
from pathlib import Path

from pydantic import BaseModel, ValidationError

from sitescope.ports.llm import LLMTask, LLMUnavailable


class MissingRecording(LookupError):
    """No recorded answer for this task content; add a recording, never call a model."""


def recording_path[T: BaseModel](recordings_dir: Path, task: LLMTask[T]) -> Path:
    """<recordings>/<task name>/<digest of prompt version and content>.json"""
    # The version is part of the digest: a new prompt never replays an old answer.
    digest = sha256(f"{task.prompt_version}\n{task.content}".encode()).hexdigest()
    return recordings_dir / task.name / f"{digest[:16]}.json"


class MockClient:
    def __init__(self, recordings_dir: Path) -> None:
        self._recordings_dir = recordings_dir

    async def run[T: BaseModel](self, task: LLMTask[T]) -> T:
        path = recording_path(self._recordings_dir, task)
        if not path.is_file():
            raise MissingRecording(
                f"no recorded answer for task {task.name} "
                f"(prompt {task.prompt_version}): expected {path}"
            )
        try:
            return task.output_model.model_validate_json(
                path.read_text(encoding="utf-8")
            )
        except ValidationError as error:
            raise LLMUnavailable(
                f"recorded answer {path.name} does not fit the schema of {task.name}"
            ) from error
