import asyncio
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from sitescope.adapters.browser.fake import FakeBrowser
from sitescope.adapters.http.fake import FakeHttp
from sitescope.adapters.storage import MemoryStorage
from sitescope.app.rate_limit import SiteRateLimit
from sitescope.config import Settings
from sitescope.core.models import AuditRequest, PageSnapshot
from sitescope.core.profile import load_profile
from sitescope.main import AuditLine, build_app
from sitescope.ports.browser import BrowserSession
from sitescope.web.events import AuditEvents

SNAPSHOTS = Path(__file__).parents[1] / "fixtures" / "snapshots"


def test_build_app_returns_app_carrying_the_given_settings() -> None:
    settings = Settings(_env_file=None, llm="mock")

    app = build_app(settings)

    assert isinstance(app, FastAPI)
    assert app.state.settings is settings


def test_a_visitor_is_refused_after_the_audits_of_the_hour_are_used_up(
    tmp_path: Path,
) -> None:
    app = build_app(
        Settings(_env_file=None),
        browser=FakeBrowser(tmp_path),
        http=FakeHttp({}),
        storage=MemoryStorage(),
    )
    request = {
        "url": "https://www.example.com",
        "categories": ["A"],
        "viewport": "mobile",
    }

    with TestClient(app) as client:
        answers = [client.post("/api/audits", json=request) for _ in range(4)]
        # An address that is refused anyway does not use up an audit.
        bad = client.post("/api/audits", json={**request, "url": "ftp://x.test"})

    assert [answer.status_code for answer in answers] == [202, 202, 202, 429]
    assert "saatte en fazla 3" in answers[3].json()["detail"]
    assert bad.status_code == 422
    # The refused audit never reached the line.
    started = [answer.json()["id"] for answer in answers[:3]]
    assert all(app.state.events.known(audit_id) for audit_id in started)
    assert len(app.state.events._logs) == 3


def test_a_second_audit_of_a_site_within_ten_minutes_fails_with_the_explanation(
    tmp_path: Path,
) -> None:
    app = build_app(
        Settings(_env_file=None),
        browser=FakeBrowser(tmp_path),
        http=FakeHttp({}),
        storage=MemoryStorage(),
    )
    request = {
        "url": "https://www.example.com",
        "categories": ["A"],
        "viewport": "mobile",
    }

    with TestClient(app) as client:
        client.post("/api/audits", json=request)
        second = client.post("/api/audits", json=request).json()["id"]
        client.get(f"/api/audits/{second}/events")  # ends when the audit does
        body = client.get(f"/api/audits/{second}").json()

    assert body["status"] == "failed"
    assert "Bu site son 10 dakika içinde tarandı" in body["error"]


class SlowBrowser(FakeBrowser):
    """The recorded sites; every visit takes ten seconds of the fake clock."""

    def __init__(self) -> None:
        super().__init__(SNAPSHOTS)
        self.seconds = 0.0

    async def snapshot(self, session: BrowserSession, url: str) -> PageSnapshot:
        self.seconds += 10
        return await super().snapshot(session, url)


async def test_the_line_skips_the_pages_left_when_the_time_limit_passes() -> None:
    browser = SlowBrowser()
    storage = MemoryStorage()
    events = AuditEvents()
    line = AuditLine(
        browser=browser,
        http=FakeHttp({}),
        storage=storage,
        events=events,
        profile=load_profile(),
        max_pages=5,
        site_limit=SiteRateLimit(storage),
        time_limit_seconds=25,
        clock=lambda: browser.seconds,
    )

    audit_id = await line.start(
        AuditRequest(url="http://multipage.test", categories=["A"], viewport="mobile"),
        "u1",
    )
    while (status := line.status(audit_id)) and status.status != "done":
        assert status.status != "failed"
        await asyncio.sleep(0)

    skipped = [data["skipped"] for name, data in events.log(audit_id) if name == "page"]
    assert [reason is None for reason in skipped] == [True, True, True, False, False]
    assert "Süre sınırı doldu" in str(skipped[-1])
    # Stored under the account that asked, so it is still theirs after a restart.
    assert await storage.audits_of("u1") == [audit_id]
