"""Audit pipeline skeleton: run the selected rules over a collected site."""

import logging
import traceback
from collections.abc import Iterable, Mapping

from pydantic import JsonValue

from sitescope.core.models import (
    Category,
    PageSnapshot,
    RuleResult,
    SiteSnapshot,
)
from sitescope.core.rules import registry
from sitescope.core.rules.base import Rule, RuleContext

logger = logging.getLogger(__name__)

_NO_PARAMS: Mapping[str, Mapping[str, JsonValue]] = {}


async def run_rules(
    snapshot: SiteSnapshot,
    categories: Iterable[Category],
    params: Mapping[str, Mapping[str, JsonValue]] = _NO_PARAMS,
) -> list[RuleResult]:
    """Page rules on every page in order, then site rules once.

    `params` holds the profile's rule parameters keyed by rule id.
    """
    registry.load_rules()
    categories = list(categories)
    page_rules = registry.select(categories, "page")
    site_rules = registry.select(categories, "site")

    results = [
        await _evaluate(rule, snapshot, page, params)
        for page in snapshot.pages
        for rule in page_rules
    ]
    results += [await _evaluate(rule, snapshot, None, params) for rule in site_rules]
    return results


async def _evaluate(
    rule: Rule,
    snapshot: SiteSnapshot,
    page: PageSnapshot | None,
    params: Mapping[str, Mapping[str, JsonValue]],
) -> RuleResult:
    try:
        return await rule.evaluate(
            RuleContext(site=snapshot, page=page, params=params.get(rule.id, {}))
        )
    except Exception as exc:  # noqa: BLE001 - one broken rule must not stop the audit
        # Frames only: the exception message may quote page text.
        logger.error(
            "rule %s failed with %s\n%s",
            rule.id,
            type(exc).__name__,
            "".join(traceback.format_tb(exc.__traceback__)),
        )
        return RuleResult(
            rule_id=rule.id,
            page_url=page.url if page else None,
            status="error",
            ratio=None,
            measured={},
            explanation=f"Kural çalışırken hata oluştu ({type(exc).__name__}).",
            findings=[],
        )
