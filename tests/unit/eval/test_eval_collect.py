import json
from pathlib import Path

import pytest
from collect import (
    AltTextRecord,
    ParagraphRecord,
    Source,
    collect,
    extract_images,
    extract_paragraphs,
    read_sources,
    write_jsonl,
)

from sitescope.adapters.http.fake import FakeHttp
from sitescope.ports.http import HttpText

FIXTURES = Path(__file__).parents[2] / "fixtures" / "eval"
LONG = "A sentence that is long enough to count as a paragraph of running text."
PAGE = f"""<html><body>
<nav><p>Home</p></nav>
<p>{LONG} <a href="/x">With   a link</a>.</p>
<p>{LONG}</p>
<p>{LONG}</p>
<figure><img src="/media/cat%20photo.jpg?w=200" alt=" A cat on a sofa ">
<figcaption>Our cat, last winter.</figcaption></figure>
<p>Before <img src="logo.svg" alt=""> after</p>
<img src="no-alt.png">
</body></html>"""


def _text(url: str, text: str, status: int = 200) -> HttpText:
    return HttpText(
        final_url=url, status=status, redirect_chain=[], headers={}, text=text
    )


def test_sources_are_address_then_licence_note() -> None:
    text = "# comment\n\nhttps://a.example/page  CC BY-SA 4.0, Example Wiki\n"
    assert read_sources(text) == [
        Source(url="https://a.example/page", license="CC BY-SA 4.0, Example Wiki")
    ]


def test_source_without_licence_note_is_refused() -> None:
    with pytest.raises(ValueError, match="line 1"):
        read_sources("https://a.example/page\n")


def test_paragraphs_are_whitespace_normalised_deduplicated_and_short_ones_dropped() -> (
    None
):
    assert extract_paragraphs(PAGE, min_chars=40) == [f"{LONG} With a link.", LONG]


def test_images_with_an_alt_text_come_with_file_name_and_context() -> None:
    assert extract_images(PAGE) == [
        ("A cat on a sofa", "Our cat, last winter.", "cat photo.jpg")
    ]


async def test_collect_fills_records_and_leaves_scores_empty() -> None:
    url = "https://a.example/page"
    http = FakeHttp({url: _text(url, PAGE)})
    paragraphs, alt_texts, skipped = await collect(
        http, [Source(url=url, license="CC0")], limit=50, min_chars=40
    )
    assert skipped == []
    assert paragraphs == [
        ParagraphRecord(
            id="p01", source_url=url, license="CC0", text=f"{LONG} With a link."
        ),
        ParagraphRecord(id="p02", source_url=url, license="CC0", text=LONG),
    ]
    assert alt_texts == [
        AltTextRecord(
            id="a01",
            source_url=url,
            license="CC0",
            alt="A cat on a sofa",
            context="Our cat, last winter.",
            file_name="cat photo.jpg",
        )
    ]
    assert paragraphs[0].score_melih is None
    assert paragraphs[0].score_yilmaz is None
    assert paragraphs[0].score_agreed is None


async def test_collect_obeys_robots_and_reports_what_it_skipped() -> None:
    blocked, missing = "https://a.example/private/page", "https://b.example/gone"
    http = FakeHttp(
        {
            "https://a.example/robots.txt": _text(
                "https://a.example/robots.txt", "User-agent: *\nDisallow: /private/\n"
            ),
            blocked: _text(blocked, PAGE),
            missing: _text(missing, PAGE, status=404),
        }
    )
    sources = [Source(url=u, license="CC0") for u in (blocked, missing)]
    paragraphs, alt_texts, skipped = await collect(http, sources, 50, 40)
    assert (paragraphs, alt_texts) == ([], [])
    assert [u for u, _ in skipped] == [blocked, missing]
    assert "robots" in skipped[0][1]


async def test_collect_skips_a_page_that_redirects_to_another_host() -> None:
    url = "https://a.example/page"
    moved = _text("https://other.example/page", PAGE)
    _, _, skipped = await collect(
        FakeHttp({url: moved}), [Source(url=url, license="CC0")], 50, 40
    )
    assert [u for u, _ in skipped] == [url]


async def test_limit_is_filled_in_turns_across_sources() -> None:
    def page(name: str) -> str:
        return "".join(f"<p>{name} paragraph number {i}.</p>" for i in range(3))

    a, b = "https://a.example/", "https://b.example/"
    http = FakeHttp({a: _text(a, page("A")), b: _text(b, page("B"))})
    sources = [Source(url=u, license="CC0") for u in (a, b)]
    paragraphs, _, _ = await collect(http, sources, limit=3, min_chars=1)
    assert [(p.id, p.text[0]) for p in paragraphs] == [
        ("p01", "A"),
        ("p02", "B"),
        ("p03", "A"),
    ]


def test_write_jsonl_never_overwrites_a_file_that_may_hold_scores(
    tmp_path: Path,
) -> None:
    path = tmp_path / "paragraphs.jsonl"
    record = ParagraphRecord(
        id="p01", source_url="https://a.example/", license="CC0", text="Ünlü"
    )
    write_jsonl(path, [record])
    line = path.read_text(encoding="utf-8")
    assert "Ünlü" in line
    assert json.loads(line)["score_agreed"] is None
    with pytest.raises(FileExistsError):
        write_jsonl(path, [record])


def test_synthetic_fixture_matches_the_record_schema() -> None:
    for name, model in (
        ("synthetic_paragraphs.jsonl", ParagraphRecord),
        ("synthetic_alt_texts.jsonl", AltTextRecord),
    ):
        lines = (FIXTURES / name).read_text(encoding="utf-8").splitlines()
        records = [model.model_validate_json(line) for line in lines]
        assert len(records) == 3
        assert all(r.license.startswith("synthetic") for r in records)


def test_scores_outside_the_scale_are_refused() -> None:
    with pytest.raises(ValueError):
        ParagraphRecord(
            id="p01",
            source_url="https://a.example/",
            license="CC0",
            text="x",
            score_melih=4,
        )
