"""What the two review tasks send for a page, and what comes back for the rules."""

import logging
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import BaseModel
from rule_pages import (
    EXTRACT,
    FLAWED_ALT_HTML,
    RECORDINGS,
    URL,
    page_snapshot,
    recorded_page,
)

from sitescope.adapters.llm.mock import MissingRecording, MockClient
from sitescope.adapters.llm.off import OffClient
from sitescope.app.tasks import alt_review, content_review
from sitescope.app.tasks.alt_review import ImageAlt
from sitescope.app.tasks.page_review import review_page
from sitescope.ports.llm import LLMTask


class Counting(MockClient):
    def __init__(self, recordings_dir: Path) -> None:
        super().__init__(recordings_dir)
        self.tasks: list[str] = []

    async def run[T: BaseModel](self, task: LLMTask[T]) -> T:
        self.tasks.append(task.name)
        return await super().run(task)


def test_content_review_input_is_the_extracted_text_of_the_page() -> None:
    review_input = content_review.page_input(URL, "Bir iki.")

    assert review_input is not None
    assert (review_input.url, review_input.text) == (URL, "Bir iki.")
    assert content_review.page_input(URL, "") is None


def test_alt_review_input_lists_each_alternative_with_its_surroundings() -> None:
    review_input = alt_review.page_input(EXTRACT(FLAWED_ALT_HTML).images)

    assert review_input.images == [
        ImageAlt(
            file_name="logo.svg",
            alt="Örnek Atölye logosu",
            context="Örnek Atölye",
        ),
        ImageAlt(
            file_name="IMG_0042.jpg",
            alt="resim",
            context="Atölyemizde el yapımı ahşap masalar üretiyoruz.",
        ),
    ]


async def test_a_page_is_reviewed_with_one_call_for_each_task() -> None:
    client = Counting(RECORDINGS)

    answers = await review_page(client, EXTRACT, recorded_page("good/index"))

    assert client.tasks == ["content_review", "alt_review"]
    assert set(answers) == {"content_review", "alt_review"}
    assert answers["alt_review"] == {
        "reviews": [{"index": 0, "adequate": True, "suggestion": None}]
    }


async def test_a_page_without_text_alternatives_costs_no_alt_review_call() -> None:
    client = Counting(RECORDINGS)

    answers = await review_page(client, EXTRACT, recorded_page("good/gizlilik"))

    assert client.tasks == ["content_review"]
    assert answers["alt_review"] == {"reviews": []}


async def test_with_the_ai_off_there_is_no_answer_for_the_rules() -> None:
    assert await review_page(OffClient(), EXTRACT, recorded_page("good/index")) == {}


async def test_a_page_without_a_recording_is_an_error_not_a_model_call() -> None:
    with pytest.raises(MissingRecording):
        await review_page(
            MockClient(RECORDINGS),
            EXTRACT,
            page_snapshot(URL, "<p>Kaydı olmayan metin.</p>"),
        )


async def test_a_page_cut_at_the_text_limit_is_logged_without_its_text(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def cut(html: str) -> SimpleNamespace:
        return SimpleNamespace(text="Gizli sayfa metni.", truncated=True, images=())

    with caplog.at_level(logging.WARNING):
        await review_page(OffClient(), cut, page_snapshot(URL, "<p>x</p>"))

    assert URL in caplog.text
    assert "Gizli" not in caplog.text
