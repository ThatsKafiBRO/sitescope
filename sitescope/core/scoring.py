"""Scoring: rule results to a score card (ratio x weight, measurable maximum)."""

from collections.abc import Iterable
from statistics import fmean
from typing import cast

from sitescope.core.models import (
    Category,
    CategoryScore,
    PageScore,
    RuleResult,
    RuleScore,
    ScoreCard,
)
from sitescope.core.profile import Profile


def build_scorecard(results: Iterable[RuleResult], profile: Profile) -> ScoreCard:
    """Score the results of one audit against the profile's weights.

    A rule's site ratio is the plain mean of its scored results. A rule with no
    scored result earns nothing and its weight leaves the maximum, so "not
    applicable" never lowers the score. A rule id the profile does not know
    raises KeyError.
    """
    by_rule: dict[str, list[RuleResult]] = {}
    by_page: dict[str, list[RuleResult]] = {}
    for result in results:
        by_rule.setdefault(result.rule_id, []).append(result)
        if result.page_url is not None:
            by_page.setdefault(result.page_url, []).append(result)

    rules = [
        _rule_score(rule_id, group, profile.rules[rule_id].weight)
        for rule_id, group in by_rule.items()
    ]

    by_category: dict[Category, list[RuleScore]] = {}
    for rule in rules:
        by_category.setdefault(_category(rule.rule_id), []).append(rule)
    categories = [
        CategoryScore(
            category=category,
            score=sum(r.score for r in members),
            max_score=_max_score(members),
        )
        for category, members in sorted(by_category.items())
    ]

    pages = []
    for url, group in by_page.items():
        scored = [
            _rule_score(r.rule_id, [r], profile.rules[r.rule_id].weight) for r in group
        ]
        pages.append(
            PageScore(
                url=url,
                score=sum(r.score for r in scored),
                max_score=_max_score(scored),
            )
        )

    return ScoreCard(
        score=sum(r.score for r in rules),
        max_score=_max_score(rules),
        categories=categories,
        rules=rules,
        pages=pages,
    )


def _rule_score(rule_id: str, results: list[RuleResult], weight: float) -> RuleScore:
    ratios = [r.ratio for r in results if r.ratio is not None]
    if ratios:  # measurable somewhere: unmeasured pages just leave the mean
        ratio = fmean(ratios)
        return RuleScore(
            rule_id=rule_id,
            status="scored",
            ratio=ratio,
            weight=weight,
            score=ratio * weight,
        )
    failed = any(r.status == "error" for r in results)
    return RuleScore(
        rule_id=rule_id,
        status="error" if failed else "not_applicable",
        ratio=None,
        weight=weight,
        score=0,
    )


def _max_score(scores: list[RuleScore]) -> float:
    """Highest measurable score: only scored rules keep their weight."""
    return sum(s.weight for s in scores if s.status == "scored")


def _category(rule_id: str) -> Category:
    # The profile only accepts catalogue ids, whose first letter is the category.
    return cast(Category, rule_id[0])
