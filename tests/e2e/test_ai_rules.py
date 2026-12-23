"""The AI rules in the real application: a member's audit asks the AI and scores
E1, E2 and E4; a visitor's audit has no AI and leaves them not applicable."""

import asyncio
from collections.abc import Sequence
from pathlib import Path

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from google.genai import errors
from pydantic import BaseModel, JsonValue
from starlette.types import ASGIApp, Receive, Scope, Send

from sitescope.adapters.browser.fake import FakeBrowser
from sitescope.adapters.http.fake import FakeHttp
from sitescope.adapters.llm.gemini import Unreachable
from sitescope.adapters.llm.mock import MockClient
from sitescope.adapters.storage import MemoryStorage
from sitescope.app.pipeline import audit_site
from sitescope.config import Settings
from sitescope.core.models import AuditResult, PageSnapshot
from sitescope.main import build_app
from sitescope.ports.llm import LLMClient, LLMTask
from sitescope.ports.storage import User

FIXTURES = Path(__file__).parents[1] / "fixtures"
AI_RULES = {"E1": 7.0, "E2": 5.0, "E4": 3.0}  # rule -> weight
MEMBER = User(
    id="u1", email="ada@example.test", display_name="Ada", email_verified=True
)


class Broken:
    """A client that fails in a way no adapter announces."""

    async def run[T: BaseModel](self, task: LLMTask[T]) -> T:
        raise RuntimeError("unexpected")


class Down:
    """A provider that refuses every call, as the adapters report it."""

    async def run[T: BaseModel](self, task: LLMTask[T]) -> T:
        try:
            raise errors.ClientError(400, {"error": {"message": "Gizli sayfa metni"}})
        except errors.ClientError as error:
            raise Unreachable(f"no answer to {task.name}") from error


def _app(user: User | None, llm: LLMClient | None = None) -> FastAPI:
    storage = MemoryStorage()
    app = build_app(
        Settings(_env_file=None),
        browser=FakeBrowser(FIXTURES / "snapshots"),
        http=FakeHttp({}),
        storage=storage,
        llm=llm or MockClient(FIXTURES / "llm"),
    )
    if user is None:
        return app
    asyncio.run(storage.save_user(user))

    def signed_in(inner: ASGIApp) -> ASGIApp:
        async def marked(scope: Scope, receive: Receive, send: Send) -> None:
            if scope["type"] == "http":
                Request(scope).state.user = user
            await inner(scope, receive, send)

        return marked

    app.add_middleware(signed_in)
    return app


def _audit(app: FastAPI) -> AuditResult:
    request = {"url": "http://good.test", "categories": ["E"], "viewport": "mobile"}
    with TestClient(app) as client:
        audit_id = client.post("/api/audits", json=request).json()["id"]
        client.get(f"/api/audits/{audit_id}/events")  # ends when the audit does
        body = client.get(f"/api/audits/{audit_id}").json()
    assert body["status"] == "done", body
    return AuditResult.model_validate(body["result"])


def test_a_members_audit_scores_the_ai_rules_from_the_recorded_answers() -> None:
    result = _audit(_app(MEMBER))

    assert len(result.plan.pages) == 2  # reviewed together, in one group
    scores = {r.rule_id: (r.status, r.score) for r in result.scorecard.rules}
    for rule_id, weight in AI_RULES.items():
        assert scores[rule_id] == ("scored", weight)
    explained = {e.rule_id: e.explanation for e in result.explanations}
    assert "AI okunabilirlik puanı 3" in explained["E1"]


def test_an_ai_failure_of_any_kind_leaves_the_audit_whole() -> None:
    card = _audit(_app(MEMBER, Broken())).scorecard

    statuses = {r.rule_id: r.status for r in card.rules}
    assert {statuses[rule_id] for rule_id in AI_RULES} == {"not_applicable"}
    assert statuses["E3"] == "scored"  # the code rules of the category went on


async def test_no_page_is_sent_to_the_ai_after_the_audit_time_limit() -> None:
    asked: list[str] = []
    ticks = iter(range(100))

    async def review(pages: Sequence[PageSnapshot]) -> list[dict[str, JsonValue]]:
        asked.extend(page.url for page in pages)
        return [{} for _ in pages]

    audit = await audit_site(
        "http://good.test",
        ["E"],
        browser=FakeBrowser(FIXTURES / "snapshots"),
        http=FakeHttp({}),
        max_pages=5,
        max_text_bytes=1000,
        review=review,
        time_limit_seconds=0,
        clock=lambda: float(next(ticks)),
    )

    assert [page.url for page in audit.snapshot.pages] == ["http://good.test/"]
    assert asked == []


def test_a_visitors_audit_leaves_the_ai_rules_not_applicable() -> None:
    with_ai = _audit(_app(MEMBER)).scorecard
    without_ai = _audit(_app(None)).scorecard

    statuses = {r.rule_id: r.status for r in without_ai.rules}
    assert {statuses[rule_id] for rule_id in AI_RULES} == {"not_applicable"}
    # The three weights leave the highest score that can be measured.
    assert with_ai.max_score - without_ai.max_score == sum(AI_RULES.values())


def test_a_visitor_is_told_the_ai_rules_run_for_signed_in_users() -> None:
    result = _audit(_app(None))

    said = {e.explanation for e in result.explanations if e.rule_id in AI_RULES}
    assert len(said) == 1
    assert "giriş yapan kullanıcılar" in said.pop()


def test_a_member_is_told_when_the_ai_service_did_not_answer(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level("WARNING"):
        result = _audit(_app(MEMBER, Down()))

    said = {e.explanation for e in result.explanations if e.rule_id in AI_RULES}
    assert len(said) == 1
    assert "servisi yanıt vermedi" in said.pop()
    # The log names what failed, never what the provider wrote.
    assert (
        "AI task skipped: task=content_review reason=Unreachable "
        "cause=ClientError code=400"
    ) in caplog.text
    assert "Gizli" not in caplog.text
