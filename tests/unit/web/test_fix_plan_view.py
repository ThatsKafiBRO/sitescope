"""The fix plan on the result page, and the model choice of each account level.

The second half runs through the real application with fake adapters: the choice
goes from the form and from the API to the client the audit is given.
"""

import asyncio
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from pydantic import BaseModel, SecretStr
from selectolax.lexbor import LexborHTMLParser as HTMLParser
from starlette.types import ASGIApp, Receive, Scope, Send

import sitescope.main as composition
from sitescope.adapters.browser.fake import FakeBrowser
from sitescope.adapters.http.fake import FakeHttp
from sitescope.adapters.storage import MemoryStorage
from sitescope.config import Settings
from sitescope.core.models import AuditResult
from sitescope.main import build_app
from sitescope.ports.llm import LLMTask, LLMUnavailable
from sitescope.ports.storage import User
from sitescope.web.pages import add_pages

FIXTURES = Path(__file__).parents[2] / "fixtures"
MEMBER = User(
    id="u1", email="ada@example.test", display_name="Ada", email_verified=True
)
LEAD = User(id="u2", email="lead@example.test", display_name="L", email_verified=True)
CODE = '<img src="a.png" alt="Ürün & fiyat">\n<script>alert(1)</script>'


def _page(plan: dict[str, Any] | None) -> HTMLParser:
    sample = AuditResult.model_validate_json(
        (FIXTURES / "sample_audit_result.json").read_text(encoding="utf-8")
    )
    rule = sample.scorecard.rules[0].model_copy(
        update={"rule_id": "A1", "status": "scored", "weight": 4.0, "score": 1.5}
    )
    card = sample.scorecard.model_copy(update={"rules": [rule]})
    result = sample.model_copy(
        update={"scorecard": card, "ai_outputs": {"fix_plan": plan} if plan else {}}
    )

    async def load(audit_id: str) -> AuditResult | None:
        return result

    app = FastAPI()
    add_pages(app, load)
    response = TestClient(app).get("/a/ornek")
    assert response.status_code == 200
    return HTMLParser(response.text)


def test_plan_shows_priority_gain_and_escaped_example_code() -> None:
    tree = _page(
        {
            "items": [
                {
                    "priority": 1,
                    "rule_id": "A1",
                    "title": "Görsellere <b>metin</b> ekleyin",
                    "steps": "Her görsele alt yazın.",
                    "example_code": CODE,
                }
            ],
            "meta_descriptions": [
                {"url": "http://flawed.test/", "description": "Kısa özet."}
            ],
        }
    )

    plan = tree.css_first("section[aria-labelledby=plan-baslik]")
    assert plan is not None
    [item] = plan.css("ol > li")
    text = item.text()
    assert "1. Görsellere <b>metin</b> ekleyin" in text  # printed, not parsed
    assert item.css_first("b") is None
    assert "A1" in text
    assert "2,5 puan" in text  # the rule's weight minus its score
    assert "Her görsele alt yazın." in text
    # The code is text in a labelled read-only field: nothing in it runs, and
    # selecting the field selects exactly the code.
    code = item.css_first("textarea[readonly]")
    assert code is not None
    assert code.text() == CODE
    assert plan.css_first("script") is None
    assert item.css_first(f'label[for="{code.attributes["id"]}"]') is not None
    assert "http://flawed.test/" in plan.text()
    assert "Kısa özet." in plan.text()


def test_result_without_a_plan_has_no_plan_section() -> None:
    assert _page(None).css_first("section[aria-labelledby=plan-baslik]") is None


class _Named:
    """Stands in for one provider's client; an audit that reaches it says so."""

    def __init__(self, name: str, used: list[str]) -> None:
        self._name = name
        self._used = used

    async def run[T: BaseModel](self, task: LLMTask[T]) -> T:
        self._used.append(self._name)
        raise LLMUnavailable("no model in tests")


def _client(
    user: User | None, monkeypatch: pytest.MonkeyPatch
) -> tuple[TestClient, list[str]]:
    used: list[str] = []
    monkeypatch.setattr(
        composition, "GeminiClient", lambda *args: _Named("gemini", used)
    )
    monkeypatch.setattr(
        composition, "ClaudeClient", lambda *args: _Named("claude", used)
    )
    storage = MemoryStorage()
    app = build_app(
        Settings(
            _env_file=None,
            llm="auto",
            gemini_api_key=SecretStr("gemini-key"),
            anthropic_api_key=SecretStr("claude-key"),
            allowlist=LEAD.email,
            allow_private_hosts=True,
        ),
        browser=FakeBrowser(FIXTURES / "snapshots"),
        http=FakeHttp({}),
        storage=storage,
    )
    if user is not None:
        asyncio.run(storage.save_user(user))

        def signed_in(inner: ASGIApp) -> ASGIApp:
            async def marked(scope: Scope, receive: Receive, send: Send) -> None:
                if scope["type"] == "http":
                    Request(scope).state.user = user
                await inner(scope, receive, send)

            return marked

        app.add_middleware(signed_in)
    return TestClient(app, follow_redirects=False), used


def _options(client: TestClient) -> list[str | None]:
    tree = HTMLParser(client.get("/").text)
    return [o.attributes["value"] for o in tree.css('select[name="model"] option')]


def _api_start(client: TestClient, **changed: str) -> Any:
    body = {"url": "http://flawed.test", "categories": ["E"], "viewport": "mobile"}
    return client.post("/api/audits", json={**body, **changed})


def _finish(client: TestClient, audit_id: str) -> None:
    client.get(f"/api/audits/{audit_id}/events")  # ends when the audit does
    assert client.get(f"/api/audits/{audit_id}").json()["status"] == "done"


def test_standard_member_is_not_offered_claude_and_the_api_refuses_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, used = _client(MEMBER, monkeypatch)
    with client:
        assert _options(client) == ["auto", "gemini"]

        refused = _api_start(client, model="claude")
        assert refused.status_code == 403
        form = {
            "url": "http://flawed.test",
            "categories": "E",
            "viewport": "mobile",
            "pages": "1",
            "model": "claude",
        }
        assert client.post("/", data=form).status_code == 422

        started = _api_start(client, model="gemini")
        assert started.status_code == 202
        _finish(client, started.json()["id"])

    assert used and set(used) == {"gemini"}  # the refused audits never started


def test_visitor_has_no_model_choice(monkeypatch: pytest.MonkeyPatch) -> None:
    client, used = _client(None, monkeypatch)
    with client:
        assert _options(client) == []
        assert _api_start(client, model="gemini").status_code == 401
        assert _api_start(client, model="claude").status_code == 401

        started = _api_start(client)  # without a choice: an audit without AI
        assert started.status_code == 202
        _finish(client, started.json()["id"])

    assert used == []


def test_claude_chosen_by_an_account_with_access_reaches_the_audit_from_the_api(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, used = _client(LEAD, monkeypatch)
    with client:
        assert _options(client) == ["auto", "gemini", "claude"]
        started = _api_start(client, model="claude")
        assert started.status_code == 202
        _finish(client, started.json()["id"])

    assert used and set(used) == {"claude"}


def test_claude_chosen_by_an_account_with_access_reaches_the_audit_from_the_form(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, used = _client(LEAD, monkeypatch)
    form = {
        "url": "http://flawed.test",
        "categories": "E",
        "viewport": "mobile",
        "pages": "1",
        "model": "claude",
    }
    with client:
        response = client.post("/", data=form)
        assert response.status_code == 303
        _finish(client, response.headers["location"].removeprefix("/a/"))

    assert used and set(used) == {"claude"}
