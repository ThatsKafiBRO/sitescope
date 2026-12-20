"""End to end without a browser: `sitescope audit` over the recorded sample sites.

The real command line and audit line run; only the two adapters that would leave
the machine are replaced by their fakes.
"""

from pathlib import Path

import pytest
from typer.testing import CliRunner

from sitescope import main
from sitescope.adapters.browser.fake import FakeBrowser
from sitescope.adapters.http.fake import FakeHttp
from sitescope.cli import app
from sitescope.core.models import AuditResult

SNAPSHOTS = Path(__file__).parents[1] / "fixtures" / "snapshots"
runner = CliRunner()


class RecordedBrowser(FakeBrowser):
    closed = 0

    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__(SNAPSHOTS)

    async def close(self) -> None:
        RecordedBrowser.closed += 1


class SilentHttp(FakeHttp):
    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__({})

    async def certificate_valid(self, url: str) -> bool | None:
        return None


@pytest.fixture(autouse=True)
def fake_adapters(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main, "PlaywrightBrowser", RecordedBrowser)
    monkeypatch.setattr(main, "HttpxClient", SilentHttp)
    monkeypatch.setattr(RecordedBrowser, "closed", 0)
    monkeypatch.setenv("SITESCOPE_LLM", "off")
    monkeypatch.setenv("SITESCOPE_PAGESPEED_API_KEY", "")


def test_table_shows_the_total_every_rule_and_the_findings_with_evidence() -> None:
    as_json = runner.invoke(app, ["audit", "http://flawed.test/", "--json"])
    card = AuditResult.model_validate_json(as_json.stdout).scorecard

    result = runner.invoke(app, ["audit", "http://flawed.test/"])

    assert result.exit_code == 0, result.output
    lines = result.stdout.splitlines()
    assert lines[0] == "SiteScope: http://flawed.test/"
    assert lines[1] == f"Puan: {card.score:.1f} / {card.max_score:.1f}"
    rows = lines[4 : 4 + len(card.rules)]
    assert [row.split()[0] for row in rows] == [rule.rule_id for rule in card.rules]
    # A rule that was not measured shows a dash, not a ratio of zero.
    unmeasured = next(rule for rule in card.rules if rule.ratio is None)
    row = next(row for row in rows if row.startswith(unmeasured.rule_id))
    assert row.split()[-3:] == ["-", "0.0", f"{unmeasured.weight:.1f}"]
    findings = lines[lines.index("Bulgular:") + 1 :]
    # Each finding names its evidence: a selector, a header or a resource address.
    evidence = {line.rsplit("(", 1)[1].rstrip(")") for line in findings}
    assert {
        "meta[name=description]",
        "Strict-Transport-Security",
        "http://flawed.test/sitemap.xml",
    } <= evidence
    assert "None" not in evidence


def test_pages_option_limits_the_pages_the_audit_plans() -> None:
    planned = {}
    for pages in ("1", "3"):
        result = runner.invoke(
            app, ["audit", "http://multipage.test/", "--pages", pages, "--json"]
        )
        assert result.exit_code == 0, result.output
        planned[pages] = AuditResult.model_validate_json(result.stdout).plan.pages

    assert planned["1"] == ["http://multipage.test/"]
    assert len(planned["3"]) == 3 and planned["3"][0] == "http://multipage.test/"


def test_start_page_that_does_not_open_ends_with_an_error_and_a_closed_browser() -> (
    None
):
    result = runner.invoke(app, ["audit", "http://unrecorded.test/"])

    assert result.exit_code == 1
    assert "Denetim durdu: Başlangıç sayfası açılamadı" in result.stderr
    assert result.stdout == ""
    assert RecordedBrowser.closed == 1
