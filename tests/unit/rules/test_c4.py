"""C4: share of images that are suitable: format, size shown at, lazy loading."""

import pytest
from perf_pages import evaluate_perf, resource
from rule_pages import URL

from sitescope.core.models import Resource, ShownImage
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


async def test_without_the_shown_images_only_the_format_is_judged() -> None:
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


def _shown(
    path: str = "a.webp",
    natural: float = 400,
    shown: float = 400,
    below: bool = False,
    lazy: bool = False,
) -> ShownImage:
    return ShownImage(
        url=URL + path,
        natural_width=natural,
        shown_width=shown,
        below_first_screen=below,
        lazy=lazy,
    )


def _webp(path: str = "a.webp") -> Resource:
    return resource(path, "image", content_type="image/webp")


@pytest.mark.parametrize(
    ("natural", "shown", "oversized"),
    [
        (400, 200, False),  # exactly twice: still fits
        (401, 200, True),
        (4000, 200, True),
        (100, 200, False),  # smaller than shown is not this rule's concern
        (4000, 0, False),  # not shown: nothing to compare with
        (0, 200, False),  # did not load: no natural size
    ],
)
async def test_an_image_over_twice_its_shown_width_is_oversized(
    natural: float, shown: float, oversized: bool
) -> None:
    result = await evaluate_perf(
        C4(), resources=[_webp()], images=[_shown(natural=natural, shown=shown)]
    )

    assert result.ratio == (0.0 if oversized else 1.0)
    assert [f.resource_url for f in result.findings] == (
        [URL + "a.webp"] if oversized else []
    )
    if oversized:
        assert f"doğal genişlik {natural:g} piksel" in result.findings[0].message
        assert "2 katından büyük" in result.findings[0].message


async def test_a_vector_image_is_never_oversized() -> None:
    logo = resource("logo.svg", "image", content_type="image/svg+xml")

    result = await evaluate_perf(
        C4(), resources=[logo], images=[_shown("logo.svg", natural=2000, shown=100)]
    )

    assert result.ratio == 1.0


@pytest.mark.parametrize(
    ("below", "lazy", "fails"),
    [
        (True, False, True),
        (True, True, False),
        (False, True, False),  # lazy on the first screen is not a fault
        (False, False, False),
    ],
)
async def test_images_below_the_first_screen_must_load_lazily(
    below: bool, lazy: bool, fails: bool
) -> None:
    result = await evaluate_perf(
        C4(), resources=[_webp()], images=[_shown(below=below, lazy=lazy)]
    )

    assert result.ratio == (0.0 if fails else 1.0)
    if fails:
        assert "gecikmeli yüklenmiyor" in result.findings[0].message


async def test_an_image_is_suitable_only_when_it_meets_every_criterion() -> None:
    resources = [
        resource("old.jpg", "image", content_type="image/jpeg"),
        _webp("big.webp"),
        _webp("late.webp"),
        _webp("fine.webp"),
        # Loaded by a stylesheet, not shown by an img element: not counted.
        resource("background.jpg", "image", content_type="image/jpeg"),
    ]
    images = [
        _shown("old.jpg", natural=4000, shown=100, below=True),  # fails all three
        _shown("big.webp", natural=900, shown=300),
        _shown("late.webp", below=True),
        _shown("fine.webp", below=True, lazy=True),
    ]

    result = await evaluate_perf(C4(), resources=resources, images=images)

    assert result.measured["total"] == 4
    assert result.measured["failed"] == 3  # one finding for each unsuitable image
    assert [f.resource_url for f in result.findings] == [
        URL + "old.jpg",
        URL + "big.webp",
        URL + "late.webp",
    ]
    assert "image/jpeg" in result.findings[0].message
    assert "2 katından büyük" in result.findings[0].message
    assert "gecikmeli yüklenmiyor" in result.findings[0].message
    # 25 % suitable is under the 30 % that earns nothing.
    assert result.ratio == 0.0
    assert "ölçülemedi" not in result.explanation
    assert "en çok 2 katı" in result.explanation


async def test_a_page_whose_img_elements_show_nothing_scores_full() -> None:
    background = resource("background.jpg", "image", content_type="image/jpeg")

    result = await evaluate_perf(C4(), resources=[background], images=[])

    assert result.ratio == 1.0
    assert result.measured["total"] == 0
