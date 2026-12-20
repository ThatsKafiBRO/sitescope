"""Sign in with GitHub or Google; the providers are faked with respx."""

import asyncio
from datetime import UTC, datetime
from typing import Any, NoReturn
from urllib.parse import parse_qs, urlsplit

import httpx2
import pytest
import respx
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from sitescope.adapters.storage import MemoryStorage
from sitescope.ports.storage import User
from sitescope.web.auth import (
    OAUTH_STATE_COOKIE,
    SESSION_COOKIE,
    OAuthApp,
    add_auth,
    current_user,
)

ORIGIN = "https://testserver"
PUBLIC_URL = "https://sitescope.example"
EMAIL = "ada@example.test"
PASSWORD = "correct horse battery"
ACCOUNT = {"email": EMAIL, "password": PASSWORD}
ACCESS_TOKEN = "provider-access-token"
APPS = {
    "github": OAuthApp(client_id="github-id", client_secret="github-secret"),
    "google": OAuthApp(client_id="google-id", client_secret="google-secret"),
}


@pytest.fixture
def storage() -> MemoryStorage:
    return MemoryStorage()


@pytest.fixture
def client(storage: MemoryStorage) -> TestClient:
    app = FastAPI()

    @app.get("/whoami")
    async def whoami(request: Request) -> dict[str, str | None]:
        user = current_user(request)
        return {"email": user.email if user else None}

    add_auth(
        app,
        storage,
        now=lambda: datetime(2026, 12, 1, 12, 0, tzinfo=UTC),
        providers=APPS,
        public_url=PUBLIC_URL,
    )
    # The cookies are Secure, so the client has to speak https to send them back.
    return TestClient(app, base_url=ORIGIN, follow_redirects=False)


def _fake_github(
    mock: respx.MockRouter, *, verified: bool = True, user_id: int = 4242
) -> None:
    mock.post("https://github.com/login/oauth/access_token").respond(
        json={"access_token": ACCESS_TOKEN, "token_type": "bearer"}
    )
    mock.get("https://api.github.com/user").respond(
        json={"id": user_id, "login": "ada", "name": "Ada Lovelace"}
    )
    mock.get("https://api.github.com/user/emails").respond(
        json=[
            {"email": "old@example.test", "primary": False, "verified": True},
            {"email": "Ada@Example.Test", "primary": True, "verified": verified},
        ]
    )


def _fake_google(mock: respx.MockRouter, *, verified: bool = True) -> None:
    mock.post("https://oauth2.googleapis.com/token").respond(
        json={"access_token": ACCESS_TOKEN, "token_type": "Bearer"}
    )
    mock.get("https://openidconnect.googleapis.com/v1/userinfo").respond(
        json={"sub": "google-sub-1", "email": EMAIL, "email_verified": verified}
    )


def _start(client: TestClient, provider: str) -> dict[str, list[str]]:
    response = client.get(f"/auth/{provider}")
    assert response.status_code == 302
    return parse_qs(urlsplit(response.headers["location"]).query)


def _sign_in(client: TestClient, provider: str = "github") -> httpx2.Response:
    state = _start(client, provider)["state"][0]
    return client.get(
        f"/auth/{provider}/callback", params={"code": "a-code", "state": state}
    )


def _user(storage: MemoryStorage) -> User | None:
    return asyncio.run(storage.get_user_by_email(EMAIL))


def _stored(storage: MemoryStorage) -> User:
    user = _user(storage)
    assert user is not None
    return user


def _register(client: TestClient, storage: MemoryStorage, *, verified: bool) -> User:
    assert client.post("/auth/register", json=ACCOUNT).status_code == 201
    user = _stored(storage).model_copy(update={"email_verified": verified})
    asyncio.run(storage.save_user(user))
    return user


@pytest.mark.parametrize(
    ("provider", "host", "client_id", "scope"),
    [
        ("github", "github.com", "github-id", "user:email"),
        ("google", "accounts.google.com", "google-id", "openid email"),
    ],
)
def test_start_sends_the_visitor_to_the_provider_asking_only_identity_and_email(
    client: TestClient, provider: str, host: str, client_id: str, scope: str
) -> None:
    response = client.get(f"/auth/{provider}")

    assert response.status_code == 302
    target = urlsplit(response.headers["location"])
    query = parse_qs(target.query)
    assert (target.scheme, target.netloc) == ("https", host)
    assert query["client_id"] == [client_id]
    assert query["scope"] == [scope]
    assert query["response_type"] == ["code"]
    # Built from the configured address, never from the request's Host header.
    assert query["redirect_uri"] == [f"{PUBLIC_URL}/auth/{provider}/callback"]


def test_start_keeps_the_state_in_a_guarded_cookie(client: TestClient) -> None:
    response = client.get("/auth/github")

    state = parse_qs(urlsplit(response.headers["location"]).query)["state"][0]
    assert len(state) >= 30
    assert state in response.cookies[OAUTH_STATE_COOKIE]
    flags = response.headers["set-cookie"].lower()
    assert "httponly" in flags
    assert "secure" in flags
    assert "samesite=lax" in flags


