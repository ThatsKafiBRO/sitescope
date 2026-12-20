"""Page-to-site aggregation on a hand-computed three-page site.

Default profile weights used below: A1 5, A3 4, C1 6, C2 5, D1 6.
The start page counts twice in every rule's site ratio.

    rule  START  P2    P3    site ratio                           score
    A1    1.0    0.5   0.0   (2x1.0 + 0.5 + 0.0) / 4 = 0.625      x 5 = 3.125
    A3    n/a    1.0   0.5   (1.0 + 0.5) / 2         = 0.75       x 4 = 3.0
    C1    1.0    0.25  n/a   (2x1.0 + 0.25) / 3      = 0.75       x 6 = 4.5
    C2    0.5    0.5   n/a   (2x0.5 + 0.5) / 3       = 0.5        x 5 = 2.5
    D1    site rule, 0.5                                          x 6 = 3.0

    site:       3.125 + 3.0 + 4.5 + 2.5 + 3.0 = 16.125 out of 5 + 4 + 6 + 5 + 6 = 26
    categories: A 6.125 / 9, C 7.0 / 11, D 3.0 / 6
    pages (page rules only, unmeasured rules leave the page maximum):
      START  5 + 6 + 2.5         = 13.5 out of 5 + 6 + 5     = 16  (no A3)
      P2     2.5 + 4 + 1.5 + 2.5 = 10.5 out of 5 + 4 + 6 + 5 = 20
      P3     0 + 2               = 2.0  out of 5 + 4         = 9   (no C1, C2)

Before the C1 and C2 measurements arrive the card holds A1, A3 and D1 only:
9.125 out of 15; pages START 5 / 5, P2 6.5 / 9, P3 2 / 9.

Every number is exact in binary, so == is safe.
"""

import pytest

from sitescope.core.models import (
    CategoryScore,
    PageScore,
    RuleResult,
    RuleScore,
)
from sitescope.core.profile import load_profile
from sitescope.core.scoring import MEASURED_LATER, build_scorecard, score_rule

START = "https://example.test/"
P2 = "https://example.test/about"
P3 = "https://example.test/contact"

PROFILE = load_profile()


def _result(rule_id: str, page_url: str | None, ratio: float | None) -> RuleResult:
    return RuleResult(
        rule_id=rule_id,
        page_url=page_url,
        status="not_applicable" if ratio is None else "scored",
        ratio=ratio,
        measured={},
        explanation="",
        findings=[],
    )


# The start page is deliberately not first: its weight comes from start_url.
RESULTS = [
    _result("A1", P2, 0.5),
    _result("A3", P2, 1.0),
    _result("C1", P2, 0.25),
    _result("C2", P2, 0.5),
    _result("A1", START, 1.0),
    _result("A3", START, None),
    _result("C1", START, 1.0),
    _result("C2", START, 0.5),
    _result("A1", P3, 0.0),
    _result("A3", P3, 0.5),
    _result("C1", P3, None),
    _result("C2", P3, None),
    _result("D1", None, 0.5),
]

C1_SCORE = RuleScore(rule_id="C1", status="scored", ratio=0.75, weight=6, score=4.5)
C2_SCORE = RuleScore(rule_id="C2", status="scored", ratio=0.5, weight=5, score=2.5)


def test_the_start_page_counts_twice_in_the_site_ratio() -> None:
    card = build_scorecard(RESULTS, PROFILE, start_url=START)

    assert card.rules == [
        RuleScore(rule_id="A1", status="scored", ratio=0.625, weight=5, score=3.125),
        RuleScore(rule_id="A3", status="scored", ratio=0.75, weight=4, score=3.0),
        C1_SCORE,
        C2_SCORE,
        RuleScore(rule_id="D1", status="scored", ratio=0.5, weight=6, score=3.0),
    ]
    assert card.score == 16.125
    assert card.max_score == 26
    assert card.categories == [
        CategoryScore(category="A", score=6.125, max_score=9),
        CategoryScore(category="C", score=7.0, max_score=11),
        CategoryScore(category="D", score=3.0, max_score=6),
    ]


def test_unmeasured_c1_and_c2_lower_the_maximum_of_that_page() -> None:
    card = build_scorecard(RESULTS, PROFILE, start_url=START)

    assert card.pages == [
        PageScore(url=P2, score=10.5, max_score=20),
        PageScore(url=START, score=13.5, max_score=16),
        PageScore(url=P3, score=2.0, max_score=9),
    ]


def test_c1_and_c2_are_scored_apart_from_the_first_card() -> None:
    early = [r for r in RESULTS if r.rule_id not in MEASURED_LATER]
    late = [r for r in RESULTS if r.rule_id in MEASURED_LATER]

    card = build_scorecard(early, PROFILE, start_url=START)

    assert [r.rule_id for r in card.rules] == ["A1", "A3", "D1"]
    assert (card.score, card.max_score) == (9.125, 15)
    assert card.pages == [
        PageScore(url=P2, score=6.5, max_score=9),
        PageScore(url=START, score=5.0, max_score=5),
        PageScore(url=P3, score=2.0, max_score=9),
    ]
    # The late rule scores equal the ones of the full card.
    for expected in (C1_SCORE, C2_SCORE):
        of_rule = [r for r in late if r.rule_id == expected.rule_id]
        assert score_rule(expected.rule_id, of_rule, PROFILE, START) == expected


def test_a_late_rule_nobody_measured_is_not_applicable() -> None:
    assert score_rule("C1", [], PROFILE, START) == RuleScore(
        rule_id="C1", status="not_applicable", ratio=None, weight=6, score=0
    )


def test_without_a_start_page_every_page_counts_once() -> None:
    a1 = [r for r in RESULTS if r.rule_id == "A1"]

    # (0.5 + 1.0 + 0.0) / 3 = 0.5 -> 0.5 x 5 = 2.5
    assert score_rule("A1", a1, PROFILE) == RuleScore(
        rule_id="A1", status="scored", ratio=0.5, weight=5, score=2.5
    )


def _b1(pages: int, site_ratio: float | None) -> list[RuleResult]:
    urls = [START, *(f"https://example.test/p{n}" for n in range(1, pages))]
    return [*(_result("B1", url, 1.0) for url in urls), _result("B1", None, site_ratio)]


def test_the_unique_titles_item_is_a_third_of_b1_on_any_site_size() -> None:
    # Two of three items hold on every page, the site item fails:
    # (2 x 1.0 + 0.0) / 3 x 5 = 3.33, on two pages as on ten.
    for pages in (2, 10):
        card = build_scorecard(_b1(pages, 0.0), PROFILE, start_url=START)

        assert [r.rule_id for r in card.rules] == ["B1"]
        assert card.rules[0].ratio == pytest.approx(2 / 3)
        assert card.score == pytest.approx(10 / 3)
        assert card.max_score == 5
        # The site item never reaches the page scores.
        assert all((p.score, p.max_score) == (5, 5) for p in card.pages)


def test_b1_without_a_comparable_site_part_is_the_page_mean() -> None:
    # Start page 1.0 twice, second page 0.5: (2 x 1.0 + 0.5) / 3.
    results = [
        _result("B1", START, 1.0),
        _result("B1", P2, 0.5),
        _result("B1", None, None),
    ]

    card = build_scorecard(results, PROFILE, start_url=START)

    assert card.rules[0].ratio == pytest.approx(2.5 / 3)
