"""Two score cards compared: the 2 point noise band and the rules that moved."""

import pytest

from sitescope.core.models import RuleScore, RuleStatus, ScoreCard
from sitescope.core.scoring import RuleChange, compare_scorecards


def _rule(
    rule_id: str,
    ratio: float | None,
    weight: float = 4,
    status: RuleStatus | None = None,
) -> RuleScore:
    return RuleScore(
        rule_id=rule_id,
        status=status or ("scored" if ratio is not None else "not_applicable"),
        ratio=ratio,
        weight=weight,
        score=(ratio or 0) * weight,
    )


def _card(score: float, *rules: RuleScore) -> ScoreCard:
    return ScoreCard(
        score=score, max_score=100, categories=[], rules=list(rules), pages=[]
    )


@pytest.mark.parametrize(
    ("before", "after", "direction"),
    [
        (60, 61.9, "unchanged"),
        (60, 58.1, "unchanged"),
        (60, 60, "unchanged"),
        (60, 62, "up"),
        (60, 58, "down"),
        # 2.0 in decimal, a hair under it in binary: still a change.
        (60.3, 62.3, "up"),
        (62.3, 60.3, "down"),
    ],
)
def test_less_than_two_points_is_unchanged(
    before: float, after: float, direction: str
) -> None:
    change = compare_scorecards(_card(before), _card(after))

    assert change.direction == direction
    assert change.delta == pytest.approx(after - before)


def test_rule_summary_lists_only_the_rules_that_moved_with_the_reason() -> None:
    before = _card(
        50,
        _rule("A1", 0.5),
        _rule("A3", 1.0),  # stays as it is
        _rule("B2", 0.5),
        _rule("C1", 0.5),
        _rule("D1", 0.5),
        _rule("D2", 0.5, weight=4),
    )
    after = _card(
        50,
        _rule("A1", 1.0),
        _rule("A3", 1.0),
        _rule("B2", None),
        _rule("C1", None, status="error"),
        _rule("D2", 0.5, weight=6),
        _rule("E1", 0.25),
    )

    summary = compare_scorecards(before, after)

    assert summary.rules == [
        RuleChange(
            rule_id="A1", reason="ratio", before=before.rules[0], after=after.rules[0]
        ),
        RuleChange(
            rule_id="B2", reason="status", before=before.rules[2], after=after.rules[2]
        ),
        RuleChange(
            rule_id="C1", reason="status", before=before.rules[3], after=after.rules[3]
        ),
        RuleChange(rule_id="D1", reason="removed", before=before.rules[4], after=None),
        RuleChange(
            rule_id="D2", reason="weight", before=before.rules[5], after=after.rules[4]
        ),
        RuleChange(rule_id="E1", reason="added", before=None, after=after.rules[5]),
    ]
    # The rules are reported whatever the total did: here it did not move.
    assert summary.direction == "unchanged"


def test_identical_cards_have_no_rule_changes() -> None:
    card = _card(40, _rule("A1", 0.5), _rule("B2", None))

    assert compare_scorecards(card, card).rules == []
