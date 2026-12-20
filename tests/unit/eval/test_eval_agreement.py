import json
from pathlib import Path

import pytest
from agreement import agreement, main, read_scores

FIXTURES = Path(__file__).parents[2] / "fixtures" / "eval"


def test_exact_agreement_and_kappa() -> None:
    # Observed 3/4; by chance 0.5*0.25 + 0.5*0.75 = 0.5; kappa = (0.75 - 0.5) / (1 - 0.5).
    exact, kappa = agreement([0, 0, 1, 1], [0, 1, 1, 1])
    assert exact == pytest.approx(0.75)
    assert kappa == pytest.approx(0.5)


def test_full_agreement_gives_kappa_one() -> None:
    assert agreement([0, 3, 2], [0, 3, 2]) == (1.0, pytest.approx(1.0))


def test_chance_level_agreement_gives_kappa_zero() -> None:
    exact, kappa = agreement([True, True, False, False], [True, False, True, False])
    assert exact == pytest.approx(0.5)
    assert kappa == pytest.approx(0.0)


def test_kappa_is_undefined_when_both_raters_used_one_label() -> None:
    assert agreement([2, 2], [2, 2]) == (1.0, None)


def test_unequal_or_empty_lists_are_refused() -> None:
    with pytest.raises(ValueError):
        agreement([1, 2], [1])
    with pytest.raises(ValueError):
        agreement([], [])


def test_unrated_records_are_refused_by_id() -> None:
    with pytest.raises(ValueError, match="p01"):
        read_scores(
            FIXTURES / "synthetic_paragraphs.jsonl", "score_melih", "score_yilmaz"
        )


def test_main_prints_both_measures(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rows = [(0, 0), (0, 1), (1, 1), (1, 1)]
    path = tmp_path / "rated.jsonl"
    path.write_text(
        "".join(
            json.dumps({"id": f"p{i}", "score_melih": a, "score_yilmaz": b}) + "\n"
            for i, (a, b) in enumerate(rows)
        ),
        encoding="utf-8",
    )
    main([str(path)])
    out = capsys.readouterr().out
    assert "records: 4" in out
    assert "exact_agreement: 0.750" in out
    assert "cohen_kappa: 0.500" in out
