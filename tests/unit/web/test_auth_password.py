"""Register, sign in and sign out with an e-mail address and a password."""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from sitescope.adapters.storage import MemoryStorage
from sitescope.ports.storage import User
from sitescope.web.auth import SESSION_COOKIE, AuthLimits, add_auth, current_user

ORIGIN = "https://testserver"
EMAIL = "ada@example.test"
PASSWORD = "correct horse battery"
ACCOUNT = {"email": EMAIL, "password": PASSWORD}
LIMITS = AuthLimits(
    login_attempts=3,
    login_window=timedelta(minutes=10),
    registrations_per_ip=2,
    registration_window=timedelta(hours=1),
    session_lifetime=timedelta(days=1),
)


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def storage() -> MemoryStorage:
    return MemoryStorage()


@pytest.fixture
def client(storage: MemoryStorage, clock: Clock) -> TestClient:
    app = FastAPI()

    @app.get("/whoami")
    async def whoami(request: Request) -> dict[str, str | None]:
        user = current_user(request)
        return {"email": user.email if user else None}

    @app.post("/", status_code=202)
    @app.post("/api/audits", status_code=202)
    async def start_audit() -> dict[str, str]:
        return {"id": "started"}

    add_auth(app, storage, limits=LIMITS, now=clock)
    # The session cookie is Secure, so the client has to speak https to send it back.
    return TestClient(app, base_url=ORIGIN)


def _user(storage: MemoryStorage, email: str = EMAIL) -> User:
    user = asyncio.run(storage.get_user_by_email(email))
    assert user is not None
    return user


def _verify_email(storage: MemoryStorage) -> None:
    verified = _user(storage).model_copy(update={"email_verified": True})
    asyncio.run(storage.save_user(verified))


def _signed_in(client: TestClient) -> TestClient:
    assert client.post("/auth/register", json=ACCOUNT).status_code == 201
    assert client.post("/auth/login", json=ACCOUNT).status_code == 200
    return client


def test_registered_password_is_stored_only_as_an_argon2id_hash(
    client: TestClient, storage: MemoryStorage
) -> None:
    response = client.post("/auth/register", json=ACCOUNT)

    assert response.status_code == 201
    user = _user(storage)
    assert user.password_hash is not None
    assert user.password_hash.startswith("$argon2id$")
    assert PASSWORD not in user.model_dump_json()
    assert PASSWORD not in response.text
    assert user.email_verified is False
    assert user.access == "standard"


def test_registering_does_not_sign_in(client: TestClient) -> None:
    response = client.post("/auth/register", json=ACCOUNT)

    assert SESSION_COOKIE not in response.cookies


def test_email_is_stored_in_lower_case(
    client: TestClient, storage: MemoryStorage
) -> None:
    client.post("/auth/register", json={**ACCOUNT, "email": " Ada@Example.Test "})

    assert _user(storage).email == EMAIL
    assert client.post("/auth/login", json=ACCOUNT).status_code == 200


def test_registering_a_known_address_answers_the_same_and_keeps_the_account(
    client: TestClient, storage: MemoryStorage
) -> None:
    first = client.post("/auth/register", json=ACCOUNT)
    original = _user(storage)

    second = client.post("/auth/register", json={**ACCOUNT, "password": "another one"})

    assert (second.status_code, second.json()) == (first.status_code, first.json())
    assert _user(storage) == original


@pytest.mark.parametrize(
    "body",
    [
        {"email": "not-an-address", "password": PASSWORD},
        {"email": EMAIL, "password": "short"},
        {"email": EMAIL, "password": "x" * 2000},
        {"email": "a" * 250 + "@example.test", "password": PASSWORD},
    ],
)
def test_bad_address_or_password_is_refused(
    client: TestClient, storage: MemoryStorage, body: dict[str, str]
) -> None:
    assert client.post("/auth/register", json=body).status_code == 422
    assert asyncio.run(storage.get_user_by_email(EMAIL)) is None


def test_registrations_from_one_address_are_limited_until_the_window_passes(
    client: TestClient, storage: MemoryStorage, clock: Clock
) -> None:
    for number in range(LIMITS.registrations_per_ip):
        body = {"email": f"user{number}@example.test", "password": PASSWORD}
        assert client.post("/auth/register", json=body).status_code == 201

    refused = client.post("/auth/register", json=ACCOUNT)

    assert refused.status_code == 429
    assert asyncio.run(storage.get_user_by_email(EMAIL)) is None
    clock.now += LIMITS.registration_window + timedelta(seconds=1)
    assert client.post("/auth/register", json=ACCOUNT).status_code == 201


def test_sign_in_opens_a_server_side_session_behind_a_guarded_cookie(
    client: TestClient, storage: MemoryStorage, clock: Clock
) -> None:
    client.post("/auth/register", json=ACCOUNT)

    response = client.post("/auth/login", json=ACCOUNT)

    assert response.status_code == 200
    session = asyncio.run(storage.get_session(response.cookies[SESSION_COOKIE]))
    assert session is not None
    assert session.user_id == _user(storage).id
    assert session.expires_at == clock.now + LIMITS.session_lifetime
    flags = response.headers["set-cookie"].lower()
    assert "httponly" in flags
    assert "secure" in flags
    assert "samesite=lax" in flags
    assert client.get("/whoami").json() == {"email": EMAIL}


