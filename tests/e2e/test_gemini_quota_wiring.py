"""The Gemini quota limits in the real application: the limits of the settings
reach the client every account shares, a spent limit refuses the call before it is
sent, and the member reads that the quota is spent."""

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import Request
from fastapi.testclient import TestClient
from pydantic import SecretStr
from starlette.types import ASGIApp, Receive, Scope, Send

from sitescope.adapters.browser.fake import FakeBrowser
from sitescope.adapters.http.fake import FakeHttp
from sitescope.adapters.llm import gemini
from sitescope.adapters.storage import MemoryStorage
from sitescope.app.tasks.quota import GeminiLimits, QuotaExhausted
from sitescope.config import Settings
from sitescope.core.models import AuditResult
from sitescope.main import build_app, build_gemini
from sitescope.ports.llm import LLMTask
from sitescope.ports.storage import User

SNAPSHOTS = Path(__file__).parents[1] / "fixtures" / "snapshots"
AI_RULES = {"E1", "E2", "E4"}
MEMBER = User(
    id="u1", email="ada@example.test", display_name="Ada", email_verified=True
)


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The models of the calls that reached the provider; each gets an empty answer."""
    calls: list[str] = []

    class FakeSdk:
        def __init__(self, *, api_key: str) -> None:
            self.aio = SimpleNamespace(models=SimpleNamespace(generate_content=self.go))

        async def go(self, **kwargs: Any) -> Any:
            calls.append(kwargs["model"])
            return SimpleNamespace(text="{}", usage_metadata=None)

    monkeypatch.setattr(gemini.genai, "Client", FakeSdk)
    return calls


def test_the_default_limits_are_the_free_tier_of_the_default_model(
    sent: list[str],
) -> None:
    settings = Settings(_env_file=None, gemini_api_key=SecretStr("key"))

    assert settings.gemini_model == "gemini-3.5-flash-lite"
    assert build_gemini(settings).remaining() == GeminiLimits(
        requests_per_minute=15, tokens_per_minute=250_000, requests_per_day=500
    )


def test_a_spent_limit_refuses_the_call_unsent_and_the_member_reads_why(
    sent: list[str],
) -> None:
    storage = MemoryStorage()
    app = build_app(
        Settings(
            _env_file=None,
            llm="gemini",
            gemini_api_key=SecretStr("key"),
            gemini_requests_per_day=1,
        ),
        browser=FakeBrowser(SNAPSHOTS),
        http=FakeHttp({}),
        storage=storage,
    )
    asyncio.run(storage.save_user(MEMBER))

    def signed_in(inner: ASGIApp) -> ASGIApp:
        async def marked(scope: Scope, receive: Receive, send: Send) -> None:
            if scope["type"] == "http":
                Request(scope).state.user = MEMBER
            await inner(scope, receive, send)

        return marked

    app.add_middleware(signed_in)
    request = {"url": "http://good.test", "categories": ["E"], "viewport": "mobile"}

    with TestClient(app) as client:
        audit_id = client.post("/api/audits", json=request).json()["id"]
        client.get(f"/api/audits/{audit_id}/events")  # ends when the audit does
        body = client.get(f"/api/audits/{audit_id}").json()

    assert body["status"] == "done", body
    assert len(sent) == 1  # the day's one request; every later call stayed home
    result = AuditResult.model_validate(body["result"])
    said = {e.explanation for e in result.explanations if e.rule_id in AI_RULES}
    assert len(said) == 1
    assert "kotası doldu" in said.pop()


async def test_every_account_and_model_choice_counts_against_the_same_quota(
    sent: list[str], tmp_path: Path
) -> None:
    app = build_app(
        Settings(
            _env_file=None,
            llm="auto",
            gemini_api_key=SecretStr("key"),
            gemini_requests_per_minute=1,
        ),
        browser=FakeBrowser(tmp_path),
        http=FakeHttp({}),
        storage=MemoryStorage(),
    )
    task = LLMTask(
        name="content_review",
        prompt_version="1",
        system="s",
        content="c",
        output_model=GeminiLimits,  # any model the empty answer fits
    )

    await app.state.llm_for(MEMBER, "auto").run(task)
    with pytest.raises(QuotaExhausted):
        await app.state.llm_for(MEMBER, "gemini").run(task)

    assert len(sent) == 1
