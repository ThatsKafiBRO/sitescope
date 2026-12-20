"""The guards of the code rules: a missing page and a wrongly typed profile value.

A rule that is run the wrong way must say so, instead of scoring a page it never
saw or comparing against a threshold that is not a number.
"""

import pytest
from pydantic import JsonValue
from rule_pages import URL, evaluate_page, page_snapshot

from sitescope.core.models import LinkCheck, SiteRef, SiteSnapshot
from sitescope.core.profile import load_profile
from sitescope.core.rules.a1 import A1
from sitescope.core.rules.a2 import A2
from sitescope.core.rules.b1 import B1Page
from sitescope.core.rules.b2 import B2
from sitescope.core.rules.b3 import B3
from sitescope.core.rules.b4 import B4
from sitescope.core.rules.base import Rule, RuleContext
from sitescope.core.rules.c1 import C1
from sitescope.core.rules.d2 import D2
from sitescope.core.rules.e3 import E3

LINK = '<a href="/urunler">Ürünler</a>'


def _context(rule: Rule, html: str = "", **changed: JsonValue) -> RuleContext:
    """A one-page audit with the default profile's parameters, some replaced."""
    page = page_snapshot(URL, html).model_copy(update={"axe_violations": []})
    site = SiteSnapshot(
        site=SiteRef(host="example.com", start_url=URL),
        pages=[page],
        link_checks=[LinkCheck(url=URL, status=200)],
    )
    params = {**load_profile().params[rule.id], **changed}
    return RuleContext(site=site, page=page, params=params)


@pytest.mark.parametrize("rule", [A1(), B1Page(), B3(), B4(), C1(), D2(), E3()])
async def test_page_rule_refuses_to_run_without_a_page(rule: Rule) -> None:
    ctx = _context(rule)
    site_only = RuleContext(site=ctx.site, page=None, params=ctx.params)

    with pytest.raises(ValueError, match="page"):
        await rule.evaluate(site_only)


@pytest.mark.parametrize(
    ("rule", "html", "name", "value"),
    [
        (A1(), '<img src="/a.png">', "full_ratio", "1.0"),
        (A1(), '<img src="/a.png">', "zero_ratio", True),
        (B1Page(), "", "title_min", "10"),
        (B2(), "", "broken_status_from", True),
        (E3(), LINK, "vague_texts", "tıklayın"),
        (E3(), LINK, "vague_texts", ["tıklayın", 3]),
    ],
)
async def test_wrongly_typed_profile_value_is_refused(
    rule: Rule, html: str, name: str, value: JsonValue
) -> None:
    ctx = _context(rule, html, **{name: value})
    if rule.scope == "site":
        ctx = RuleContext(site=ctx.site, page=None, params=ctx.params)

    with pytest.raises(TypeError, match=name):
        await rule.evaluate(ctx)


async def test_a2_counts_no_text_on_an_empty_page() -> None:
    result = await evaluate_page(A2(), "", [])

    assert result.status == "scored"
    assert result.ratio == 1.0
    assert result.measured == {"total": 0, "failed": 0}
