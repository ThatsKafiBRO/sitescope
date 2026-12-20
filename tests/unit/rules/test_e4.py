"""E4: language consistency, the AI's mistakes for every 1 000 words of the page."""

import pytest
from pydantic import JsonValue
from rule_pages import (
    FLAWED_TEXT_HTML,
    FLAWED_TEXT_WORDS,
    URL,
    evaluate_page,
    evaluate_snapshot,
    page_snapshot,
    recorded_page,
    recorded_review,
)

from sitescope.core.rules import registry
from sitescope.core.rules.base import Need
from sitescope.core.rules.e4 import E4


def _issues(*texts: str) -> dict[str, JsonValue]:
    return {
        "content_review": {
            "readability_score": 3,
            "problem_sentences": [],
            "language_issues": [
                {"kind": "spelling", "text": text, "suggestion": None} for text in texts
            ],
        }
    }


def _words(count: int, *extra: str) -> str:
    return "<p>" + " ".join(["masa"] * (count - len(extra)) + list(extra)) + "</p>"


def test_e4_registers_as_a_page_rule_that_needs_the_ai() -> None:
    registry.load_rules()

    assert "E4" in [rule.id for rule in registry.select(["E"], "page")]
    assert E4.needs == frozenset({Need.DOM, Need.LLM})


async def test_good_page_scores_full_on_the_recorded_review() -> None:
    page = recorded_page("good/index")

    result = await evaluate_snapshot(E4(), page, await recorded_review(page))

    assert (result.status, result.ratio) == ("scored", 1.0)
    assert result.measured["errors"] == 0
    assert result.findings == []


async def test_flawed_page_is_scored_by_its_mistakes_in_1000_words() -> None:
    ai = await recorded_review(page_snapshot(URL, FLAWED_TEXT_HTML))

    result = await evaluate_page(E4(), FLAWED_TEXT_HTML, None, ai)

    # 2 mistakes in 400 words are 5 in 1 000: (10 - 5) / (10 - 1)
    assert result.ratio == pytest.approx(5 / 9)
    assert result.measured == {
        "errors": 2,
        "words": FLAWED_TEXT_WORDS,
        "errors_per_1000_words": 5.0,
    }
    assert "400 kelimede 2 yazım ya da dil hatası" in result.explanation
    assert "1.000 kelimede 5" in result.explanation
    assert "1 ve altı tam, 10 ve üstü sıfır puan" in result.explanation
    assert "oran 0.56" in result.explanation
    assert [(f.selector, f.snippet) for f in result.findings] == [
        ("body", "ulaşabilrsiniz"),
        ("body", "Our team is hazır"),
    ]
    assert "ulaşabilirsiniz" in result.findings[0].message  # the suggestion
    assert "Yazım hatası" in result.findings[0].message
    assert "Başka dilde" in result.findings[1].message


@pytest.mark.parametrize(
    ("words", "ratio"),
    [(1000, 1.0), (100, 0.0), (50, 0.0)],  # 1, 10 and 20 mistakes in 1 000 words
)
async def test_ratio_is_full_at_one_and_zero_from_ten_in_1000(
    words: int, ratio: float
) -> None:
    result = await evaluate_page(E4(), _words(words, "hta"), None, _issues("hta"))

    assert result.ratio == ratio


async def test_a_mistake_the_page_does_not_contain_is_not_counted() -> None:
    ai = _issues("hta", "sayfada olmayan")

    result = await evaluate_page(E4(), _words(200, "hta"), None, ai)

    assert result.measured["errors"] == 1
    assert [f.snippet for f in result.findings] == ["hta"]


async def test_a_repeated_mistake_or_a_piece_of_a_word_is_not_counted() -> None:
    # "a" is in every word but is no word of the page; "hta" is listed three times.
    ai = _issues("a", "hta", "hta", "hta")

    result = await evaluate_page(E4(), _words(200, "hta"), None, ai)

    assert result.measured["errors"] == 1
    assert [f.snippet for f in result.findings] == ["hta"]


@pytest.mark.parametrize("ai", [None, {}, {"alt_review": {"reviews": []}}])
async def test_without_an_ai_answer_the_rule_is_not_applicable(
    ai: dict[str, JsonValue] | None,
) -> None:
    result = await evaluate_page(E4(), _words(100), None, ai)

    assert (result.status, result.ratio) == ("not_applicable", None)
    assert "AI" in result.explanation
