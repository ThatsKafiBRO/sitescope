"""The AI step of the audit line, through the real application: asked once the site
rules are done, the pages sent in groups, a ten-page audit within four model calls."""

import asyncio
import json
from functools import partial
from pathlib import Path
from typing import Any

from fastapi import Request
from fastapi.testclient import TestClient
from pydantic import BaseModel
from starlette.types import ASGIApp, Receive, Scope, Send

from sitescope.adapters.browser.fake import FakeBrowser
from sitescope.adapters.browser.text_extract import extract_text
from sitescope.adapters.http.fake import FakeHttp
from sitescope.adapters.llm.mock import MockClient, recording_path
from sitescope.adapters.storage import MemoryStorage
from sitescope.app.tasks.page_review import review_pages
from sitescope.config import Settings
from sitescope.core.models import AuditResult, PageSnapshot
from sitescope.main import build_app
from sitescope.ports.llm import LLMTask, LLMUnavailable
from sitescope.ports.storage import User

BASE = "http://ten.test"
PAGES = [f"{BASE}/", *(f"{BASE}/sayfa-{n}.html" for n in range(1, 10))]
AI_RULES = {"E1", "E2", "E4"}
EXTRACT = partial(extract_text, max_chars=20_000)
REVIEW = {"readability_score": 3, "problem_sentences": [], "language_issues": []}
MEMBER = User(
    id="u1", email="ada@example.test", display_name="Ada", email_verified=True
)


def _html(number: int) -> str:
    """A page with text and one described image, and no meta description."""
    menu = "".join(f'<li><a href="{url}">Sayfa</a></li>' for url in PAGES)
    return (
        f'<!DOCTYPE html><html lang="tr"><head><title>Sayfa {number}</title></head>'
        f"<body><nav><ul>{menu}</ul></nav><main><h1>Sayfa {number}</h1>"
        f"<p>Atölyemizin {number}. sayfasında meşe masalar anlatılır.</p>"
        f'<p><img src="/masa-{number}.jpg" alt="Meşe masa {number}"> Meşe masa.</p>'
        "</main></body></html>"
    )


def _answer(task: LLMTask[Any]) -> dict[str, Any]:
    """A hand-written answer that fits what was sent; never a model's output."""
    sent = json.loads(task.content)
    if task.name == "content_review":
        return {"reviews": [REVIEW for _ in sent["pages"]]}
    if task.name == "alt_review":
        return {
            "reviews": [
                {"index": index, "adequate": True, "suggestion": None}
                for index in range(len(sent["images"]))
            ]
        }
    return {"items": [], "meta_descriptions": []}


class Counting(MockClient):
    """MockClient that notes every call; a task it has no recording for gets one
    written first, so the answer is still replayed from disk."""

    def __init__(self, recordings_dir: Path) -> None:
        super().__init__(recordings_dir)
        self._dir = recordings_dir
        self.tasks: list[str] = []
        self.pages_sent: list[int] = []  # pages in each content_review call

    async def run[T: BaseModel](self, task: LLMTask[T]) -> T:
        self.tasks.append(task.name)
        if task.name == "content_review":
            self.pages_sent.append(len(json.loads(task.content)["pages"]))
        path = recording_path(self._dir, task)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(_answer(task)), encoding="utf-8")
        return await super().run(task)


def _run(
    tmp_path: Path, categories: list[str]
) -> tuple[Counting, AuditResult, list[tuple[str, dict[str, Any]]]]:
    """A member's audit of the ten-page site: the client, the result and the events."""
    snapshots = tmp_path / "snapshots"
    snapshots.mkdir()
    for number, url in enumerate(PAGES):
        page = PageSnapshot(
            url=url,
            final_url=url,
            status=200,
            redirect_chain=[],
            headers={},
            html=_html(number),
        )
        (snapshots / f"{number}.json").write_text(
            page.model_dump_json(), encoding="utf-8"
        )
    llm = Counting(tmp_path / "llm")
    storage = MemoryStorage()
    app = build_app(
        Settings(_env_file=None),
        browser=FakeBrowser(snapshots),
        http=FakeHttp({}),
        storage=storage,
        llm=llm,
    )
    asyncio.run(storage.save_user(MEMBER))

    def signed_in(inner: ASGIApp) -> ASGIApp:
        async def marked(scope: Scope, receive: Receive, send: Send) -> None:
            if scope["type"] == "http":
                Request(scope).state.user = MEMBER
            await inner(scope, receive, send)

        return marked

    app.add_middleware(signed_in)
    request = {"url": BASE, "categories": categories, "viewport": "mobile"}
    with TestClient(app) as client:
        audit_id = client.post("/api/audits", json=request).json()["id"]
        stream = client.get(f"/api/audits/{audit_id}/events").text
        body = client.get(f"/api/audits/{audit_id}").json()
    assert body["status"] == "done", body
    events = []
    for block in stream.strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.splitlines())
        events.append((fields["event"], json.loads(fields["data"])))
    return llm, AuditResult.model_validate(body["result"]), events


