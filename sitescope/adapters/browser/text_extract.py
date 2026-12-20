"""What a collected page gives the AI: its main text, cut at a limit, and its images.

Menus, page headers and footers repeat on every page and say nothing about the
page itself; the limit keeps one long page from taking the whole request.
"""

import re
from dataclasses import dataclass

from selectolax.lexbor import LexborHTMLParser

from sitescope.core.rules.e1 import visible_text
from sitescope.core.rules.e2 import DescribedImage, described_images

_MAIN = "main, [role=main]"
# Never part of the content, wherever they stand.
_BESIDE = "[hidden], nav, aside, [role=navigation], [role=complementary]"
# The frame of the page. Inside a main part or an article they belong to the content.
_FRAME = "header, footer, [role=banner], [role=contentinfo]"
_HIDING_STYLE = re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden", re.IGNORECASE)


@dataclass(frozen=True)
class PageText:
    text: str
    truncated: bool  # the page had more text than the limit
    images: list[DescribedImage]


def _remove(tree: LexborHTMLParser, selector: str) -> None:
    # One at a time: a removed element takes the matches inside it along.
    while (node := tree.css_first(selector)) is not None:
        node.decompose()


def extract_text(html: str, max_chars: int) -> PageText:
    """The main text of the page in at most ``max_chars`` characters, and its images."""
    tree = LexborHTMLParser(html)
    # shortcut: only the hidden attribute and inline styles are seen, not hiding done
    # in a style sheet; ask the browser for visibility if such text reaches the AI.
    for node in tree.css("[style]"):
        if _HIDING_STYLE.search(node.attributes.get("style") or ""):
            node.attrs["hidden"] = ""
    _remove(tree, _BESIDE)
    roots = tree.css(_MAIN)[:1]
    if not roots:
        nested = {node.mem_id for node in tree.css("article article")}
        roots = [node for node in tree.css("article") if node.mem_id not in nested]
    if not roots and tree.body is not None:
        _remove(tree, _FRAME)
        roots = [tree.body]
    # The same reading as the rules, so a sentence the AI quotes is found by them.
    text = visible_text(" ".join(node.html or "" for node in roots))
    # Whole words only: a word cut in half would read as a spelling mistake.
    cut = text[: max_chars + 1].rsplit(" ", 1)[0][:max_chars]
    return PageText(
        text=cut if len(text) > max_chars else text,
        truncated=len(text) > max_chars,
        # Not narrowed or cut: the rule pairs the verdicts with every described image
        # of the page by position.
        images=described_images(html),
    )
