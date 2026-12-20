import json
from datetime import date
from pathlib import Path

import pytest
import run as eval_run
from collect import AltTextRecord, ParagraphRecord
from pydantic import BaseModel
from run import read_reference, run, score, summarize

from sitescope.app.tasks.alt_review import AltReviewOutput, AltVerdict
from sitescope.app.tasks.content_review import (
    ContentReviewGroupOutput,
    ContentReviewOutput,
)
from sitescope.ports.llm import LLMTask, LLMUnavailable

FIXTURES = Path(__file__).parents[2] / "fixtures" / "eval"
SYNTHETIC = "synthetic: written for tests, not reference data"
TODAY = date(2000, 1, 2)


def _paragraph(number: int, agreed: int) -> ParagraphRecord:
    # The text carries the score the fake model gives, so answers follow the input.
    return ParagraphRecord(
        id=f"p{number:02}",
        source_url=f"https://example.invalid/synthetic/{number}",
        license=SYNTHETIC,
        text=f"model says {number % 4}",
        score_agreed=agreed,  # type: ignore[arg-type]
    )


def _alt(number: int, agreed: bool) -> AltTextRecord:
    return AltTextRecord(
        id=f"a{number:02}",
        source_url=f"https://example.invalid/synthetic/{number}",
        license=SYNTHETIC,
        alt="adequate" if number % 2 else "image",
        context="",
        file_name=f"synthetic-{number}.png",
        score_agreed=agreed,
    )


class FakeLLM:
    """Scores from the input itself; fails the calls whose number is in `failing`."""

    def __init__(self, failing: frozenset[int] = frozenset()) -> None:
        self.calls: list[str] = []
        self._failing = failing

    async def run[T: BaseModel](self, task: LLMTask[T]) -> T:
        self.calls.append(task.name)
        if len(self.calls) in self._failing:
            raise LLMUnavailable("no answer")
        sent = json.loads(task.content)
        answer: BaseModel
        if task.name == "content_review":
            answer = ContentReviewGroupOutput(
                reviews=[
                    ContentReviewOutput(
                        readability_score=int(page["text"][-1]),
                        problem_sentences=[],
                        language_issues=[],
                    )
                    for page in sent["pages"]
                ]
            )
        else:
            answer = AltReviewOutput(
                reviews=[
                    AltVerdict(index=index, adequate=image["alt"] == "adequate")
                    for index, image in enumerate(sent["images"])
                ]
            )
        assert isinstance(answer, task.output_model)
        return answer


async def test_paragraphs_are_scored_in_groups_next_to_the_human_score() -> None:
    llm = FakeLLM()
    records = [_paragraph(n, agreed=1) for n in range(1, 8)]
    rows = await score(llm, "paragraph", records, "model-x", pause=0)
    assert llm.calls == ["content_review"] * 2  # 7 records, 5 a call
    assert [row["model_score"] for row in rows] == [1, 2, 3, 0, 1, 2, 3]
    assert rows[0] == {
        "id": "p01",
        "kind": "paragraph",
        "model": "model-x",
        "prompt_version": "v1",
        "human": 1,
        "model_score": 1,
    }


async def test_alt_texts_are_scored_by_their_index() -> None:
    rows = await score(
        FakeLLM(), "alt_text", [_alt(1, True), _alt(2, True)], "model-x", pause=0
    )
    assert [(row["human"], row["model_score"]) for row in rows] == [
        (True, True),
        (True, False),
    ]


async def test_an_unanswered_group_stays_empty_and_the_rest_goes_on() -> None:
    llm = FakeLLM(failing=frozenset({1}))
    records = [_paragraph(n, agreed=1) for n in range(1, 8)]
    rows = await score(llm, "paragraph", records, "model-x", pause=0)
    assert [row["model_score"] for row in rows] == [None] * 5 + [2, 3]


async def test_an_answer_with_the_wrong_number_of_reviews_is_no_answer() -> None:
    class OneReview(FakeLLM):
        async def run[T: BaseModel](self, task: LLMTask[T]) -> T:
            answer = await super().run(task)
            answer.reviews.pop()  # type: ignore[attr-defined]
            return answer

    rows = await score(
        OneReview(), "alt_text", [_alt(1, True), _alt(2, True)], "model-x", pause=0
    )
    assert [row["model_score"] for row in rows] == [None, None]


