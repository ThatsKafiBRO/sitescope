"""E2: text alternative quality, the share of alternatives the AI finds adequate."""

import pytest
from pydantic import JsonValue
from rule_pages import (
    FLAWED_ALT_HTML,
    URL,
    evaluate_page,
    evaluate_snapshot,
    page_snapshot,
    recorded_page,
    recorded_review,
)

from sitescope.core.rules import registry
from sitescope.core.rules.base import Need
from sitescope.core.rules.e2 import E2, described_images


def _verdicts(*adequate: bool) -> dict[str, JsonValue]:
    return {
        "alt_review": {
            "reviews": [
                {"index": index, "adequate": verdict, "suggestion": None}
                for index, verdict in enumerate(adequate)
            ]
        }
    }


def _images(count: int) -> str:
    return "".join(f'<img src="/{n}.png" alt="Görsel {n}">' for n in range(count))


def test_e2_registers_as_a_page_rule_that_needs_the_ai() -> None:
    registry.load_rules()

    assert "E2" in [rule.id for rule in registry.select(["E"], "page")]
    assert E2.needs == frozenset({Need.DOM, Need.LLM})


async def test_good_page_scores_full_on_the_recorded_review() -> None:
    page = recorded_page("good/index")

    result = await evaluate_snapshot(E2(), page, await recorded_review(page))

    assert (result.status, result.ratio) == ("scored", 1.0)
    assert result.measured == {"total": 1, "failed": 0, "share": 1.0}
    assert result.findings == []


async def test_flawed_page_loses_points_for_the_placeholder_alternative() -> None:
    ai = await recorded_review(page_snapshot(URL, FLAWED_ALT_HTML))

    result = await evaluate_page(E2(), FLAWED_ALT_HTML, None, ai)

    # 1 of 2 is adequate: (0.5 - 0.4) / (1.0 - 0.4)
    assert result.ratio == pytest.approx(1 / 6)
    assert result.measured == {"total": 2, "failed": 1, "share": 0.5}
    assert "2 alternatif metinden 1 tanesinde" in result.explanation
    assert "%40 ve altı sıfır" in result.explanation
    assert "oran 0.17" in result.explanation
    (finding,) = result.findings
    assert finding.selector == "img#masa"
    assert finding.snippet == '<img id="masa" src="/img/IMG_0042.jpg" alt="resim">'
    assert '"resim"' in finding.message
    assert "el yapımı ahşap masa" in finding.message  # the model's suggestion


async def test_two_adequate_of_five_is_the_zero_threshold() -> None:
    ai = _verdicts(True, True, False, False, False)

    result = await evaluate_page(E2(), _images(5), None, ai)

    assert result.ratio == 0.0
    assert result.measured["share"] == pytest.approx(0.4)


@pytest.mark.parametrize("ai", [None, {}, {"content_review": {}}])
async def test_without_an_ai_answer_the_rule_is_not_applicable(
    ai: dict[str, JsonValue] | None,
) -> None:
    result = await evaluate_page(E2(), _images(2), None, ai)

    assert (result.status, result.ratio) == ("not_applicable", None)
    assert "AI" in result.explanation


async def test_an_answer_that_skips_an_image_is_not_applicable() -> None:
    result = await evaluate_page(E2(), _images(3), None, _verdicts(True, False))

    assert result.status == "not_applicable"
    assert result.findings == []


async def test_an_answer_that_judges_an_image_twice_is_not_applicable() -> None:
    ai = _verdicts(True, False)
    reviews = ai["alt_review"]["reviews"]  # type: ignore[index, call-overload]
    reviews.append({"index": 1, "adequate": True})  # type: ignore[union-attr]

    result = await evaluate_page(E2(), _images(2), None, ai)

    assert result.status == "not_applicable"


def test_an_image_address_that_cannot_be_read_has_no_file_name() -> None:
    (image,) = described_images('<p><img src="http://[x" alt="Logo"></p>')

    assert (image.file_name, image.alt) == ("", "Logo")


async def test_page_without_text_alternatives_scores_full_when_the_ai_is_on() -> None:
    result = await evaluate_page(E2(), "<p>Merhaba</p>", None, _verdicts())

    assert result.ratio == 1.0
    assert result.measured == {"total": 0, "failed": 0}


def test_only_images_with_a_text_alternative_are_described() -> None:
    html = (
        '<p>Meşe masa <img id="a" src="https://cdn.test/img/masa.jpg?w=2" alt=" Masa ">'
        ' atölyede.</p><img src="/x.png"><img src="/y.png" alt="">'
    )

    (image,) = described_images(html)

    assert (image.file_name, image.alt, image.selector) == ("masa.jpg", "Masa", "img#a")
    assert image.context == "Meşe masa atölyede."
