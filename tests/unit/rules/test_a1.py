"""A1: share of images and icon buttons that have a text alternative."""

import pytest
from rule_pages import FLAWED_AXE, URL, evaluate_page, site_page, violation

from sitescope.core.rules import registry
from sitescope.core.rules.a1 import A1


def test_a1_registers_as_a_page_rule_of_the_accessibility_category() -> None:
    registry.load_rules()

    assert "A1" in [rule.id for rule in registry.select(["A"], "page")]


async def test_good_page_has_alternatives_everywhere() -> None:
    result = await evaluate_page(A1(), site_page("good"), [])

    assert result.rule_id == "A1"
    assert result.page_url == URL
    assert result.status == "scored"
    assert result.ratio == 1.0
    assert result.findings == []
    assert result.measured["total"] == 1
    assert result.measured["failed"] == 0


async def test_flawed_page_reports_the_image_without_alternative() -> None:
    result = await evaluate_page(A1(), site_page("flawed"), FLAWED_AXE)

    assert result.status == "scored"
    assert result.ratio == 0.0  # 0 of 1 correct is below the zero threshold
    # Only the text alternative violation is this rule's; contrast belongs to A2.
    assert [(f.page_url, f.selector, f.severity) for f in result.findings] == [
        (URL, "img", "critical")
    ]
    assert result.findings[0].snippet == FLAWED_AXE[0].snippet
    assert "1 öğeden 1 tanesinde alternatif metin yok" in result.explanation


async def test_ratio_scales_between_the_profile_thresholds() -> None:
    html = (
        '<img src="a"><img src="b" alt="b"><img src="c" alt="c"><img src="d" alt="d">'
    )

    result = await evaluate_page(A1(), html, [violation("image-alt", "img")])

    # 3 of 4 correct: 75 % lies halfway between 50 % (zero) and 100 % (full).
    assert result.ratio == pytest.approx(0.5)
    assert result.measured == {"total": 4, "failed": 1, "share": 0.75}
    assert "4 öğeden 1 tanesinde alternatif metin yok" in result.explanation
    assert "%75" in result.explanation
    assert "%50" in result.explanation
    assert "0.50" in result.explanation


async def test_icon_button_without_a_name_counts() -> None:
    html = (
        "<button><svg></svg></button><button>Gönder</button>"
        '<img src="a" alt="a"><img src="b" alt="b"><img src="c" alt="c">'
    )

    result = await evaluate_page(A1(), html, [violation("button-name", "button")])

    # The text button is not an icon button: 3 images and 1 icon button are counted.
    assert result.measured["total"] == 4
    assert result.ratio == pytest.approx(0.5)


async def test_page_without_images_scores_full() -> None:
    result = await evaluate_page(A1(), "<p>Merhaba</p>", [])

    assert result.status == "scored"
    assert result.ratio == 1.0
    assert result.measured["total"] == 0


async def test_page_axe_did_not_check_is_not_applicable() -> None:
    result = await evaluate_page(A1(), site_page("flawed"), None)

    assert result.status == "not_applicable"
    assert result.ratio is None
    assert result.findings == []
