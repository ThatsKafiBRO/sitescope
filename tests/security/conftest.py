"""The application the session and account scenarios attack: accounts, provider
sign-in and the JSON endpoints over a memory storage. Nothing leaves the process."""

import asyncio
import uuid

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sitescope.adapters.storage import MemoryStorage
from sitescope.core.models import (
    AuditRequest,
    AuditResult,
    CategoryScore,
    CrawlPlan,
    ScoreCard,
)
from sitescope.core.urlguard import normalize
from sitescope.ports.storage import User
from sitescope.web.api import AuditStatus, add_api
from sitescope.web.auth import OAuthApp, add_auth
from sitescope.web.events import AuditEvents

ORIGIN = "https://testserver"
PUBLIC_URL = "https://sitescope.example"
VICTIM = "ada@example.test"
PASSWORD = "correct horse battery"
AUDIT = {"url": "https://www.example.com/", "categories": ["A"], "viewport": "mobile"}
HISTORY = "/api/sites/example.com/history"


class InstantAudits:
    """An audit line that finishes every audit at once."""

    def __init__(self, storage: MemoryStorage) -> None:
        self._storage = storage
        self._started: set[str] = set()

    async def start(self, request: AuditRequest, user_id: str | None = None) -> str:
        audit_id = str(uuid.uuid4())
        self._started.add(audit_id)
        result = AuditResult(
            request=request,
            site=normalize(request.url),
            plan=CrawlPlan(pages=[request.url]),
            scorecard=ScoreCard(
                score=7,
                max_score=10,
                categories=[CategoryScore(category="A", score=7, max_score=10)],
                rules=[],
                pages=[],
            ),
            findings=[],
            versions={"engine": "1.0.0", "profile": "default"},
        )
        await self._storage.save_audit(audit_id, user_id, result)
        return audit_id

    def status(self, audit_id: str) -> AuditStatus | None:
        return AuditStatus(status="done") if audit_id in self._started else None


@pytest.fixture
def storage() -> MemoryStorage:
    return MemoryStorage()


@pytest.fixture
def app(storage: MemoryStorage) -> FastAPI:
    app = FastAPI()
    add_auth(
        app,
        storage,
        providers={"github": OAuthApp(client_id="id", client_secret="secret")},
        public_url=PUBLIC_URL,
    )
    add_api(app, InstantAudits(storage), storage, AuditEvents())
    return app


def browser(app: FastAPI) -> TestClient:
    """A browser of its own cookie jar. The cookies are Secure, so it speaks https."""
    return TestClient(app, base_url=ORIGIN, follow_redirects=False)


def history_ids(client: TestClient) -> list[str]:
    """The audits in the member's trend of the audited category, oldest first."""
    [view] = client.get(HISTORY).json()["views"]
    return [point["id"] for point in view["categories"]["A"]]


def stored_user(storage: MemoryStorage, email: str = VICTIM) -> User:
    user = asyncio.run(storage.get_user_by_email(email))
    assert user is not None
    return user


def register(
    app: FastAPI,
    storage: MemoryStorage,
    *,
    verified: bool,
    email: str = VICTIM,
    password: str = PASSWORD,
) -> TestClient:
    """Register the address and return the browser that is signed in with its password."""
    client = browser(app)
    account = {"email": email, "password": password}
    assert client.post("/auth/register", json=account).status_code == 201
    if verified:  # stands for opening the mailed link
        user = stored_user(storage, email)
        asyncio.run(storage.save_user(user.model_copy(update={"email_verified": True})))
    assert client.post("/auth/login", json=account).status_code == 200
    return client


def start_audit(client: TestClient) -> str:
    response = client.post("/api/audits", json=AUDIT)
    assert response.status_code == 202
    audit_id: str = response.json()["id"]
    return audit_id
