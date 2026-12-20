"""The timing service in the real application: with a PageSpeed key the audit line
measures the planned pages and C1 and C2 are scored; without one nothing is called."""

import json
from pathlib import Path

import httpx2
import pytest
import respx
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from sitescope import main
from sitescope.adapters.browser.fake import FakeBrowser
from sitescope.adapters.http.fake import FakeHttp
from sitescope.adapters.perflab.pagespeed import ENDPOINT
from sitescope.adapters.storage import MemoryStorage
from sitescope.cli import app as cli
from sitescope.config import Settings
from sitescope.core.models import PerfMetrics, Viewport
from sitescope.main import build_app
from sitescope.ports.perflab import PerfLab

FIXTURES = Path(__file__).parents[1] / "fixtures"
START = "http://good.test/"


class FixedLab:
    """Stands in for the timing service and keeps what it was asked."""

    def __init__(self) -> None:
        self.asked: list[tuple[list[str], Viewport]] = []

    async def measure(
        self, urls: list[str], viewport: Viewport
    ) -> dict[str, PerfMetrics]:
        self.asked.append((urls, viewport))
        return {urls[0]: PerfMetrics(lcp_ms=1200.0, cls=0.01, tbt_ms=50.0)}


def _statuses(settings: Settings, perflab: PerfLab | None = None) -> dict[str, str]:
    """The status of the two timing rules in the score card of one audit."""
    app = build_app(
        settings,
        browser=FakeBrowser(FIXTURES / "snapshots"),
        http=FakeHttp({}),
        storage=MemoryStorage(),
        perflab=perflab,
    )
    request = {"url": START, "categories": ["C"], "viewport": "desktop"}
    with TestClient(app) as client:
        audit_id = client.post("/api/audits", json=request).json()["id"]
        client.get(f"/api/audits/{audit_id}/events")  # ends when the audit does
        body = client.get(f"/api/audits/{audit_id}").json()
    assert body["status"] == "done", body
    return {
        rule["rule_id"]: rule["status"]
        for rule in body["result"]["scorecard"]["rules"]
        if rule["rule_id"] in ("C1", "C2")
    }


def test_the_line_measures_the_planned_pages_in_the_chosen_view() -> None:
    lab = FixedLab()

    statuses = _statuses(Settings(_env_file=None), lab)

    assert statuses == {"C1": "scored", "C2": "scored"}
    [(urls, viewport)] = lab.asked
    assert urls[0] == START
    assert viewport == "desktop"


@respx.mock
def test_the_configured_key_reaches_the_service_and_the_rules_are_scored() -> None:
    answer = json.loads(
        (FIXTURES / "pagespeed" / "start_run1.json").read_text(encoding="utf-8")
    )
    route = respx.get(ENDPOINT).mock(return_value=httpx2.Response(200, json=answer))

    statuses = _statuses(Settings(_env_file=None, pagespeed_api_key="the-key"))

    assert statuses == {"C1": "scored", "C2": "scored"}
    asked = route.calls[0].request.url.params
    assert asked["key"] == "the-key"
    assert asked["url"] == START
    assert asked["strategy"] == "desktop"


@respx.mock
def test_without_a_key_the_service_is_not_called() -> None:
    route = respx.get(ENDPOINT).mock(return_value=httpx2.Response(500))

    statuses = _statuses(Settings(_env_file=None))

    assert statuses == {"C1": "not_applicable", "C2": "not_applicable"}
    assert not route.called


class _Recorded(FakeBrowser):
    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__(FIXTURES / "snapshots")

    async def close(self) -> None:
        return None


class _Silent(FakeHttp):
    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__({})

    async def certificate_valid(self, url: str) -> bool | None:
        return None


@respx.mock
def test_the_command_line_measures_with_the_configured_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    answer = json.loads(
        (FIXTURES / "pagespeed" / "start_run1.json").read_text(encoding="utf-8")
    )
    route = respx.get(ENDPOINT).mock(return_value=httpx2.Response(200, json=answer))
    monkeypatch.setattr(main, "PlaywrightBrowser", _Recorded)
    monkeypatch.setattr(main, "HttpxClient", _Silent)
    monkeypatch.setenv("SITESCOPE_LLM", "off")
    monkeypatch.setenv("SITESCOPE_PAGESPEED_API_KEY", "cli-key")

    result = CliRunner().invoke(cli, ["audit", START, "--json"])

    assert result.exit_code == 0, result.output
    assert route.calls[0].request.url.params["key"] == "cli-key"
    card = json.loads(result.stdout)["scorecard"]["rules"]
    assert {
        r["rule_id"]: r["status"] for r in card if r["rule_id"] in ("C1", "C2")
    } == {
        "C1": "scored",
        "C2": "scored",
    }
