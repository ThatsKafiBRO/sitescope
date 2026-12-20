"""Who may delete an audit, read a site's history and delete an account."""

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
from sitescope.web.api import AuditStatus, add_api
from sitescope.web.auth import add_auth
from sitescope.web.events import AuditEvents

ORIGIN = "https://testserver"
PASSWORD = "correct horse battery"
OWNER = "ada@example.test"
STRANGER = "eve@example.test"
REQUEST = {"url": "https://www.example.com/", "categories": ["A"], "viewport": "mobile"}


def _result(request: AuditRequest) -> AuditResult:
    return AuditResult(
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


class InstantAudits:
    """An audit line that finishes at once, or keeps every audit running."""

    def __init__(self, storage: MemoryStorage) -> None:
        self._storage = storage
        self.running = False
        self._started: set[str] = set()

    async def start(self, request: AuditRequest, user_id: str | None = None) -> str:
        audit_id = str(uuid.uuid4())
        self._started.add(audit_id)
        if not self.running:
            await self._storage.save_audit(audit_id, user_id, _result(request))
        return audit_id

    def status(self, audit_id: str) -> AuditStatus | None:
        if audit_id not in self._started:
            return None
        return AuditStatus(status="running" if self.running else "done")


@pytest.fixture
def storage() -> MemoryStorage:
    return MemoryStorage()


@pytest.fixture
def audits(storage: MemoryStorage) -> InstantAudits:
    return InstantAudits(storage)


@pytest.fixture
def app(storage: MemoryStorage, audits: InstantAudits) -> FastAPI:
    app = FastAPI()
    add_auth(app, storage)
    add_api(app, audits, storage, AuditEvents())
    return app


def _visitor(app: FastAPI) -> TestClient:
    # The session cookie is Secure, so the client has to speak https to send it back.
    return TestClient(app, base_url=ORIGIN)


def _member(app: FastAPI, storage: MemoryStorage, email: str) -> TestClient:
    client = _visitor(app)
    account = {"email": email, "password": PASSWORD}
    assert client.post("/auth/register", json=account).status_code == 201
    user = asyncio.run(storage.get_user_by_email(email))
    assert user is not None
    asyncio.run(storage.save_user(user.model_copy(update={"email_verified": True})))
    assert client.post("/auth/login", json=account).status_code == 200
    return client


@pytest.fixture
def owner(app: FastAPI, storage: MemoryStorage) -> TestClient:
    return _member(app, storage, OWNER)


@pytest.fixture
def stranger(app: FastAPI, storage: MemoryStorage) -> TestClient:
    return _member(app, storage, STRANGER)


def _history_ids(client: TestClient) -> list[str]:
    """The audits in the trend of the audited category, oldest first."""
    [view] = client.get("/api/sites/example.com/history").json()["views"]
    return [point["id"] for point in view["categories"]["A"]]


def _start(client: TestClient) -> str:
    response = client.post("/api/audits", json=REQUEST)
    assert response.status_code == 202
    audit_id: str = response.json()["id"]
    return audit_id


def test_the_result_is_open_to_whoever_has_its_id(
    app: FastAPI, owner: TestClient, stranger: TestClient
) -> None:
    audit_id = _start(owner)

    assert stranger.get(f"/api/audits/{audit_id}").status_code == 200
    assert _visitor(app).get(f"/api/audits/{audit_id}").status_code == 200


def test_someone_elses_audit_cannot_be_deleted_and_looks_like_a_missing_one(
    app: FastAPI, owner: TestClient, stranger: TestClient
) -> None:
    audit_id = _start(owner)
    missing = stranger.delete(f"/api/audits/{uuid.uuid4()}")

    for other in (stranger, _visitor(app)):
        refused = other.delete(f"/api/audits/{audit_id}")

        assert (refused.status_code, refused.json()) == (404, missing.json())
    assert owner.get(f"/api/audits/{audit_id}").status_code == 200


def test_the_owner_deletes_the_audit(owner: TestClient) -> None:
    audit_id = _start(owner)

    assert owner.delete(f"/api/audits/{audit_id}").status_code == 204
    assert owner.get(f"/api/audits/{audit_id}").status_code == 404


def test_someone_elses_running_audit_is_not_told_apart_from_a_missing_one(
    owner: TestClient, stranger: TestClient, audits: InstantAudits
) -> None:
    audits.running = True
    audit_id = _start(owner)

    assert stranger.delete(f"/api/audits/{audit_id}").status_code == 404
    assert owner.delete(f"/api/audits/{audit_id}").status_code == 409


def test_a_visitors_audit_is_deleted_with_its_id_alone(app: FastAPI) -> None:
    audit_id = _start(_visitor(app))

    assert _visitor(app).delete(f"/api/audits/{audit_id}").status_code == 204


def test_an_audit_with_no_known_owner_cannot_be_deleted(
    owner: TestClient, storage: MemoryStorage
) -> None:
    request = AuditRequest.model_validate(REQUEST)
    asyncio.run(storage.save_audit("from-an-earlier-run", "someone", _result(request)))

    assert owner.delete("/api/audits/from-an-earlier-run").status_code == 404
    assert owner.get("/api/audits/from-an-earlier-run").status_code == 200


def test_the_owner_reads_the_history_of_a_site(owner: TestClient) -> None:
    first, second = _start(owner), _start(owner)

    assert _history_ids(owner) == [first, second]


def test_the_history_takes_the_host_in_any_spelling_of_the_site(
    owner: TestClient,
) -> None:
    _start(owner)

    assert owner.get("/api/sites/WWW.Example.com./history").status_code == 200
    assert owner.get("/api/sites/not a host/history").status_code == 404


def test_someone_elses_history_cannot_be_read_and_looks_like_a_missing_one(
    app: FastAPI, owner: TestClient, stranger: TestClient
) -> None:
    _start(owner)
    missing = stranger.get("/api/sites/never-audited.test/history")

    for other in (stranger, _visitor(app)):
        refused = other.get("/api/sites/example.com/history")

        assert (refused.status_code, refused.json()) == (404, missing.json())


def test_a_visitors_audits_are_in_nobodys_history(app: FastAPI) -> None:
    visitor = _visitor(app)
    _start(visitor)

    assert visitor.get("/api/sites/example.com/history").status_code == 404


def test_deleting_the_account_needs_a_session(app: FastAPI) -> None:
    assert _visitor(app).delete("/api/account").status_code == 401


def test_deleting_the_account_removes_its_audits_and_ends_its_sessions(
    app: FastAPI, owner: TestClient, storage: MemoryStorage
) -> None:
    audit_id = _start(owner)
    elsewhere = _visitor(app)  # the same account, signed in on another device
    account = {"email": OWNER, "password": PASSWORD}
    assert elsewhere.post("/auth/login", json=account).status_code == 200

    assert owner.delete("/api/account").status_code == 204

    assert owner.get(f"/api/audits/{audit_id}").status_code == 404
    assert owner.delete("/api/account").status_code == 401
    assert elsewhere.delete("/api/account").status_code == 401
    assert _visitor(app).post("/auth/login", json=account).status_code == 401
    assert asyncio.run(storage.get_user_by_email(OWNER)) is None


def _restarted(storage: MemoryStorage, client: TestClient) -> TestClient:
    """The same storage and session cookie in a new process."""
    app = FastAPI()
    add_auth(app, storage)
    add_api(app, InstantAudits(storage), storage, AuditEvents())
    again = _visitor(app)
    again.cookies.update(client.cookies)
    return again


def test_after_a_restart_the_owner_still_reads_the_history_and_deletes_the_audit(
    owner: TestClient, stranger: TestClient, storage: MemoryStorage
) -> None:
    audit_id = _start(owner)
    later, other = _restarted(storage, owner), _restarted(storage, stranger)

    assert other.get("/api/sites/example.com/history").status_code == 404
    assert other.delete(f"/api/audits/{audit_id}").status_code == 404
    assert _history_ids(later) == [audit_id]
    assert later.delete(f"/api/audits/{audit_id}").status_code == 204
    assert asyncio.run(storage.get_audit(audit_id)) is None


def test_after_a_restart_deleting_the_account_still_removes_its_audits(
    owner: TestClient, stranger: TestClient, storage: MemoryStorage
) -> None:
    audit_id, kept = _start(owner), _start(stranger)

    assert _restarted(storage, owner).delete("/api/account").status_code == 204

    assert asyncio.run(storage.get_audit(audit_id)) is None
    assert asyncio.run(storage.get_audit(kept)) is not None


def test_deleting_the_account_leaves_other_accounts_alone(
    owner: TestClient, stranger: TestClient
) -> None:
    kept = _start(stranger)

    assert owner.delete("/api/account").status_code == 204

    assert stranger.get(f"/api/audits/{kept}").status_code == 200
    assert stranger.get("/api/sites/example.com/history").status_code == 200


def test_the_address_of_a_deleted_account_can_register_again(
    app: FastAPI, owner: TestClient, storage: MemoryStorage
) -> None:
    assert owner.delete("/api/account").status_code == 204

    again = _member(app, storage, OWNER)

    assert again.get("/api/sites/example.com/history").status_code == 404


def test_an_account_with_a_running_audit_is_not_deleted_yet(
    owner: TestClient, audits: InstantAudits
) -> None:
    audits.running = True
    _start(owner)

    assert owner.delete("/api/account").status_code == 409
    assert owner.delete("/api/account").status_code == 409  # still signed in


def test_another_site_cannot_delete_the_account_or_an_audit(owner: TestClient) -> None:
    audit_id = _start(owner)
    foreign = {"Origin": "https://evil.example"}

    assert owner.delete("/api/account", headers=foreign).status_code == 403
    assert owner.delete(f"/api/audits/{audit_id}", headers=foreign).status_code == 403
    assert owner.get(f"/api/audits/{audit_id}").status_code == 200
