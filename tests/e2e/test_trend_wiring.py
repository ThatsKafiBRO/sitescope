"""The trend summary in the real application: a site's history tells, for each pair
of consecutive full audits, whether the score moved and which rules did."""

import asyncio
from pathlib import Path
from typing import get_args

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from starlette.types import ASGIApp, Receive, Scope, Send

from sitescope.adapters.browser.fake import FakeBrowser
from sitescope.adapters.http.fake import FakeHttp
from sitescope.adapters.storage import MemoryStorage
from sitescope.config import Settings
from sitescope.core.models import AuditResult, Category
from sitescope.main import build_app
from sitescope.ports.storage import User

SNAPSHOTS = Path(__file__).parents[1] / "fixtures" / "snapshots"
MEMBER = User(
    id="u1", email="ada@example.test", display_name="Ada", email_verified=True
)


def _signed_in(app: FastAPI) -> TestClient:
    def guard(inner: ASGIApp) -> ASGIApp:
        async def marked(scope: Scope, receive: Receive, send: Send) -> None:
            if scope["type"] == "http":
                Request(scope).state.user = MEMBER
            await inner(scope, receive, send)

        return marked

    app.add_middleware(guard)
    return TestClient(app)


def _without_points(result: AuditResult, points: float) -> tuple[AuditResult, str]:
    """The same audit with one scored rule earning ``points`` less, and its id."""
    card = result.scorecard
    rule = next(r for r in card.rules if r.score >= points)
    lower = rule.model_copy(
        update={
            "score": rule.score - points,
            "ratio": (rule.score - points) / rule.weight,
        }
    )
    rules = [lower if r is rule else r for r in card.rules]
    worse = card.model_copy(update={"score": card.score - points, "rules": rules})
    return result.model_copy(update={"scorecard": worse}), rule.rule_id


def test_history_reports_the_change_and_the_rules_between_full_audits() -> None:
    storage = MemoryStorage()
    app = build_app(
        Settings(_env_file=None),
        browser=FakeBrowser(SNAPSHOTS),
        http=FakeHttp({}),
        storage=storage,
    )
    asyncio.run(storage.save_user(MEMBER))
    full = {
        "url": "http://multipage.test",
        "categories": list(get_args(Category)),
        "viewport": "mobile",
    }

    with _signed_in(app) as client:
        first = client.post("/api/audits", json=full).json()["id"]
        client.get(f"/api/audits/{first}/events")  # ends when the audit does
        result = asyncio.run(storage.get_audit(first))
        assert result is not None
        slightly, moved_a = _without_points(result, 1.9)
        clearly, moved_b = _without_points(result, 2.0)
        asyncio.run(storage.save_audit("slightly", MEMBER.id, slightly))
        asyncio.run(storage.save_audit("clearly", MEMBER.id, clearly))
        history = "/api/sites/multipage.test/history"
        [view] = client.get(history).json()["views"]
        asyncio.run(storage.delete_audit("slightly"))
        [shorter] = client.get(history).json()["views"]

    small, large = view["changes"]
    assert (small["before"], small["after"]) == (first, "slightly")
    assert small["direction"] == "unchanged"
    assert [(r["rule_id"], r["reason"]) for r in small["rules"]] == [(moved_a, "ratio")]
    assert (large["before"], large["after"]) == ("slightly", "clearly")
    assert large["direction"] == "unchanged"  # 0.1 below the audit before it
    assert [(r["rule_id"], r["reason"]) for r in large["rules"]] == [(moved_b, "ratio")]

    [change] = shorter["changes"]
    assert (change["before"], change["after"]) == (first, "clearly")
    assert change["direction"] == "down"
    assert change["delta"] == -2.0
