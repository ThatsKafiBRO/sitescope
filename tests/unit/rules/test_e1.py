"""E1: readability, the AI score of the page text between the profile's two ends."""

import pytest
from pydantic import JsonValue
from rule_pages import (
    FLAWED_TEXT_HTML,
    HEAVY_SENTENCE,
    URL,
    evaluate_page,
    evaluate_site,
    evaluate_snapshot,
    page_snapshot,
    recorded_page,
    recorded_review,
)

from sitescope.core.rules import registry
from sitescope.core.rules.base import Need
from sitescope.core.rules.e1 import E1, NO_ANSWER, visible_text


def _review(score: int, sentences: list[str] | None = None) -> dict[str, JsonValue]:
    return {
        "content_review": {
            "readability_score": score,
            "problem_sentences": [
                {"sentence": sentence, "reason": "Çok uzun."}
                for sentence in sentences or []
            ],
            "language_issues": [],
        }
    }


def test_e1_registers_as_a_page_rule_that_needs_the_ai() -> None:
    registry.load_rules()

    assert "E1" in [rule.id for rule in registry.select(["E"], "page")]
    assert E1.needs == frozenset({Need.DOM, Need.LLM})


async def test_good_page_scores_full_on_the_recorded_review() -> None:
    page = recorded_page("good/index")

    result = await evaluate_snapshot(E1(), page, await recorded_review(page))

    assert (result.status, result.ratio) == ("scored", 1.0)
    assert result.page_url == page.url
    assert result.measured == {"ai_score": 3}
    assert result.findings == []


async def test_flawed_page_scores_a_third_and_shows_the_heavy_sentence() -> None:
    ai = await recorded_review(page_snapshot(URL, FLAWED_TEXT_HTML))

    result = await evaluate_page(E1(), FLAWED_TEXT_HTML, None, ai)

    assert result.ratio == pytest.approx(1 / 3)
    assert result.measured == {"ai_score": 1}
    assert "AI okunabilirlik puanı 1" in result.explanation
    assert "0 sıfır, 3 tam puan" in result.explanation
    assert "oran 0.33" in result.explanation
    assert [(f.selector, f.snippet) for f in result.findings] == [
        ("body", HEAVY_SENTENCE)
    ]
    assert "birkaç düşünceyi" in result.findings[0].message  # the model's reason


@pytest.mark.parametrize(("score", "ratio"), [(0, 0.0), (2, 2 / 3), (3, 1.0)])
async def test_ratio_follows_the_ai_score(score: int, ratio: float) -> None:
    result = await evaluate_page(E1(), "<p>Kısa bir metin.</p>", None, _review(score))

    assert result.ratio == pytest.approx(ratio)


@pytest.mark.parametrize("ai", [None, {}, {"alt_review": {"reviews": []}}])
async def test_without_an_ai_answer_the_rule_is_not_applicable(
    ai: dict[str, JsonValue] | None,
) -> None:
    result = await evaluate_page(E1(), "<p>Kısa bir metin.</p>", None, ai)

    assert (result.status, result.ratio) == ("not_applicable", None)
    assert "AI" in result.explanation
    assert result.findings == []


async def test_a_sentence_the_page_does_not_contain_is_not_a_finding() -> None:
    ai = _review(1, ["Bu cümle sayfada yok.", "Kısa   bir metin."])

    result = await evaluate_page(E1(), "<p>Kısa bir metin.</p>", None, ai)

    assert [f.snippet for f in result.findings] == ["Kısa bir metin."]


def test_visible_text_keeps_a_word_whole_across_inline_elements() -> None:
    html = (
        "<p>Bize <a>ulaşın</a>. <span>B</span>ir uzun<wbr>kelime, <b>kalın</b>!</p>"
        "<ul><li>bir</li><li>iki</li></ul>"
    )

    assert visible_text(html) == "Bize ulaşın. Bir uzunkelime, kalın! bir iki"


def test_visible_text_leaves_out_scripts_and_styles() -> None:
    html = (
        "<head><title>Başlık</title><style>p{}</style></head><body><p>Bir  <b>iki</b>"
        "</p><script>var x;</script><noscript>yok</noscript>\n<p>üç</p></body>"
    )

    assert visible_text(html) == "Bir iki üç"


def test_visible_text_of_a_page_without_a_body_is_empty() -> None:
    assert visible_text("<frameset><frame src='a.html'></frameset>") == ""


@pytest.mark.parametrize("rule_id", ["E1", "E2", "E4"])
async def test_an_ai_rule_run_without_a_page_is_refused(rule_id: str) -> None:
    registry.load_rules()
    (rule,) = [r for r in registry.select(["E"], "page") if r.id == rule_id]

    with pytest.raises(ValueError, match="need a page"):
        await evaluate_site(rule, [])


@pytest.mark.parametrize(
    ("why", "said"),
    [
        ("signed_out", "giriş yapan kullanıcılar"),
        ("no_service", "servisi yanıt vermedi"),
        ("off", "AI yanıtı yok"),
    ],
)
async def test_the_explanation_says_why_there_is_no_ai_answer(
    why: str, said: str
) -> None:
    result = await evaluate_page(E1(), "<p>Kısa bir metin.</p>", None, {NO_ANSWER: why})

    assert result.status == "not_applicable"
    assert said in result.explanation