def test_each_start_gets_a_new_state(client: TestClient) -> None:
    assert _start(client, "github")["state"] != _start(client, "github")["state"]


def test_callback_with_another_state_is_refused(
    client: TestClient, storage: MemoryStorage, respx_mock: respx.MockRouter
) -> None:
    _start(client, "github")

    # No provider route is faked: a request to the provider would fail the test.
    response = client.get(
        "/auth/github/callback", params={"code": "a-code", "state": "forged"}
    )

    assert response.status_code == 400
    assert SESSION_COOKIE not in response.cookies
    assert _user(storage) is None
    assert client.get("/whoami").json() == {"email": None}


def test_callback_without_a_started_sign_in_is_refused(
    client: TestClient, storage: MemoryStorage, respx_mock: respx.MockRouter
) -> None:
    response = client.get(
        "/auth/github/callback", params={"code": "a-code", "state": "anything"}
    )

    assert response.status_code == 400
    assert _user(storage) is None


def test_state_of_one_provider_is_refused_by_the_other(
    client: TestClient, storage: MemoryStorage, respx_mock: respx.MockRouter
) -> None:
    state = _start(client, "github")["state"][0]

    response = client.get(
        "/auth/google/callback", params={"code": "a-code", "state": state}
    )

    assert response.status_code == 400
    assert _user(storage) is None


def test_state_cookie_is_dropped_after_the_sign_in(
    client: TestClient, respx_mock: respx.MockRouter
) -> None:
    _fake_github(respx_mock)
    state = _start(client, "github")["state"][0]
    params = {"code": "a-code", "state": state}
    assert client.get("/auth/github/callback", params=params).status_code == 303

    assert client.get("/auth/github/callback", params=params).status_code == 400


def test_callback_the_visitor_refused_at_the_provider_is_refused(
    client: TestClient, storage: MemoryStorage, respx_mock: respx.MockRouter
) -> None:
    state = _start(client, "github")["state"][0]

    response = client.get(
        "/auth/github/callback", params={"error": "access_denied", "state": state}
    )

    assert response.status_code == 400
    assert _user(storage) is None


def test_new_verified_address_opens_a_verified_account_without_a_password(
    client: TestClient, storage: MemoryStorage, respx_mock: respx.MockRouter
) -> None:
    _fake_github(respx_mock)

    response = _sign_in(client)

    assert response.status_code == 303
    assert response.headers["location"] == f"{PUBLIC_URL}/"
    user = _stored(storage)
    assert user.email == EMAIL  # the primary address, in lower case
    assert user.email_verified is True
    assert user.password_hash is None
    assert user.display_name == "Ada Lovelace"
    session = asyncio.run(storage.get_session(response.cookies[SESSION_COOKIE]))
    assert session is not None
    assert session.user_id == user.id
    flags = response.headers["set-cookie"].lower()
    assert "httponly" in flags
    assert "secure" in flags
    assert client.get("/whoami").json() == {"email": EMAIL}


def test_google_sign_in_opens_an_account(
    client: TestClient, storage: MemoryStorage, respx_mock: respx.MockRouter
) -> None:
    _fake_google(respx_mock)

    response = _sign_in(client, "google")

    assert response.status_code == 303
    assert _stored(storage).email_verified is True
    assert client.get("/whoami").json() == {"email": EMAIL}


def test_provider_token_is_sent_to_the_provider_and_kept_nowhere(
    client: TestClient, storage: MemoryStorage, respx_mock: respx.MockRouter
) -> None:
    _fake_github(respx_mock)

    response = _sign_in(client)

    token_request = respx_mock.calls[0].request
    assert token_request.headers["accept"] == "application/json"
    sent = parse_qs(token_request.content.decode())
    assert sent["client_id"] == ["github-id"]
    assert sent["client_secret"] == ["github-secret"]
    assert sent["code"] == ["a-code"]
    assert sent["redirect_uri"] == [f"{PUBLIC_URL}/auth/github/callback"]
    profile_request = respx_mock.calls[-1].request
    assert profile_request.headers["authorization"] == f"Bearer {ACCESS_TOKEN}"
    kept: dict[str, Any] = vars(storage)
    assert ACCESS_TOKEN not in repr(kept)
    assert ACCESS_TOKEN not in str(response.headers)


def test_verified_account_with_the_same_address_gets_the_identity_and_keeps_its_password(
    client: TestClient, storage: MemoryStorage, respx_mock: respx.MockRouter
) -> None:
    original = _register(client, storage, verified=True)
    _fake_github(respx_mock)

    assert _sign_in(client).status_code == 303

    assert _stored(storage) == original  # same account, nothing rewritten
    assert client.get("/whoami").json() == {"email": EMAIL}
    assert client.post("/auth/login", json=ACCOUNT).status_code == 200


