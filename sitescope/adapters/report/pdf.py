"""The report as a PDF: its HTML, printed by the browser the caller hands in.

Every value is escaped, so markup quoted from an audited page stays text. The
document needs nothing from the network: its few styles are inline.
"""

from collections.abc import Awaitable, Callable
from html import escape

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

_STYLE = (
    "body{font-family:sans-serif;font-size:11pt;color:#111}"
    "table{border-collapse:collapse;width:100%;margin:8pt 0}"
    "th,td{border:1px solid #666;padding:3pt 5pt;text-align:left;"
    "vertical-align:top;overflow-wrap:anywhere}"
    "pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#eee;padding:5pt}"
    "h2{margin-top:18pt}"
)


def _row(cells: tuple[str, ...], tag: str = "td", attrs: str = "") -> str:
    filled = "".join(f"<{tag}{attrs}>{escape(cell)}</{tag}>" for cell in cells)
    return f"<tr>{filled}</tr>"


def _block(block: Block) -> str:
    match block:
        case str():
            return f"<p>{escape(block)}</p>"
        case Heading():
            return f"<h3>{escape(block.text)}</h3>"
        case Bullets():
            items = "".join(f"<li>{escape(item)}</li>" for item in block.items)
            return f"<ul>{items}</ul>"
        case Table():
            head = _row(block.head, "th", ' scope="col"')
            rows = "".join(map(_row, block.rows))
            return f"<table><thead>{head}</thead><tbody>{rows}</tbody></table>"
        case Code():
            return f"<pre>{escape(block.text)}</pre>"


def html(result: AuditResult) -> str:
    heading = escape(title(result))
    body = "".join(
        f"<h2>{escape(section.title)}</h2>" + "".join(map(_block, section.blocks))
        for section in sections(result)
    )
    return (
        f'<!doctype html><html lang="tr"><head><meta charset="utf-8">'
        f"<title>{heading}</title><style>{_STYLE}</style></head>"
        f"<body><h1>{heading}</h1>{body}</body></html>"
    )


async def render(
    result: AuditResult, print_pdf: Callable[[str], Awaitable[bytes]]
) -> bytes:
    """The report printed by ``print_pdf``: the browser, behind the audits' line."""
    return await print_pdf(html(result))
