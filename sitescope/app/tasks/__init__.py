"""AI tasks: versioned prompts with the input and output models of each task."""

from pathlib import Path

PROMPTS_DIR = Path(__file__).parent / "prompts"


def load_prompt(task_name: str, version: str) -> str:
    return (PROMPTS_DIR / f"{task_name}.{version}.md").read_text(encoding="utf-8")
