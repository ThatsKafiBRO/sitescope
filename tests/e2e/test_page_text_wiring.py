"""The page text limit in the real application: a member's audit sends the AI the
main content of each page, without menu and footer, cut at the configured limit."""

import asyncio
from pathlib import Path

from fastapi import Request
from fastapi.testclient import TestClient
from pydantic import BaseModel
from starlette.types import ASGIApp, Receive, Scope, Send

from sitescope.adapters.browser.fake import FakeBrowser
from sitescope.adapters.http.fake import FakeHttp
from sitescope.adapters.storage import MemoryStorage
from sitescope.app.tasks.content_review import ContentReviewGroupInput
from sitescope.config import Settings
from sitescope.main import build_app
from sitescope.ports.llm import LLMTask
from sitescope.ports.storage import User

FIXTURES = Path(__file__).parents[1] / "fixtures"
MEMBER = User(
    id="u1", email="ada@example.test", display_name="Ada", email_verified=True
)
START = "http://good.test/"
MAIN_TEXT = (
    "El yapımı ahşap mobilya Atölyemizde çam, meşe ve ceviz ağacından elde işlenmiş "
    "masa, sandalye ve raf üretiyoruz. Neler yapıyoruz Her ürün siparişe göre "
    "ölçülür, kesilir ve doğal yağla korunur."
)
EMPTY_ANSWERS = {
    "content_review": {
        "readability_score": 3,
        "problem_sentences": [],
        "language_issues": [],
    },
    "alt_review": {"reviews": []},
    "fix_plan": {"items": [], "meta_descriptions": []},
}


class Reader:
    """Stands in for the model and keeps the page texts it was sent."""

    def __init__(self) -> None:
        self.texts: dict[str, str] = {}

    async def run[T: BaseModel](self, task: LLMTask[T]) -> T:
        if task.name == "content_review":
            group = ContentReviewGroupInput.model_validate_json(task.content)
            self.texts.update({page.url: page.text for page in group.pages})
            reviews = [EMPTY_ANSWERS[task.name] for _ in group.pages]
            return task.output_model.model_validate({"reviews": reviews})
        return task.output_model.model_validate(EMPTY_ANSWERS[task.name])


def _texts_sent(settings: Settings) -> dict[str, str]:
    storage = MemoryStorage()
    reader = Reader()
    app = build_app(
        settings,
        browser=FakeBrowser(FIXTURES / "snapshots"),
        http=FakeHttp({}),
        storage=storage,
        llm=reader,
    )
    asyncio.run(storage.save_user(MEMBER))

    def signed_in(inner: ASGIApp) -> ASGIApp:
        async def marked(scope: Scope, receive: Receive, send: Send) -> None:
            if scope["type"] == "http":
                Request(scope).state.user = MEMBER
            await inner(scope, receive, send)

        return marked

    app.add_middleware(signed_in)
    request = {"url": START, "categories": ["E"], "viewport": "mobile"}
    with TestClient(app) as client:
        audit_id = client.post("/api/audits", json=request).json()["id"]
        client.get(f"/api/audits/{audit_id}/events")  # ends when the audit does
        body = client.get(f"/api/audits/{audit_id}").json()
    assert body["status"] == "done", body
    return reader.texts


def test_the_ai_is_sent_the_main_content_without_menu_and_footer() -> None:
    texts = _texts_sent(Settings(_env_file=None))

    assert texts[START] == MAIN_TEXT  # no "Ana sayfa" menu, no "İletişim" footer


def test_the_configured_limit_cuts_the_text_of_every_page() -> None:
    texts = _texts_sent(Settings(_env_file=None, max_page_text_chars=30))

    assert texts[START] == "El yapımı ahşap mobilya"  # whole words within 30
    assert len(texts) == 2
    assert all(len(text) <= 30 for text in texts.values())
