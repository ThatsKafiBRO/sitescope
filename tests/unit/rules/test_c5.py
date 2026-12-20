"""C5: share of static files that are cacheable and, when text, compressed."""

import pytest
from perf_pages import evaluate_perf, resource
from rule_pages import URL

from sitescope.core.models import Resource
from sitescope.core.rules import registry
from sitescope.core.rules.base import Need
from sitescope.core.rules.c5 import C5

CACHED = "public, max-age=3600"


def _scripts(good: int, bad: int) -> list[Resource]:
    return [
        *(
            resource(f"g{n}.js", "script", cache_control=CACHED, content_encoding="br")
            for n in range(good)
        ),
        *(resource(f"b{n}.js", "script") for n in range(bad)),
    ]


def test_c5_registers_as_a_page_rule_of_the_performance_category() -> None:
    registry.load_rules()

    assert "C5" in [rule.id for rule in registry.select(["C"], "page")]
    assert C5().needs == frozenset({Need.RESOURCES})


@pytest.mark.parametrize(
    ("good", "bad", "ratio"),
    [
        (4, 0, 1.0),  # 100 %: the full threshold
        (3, 1, 0.5),  # 75 %: halfway between 50 % and 100 %
        (2, 2, 0.0),  # 50 %: the zero threshold
        (0, 4, 0.0),
    ],
)
async def test_ratio_scales_between_the_profile_thresholds(
    good: int, bad: int, ratio: float
) -> None:
    result = await evaluate_perf(C5(), resources=_scripts(good, bad))

    assert result.rule_id == "C5"
    assert result.status == "scored"
    assert result.ratio == pytest.approx(ratio)
    assert result.measured["total"] == 4
    assert result.measured["failed"] == bad
    assert len(result.findings) == bad


@pytest.mark.parametrize(
    ("headers", "cacheable"),
    [
        ({"cache_control": "max-age=3600"}, True),
        ({"cache_control": "public, MAX-AGE=31536000, immutable"}, True),
        ({"expires": "Thu, 31 Dec 2026 23:59:59 GMT"}, True),
        ({}, False),
        ({"expires": "0"}, False),  # the usual way to say "already stale"
        ({"etag": '"abc"'}, False),  # revalidation still costs a request
        ({"cache_control": "max-age=0"}, False),
        ({"cache_control": "no-store"}, False),
        ({"cache_control": "no-cache, max-age=3600"}, False),
        # Cache-Control wins over Expires when both are sent.
        (
            {"cache_control": "no-store", "expires": "Thu, 31 Dec 2026 23:59:59 GMT"},
            False,
        ),
    ],
)
async def test_cache_headers_must_allow_reuse(
    headers: dict[str, str], cacheable: bool
) -> None:
    # A raster image needs no compression, so only caching decides.
    image = resource("photo.webp", "image", content_type="image/webp", **headers)

    result = await evaluate_perf(C5(), resources=[image])

    assert result.ratio == (1.0 if cacheable else 0.0)
    assert [(f.resource_url, f.header) for f in result.findings] == (
        [] if cacheable else [(URL + "photo.webp", "cache-control")]
    )


@pytest.mark.parametrize(
    ("kind", "content_type", "encoding", "ok"),
    [
        ("script", "text/javascript", "gzip", True),
        ("script", "text/javascript", "br", True),
        ("script", "text/javascript", "zstd", True),
        ("script", "text/javascript", None, False),
        ("script", "text/javascript", "identity", False),
        ("stylesheet", "text/css", None, False),
        ("image", "image/svg+xml", None, False),  # SVG is text
        ("image", "image/png", None, True),  # already compressed formats
        ("font", "font/woff2", None, True),
    ],
)
async def test_text_files_must_be_compressed(
    kind: str, content_type: str, encoding: str | None, ok: bool
) -> None:
    headers = {"cache_control": CACHED, "content_type": content_type}
    if encoding:
        headers["content_encoding"] = encoding

    result = await evaluate_perf(C5(), resources=[resource("file", kind, **headers)])

    assert result.ratio == (1.0 if ok else 0.0)
    assert [(f.resource_url, f.header) for f in result.findings] == (
        [] if ok else [(URL + "file", "content-encoding")]
    )


async def test_file_missing_both_is_one_finding_naming_both() -> None:
    result = await evaluate_perf(C5(), resources=[resource("app.js", "script")])

    assert result.measured["failed"] == 1
    assert len(result.findings) == 1
    assert "önbellek" in result.findings[0].message
    assert "sıkıştır" in result.findings[0].message


async def test_only_static_files_are_counted() -> None:
    resources = [
        resource("", "document"),
        resource("api/data", "fetch"),
        resource("api/old", "xhr"),
        resource("app.js", "script", cache_control=CACHED, content_encoding="gzip"),
    ]

    result = await evaluate_perf(C5(), resources=resources)

    assert result.measured["total"] == 1
    assert result.ratio == 1.0


async def test_explanation_shows_the_share_the_thresholds_and_the_ratio() -> None:
    result = await evaluate_perf(C5(), resources=_scripts(3, 1))

    assert "4 statik dosyadan 1 tanesinde" in result.explanation
    assert "%75" in result.explanation
    assert "%50" in result.explanation
    assert "0.50" in result.explanation


async def test_page_without_static_files_scores_full() -> None:
    result = await evaluate_perf(C5(), resources=[resource("", "document")])

    assert result.status == "scored"
    assert result.ratio == 1.0


async def test_page_without_a_resource_list_is_not_applicable() -> None:
    result = await evaluate_perf(C5(), resources=None)

    assert result.status == "not_applicable"
    assert result.ratio is None
