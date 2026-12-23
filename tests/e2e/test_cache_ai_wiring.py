"""The result cache in the real application tells an audit with AI from one
without: a member who audits the site a visitor just audited gets a result of
their own, with the AI rules scored."""

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi import Request
from fastapi.testclient import TestClient
from starlette.types import ASGIApp, Receive, Scope, Send

from sitescope.adapters.browser.fake import FakeBrowser
from sitescope.adapters.http.fake import FakeHttp
from sitescope.adapters.llm.mock import MockClient
from sitescope.adapters.storage import MemoryStorage
from sitescope.app.rate_limit import SiteRateLimit
from sitescope.config import Settings
from sitescope.core.models import AuditResult
from sitescope.main import build_app
from sitescope.ports.storage import User

FIXTURES = Path(__file__).parents[1] / "fixtures"
AI_RULES = {"E1", "E2", "E4"}
MEMBER = User(
    id="u1", email="ada@example.test", display_name="Ada", email_verified=True
)
SIGNED_IN = {"x-signed-in": "1"}  # read by the test's middleware only


def test_a_member_does_not_get_the_ai_less_result_a_visitor_cached() -> None:
    storage = MemoryStorage()
    asyncio.run(storage.save_user(MEMBER))
    now = [datetime.now(UTC)]
    app = build_app(
        Settings(_env_file=None),
        browser=FakeBrowser(FIXTURES / "snapshots"),
        http=FakeHttp({}),
        storage=storage,
        llm=MockClient(FIXTURES / "llm"),
        # Its own clock: the member comes after the site's ten minutes of rest and
        # inside the hour the cache keeps a result.
        site_limit=SiteRateLimit(storage, clock=lambda: now[0]),
    )

    def sessions(inner: ASGIApp) -> ASGIApp:
        async def marked(scope: Scope, receive: Receive, send: Send) -> None:
            if scope["type"] == "http" and "x-signed-in" in Request(scope).headers:
                Request(scope).state.user = MEMBER
            await inner(scope, receive, send)

        return marked

    app.add_middleware(sessions)
    # The home page form, with the same page count for both: nothing but the AI
    # tells the two audits apart.
    form = {
        "url": "http://good.test",
        "categories": ["E"],
        "viewport": "mobile",
        "pages": "2",
        "model": "auto",
    }

    def audit(client: TestClient, headers: dict[str, str]) -> AuditResult:
        sent = client.post("/", data=form, headers=headers)
        assert sent.status_code == 303, sent.text
        audit_id = sent.headers["location"].removeprefix("/a/")
        client.get(f"/api/audits/{audit_id}/events")  # ends when the audit does
        body = client.get(f"/api/audits/{audit_id}", headers=headers).json()
        assert body["status"] == "done", body
        return AuditResult.model_validate(body["result"])

    def ai_statuses(result: AuditResult) -> set[str]:
        return {r.status for r in result.scorecard.rules if r.rule_id in AI_RULES}

    with TestClient(app, follow_redirects=False) as client:
        visitor = audit(client, {})
        now[0] += timedelta(minutes=11)
        member = audit(client, SIGNED_IN)
        now[0] += timedelta(minutes=1)
        again = audit(client, SIGNED_IN)  # inside the ten minutes: only the cache

    assert ai_statuses(visitor) == {"not_applicable"}
    assert ai_statuses(member) == {"scored"}
    assert member.scorecard.max_score > visitor.scorecard.max_score
    assert again.scorecard == member.scorecard
