"""End to end: `sitescope audit` against the local sample sites, in a real browser."""

import pytest
from typer.testing import CliRunner

from sitescope.cli import app
from sitescope.core.models import AuditResult

# The sample sites live on 127.0.0.1, which the address guard refuses by default.
# No timing service either: a key in the developer's .env would send it real calls.
LOCAL = {"SITESCOPE_ALLOW_PRIVATE_HOSTS": "true", "SITESCOPE_PAGESPEED_API_KEY": ""}
runner = CliRunner()


def audit_json(url: str) -> AuditResult:
    result = runner.invoke(app, ["audit", url, "--json"], env=LOCAL)
    assert result.exit_code == 0, result.output
    return AuditResult.model_validate_json(result.stdout)


@pytest.mark.browser
def test_flawed_site_scorecard(fixture_sites: dict[str, str]) -> None:
    audit = audit_json(fixture_sites["flawed"])

    card = audit.scorecard
    # The sample page has no form (A3) and sets no cookie (D3); no PageSpeed reading
    # is taken here (C1, C2), and mixed content (D4) is measured on HTTPS pages only.
    # The AI is off unless the settings turn it on (E1, E2, E4).
    assert {r.rule_id for r in card.rules if r.status == "not_applicable"} == {
        "A3",
        "C1",
        "C2",
        "D3",
        "D4",
        "E1",
        "E2",
        "E4",
    }
    scores = {r.rule_id: r.score for r in card.rules if r.status == "scored"}
    # A1: an image without a text alternative. A2: low contrast text.
    # B1: long title, no description. B3: no share description.
    # C5: the local server compresses nothing. D1: no redirect, no HSTS, no HTTPS.
    assert scores == {
        "A1": 0.0,
        "A2": pytest.approx(4 * 17 / 27),
        "A4": 4.0,
        "A5": 3.0,
        "B1": 0.0,
        "B2": 6.0,
        "B3": 3.0,
        "B4": 5.0,
        "C3": 4.0,
        "C4": 3.0,
        "C5": 0.0,
        "D1": 0.0,
        "D2": 6.0,
        "D5": 2.0,
        "E3": 3.0,
        "E5": 2.0,  # the 404 page is probed on this path
    }
    assert (card.score, card.max_score) == (pytest.approx(41 + 4 * 17 / 27), 64.0)
    # The mobile rule read the overflow and the tap targets the browser measured.
    [mobile] = [e for e in audit.explanations if e.rule_id == "B4"]
    assert "3 maddeden 3 tanesi ölçüldü" in mobile.explanation
    # The image rule judged the img elements as shown, not only the files' format.
    [images] = [e for e in audit.explanations if e.rule_id == "C4"]
    assert "en çok 2 katı" in images.explanation
    # The keyboard rule read the focus walk the browser made as its last step.
    [keyboard] = [e for e in audit.explanations if e.rule_id == "A5"]
    assert "Odak göstergesi: Tab ile gezilen" in keyboard.explanation
    assert audit.plan.pages == [fixture_sites["flawed"] + "/"]
    assert {finding.rule_id for finding in audit.findings} == {
        "A1",
        "A2",
        "B1",
        "B3",
        "C5",
        "D1",
    }


@pytest.mark.browser
def test_good_site_loses_points_only_to_the_local_server(
    fixture_sites: dict[str, str],
) -> None:
    audit = audit_json(fixture_sites["good"])

    lost = {
        r.rule_id: r.score
        for r in audit.scorecard.rules
        if r.status == "scored" and r.score < r.weight
    }
    # The local server speaks plain http only, so D1 keeps one item of three, and
    # it compresses nothing (C5).
    assert lost == {"C5": 0.0, "D1": pytest.approx(2.0)}
    assert (audit.scorecard.score, audit.scorecard.max_score) == (58.0, 64.0)


@pytest.mark.browser
def test_scorecard_table_lists_the_rules_and_the_total(
    fixture_sites: dict[str, str],
) -> None:
    result = runner.invoke(app, ["audit", fixture_sites["flawed"]], env=LOCAL)

    assert result.exit_code == 0, result.output
    assert "43.5 / 64.0" in result.stdout
    assert all(rule in result.stdout for rule in ("A1", "B1", "D1"))
    assert "Strict-Transport-Security" in result.stdout  # findings carry evidence


def test_address_that_is_not_http_is_rejected_before_any_request() -> None:
    result = runner.invoke(app, ["audit", "ftp://example.com/"])

    assert result.exit_code == 2
    assert "Geçersiz adres" in result.stderr


@pytest.mark.browser
def test_refused_start_page_fails_the_audit(fixture_sites: dict[str, str]) -> None:
    # Without the test setting the guard refuses the local address.
    result = runner.invoke(
        app,
        ["audit", fixture_sites["good"]],
        env={"SITESCOPE_ALLOW_PRIVATE_HOSTS": "false"},
    )

    assert result.exit_code == 1
    assert "Başlangıç sayfası açılamadı" in result.stderr


@pytest.mark.browser
def test_pages_option_audits_the_planned_pages_in_the_browser(
    fixture_sites: dict[str, str],
) -> None:
    site = fixture_sites["multipage"]
    result = runner.invoke(app, ["audit", site, "--pages", "3", "--json"], env=LOCAL)
    assert result.exit_code == 0, result.output
    audit = AuditResult.model_validate_json(result.stdout)

    assert len(audit.plan.pages) == 3 and audit.plan.pages[0] == site + "/"
    accessibility = {
        r.rule_id: r.score for r in audit.scorecard.rules if r.status == "scored"
    }
    # The pages have no form, so A3 is the one accessibility rule left unscored.
    assert {k: v for k, v in accessibility.items() if k.startswith("A")} == {
        "A1": 5.0,
        "A2": 4.0,
        "A4": 4.0,
        "A5": 3.0,
    }