def test_unverified_account_with_the_same_address_loses_its_old_password(
    client: TestClient, storage: MemoryStorage, respx_mock: respx.MockRouter
) -> None:
    # Somebody registered the address before its owner came, and is signed in.
    original = _register(client, storage, verified=False)
    squatter = TestClient(client.app, base_url=ORIGIN)
    assert squatter.post("/auth/login", json=ACCOUNT).status_code == 200
    assert squatter.get("/whoami").json() == {"email": EMAIL}
    _fake_github(respx_mock)

    assert _sign_in(client).status_code == 303

    user = _stored(storage)
    assert user.id == original.id
    assert user.password_hash is None
    assert user.email_verified is True
    assert client.get("/whoami").json() == {"email": EMAIL}
    assert squatter.post("/auth/login", json=ACCOUNT).status_code == 401
    # The session opened with the old password ended too.
    assert squatter.get("/whoami").json() == {"email": None}


@pytest.mark.parametrize("provider", ["github", "google"])
def test_unverified_provider_address_is_not_merged_into_the_account(
    client: TestClient,
    storage: MemoryStorage,
    respx_mock: respx.MockRouter,
    provider: str,
) -> None:
    original = _register(client, storage, verified=True)
    if provider == "github":
        _fake_github(respx_mock, verified=False)
    else:
        _fake_google(respx_mock, verified=False)

    response = _sign_in(client, provider)

    assert response.status_code == 403
    assert SESSION_COOKIE not in response.cookies
    assert _stored(storage) == original
    assert client.get("/whoami").json() == {"email": None}


def test_unverified_provider_address_opens_no_account(
    client: TestClient, storage: MemoryStorage, respx_mock: respx.MockRouter
) -> None:
    _fake_github(respx_mock, verified=False)

    assert _sign_in(client).status_code == 403
    assert _user(storage) is None


def test_another_provider_account_with_the_same_address_signs_in_to_the_same_account(
    client: TestClient, storage: MemoryStorage, respx_mock: respx.MockRouter
) -> None:
    _fake_github(respx_mock)
    _fake_google(respx_mock)
    assert _sign_in(client, "github").status_code == 303
    first = _stored(storage)

    assert _sign_in(client, "google").status_code == 303

    assert _stored(storage) == first


def test_known_identity_signs_in_even_after_the_account_changed_its_address(
    client: TestClient, storage: MemoryStorage, respx_mock: respx.MockRouter
) -> None:
    _fake_github(respx_mock)
    assert _sign_in(client).status_code == 303
    moved = _stored(storage).model_copy(update={"email": "moved@example.test"})
    asyncio.run(storage.save_user(moved))

    assert _sign_in(client).status_code == 303

    assert client.get("/whoami").json() == {"email": "moved@example.test"}
    assert _user(storage) is None  # no second account for the provider's address


def test_provider_failure_signs_nobody_in(
    client: TestClient, storage: MemoryStorage, respx_mock: respx.MockRouter
) -> None:
    respx_mock.post("https://github.com/login/oauth/access_token").respond(
        json={"error": "bad_verification_code"}
    )

    response = _sign_in(client)

    assert response.status_code == 502
    assert SESSION_COOKIE not in response.cookies
    assert _user(storage) is None


@pytest.mark.parametrize(
    "failure", [httpx2.ConnectError("refused"), httpx2.ReadTimeout("slow")]
)
def test_provider_that_cannot_be_reached_signs_nobody_in(
    client: TestClient,
    storage: MemoryStorage,
    monkeypatch: pytest.MonkeyPatch,
    failure: httpx2.TransportError,
) -> None:
    async def unreachable(*args: object, **kwargs: object) -> NoReturn:
        raise failure

    # The sign-in client's own transport fails, with the error type it really raises.
    monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", unreachable)

    response = _sign_in(client)

    assert response.status_code == 502
    assert SESSION_COOKIE not in response.cookies
    assert _user(storage) is None


@pytest.mark.parametrize(
    "emails",
    [[], [{"email": EMAIL, "primary": False, "verified": True}], {"message": "no"}],
)
def test_provider_answer_without_a_primary_address_signs_nobody_in(
    client: TestClient,
    storage: MemoryStorage,
    respx_mock: respx.MockRouter,
    emails: Any,
) -> None:
    _fake_github(respx_mock)
    respx_mock.get("https://api.github.com/user/emails").respond(json=emails)

    assert _sign_in(client).status_code == 502
    assert _user(storage) is None


def test_provider_sign_in_needs_the_public_address(storage: MemoryStorage) -> None:
    with pytest.raises(ValueError, match="public address"):
        add_auth(FastAPI(), storage, providers=APPS)


def test_unknown_provider_is_refused_at_start_up(storage: MemoryStorage) -> None:
    with pytest.raises(ValueError, match="gitlab"):
        add_auth(
            FastAPI(),
            storage,
            providers={"gitlab": OAuthApp(client_id="x", client_secret="y")},
            public_url=PUBLIC_URL,
        )


def test_without_providers_there_is_no_provider_sign_in(storage: MemoryStorage) -> None:
    app = FastAPI()
    add_auth(app, storage)

    assert TestClient(app, base_url=ORIGIN).get("/auth/github").status_code == 404
