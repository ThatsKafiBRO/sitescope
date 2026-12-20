"""Scoring: rule results to a score card (ratio x weight, measurable maximum).

Page results merge into one site ratio per rule, the start page counting twice.
"""

from collections.abc import Iterable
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

# Rules whose measurements arrive after the pages are scored. Leave their results
# out of build_scorecard for the first card and score them with score_rule later.
MEASURED_LATER = frozenset({"C1", "C2"})

# Fixed by the architecture document, not a tunable threshold.
_START_PAGE_WEIGHT = 2


def build_scorecard(
    results: Iterable[RuleResult], profile: Profile, start_url: str | None = None
) -> ScoreCard:
    """Score the results of one audit against the profile's weights.

    A rule's site ratio is the mean of its scored results, the result of the
    start page counting twice. A page where the rule is not scored leaves that
    mean and loses the rule's weight from its own maximum; this is how C1 and
    C2 are averaged over the measured pages only. A rule with no scored result
    earns nothing and its weight leaves the maximum, so "not applicable" never
    lowers the score. A rule id the profile does not know raises KeyError.
    start_url must be spelled exactly as the page_url of the start page's
    results; without it every page counts once.
    """
    by_rule: dict[str, list[RuleResult]] = {}
    by_page: dict[str, list[RuleResult]] = {}
    for result in results:
        by_rule.setdefault(result.rule_id, []).append(result)
        if result.page_url is not None:
            by_page.setdefault(result.page_url, []).append(result)

    rules = [
        _rule_score(rule_id, group, profile.rules[rule_id].weight, start_url)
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
            _rule_score(r.rule_id, [r], profile.rules[r.rule_id].weight, None)
            for r in group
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


def score_rule(
    rule_id: str,
    results: list[RuleResult],
    profile: Profile,
    start_url: str | None = None,
) -> RuleScore:
    """Site score of one rule from its results; for rules scored after the card.

    No results at all (nothing was measured) give a not-applicable score.
    """
    return _rule_score(rule_id, results, profile.rules[rule_id].weight, start_url)


def _rule_score(
    rule_id: str, results: list[RuleResult], weight: float, start_url: str | None
) -> RuleScore:
    weighted = [
        (r.ratio, _START_PAGE_WEIGHT if start_url and r.page_url == start_url else 1)
        for r in results
        if r.ratio is not None
    ]
    if weighted:  # measurable somewhere: unmeasured pages just leave the mean
        ratio = sum(r * w for r, w in weighted) / sum(w for _, w in weighted)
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
