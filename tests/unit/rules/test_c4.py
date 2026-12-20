"""C4: share of images that are suitable; today that is the modern format."""

import pytest
from perf_pages import evaluate_perf, resource
from rule_pages import URL

from sitescope.core.models import Resource
from sitescope.core.rules import registry
from sitescope.core.rules.base import Need
from sitescope.core.rules.c4 import C4


def _images(modern: int, legacy: int) -> list[Resource]:
    return [
        *(
            resource(f"m{n}.webp", "image", content_type="image/webp")
            for n in range(modern)
        ),
        *(
            resource(f"l{n}.jpg", "image", content_type="image/jpeg")
            for n in range(legacy)
        ),
    ]


def test_c4_registers_as_a_page_rule_of_the_performance_category() -> None:
    registry.load_rules()

    assert "C4" in [rule.id for rule in registry.select(["C"], "page")]
    assert C4().needs == frozenset({Need.RESOURCES})


@pytest.mark.parametrize(
    ("modern", "legacy", "ratio"),
    [
        (20, 0, 1.0),  # 100 %: the full threshold
        (13, 7, 0.5),  # 65 %: halfway between 30 % and 100 %
        (6, 14, 0.0),  # 30 %: the zero threshold
        (0, 20, 0.0),
    ],
)
async def test_ratio_scales_between_the_profile_thresholds(
    modern: int, legacy: int, ratio: float
) -> None:
    result = await evaluate_perf(C4(), resources=_images(modern, legacy))

    assert result.rule_id == "C4"
    assert result.status == "scored"
    assert result.ratio == pytest.approx(ratio)
    assert result.measured["total"] == 20
    assert result.measured["failed"] == legacy
    assert len(result.findings) == legacy


@pytest.mark.parametrize(
    ("content_type", "legacy"),
    [
        ("image/jpeg", True),
        ("image/png", True),
        ("IMAGE/PNG; charset=binary", True),
        ("image/gif", True),
        ("image/bmp", True),
        ("image/webp", False),
        ("image/avif", False),
        ("image/svg+xml", False),  # a vector image has no better format to move to
        ("image/x-icon", False),
    ],
)
async def test_format_is_read_from_the_content_type(
    content_type: str, legacy: bool
) -> None:
    image = resource("picture", "image", content_type=content_type)

    result = await evaluate_perf(C4(), resources=[image])

    assert result.ratio == (0.0 if legacy else 1.0)
    assert [(f.page_url, f.resource_url) for f in result.findings] == (
        [(URL, URL + "picture")] if legacy else []
    )


async def test_only_images_are_counted() -> None:
    resources = [
        resource("", "document", content_type="text/html"),
        resource("app.js", "script", content_type="text/javascript"),
        resource("logo.webp", "image", content_type="image/webp"),
    ]

    result = await evaluate_perf(C4(), resources=resources)

    assert result.measured["total"] == 1
    assert result.ratio == 1.0


async def test_image_without_a_content_type_is_not_blamed() -> None:
    result = await evaluate_perf(C4(), resources=[resource("x", "image")])

    assert result.ratio == 1.0
    assert result.findings == []


async def test_explanation_names_what_was_not_measured() -> None:
    result = await evaluate_perf(C4(), resources=_images(13, 7))

    assert "20 görselden 7 tanesinde" in result.explanation
    assert "%65" in result.explanation
    assert "%30" in result.explanation
    assert "0.50" in result.explanation
    assert "ölçülemedi" in result.explanation


async def test_page_without_images_scores_full() -> None:
    result = await evaluate_perf(C4(), resources=[resource("", "document")])

    assert result.status == "scored"
    assert result.ratio == 1.0
    assert result.measured["total"] == 0


async def test_page_without_a_resource_list_is_not_applicable() -> None:
    result = await evaluate_perf(C4(), resources=None)

    assert result.status == "not_applicable"
    assert result.ratio is None
