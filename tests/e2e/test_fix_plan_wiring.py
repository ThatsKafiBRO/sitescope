"""The fix plan in the real application: a member's audit ends with a plan of the
selected categories, ordered by the points each rule wins back."""

import asyncio
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from pydantic import BaseModel
from starlette.types import ASGIApp, Receive, Scope, Send

from sitescope.adapters.browser.fake import FakeBrowser
from sitescope.adapters.http.fake import FakeHttp
from sitescope.adapters.storage import MemoryStorage
from sitescope.app.tasks.fix_plan import (
    FixItem,
    FixPlanInput,
    FixPlanOutput,
    MetaDescription,
)
from sitescope.config import Settings
from sitescope.core.models import AuditResult
from sitescope.main import build_app
from sitescope.ports.llm import LLMTask
from sitescope.ports.storage import User

FIXTURES = Path(__file__).parents[1] / "fixtures"
MEMBER = User(
    id="u1", email="ada@example.test", display_name="Ada", email_verified=True
)


class Writer:
    """Stands in for the model: one item per rule it was sent, in the wrong order,
    with a rule and a page of its own added."""

    def __init__(self) -> None:
        self.seen: list[FixPlanInput] = []

    async def run[T: BaseModel](self, task: LLMTask[T]) -> T:
        assert task.name == "fix_plan"  # no AI rule is in the selected categories
        given = FixPlanInput.model_validate_json(task.content)
        self.seen.append(given)
        rules = list(dict.fromkeys(f.rule_id for f in given.findings))
        plan = FixPlanOutput(
            items=[
                FixItem(
                    priority=1,
                    rule_id=rule_id,
                    title="Düzeltme",
                    steps="Düzeltin.",
                    example_code="<p>örnek</p>",
                )
                for rule_id in [*reversed(rules), "A1"]
            ],
            meta_descriptions=[
                MetaDescription(url=url, description="Özet.")
                for url in [
                    *(page.url for page in given.pages_without_description),
                    "http://other.test/",
                ]
            ],
        )
        return task.output_model.model_validate(plan.model_dump())


def _app(user: User | None, llm: Writer) -> FastAPI:
    storage = MemoryStorage()
    app = build_app(
        Settings(_env_file=None),
        browser=FakeBrowser(FIXTURES / "snapshots"),
        http=FakeHttp({}),
        storage=storage,
        llm=llm,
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


def _audit(client: TestClient, categories: list[str]) -> AuditResult:
    request = {
        "url": "http://flawed.test",
        "categories": categories,
        "viewport": "mobile",
    }
    audit_id = client.post("/api/audits", json=request).json()["id"]
    client.get(f"/api/audits/{audit_id}/events")  # ends when the audit does
    body = client.get(f"/api/audits/{audit_id}").json()
    assert body["status"] == "done", body
    return AuditResult.model_validate(body["result"])


def test_a_members_audit_ends_with_a_plan_of_the_selected_categories() -> None:
    writer = Writer()
    with TestClient(_app(MEMBER, writer)) as client:
        result = _audit(client, ["B", "D"])
        narrower = _audit(client, ["D"])  # answered from the stored result

    [given] = writer.seen
    sent = list(dict.fromkeys(f.rule_id for f in given.findings))
    lost = {r.rule_id: r.weight - r.score for r in result.scorecard.rules}
    assert len(sent) > 1
    assert {rule_id[0] for rule_id in sent} <= {"B", "D"}
    assert sent == sorted(sent, key=lambda rule_id: -lost[rule_id])
    assert [p.url for p in given.pages_without_description] == ["http://flawed.test/"]

    plan = FixPlanOutput.model_validate(result.ai_outputs["fix_plan"])
    # The model's order and its own additions do not reach the result.
    assert [item.rule_id for item in plan.items] == sent
    assert [item.priority for item in plan.items] == list(range(1, len(sent) + 1))
    assert [d.url for d in plan.meta_descriptions] == ["http://flawed.test/"]

    narrow = FixPlanOutput.model_validate(narrower.ai_outputs["fix_plan"])
    assert [item.rule_id for item in narrow.items] == [r for r in sent if r[0] == "D"]
    assert narrow.items
    assert narrow.meta_descriptions == []


def test_a_visitors_audit_has_no_plan() -> None:
    writer = Writer()
    with TestClient(_app(None, writer)) as client:
        result = _audit(client, ["A", "B"])

    assert writer.seen == []
    assert "fix_plan" not in result.ai_outputs
