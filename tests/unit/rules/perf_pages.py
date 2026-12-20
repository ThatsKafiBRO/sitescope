"""Shared helpers of the performance rule tests: one built page, no network.

The recorded snapshots carry no resource list and no PageSpeed reading, so the
pages are built here with hand-picked values at the thresholds.
"""

from rule_pages import URL

from sitescope.core.models import (
    PageSnapshot,
    PerfMetrics,
    Resource,
    RuleResult,
    ShownImage,
    SiteRef,
    SiteSnapshot,
)
from sitescope.core.profile import load_profile
from sitescope.core.rules.base import Rule, RuleContext


def resource(
    path: str, kind: str, size_bytes: int | None = 1000, **headers: str
) -> Resource:
    """A resource of the page; header names are given with underscores."""
    return Resource(
        url=URL + path,
        type=kind,
        size_bytes=size_bytes,
        headers={name.replace("_", "-"): value for name, value in headers.items()},
    )


async def evaluate_perf(
    rule: Rule,
    *,
    pagespeed: PerfMetrics | None = None,
    browser: PerfMetrics | None = None,
    resources: list[Resource] | None = None,
    images: list[ShownImage] | None = None,
) -> RuleResult:
    """Run a rule on a page: its PageSpeed reading, browser timings and resources.

    None means "not measured" or "not collected". Parameters come from the
    default profile, as in a real audit.
    """
    page = PageSnapshot(
        url=URL,
        final_url=URL,
        status=200,
        redirect_chain=[],
        headers={},
        html="",
        perf=browser,
        resources=resources,
        images=images,
    )
    site = SiteSnapshot(
        site=SiteRef(host="example.com", start_url=URL),
        pages=[page],
        pagespeed={} if pagespeed is None else {URL: pagespeed},
    )
    params = load_profile().params[rule.id]
    return await rule.evaluate(RuleContext(site=site, page=page, params=params))
