from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from sitescope.adapters.browser.fake import FakeBrowser
from sitescope.adapters.http.fake import FakeHttp
from sitescope.adapters.storage import MemoryStorage
from sitescope.config import Settings
from sitescope.main import build_app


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
