"""A site's trend: series by view and category, the overall one from full audits."""

import asyncio
from pathlib import Path
from typing import Any, get_args

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from starlette.types import ASGIApp, Receive, Scope, Send

from sitescope.adapters.browser.fake import FakeBrowser
from sitescope.adapters.http.fake import FakeHttp
from sitescope.adapters.storage import MemoryStorage
from sitescope.config import Settings
from sitescope.core.models import (
    AuditRequest,
    AuditResult,
    Category,
    CategoryScore,
    CrawlPlan,
    ScoreCard,
    Viewport,
)
from sitescope.core.urlguard import normalize
from sitescope.main import build_app
from sitescope.ports.storage import User
from sitescope.web.api import AuditStatus, add_api
from sitescope.web.events import AuditEvents

SNAPSHOTS = Path(__file__).parents[2] / "fixtures" / "snapshots"
URL = "https://www.example.com/"
HISTORY = "/api/sites/example.com/history"
ALL: list[Category] = list(get_args(Category))
OWNER = User(id="u1", email="ada@example.test", display_name="Ada", email_verified=True)
STRANGER = User(
    id="u2", email="eve@example.test", display_name="Eve", email_verified=True
)


class NoAudits:
    """An audit line nothing is started on: the history reads only the storage."""

    async def start(self, request: AuditRequest, user_id: str | None = None) -> str:
        raise AssertionError("unreachable")

    async def start_both(
        self, url: str, categories: list[Category], user_id: str | None = None
    ) -> list[str]:
        raise AssertionError("unreachable")

    def status(self, audit_id: str) -> AuditStatus | None:
        return None


def _signed_in(app: FastAPI, user: User | None) -> TestClient:
    """Every request comes from this account, as the session guard would mark it."""

    def guard(inner: ASGIApp) -> ASGIApp:
        async def marked(scope: Scope, receive: Receive, send: Send) -> None:
            if scope["type"] == "http":
                Request(scope).state.user = user
            await inner(scope, receive, send)

        return marked

    app.add_middleware(guard)
    return TestClient(app)


def _save(
    storage: MemoryStorage,
    audit_id: str,
    categories: list[Category],
    *,
    viewport: Viewport = "mobile",
    score: float = 10,
    models: list[str] | None = None,
    user: User = OWNER,
) -> None:
    """Store a finished audit that scored ``score`` in each of its categories."""
    card = ScoreCard(
        score=score * len(categories),
        max_score=20 * len(categories),
        categories=[
            CategoryScore(category=c, score=score, max_score=20) for c in categories
        ],
        rules=[],
        pages=[],
    )
    result = AuditResult(
        request=AuditRequest(url=URL, categories=categories, viewport=viewport),
        site=normalize(URL),
        plan=CrawlPlan(pages=[URL]),
        scorecard=card,
        findings=[],
        ai_outputs={"usage": {"models": models}} if models else {},
        versions={"engine": "1.0.0", "profile": "default"},
    )
    asyncio.run(storage.save_audit(audit_id, user.id, result))


def _history(storage: MemoryStorage, user: User | None = OWNER) -> Any:
    app = FastAPI()
    add_api(app, NoAudits(), storage, AuditEvents())
    response = _signed_in(app, user).get(HISTORY)
    return response.json() if response.status_code == 200 else response.status_code


def _ids(points: list[dict[str, Any]]) -> list[str]:
    return [point["id"] for point in points]


def test_partial_audit_stays_out_of_the_overall_trend() -> None:
    storage = MemoryStorage()
    _save(storage, "full-1", ALL, score=10)
    _save(storage, "partial", ["A", "D"], score=18)
    _save(storage, "full-2", ALL, score=12)

    history = _history(storage)

    assert history["host"] == "example.com"
    [mobile] = history["views"]
    assert mobile["overall"] == [
        {
            "id": "full-1",
            "score": 50,
            "max_score": 100,
            "models": [],
            "model_changed": False,
        },
        {
            "id": "full-2",
            "score": 60,
            "max_score": 100,
            "models": [],
            "model_changed": False,
        },
    ]
    # Its categories are still measured, so their own trends take it.
    assert list(mobile["categories"]) == ALL
    assert _ids(mobile["categories"]["A"]) == ["full-1", "partial", "full-2"]
    assert [p["score"] for p in mobile["categories"]["D"]] == [10, 18, 12]
    assert _ids(mobile["categories"]["B"]) == ["full-1", "full-2"]


