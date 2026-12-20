"""Hand-computed score cards; every ratio is exact in binary, so == is safe."""

import pytest

from sitescope.core.models import (
    CategoryScore,
    PageScore,
    RuleResult,
    RuleScore,
    RuleStatus,
)
from sitescope.core.profile import load_profile
from sitescope.core.scoring import build_scorecard

P1 = "https://example.test/"
P2 = "https://example.test/about"

# Default profile weights used below: A1 5, A3 4, D1 6, D2 6, D3 3.
PROFILE = load_profile()


def _result(
    rule_id: str,
    page_url: str | None,
    ratio: float | None,
    status: RuleStatus = "scored",
) -> RuleResult:
    return RuleResult(
        rule_id=rule_id,
        page_url=page_url,
        status=status,
        ratio=ratio,
        measured={},
        explanation="",
        findings=[],
    )


def test_scored_rules_earn_ratio_times_weight() -> None:
    card = build_scorecard(
        [
            _result("A1", P1, 1.0),
            _result("D2", P1, 0.5),
            _result("A1", P2, 0.5),
            _result("D2", P2, 0.5),
            _result("D1", None, 1.0),
        ],
        PROFILE,
    )

    # A1: mean(1.0, 0.5) = 0.75 -> 0.75 x 5 = 3.75
    # D2: mean(0.5, 0.5) = 0.5  -> 0.5 x 6  = 3
    # D1: 1.0                   -> 1.0 x 6  = 6
    assert card.rules == [
        RuleScore(rule_id="A1", status="scored", ratio=0.75, weight=5, score=3.75),
        RuleScore(rule_id="D2", status="scored", ratio=0.5, weight=6, score=3.0),
        RuleScore(rule_id="D1", status="scored", ratio=1.0, weight=6, score=6.0),
    ]
    assert card.score == 12.75
    assert card.max_score == 17
    assert card.categories == [
        CategoryScore(category="A", score=3.75, max_score=5),
        CategoryScore(category="D", score=9.0, max_score=12),
    ]
    # Page scores cover page rules only: P1 = 5 + 3, P2 = 2.5 + 3, out of 5 + 6.
    assert card.pages == [
        PageScore(url=P1, score=8.0, max_score=11),
        PageScore(url=P2, score=5.5, max_score=11),
    ]


def test_not_applicable_and_error_weights_leave_the_max_score() -> None:
    card = build_scorecard(
        [
            _result("A1", P1, 0.5),
            _result("A3", P1, None, "not_applicable"),
            _result("D3", P1, None, "error"),
            _result("A1", P2, None, "not_applicable"),
            _result("A3", P2, None, "not_applicable"),
            _result("D3", P2, None, "not_applicable"),
            _result("D1", None, 0.5),
        ],
        PROFILE,
    )

    # A1: only P1 is measurable -> 0.5 x 5 = 2.5
    # A3 (4) and D3 (3) are never measured: no score, weight out of the maximum
    # D1: 0.5 x 6 = 3
    assert card.rules == [
        RuleScore(rule_id="A1", status="scored", ratio=0.5, weight=5, score=2.5),
        RuleScore(rule_id="A3", status="not_applicable", ratio=None, weight=4, score=0),
        RuleScore(rule_id="D3", status="error", ratio=None, weight=3, score=0),
        RuleScore(rule_id="D1", status="scored", ratio=0.5, weight=6, score=3.0),
    ]
    assert card.score == 5.5
    assert card.max_score == 11  # 5 + 6, not 5 + 4 + 3 + 6
    assert card.categories == [
        CategoryScore(category="A", score=2.5, max_score=5),
        CategoryScore(category="D", score=3.0, max_score=6),
    ]
    assert card.pages == [
        PageScore(url=P1, score=2.5, max_score=5),
        PageScore(url=P2, score=0, max_score=0),
    ]


def test_no_results_give_an_empty_card() -> None:
    card = build_scorecard([], PROFILE)

    assert (card.score, card.max_score) == (0, 0)
    assert (card.categories, card.rules, card.pages) == ([], [], [])


def test_a_rule_missing_from_the_profile_is_rejected() -> None:
    with pytest.raises(KeyError, match="Z9"):
        build_scorecard([_result("Z9", None, 1.0)], PROFILE)
