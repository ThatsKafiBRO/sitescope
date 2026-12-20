"""The report as Markdown.

Text from audited pages and from the model is escaped and put on one line, so it
cannot add a heading, a link or a table cell of its own; code goes into a fence
longer than any run of backticks inside it.
"""

import re

from sitescope.adapters.report.content import (
    Block,
    Bullets,
    Code,
    Heading,
    Table,
    sections,
    title,
)
from sitescope.core.models import AuditResult

_SPECIAL = re.compile(r"([\\`*_\[\]<>|#~])")
_BACKTICKS = re.compile(r"`+")
_MIN_FENCE = 3


def _text(value: str) -> str:
    return _SPECIAL.sub(r"\\\1", " ".join(value.split()))


def _row(cells: tuple[str, ...]) -> str:
    return "| " + " | ".join(cells) + " |"


def _block(block: Block) -> str:
    match block:
        case str():
            return _text(block)
        case Heading():
            return f"### {_text(block.text)}"
        case Bullets():
            return "\n".join(f"- {_text(item)}" for item in block.items)
        case Table():
            lines = [_row(block.head), _row(("---",) * len(block.head))]
            lines += [_row(tuple(_text(cell) for cell in row)) for row in block.rows]
            return "\n".join(lines)
        case Code():
            longest = max(map(len, _BACKTICKS.findall(block.text)), default=0)
            fence = "`" * max(_MIN_FENCE, longest + 1)
            return f"{fence}\n{block.text}\n{fence}"


def render(result: AuditResult) -> str:
    parts = [f"# {_text(title(result))}"]
    for section in sections(result):
        parts.append(f"## {section.title}")
        parts += [_block(block) for block in section.blocks]
    return "\n\n".join(parts) + "\n"
