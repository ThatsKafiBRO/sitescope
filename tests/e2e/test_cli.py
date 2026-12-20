"""End to end: `sitescope audit` against the local sample sites, over real HTTP."""

import pytest
from typer.testing import CliRunner

from sitescope.cli import app
from sitescope.core.models import AuditResult

# The sample sites live on 127.0.0.1, which the address guard refuses by default.
LOCAL = {"SITESCOPE_ALLOW_PRIVATE_HOSTS": "true"}
runner = CliRunner()


def audit_json(url: str) -> AuditResult:
    result = runner.invoke(app, ["audit", url, "--json"], env=LOCAL)
    assert result.exit_code == 0, result.output
    return AuditResult.model_validate_json(result.stdout)


def test_flawed_site_scorecard_over_plain_http(
    fixture_sites: dict[str, str],
) -> None:
    audit = audit_json(fixture_sites["flawed"])

    card = audit.scorecard
    # A plain HTTP audit has no axe result for the accessibility rules, and neither
    # a PageSpeed reading nor a resource list for the performance rules. It reads
    # no cookies (D3), and mixed content (D4) is measured on HTTPS pages only.
    assert {r.rule_id for r in card.rules if r.status == "not_applicable"} == {
        "A1",
        "A2",
        "A3",
        "A4",
        "A5",
        "C1",
        "C2",
        "C3",
        "C4",
        "C5",
        "D3",
        "D4",
    }
    scores = {
        rule.rule_id: (rule.status, rule.score)
        for rule in card.rules
        if rule.status != "not_applicable"
    }
    # B1: long title, no description. D1: no redirect, no HSTS, no HTTPS to check.
    # B3: no share description. B2 and B4 find nothing wrong in what was collected.
    # D2 and D5: the sample site sends the four headers and discloses no version.
    # E3: every link text is descriptive. E5: contact and privacy link are there;
    # the 404 page is not probed on this path, so it stays unmeasured.
    assert scores == {
        "B1": ("scored", 0.0),
        "B2": ("scored", 6.0),
        "B3": ("scored", 3.0),
        "B4": ("scored", 5.0),
        "D1": ("scored", 0.0),
        "D2": ("scored", 6.0),
        "D5": ("scored", 2.0),
        "E3": ("scored", 3.0),
        "E5": ("scored", pytest.approx(4 / 3)),
    }
    assert (card.score, card.max_score) == (pytest.approx(22 + 3 + 4 / 3), 39.0)
    assert audit.plan.pages == [fixture_sites["flawed"] + "/"]
    assert {finding.rule_id for finding in audit.findings} == {"B1", "B3", "D1"}


def test_good_site_earns_b1_in_full_and_the_hsts_item_of_d1(
    fixture_sites: dict[str, str],
) -> None:
    card = audit_json(fixture_sites["good"]).scorecard

    scores = {r.rule_id: r.score for r in card.rules if r.status == "scored"}
    # The local server speaks plain http only, so D1 keeps one item of three.
    assert scores == {
        "B1": 5.0,
        "B2": 6.0,
        "B3": 4.0,
        "B4": 5.0,
        "D1": pytest.approx(2.0),
        "D2": 6.0,
        "D5": 2.0,
        "E3": 3.0,
        "E5": pytest.approx(4 / 3),  # the 404 page is not probed on this path
    }
    assert card.max_score == 39.0


def test_scorecard_table_lists_both_rules_and_the_total(
    fixture_sites: dict[str, str],
) -> None:
    result = runner.invoke(app, ["audit", fixture_sites["flawed"]], env=LOCAL)

    assert result.exit_code == 0, result.output
    assert "26.3 / 39.0" in result.stdout
    assert "B1" in result.stdout and "D1" in result.stdout
    assert "Strict-Transport-Security" in result.stdout  # findings carry evidence


def test_address_that_is_not_http_is_rejected_before_any_request() -> None:
    result = runner.invoke(app, ["audit", "ftp://example.com/"])

    assert result.exit_code == 2
    assert "Geçersiz adres" in result.stderr


def test_refused_start_page_fails_the_audit(fixture_sites: dict[str, str]) -> None:
    # Without the test setting the guard refuses the local address.
    result = runner.invoke(
        app,
        ["audit", fixture_sites["good"]],
        env={"SITESCOPE_ALLOW_PRIVATE_HOSTS": "false"},
    )

    assert result.exit_code == 1
    assert "Başlangıç sayfası açılamadı" in result.stderr