def test_a_site_with_only_partial_audits_has_no_overall_trend() -> None:
    storage = MemoryStorage()
    _save(storage, "partial", ["B"])

    [mobile] = _history(storage)["views"]

    assert mobile["overall"] == []
    assert list(mobile["categories"]) == ["B"]


def test_mobile_and_desktop_are_separate_series() -> None:
    storage = MemoryStorage()
    _save(storage, "desktop-1", ALL, viewport="desktop", score=8)
    _save(storage, "mobile-1", ALL, viewport="mobile", score=10)
    _save(storage, "desktop-2", ["C"], viewport="desktop", score=9)

    mobile, desktop = _history(storage)["views"]

    assert (mobile["viewport"], desktop["viewport"]) == ("mobile", "desktop")
    assert _ids(mobile["overall"]) == ["mobile-1"]
    assert _ids(desktop["overall"]) == ["desktop-1"]
    assert _ids(mobile["categories"]["C"]) == ["mobile-1"]
    assert _ids(desktop["categories"]["C"]) == ["desktop-1", "desktop-2"]


def test_ai_scores_taken_with_another_model_are_marked() -> None:
    storage = MemoryStorage()
    _save(storage, "gemini-1", ALL, models=["gemini-x"])
    _save(storage, "no-ai", ALL)
    _save(storage, "gemini-2", ALL, models=["gemini-x"])
    _save(storage, "claude", ALL, models=["claude-x"])
    _save(storage, "desktop", ALL, viewport="desktop", models=["gemini-x"])

    mobile, desktop = _history(storage)["views"]

    for series in (mobile["overall"], mobile["categories"]["E"]):
        assert [(p["models"], p["model_changed"]) for p in series] == [
            (["gemini-x"], False),
            ([], False),  # no AI score in it, so nothing to mark
            (["gemini-x"], False),
            (["claude-x"], True),
        ]
    # Each view is compared with its own earlier audits.
    assert [p["model_changed"] for p in desktop["overall"]] == [False]
    # No model scores the other categories.
    assert [(p["models"], p["model_changed"]) for p in mobile["categories"]["A"]] == [
        ([], False)
    ] * 4


def test_only_the_account_that_ran_the_audits_reads_the_trend() -> None:
    storage = MemoryStorage()
    _save(storage, "full", ALL)
    _save(storage, "theirs", ["A"], user=STRANGER)

    assert _ids(_history(storage)["views"][0]["categories"]["A"]) == ["full"]
    assert _ids(_history(storage, STRANGER)["views"][0]["categories"]["A"]) == [
        "theirs"
    ]
    assert _history(storage, None) == 404
    assert _history(MemoryStorage()) == 404


def test_both_views_started_from_the_api_come_back_as_two_series() -> None:
    storage = MemoryStorage()
    app = build_app(
        Settings(_env_file=None),
        browser=FakeBrowser(SNAPSHOTS),
        http=FakeHttp({}),
        storage=storage,
    )
    asyncio.run(storage.save_user(OWNER))
    full = {"url": "http://multipage.test", "categories": ALL, "viewport": "both"}

    with _signed_in(app, OWNER) as client:
        started = client.post("/api/audits", json=full).json()
        mobile_id, desktop_id = started["id"], *started["linked"]
        for audit_id in (mobile_id, desktop_id):
            client.get(f"/api/audits/{audit_id}/events")  # ends when the audit does
        history = client.get("/api/sites/multipage.test/history").json()

    mobile, desktop = history["views"]
    assert (mobile["viewport"], desktop["viewport"]) == ("mobile", "desktop")
    assert _ids(mobile["overall"]) == [mobile_id]
    assert _ids(desktop["overall"]) == [desktop_id]
    assert _ids(desktop["categories"]["A"]) == [desktop_id]