def test_each_sign_in_gets_a_new_session_id(client: TestClient) -> None:
    client.post("/auth/register", json=ACCOUNT)

    first = client.post("/auth/login", json=ACCOUNT).cookies[SESSION_COOKIE]
    second = client.post("/auth/login", json=ACCOUNT).cookies[SESSION_COOKIE]

    assert first != second


def test_wrong_password_and_unknown_address_get_the_same_refusal(
    client: TestClient,
) -> None:
    client.post("/auth/register", json=ACCOUNT)

    wrong = client.post("/auth/login", json={**ACCOUNT, "password": "wrong password"})
    unknown = client.post(
        "/auth/login", json={"email": "nobody@example.test", "password": PASSWORD}
    )

    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()
    assert SESSION_COOKIE not in wrong.cookies
    assert client.get("/whoami").json() == {"email": None}


def test_account_without_a_password_cannot_sign_in_with_one(
    client: TestClient, storage: MemoryStorage
) -> None:
    asyncio.run(storage.save_user(User(id="u1", email=EMAIL, display_name="Ada")))

    assert client.post("/auth/login", json=ACCOUNT).status_code == 401


def test_wrong_attempts_are_limited_until_the_window_passes(
    client: TestClient, clock: Clock
) -> None:
    client.post("/auth/register", json=ACCOUNT)
    for _ in range(LIMITS.login_attempts):
        wrong = client.post("/auth/login", json={**ACCOUNT, "password": "a guess"})
        assert wrong.status_code == 401

    # Even the right password is refused now: the limit must not confirm a guess.
    assert client.post("/auth/login", json=ACCOUNT).status_code == 429
    clock.now += LIMITS.login_window + timedelta(seconds=1)
    assert client.post("/auth/login", json=ACCOUNT).status_code == 200


def test_attempt_limit_counts_each_account_on_its_own(client: TestClient) -> None:
    client.post("/auth/register", json=ACCOUNT)
    for _ in range(LIMITS.login_attempts):
        client.post(
            "/auth/login", json={"email": "other@example.test", "password": "a guess"}
        )

    assert client.post("/auth/login", json=ACCOUNT).status_code == 200


def test_sign_out_deletes_the_session_and_the_cookie(
    client: TestClient, storage: MemoryStorage
) -> None:
    session_id = _signed_in(client).cookies[SESSION_COOKIE]

    response = client.post("/auth/logout")

    assert response.status_code == 204
    assert asyncio.run(storage.get_session(session_id)) is None
    assert SESSION_COOKIE not in client.cookies
    assert client.get("/whoami").json() == {"email": None}


def test_expired_session_is_nobody_and_is_deleted(
    client: TestClient, storage: MemoryStorage, clock: Clock
) -> None:
    session_id = _signed_in(client).cookies[SESSION_COOKIE]

    clock.now += LIMITS.session_lifetime + timedelta(seconds=1)

    assert client.get("/whoami").json() == {"email": None}
    assert asyncio.run(storage.get_session(session_id)) is None


def test_unknown_session_cookie_is_nobody(client: TestClient) -> None:
    client.cookies.set(SESSION_COOKIE, "made-up")

    assert client.get("/whoami").json() == {"email": None}


@pytest.mark.parametrize("origin", ["https://evil.example", "null", "http://["])
def test_state_changing_request_from_another_origin_is_forbidden(
    client: TestClient, storage: MemoryStorage, origin: str
) -> None:
    response = client.post("/auth/register", json=ACCOUNT, headers={"Origin": origin})

    assert response.status_code == 403
    assert asyncio.run(storage.get_user_by_email(EMAIL)) is None


def test_other_origin_cannot_sign_a_user_out(
    client: TestClient, storage: MemoryStorage
) -> None:
    session_id = _signed_in(client).cookies[SESSION_COOKIE]

    response = client.post("/auth/logout", headers={"Origin": "https://evil.example"})

    assert response.status_code == 403
    assert asyncio.run(storage.get_session(session_id)) is not None


def test_same_origin_and_reads_from_anywhere_pass(client: TestClient) -> None:
    same = client.post("/auth/register", json=ACCOUNT, headers={"Origin": ORIGIN})
    read = client.get("/whoami", headers={"Origin": "https://evil.example"})

    assert same.status_code == 201
    assert read.status_code == 200


def test_unverified_account_cannot_start_an_audit(
    client: TestClient, storage: MemoryStorage
) -> None:
    _signed_in(client)

    assert client.post("/api/audits").status_code == 403
    assert client.post("/").status_code == 403
    _verify_email(storage)
    assert client.post("/api/audits").status_code == 202
    assert client.post("/").status_code == 202


def test_visitor_without_an_account_can_still_start_an_audit(
    client: TestClient,
) -> None:
    assert client.post("/api/audits").status_code == 202
