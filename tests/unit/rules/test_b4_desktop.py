"""B4 in a desktop audit: only the viewport tag is scored."""

from rule_pages import URL

from sitescope.core.models import PageSnapshot, RuleResult, SiteRef, SiteSnapshot
from sitescope.core.profile import load_profile
from sitescope.core.rules.b4 import B4
from sitescope.core.rules.base import RuleContext

_WITH_TAG = (
    '<html><head><meta name="viewport" content="width=device-width"></head></html>'
)
_WITHOUT_TAG = "<html><head></head></html>"


async def _evaluate(html: str, viewport: str) -> RuleResult:
    page = PageSnapshot(
        url=URL, final_url=URL, status=200, redirect_chain=[], headers={}, html=html
    )
    site = SiteSnapshot(site=SiteRef(host="example.com", start_url=URL), pages=[page])
    params = {**load_profile().params["B4"], "viewport": viewport}
    return await B4().evaluate(RuleContext(site=site, page=page, params=params))


async def test_desktop_audit_scores_only_the_viewport_tag() -> None:
    result = await _evaluate(_WITH_TAG, "desktop")

    assert result.status == "scored"
    assert result.ratio == 1.0
    assert result.measured["items_total"] == 1
    assert result.measured["items_measured"] == 1
    assert "görünüm alanı etiketi: sağlandı" in result.explanation
    assert "yatay taşma: uygulanamaz" in result.explanation
    assert "dokunma hedefleri: uygulanamaz" in result.explanation
    assert "ölçülemedi" not in result.explanation


async def test_desktop_audit_still_reports_a_missing_viewport_tag() -> None:
    result = await _evaluate(_WITHOUT_TAG, "desktop")

    assert result.ratio == 0.0
    assert [f.selector for f in result.findings] == ["meta[name=viewport]"]


async def test_mobile_audit_keeps_the_three_items() -> None:
    result = await _evaluate(_WITH_TAG, "mobile")

    assert result.measured["items_total"] == 3
    assert "uygulanamaz" not in result.explanation