def test_a_ten_page_audit_asks_the_model_at_most_four_times(tmp_path: Path) -> None:
    llm, result, _ = _run(tmp_path, ["B", "E"])

    assert result.plan.pages == PAGES
    assert len(llm.tasks) <= 4
    assert sorted(llm.tasks) == [
        "alt_review",
        "content_review",
        "content_review",
        "fix_plan",
    ]
    assert llm.pages_sent == [5, 5]
    assert llm.tasks[-1] == "fix_plan"  # written from the final scores


def test_every_page_of_a_group_is_scored_from_its_own_answer(tmp_path: Path) -> None:
    _, result, _ = _run(tmp_path, ["E"])

    scores = {r.rule_id: (r.status, r.score, r.weight) for r in result.scorecard.rules}
    for rule_id in AI_RULES:
        status, score, weight = scores[rule_id]
        assert (status, score) == ("scored", weight)


def test_without_the_content_category_only_the_fix_plan_is_asked(
    tmp_path: Path,
) -> None:
    llm, result, _ = _run(tmp_path, ["B"])

    assert llm.tasks == ["fix_plan"]
    assert "fix_plan" in result.ai_outputs


def test_ai_results_are_published_as_rule_events_after_the_site_rules(
    tmp_path: Path,
) -> None:
    _, _, events = _run(tmp_path, ["E"])

    rules = [data for name, data in events if name == "rule"]
    ai = [n for n, rule in enumerate(rules) if rule["rule_id"] in AI_RULES]
    site = [n for n, rule in enumerate(rules) if rule["rule_id"] not in AI_RULES]
    assert site and max(site) < min(ai)
    assert all(rules[n]["page_url"] is None for n in site)
    # One event for each AI rule of each page, scored from the group's answer.
    assert {rules[n]["status"] for n in ai} == {"scored"}
    assert sorted((rules[n]["rule_id"], rules[n]["page_url"]) for n in ai) == sorted(
        (rule_id, url) for rule_id in AI_RULES for url in PAGES
    )
    names = [name for name, _ in events]
    last_page = len(names) - 1 - names[::-1].index("page")
    assert last_page < names.index("rule")


class Scripted:
    """Stands in for the model: a fixed number of content reviews for any group."""

    def __init__(self, reviews: int) -> None:
        self.reviews = reviews
        self.tasks: list[str] = []

    async def run[T: BaseModel](self, task: LLMTask[T]) -> T:
        self.tasks.append(task.name)
        return task.output_model.model_validate({"reviews": [REVIEW] * self.reviews})


def _text_pages(count: int) -> list[PageSnapshot]:
    """Pages with text and no image."""
    return [
        PageSnapshot(
            url=f"{BASE}/{number}",
            final_url=f"{BASE}/{number}",
            status=200,
            redirect_chain=[],
            headers={},
            html=f"<main><p>Meşe masa {number}.</p></main>",
        )
        for number in range(count)
    ]


async def test_a_group_answer_without_one_review_a_page_is_left_out() -> None:
    llm = Scripted(reviews=1)

    answers = await review_pages(llm, EXTRACT, _text_pages(2), group_pages=5)

    assert llm.tasks == ["content_review"]
    assert answers == [{}, {}]  # which page the single review judges is unknown


async def test_a_site_without_text_alternatives_costs_no_alt_review_call() -> None:
    llm = Scripted(reviews=2)

    answers = await review_pages(llm, EXTRACT, _text_pages(2), group_pages=5)

    assert llm.tasks == ["content_review"]
    assert [answer["alt_review"] for answer in answers] == [{"reviews": []}] * 2


class Failing:
    def __init__(self, **said: str) -> None:
        self.__dict__.update(said)

    async def run[T: BaseModel](self, task: LLMTask[T]) -> T:
        raise LLMUnavailable("no answer")


async def test_pages_without_an_answer_are_told_why() -> None:
    pages = _text_pages(2)

    failed = await review_pages(Failing(), EXTRACT, pages, group_pages=5)
    off = await review_pages(
        Failing(skip_reason="signed_out"), EXTRACT, pages, group_pages=5
    )

    assert failed == [{"no_answer": "no_service"}] * 2
    assert off == [{"no_answer": "signed_out"}] * 2
