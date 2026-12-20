import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from sitescope.core.models import AuditResult, Finding, PageSnapshot, RuleResult

SAMPLE = Path(__file__).parents[2] / "fixtures" / "sample_audit_result.json"


def _finding(**evidence: str) -> Finding:
    return Finding(
        rule_id="A1",
        severity="serious",
        page_url="https://example.com/",
        message="Image has no text alternative.",
        **evidence,
    )


def test_finding_without_evidence_is_rejected() -> None:
    with pytest.raises(ValueError, match="evidence"):
        _finding()


def test_finding_with_only_a_snippet_is_rejected() -> None:
    with pytest.raises(ValueError, match="evidence"):
        _finding(snippet="<img src='a.png'>")


def test_finding_with_blank_evidence_is_rejected() -> None:
    with pytest.raises(ValueError, match="evidence"):
        _finding(selector="  ")


@pytest.mark.parametrize("field", ["selector", "header", "resource_url"])
def test_finding_accepts_any_single_kind_of_evidence(field: str) -> None:
    assert getattr(_finding(**{field: "x"}), field) == "x"


def test_finding_needs_a_page_url() -> None:
    with pytest.raises(ValidationError):
        Finding(rule_id="A1", severity="minor", message="m", selector="img")  # type: ignore[call-arg]


def _result(status: str, ratio: float | None) -> RuleResult:
    return RuleResult(
        rule_id="A1",
        page_url=None,
        status=status,  # type: ignore[arg-type]
        ratio=ratio,
        measured={},
        explanation="",
        findings=[],
    )


@pytest.mark.parametrize("ratio", [0.0, 0.58, 1.0])
def test_scored_result_accepts_ratio_between_zero_and_one(ratio: float) -> None:
    assert _result("scored", ratio).ratio == ratio


@pytest.mark.parametrize("ratio", [-0.01, 1.01, None])
def test_scored_result_rejects_missing_or_out_of_range_ratio(
    ratio: float | None,
) -> None:
    with pytest.raises(ValidationError):
        _result("scored", ratio)


@pytest.mark.parametrize("status", ["not_applicable", "error"])
def test_unscored_result_must_not_carry_a_ratio(status: str) -> None:
    assert _result(status, None).ratio is None
    with pytest.raises(ValidationError):
        _result(status, 0.5)


def test_page_snapshot_needs_only_plain_http_fields() -> None:
    page = PageSnapshot(
        url="http://example.com/",
        final_url="https://example.com/",
        status=200,
        redirect_chain=["http://example.com/"],
        headers={"content-type": "text/html"},
        html="<html></html>",
    )

    assert page.axe_violations is None
    assert page.perf is None
    assert page.resources is None
    assert page.cookies is None
    assert page.console_errors is None
    assert page.notes == []


def test_page_snapshot_rejects_missing_html() -> None:
    with pytest.raises(ValidationError):
        PageSnapshot(  # type: ignore[call-arg]
            url="https://example.com/",
            final_url="https://example.com/",
            status=200,
            redirect_chain=[],
            headers={},
        )


def test_sample_audit_result_loads_and_round_trips() -> None:
    raw = SAMPLE.read_text(encoding="utf-8")

    result = AuditResult.model_validate_json(raw)

    assert len(result.plan.pages) == 2
    assert len(result.scorecard.pages) == 2
    assert len(result.findings) >= 3
    assert AuditResult.model_validate_json(result.model_dump_json()) == result


def test_sample_audit_result_explains_its_rule_results() -> None:
    result = AuditResult.model_validate_json(SAMPLE.read_text(encoding="utf-8"))

    explained = {(e.rule_id, e.page_url) for e in result.explanations}
    # Page rules are explained once for each audited page, site rules once.
    assert ("A1", "https://www.example.com/iletisim") in explained
    assert ("B1", None) in explained
    assert {rule for rule, _ in explained} == {
        r.rule_id for r in result.scorecard.rules
    }
    assert {page for _, page in explained} <= {None, *result.plan.pages}
    assert all(e.explanation.strip() for e in result.explanations)


def test_a_result_stored_without_explanations_still_loads() -> None:
    stored = json.loads(SAMPLE.read_text(encoding="utf-8"))
    del stored["explanations"]

    assert AuditResult.model_validate(stored).explanations == []


def test_a_result_stored_without_page_notes_still_loads() -> None:
    stored = json.loads(SAMPLE.read_text(encoding="utf-8"))
    assert set(stored.pop("page_notes")) <= set(stored["plan"]["pages"])

    assert AuditResult.model_validate(stored).page_notes == {}
