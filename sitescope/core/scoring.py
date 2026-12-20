"""Scoring: rule results to a score card (ratio x weight, measurable maximum).

Page results merge into one site ratio per rule, the start page counting twice.
Two cards of one site compare into a trend step: direction and the rules that moved.
"""

from collections.abc import Iterable
from typing import Literal, cast

from sitescope.core.models import (
    Category,
    CategoryScore,
    Model,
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

# Rules that are a page object and a site object under one id and one weight: the
# share of the rule's items the site object checks. B1: unique titles, one of three.
_SITE_PART_SHARE = {"B1": 1 / 3}

# Fixed by the architecture document: a smaller difference between two audits is
# measurement noise (network, timing, model wording), not a change of the site.
TREND_NOISE_POINTS = 2.0

Direction = Literal["up", "down", "unchanged"]


class RuleChange(Model):
    """One rule that differs between two cards and why; None where it is absent."""

    rule_id: str
    reason: Literal["added", "removed", "status", "ratio", "weight"]
    before: RuleScore | None
    after: RuleScore | None


class TrendChange(Model):
    direction: Direction
    delta: float  # points, after minus before
    rules: list[RuleChange]  # every rule that moved, even when the total did not


def compare_scorecards(before: ScoreCard, after: ScoreCard) -> TrendChange:
    """What changed from one audit's card to the next one's.

    The totals are compared in points, as they are shown; a difference under
    TREND_NOISE_POINTS is "unchanged". The rule summary is not filtered by that
    band: it lists each rule whose status, ratio or weight differs, sorted by id.
    """
    # Rounded so that a decimal 2.0 that is a hair less in binary still counts.
    delta = round(after.score - before.score, 6)
    direction: Direction = "unchanged"
    if abs(delta) >= TREND_NOISE_POINTS:
        direction = "up" if delta > 0 else "down"
    old = {r.rule_id: r for r in before.rules}
    new = {r.rule_id: r for r in after.rules}
    rules = [
        RuleChange(rule_id=i, reason=reason, before=old.get(i), after=new.get(i))
        for i in sorted(old.keys() | new.keys())
        if (reason := _reason(old.get(i), new.get(i))) is not None
    ]
    return TrendChange(direction=direction, delta=delta, rules=rules)


def _reason(
    before: RuleScore | None, after: RuleScore | None
) -> Literal["added", "removed", "status", "ratio", "weight"] | None:
    if before is None or after is None:
        return None if before is after else "removed" if before else "added"
    if before.status != after.status:
        return "status"
    if before.ratio != after.ratio:
        return "ratio"
    return "weight" if before.weight != after.weight else None


def build_scorecard(
    results: Iterable[RuleResult], profile: Profile, start_url: str | None = None
) -> ScoreCard:
    """Score the results of one audit against the profile's weights.

    A rule's site ratio is the mean of its scored results, the result of the
    start page counting twice. A page where the rule is not scored leaves that
    mean and loses the rule's weight from its own maximum; this is how C1 and
    C2 are averaged over the measured pages only. A rule with no scored result
    earns nothing and its weight leaves the maximum, so "not applicable" never
    lowers the score. B1's site result is not one more page: it is a fixed third
    of the ratio, and a site part that is not applicable leaves the page mean.
    A rule id the profile does not know raises KeyError.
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
    share = _SITE_PART_SHARE.get(rule_id)
    site_part = [
        r.ratio for r in results if share and r.page_url is None and r.ratio is not None
    ]
    weighted = [
        (r.ratio, _START_PAGE_WEIGHT if start_url and r.page_url == start_url else 1)
        for r in results
        if r.ratio is not None and not (site_part and r.page_url is None)
    ]
    if weighted:  # measurable somewhere: unmeasured pages just leave the mean
        ratio = sum(r * w for r, w in weighted) / sum(w for _, w in weighted)
        if share and site_part:
            ratio = (1 - share) * ratio + share * site_part[0]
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
