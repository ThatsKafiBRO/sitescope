"""A5: keyboard order, focus indicator and a way to skip to the content (3 items)."""

import pytest
from rule_pages import URL, evaluate_page, evaluate_snapshot, site_page, violation

from sitescope.core.models import FocusCheck, PageSnapshot
from sitescope.core.rules import registry
from sitescope.core.rules.a5 import A5

FLAWED = """
<html lang="tr"><head><style>a:focus { outline: none; }</style></head>
<body><a href="/" tabindex="3">Ana sayfa</a><p>Merhaba</p></body></html>
"""
FLAWED_AXE = [violation("tabindex", "a"), violation("bypass", "html")]


def test_a5_registers_as_a_page_rule_of_the_accessibility_category() -> None:
    registry.load_rules()

    assert "A5" in [rule.id for rule in registry.select(["A"], "page")]


async def test_good_page_satisfies_all_three_items() -> None:
    result = await evaluate_page(A5(), site_page("good"), [])

    assert result.page_url == URL
    assert result.status == "scored"
    assert result.ratio == 1.0
    assert result.findings == []
    assert "3 maddeden 3 tanesi sağlandı" in result.explanation


async def test_flawed_page_satisfies_none() -> None:
    result = await evaluate_page(A5(), FLAWED, FLAWED_AXE)

    assert result.ratio == 0.0
    assert result.measured == {"items_satisfied": 0, "items_total": 3}
    assert [(f.page_url, f.selector) for f in result.findings] == [
        (URL, "a"),
        (URL, "style"),
        (URL, "html"),
    ]
    assert "3 maddeden 0 tanesi sağlandı" in result.explanation


async def test_inline_style_that_removes_the_outline_fails_the_focus_item() -> None:
    html = '<button id="ara" style="outline:0">Ara</button><a style="color:red">x</a>'

    result = await evaluate_page(A5(), html, [])

    assert result.ratio == pytest.approx(2 / 3)
    assert [f.selector for f in result.findings] == ["button#ara"]
    assert "odak göstergesi: sağlanmadı" in result.explanation


async def test_page_axe_did_not_check_is_not_applicable() -> None:
    result = await evaluate_page(A5(), FLAWED, None)

    assert result.status == "not_applicable"
    assert result.ratio is None


def _walked(
    marked: int, reached: int = 10, html: str = "<main></main>"
) -> PageSnapshot:
    return PageSnapshot(
        url=URL,
        final_url=URL,
        status=200,
        redirect_chain=[],
        headers={},
        html=html,
        axe_violations=[],
        focus_checks=[
            FocusCheck(selector=f"#f{n}", indicator=n < marked) for n in range(reached)
        ],
    )


@pytest.mark.parametrize(
    ("marked", "satisfied"),
    [(10, True), (4, True), (3, False), (0, False)],
)
async def test_four_of_the_ten_walked_elements_must_show_an_indicator(
    marked: int, satisfied: bool
) -> None:
    result = await evaluate_snapshot(A5(), _walked(marked))

    assert result.ratio == pytest.approx(1.0 if satisfied else 2 / 3)
    assert result.measured["focus_checked"] == 10
    assert result.measured["focus_marked"] == marked
    assert f"10 öğenin {marked} tanesinde var" in result.explanation
    assert "en az %40" in result.explanation
    # Named only when the item fails: each element that showed nothing.
    assert [f.selector for f in result.findings] == (
        [] if satisfied else [f"#f{n}" for n in range(marked, 10)]
    )


async def test_fewer_walked_elements_are_held_to_the_same_share() -> None:
    assert (await evaluate_snapshot(A5(), _walked(1, reached=3))).ratio != 1.0
    assert (await evaluate_snapshot(A5(), _walked(2, reached=3))).ratio == 1.0


async def test_a_page_the_tab_key_reaches_nothing_on_satisfies_the_item() -> None:
    result = await evaluate_snapshot(A5(), _walked(0, reached=0))

    assert result.ratio == 1.0
    assert result.measured["focus_checked"] == 0


async def test_the_walk_decides_not_the_styles_in_the_html() -> None:
    removes = "<style>a:focus { outline: none; }</style><main></main>"

    result = await evaluate_snapshot(A5(), _walked(10, html=removes))

    assert result.ratio == 1.0  # a shadow or a background can stand in for it
    assert result.findings == []