def test_summary_counts_agreement_over_the_answered_records() -> None:
    rows = [
        {"kind": "paragraph", "human": 0, "model_score": 0},
        {"kind": "paragraph", "human": 0, "model_score": 1},
        {"kind": "paragraph", "human": 1, "model_score": 1},
        {"kind": "paragraph", "human": 1, "model_score": 1},
        {"kind": "paragraph", "human": 3, "model_score": None},
        {"kind": "alt_text", "human": True, "model_score": None},
    ]
    lines = summarize(rows)
    # Same numbers as the agreement test: observed 3/4, kappa 0.5.
    assert lines == [
        (
            "paragraph: records 5, answered 4, exact_agreement 0.750, "
            "cohen_kappa 0.500, target 0.70 met"
        ),
        "alt_text: records 1, answered 0, not measured",
    ]


def test_summary_says_when_the_target_is_missed() -> None:
    rows = [
        {"kind": "alt_text", "human": True, "model_score": False},
        {"kind": "alt_text", "human": False, "model_score": False},
    ]
    assert summarize(rows) == [
        (
            "alt_text: records 2, answered 2, exact_agreement 0.500, "
            "cohen_kappa 0.000, target 0.70 missed"
        )
    ]


def test_records_without_an_agreed_score_are_refused_by_id() -> None:
    with pytest.raises(ValueError, match="p01, p02, p03"):
        read_reference(FIXTURES / "synthetic_paragraphs.jsonl", ParagraphRecord)


def test_agreed_records_are_read(tmp_path: Path) -> None:
    path = tmp_path / "alt_texts.jsonl"
    path.write_text(_alt(1, False).model_dump_json() + "\n", encoding="utf-8")
    assert read_reference(path, AltTextRecord) == [_alt(1, False)]


async def test_run_writes_one_result_file_for_the_model_and_day(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    await run(
        FakeLLM(), "model-x", [_paragraph(1, 1)], [_alt(1, True)], tmp_path, TODAY, 0
    )
    lines = (tmp_path / "model-x-2000-01-02.jsonl").read_text("utf-8").splitlines()
    assert [json.loads(line)["id"] for line in lines] == ["p01", "a01"]
    out = capsys.readouterr().out
    assert "paragraph: records 1, answered 1, exact_agreement 1.000" in out


async def test_run_never_replaces_a_result_file_and_asks_nothing(
    tmp_path: Path,
) -> None:
    (tmp_path / "model-x-2000-01-02.jsonl").write_text("kept", encoding="utf-8")
    llm = FakeLLM()
    await run(llm, "model-x", [_paragraph(1, 1)], [_alt(1, True)], tmp_path, TODAY, 0)
    assert llm.calls == []
    assert (tmp_path / "model-x-2000-01-02.jsonl").read_text("utf-8") == "kept"


async def test_run_writes_nothing_when_no_record_was_answered(tmp_path: Path) -> None:
    llm = FakeLLM(failing=frozenset({1, 2}))
    await run(llm, "model-x", [_paragraph(1, 1)], [_alt(1, True)], tmp_path, TODAY, 0)
    assert list(tmp_path.iterdir()) == []


def test_main_without_keys_calls_no_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "paragraphs.jsonl").write_text(
        _paragraph(1, 1).model_dump_json() + "\n", encoding="utf-8"
    )
    (tmp_path / "alt_texts.jsonl").write_text(
        _alt(1, True).model_dump_json() + "\n", encoding="utf-8"
    )
    monkeypatch.setattr(eval_run, "REFERENCE_DIR", tmp_path)
    monkeypatch.setattr(eval_run, "RESULTS_DIR", tmp_path / "results")
    monkeypatch.setenv("SITESCOPE_GEMINI_API_KEY", "")
    monkeypatch.setenv("SITESCOPE_ANTHROPIC_API_KEY", "")
    eval_run.main([])
    out = capsys.readouterr().out
    assert "skipped gemini: no key" in out
    assert "skipped claude: no key" in out
    assert not (tmp_path / "results").exists()


def test_main_refuses_a_reference_set_that_is_not_there(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(eval_run, "REFERENCE_DIR", tmp_path)
    with pytest.raises(SystemExit, match="paragraphs.jsonl"):
        eval_run.main([])
