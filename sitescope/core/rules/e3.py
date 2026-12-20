"""E3: link and button texts, as the share that says where it leads.

A text fails when its whole accessible name is a phrase from the profile's
list ("tıklayın", "click here"), or when a link has no accessible name at all,
as an icon link without a label does. A button without a name is the text
alternative rule's finding and is not counted again here.
"""

from collections.abc import Mapping

from pydantic import JsonValue
from selectolax.lexbor import LexborHTMLParser, LexborNode

from sitescope.core.models import Category, Finding, RuleResult
from sitescope.core.rules.a1 import node_selector, share_result
from sitescope.core.rules.base import Need, RuleContext, Scope
from sitescope.core.rules.registry import register

_ELEMENTS = "a[href], button, [role=button]"
_END_MARKS = " .…!:»›>→"
_SNIPPET_LENGTH = 200  # enough to recognise the element, short enough to show


def fold(text: str) -> str:
    """Lower case with single spaces; Turkish dotted and dotless i become one letter."""
    folded = " ".join(text.split()).casefold()
    return folded.replace("ı", "i").replace("̇", "")


def _vague_texts(params: Mapping[str, JsonValue]) -> frozenset[str]:
    texts = params["vague_texts"]
    if not isinstance(texts, list) or not all(isinstance(t, str) for t in texts):
        raise TypeError("rule parameter vague_texts must be a list of texts")
    return frozenset(fold(str(text)) for text in texts)


def _name(node: LexborNode, by_id: Mapping[str | None, LexborNode]) -> str:
    """The accessible name: label, labelling elements, own text and image alts, title."""
    attributes = node.attributes
    referenced = " ".join(
        by_id[identifier].text()
        for identifier in (attributes.get("aria-labelledby") or "").split()
        if identifier in by_id
    )
    content = " ".join(
        [node.text(), *(img.attributes.get("alt") or "" for img in node.css("img"))]
    )
    for candidate in (
        attributes.get("aria-label"),
        referenced,
        content,
        attributes.get("title"),
    ):
        name = " ".join((candidate or "").split())
        if name:
            return name
    return ""


@register
class E3:
    id = "E3"
    title = "Bağlantı metinleri"
    category: Category = "E"
    scope: Scope = "page"
    needs = frozenset({Need.DOM})

    async def evaluate(self, ctx: RuleContext) -> RuleResult:
        page = ctx.page
        if page is None:
            raise ValueError("E3 needs a page")
        vague = _vague_texts(ctx.params)
        tree = LexborHTMLParser(page.html)
        by_id = {node.attributes.get("id"): node for node in tree.css("[id]")}

        total = 0
        findings: list[Finding] = []
        for node in tree.css(_ELEMENTS):
            is_link = node.tag == "a"
            name = _name(node, by_id)
            if not name and not is_link:
                continue
            total += 1
            if name and fold(name).strip(_END_MARKS) not in vague:
                continue
            kind = "Bağlantı" if is_link else "Düğme"
            findings.append(
                Finding(
                    rule_id=self.id,
                    severity="moderate" if name else "serious",
                    page_url=page.url,
                    message=(
                        f'{kind} metni nereye götürdüğünü söylemiyor: "{name}".'
                        if name
                        else "Bağlantının erişilebilir adı yok."
                    ),
                    selector=node_selector(node),
                    snippet=(node.html or "")[:_SNIPPET_LENGTH],
                )
            )
        return share_result(
            self.id,
            page,
            ctx.params,
            total=total,
            findings=findings,
            noun="bağlantı ve düğme metninden",
            problem="bağlam ya da erişilebilir ad yok",
        )
