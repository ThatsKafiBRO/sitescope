"""B4: viewport tag, horizontal overflow and tap targets."""

import pytest
from rule_pages import URL, evaluate_page, evaluate_snapshot, site_page

from sitescope.core.models import PageSnapshot, TapTarget
from sitescope.core.rules import registry
from sitescope.core.rules.b4 import B4


def _html(viewport: str | None) -> str:
    meta = f'<meta name="viewport" content="{viewport}">' if viewport else ""
    return f"<html><head>{meta}</head></html>"


def test_b4_registers_as_a_page_rule_of_the_seo_category() -> None:
    registry.load_rules()

    assert "B4" in [rule.id for rule in registry.select(["B"], "page")]


async def test_good_page_has_the_viewport_tag() -> None:
    result = await evaluate_page(B4(), site_page("good"), None)

    assert result.rule_id == "B4"
    assert result.page_url == URL
    assert result.status == "scored"
    assert result.ratio == 1.0
    assert result.findings == []


async def test_page_without_the_viewport_tag_scores_zero() -> None:
    result = await evaluate_page(B4(), _html(None), None)

    assert result.ratio == 0.0
    assert [(f.page_url, f.selector) for f in result.findings] == [
        (URL, "meta[name=viewport]")
    ]


@pytest.mark.parametrize(
    ("viewport", "ratio"),
    [
        ("width=device-width, initial-scale=1", 1.0),
        ("initial-scale=1, WIDTH = Device-Width", 1.0),
        ("width=1024", 0.0),  # a fixed width is not a mobile layout
        ("initial-scale=1", 0.0),
    ],
)
async def test_viewport_tag_must_follow_the_device_width(
    viewport: str, ratio: float
) -> None:
    result = await evaluate_page(B4(), _html(viewport), None)

    assert result.ratio == ratio


async def test_overflow_and_tap_targets_not_collected_cost_nothing() -> None:
    result = await evaluate_page(B4(), _html("width=device-width"), None)

    assert result.ratio == 1.0
    assert result.measured["items_total"] == 3
    assert result.measured["items_measured"] == 1
    assert "yatay taşma: ölçülemedi" in result.explanation
    assert "dokunma hedefleri: ölçülemedi" in result.explanation


def _collected(overflow_px: float, sizes: list[tuple[float, float]]) -> PageSnapshot:
    return PageSnapshot(
        url=URL,
        final_url=URL,
        status=200,
        redirect_chain=[],
        headers={},
        html=_html("width=device-width"),
        overflow_px=overflow_px,
        tap_targets=[
            TapTarget(selector=f"#t{n}", width=width, height=height)
            for n, (width, height) in enumerate(sizes)
        ],
    )


async def test_page_that_fits_with_large_targets_satisfies_all_three_items() -> None:
    result = await evaluate_snapshot(B4(), _collected(0, [(24, 24), (120, 48)]))

    assert result.ratio == 1.0
    assert result.measured["items_measured"] == 3
    assert result.findings == []
    assert "yatay taşma (0 piksel): sağlandı" in result.explanation


async def test_page_wider_than_the_screen_fails_the_overflow_item() -> None:
    result = await evaluate_snapshot(B4(), _collected(188, []))

    assert result.ratio == pytest.approx(2 / 3)
    assert result.measured["overflow_px"] == 188
    assert "yatay taşma (188 piksel): sağlanmadı" in result.explanation
    assert [(f.selector, f.severity) for f in result.findings] == [("html", "serious")]


@pytest.mark.parametrize(
    ("small", "item"),
    [
        (0, 1.0),  # 100 %: the full threshold
        (3, 0.5),  # 85 %: halfway between 70 % and 100 %
        (6, 0.0),  # 70 %: the zero threshold
        (20, 0.0),
    ],
)
async def test_tap_targets_scale_between_the_profile_thresholds(
    small: int, item: float
) -> None:
    sizes = [(23.0, 40.0)] * small + [(24.0, 24.0)] * (20 - small)

    result = await evaluate_snapshot(B4(), _collected(0, sizes))

    assert result.ratio == pytest.approx((2 + item) / 3)
    assert result.measured["tap_targets"] == 20
    assert result.measured["small_tap_targets"] == small
    assert [f.selector for f in result.findings] == [f"#t{n}" for n in range(small)]
    assert f"20 hedefin {small} tanesi 24×24 pikselden küçük" in result.explanation
    assert "%70 ve altı sıfır" in result.explanation


async def test_a_target_too_short_is_small_even_when_wide_enough() -> None:
    result = await evaluate_snapshot(B4(), _collected(0, [(200, 18)]))

    [finding] = result.findings
    assert finding.selector == "#t0"
    assert "200×18" in finding.message


async def test_a_page_without_targets_satisfies_the_item() -> None:
    result = await evaluate_snapshot(B4(), _collected(0, []))

    assert result.ratio == 1.0
    assert result.measured["items_measured"] == 3
