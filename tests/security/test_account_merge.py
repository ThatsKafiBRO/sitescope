"""Scenario: an account is taken over through the provider sign-in.

Threat (architecture, "Güvenlik ve kotalar", row "Sağlayıcıyla giriş": session
takeover). A provider sign-in joins the account that already has the same
address, so the join is the way in for an attacker: by registering the victim's
address before the victim comes, by showing a provider account with the victim's
address that nobody proved, or by handing the victim a sign-in the attacker
started. Each is played from the first request to the last against the whole
application; the provider is faked with respx.
"""

from urllib.parse import parse_qs, urlsplit

import httpx2
import respx
from conftest import (
    HISTORY,
    PASSWORD,
    PUBLIC_URL,
    VICTIM,
    browser,
    register,
    start_audit,
    stored_user,
)
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sitescope.adapters.storage import MemoryStorage
from sitescope.web.auth import SESSION_COOKIE

ATTACKER_PASSWORD = "chosen by the attacker"


def _fake_github(
    mock: respx.MockRouter, *, subject: int, email: str, verified: bool
) -> None:
    mock.post("https://github.com/login/oauth/access_token").respond(
        json={"access_token": "provider-token", "token_type": "bearer"}
    )
    mock.get("https://api.github.com/user").respond(
        json={"id": subject, "login": "someone", "name": "Some One"}
    )
    mock.get("https://api.github.com/user/emails").respond(
        json=[{"email": email, "primary": True, "verified": verified}]
    )


def _provider_sign_in(client: TestClient) -> httpx2.Response:
    started = client.get("/auth/github")
    assert started.status_code == 302
    state = parse_qs(urlsplit(started.headers["location"]).query)["state"][0]
    return client.get("/auth/github/callback", params={"code": "c", "state": state})


# --- Threat row "Sağlayıcıyla giriş": the address was registered before its owner came ---


def test_attacker_who_registered_the_victims_address_first_is_locked_out_by_the_merge(
    app: FastAPI, storage: MemoryStorage, respx_mock: respx.MockRouter
) -> None:
    # The attacker opens an account with the victim's address and stays signed in,
    # waiting for the victim to arrive and fill it. The address is never verified.
    attacker = register(app, storage, verified=False, password=ATTACKER_PASSWORD)
    waiting_account = stored_user(storage)
    assert attacker.delete("/api/account", headers={"Origin": "null"}).status_code == (
        403
    )  # signed in: the request got as far as the origin check
    _fake_github(respx_mock, subject=1, email=VICTIM, verified=True)

    # The victim signs in with the provider, which proved the address.
    victim = browser(app)
    response = _provider_sign_in(victim)

    assert response.status_code == 303
    assert response.headers["location"] == f"{PUBLIC_URL}/"
    merged = stored_user(storage)
    assert merged.id == waiting_account.id  # joined, no second account for the address
    assert merged.email_verified is True
    assert merged.password_hash is None  # the attacker's password is gone
    audit_id = start_audit(victim)
    assert [entry["id"] for entry in victim.get(HISTORY).json()] == [audit_id]

    # The session the attacker kept open ended with the password.
    assert attacker.get(HISTORY).status_code == 404
    assert attacker.delete(f"/api/audits/{audit_id}").status_code == 404
    assert attacker.delete("/api/account").status_code == 401
    # And the password opens no new one.
    again = browser(app).post(
        "/auth/login", json={"email": VICTIM, "password": ATTACKER_PASSWORD}
    )
    assert again.status_code == 401
    assert SESSION_COOKIE not in again.cookies
    # The victim lost nothing.
    assert victim.get(HISTORY).status_code == 200
    assert stored_user(storage) == merged


def test_victim_comes_back_through_the_provider_after_the_merge(
    app: FastAPI, storage: MemoryStorage, respx_mock: respx.MockRouter
) -> None:
    register(app, storage, verified=False, password=ATTACKER_PASSWORD)
    _fake_github(respx_mock, subject=1, email=VICTIM, verified=True)
    first = browser(app)
    assert _provider_sign_in(first).status_code == 303
    audit_id = start_audit(first)

    second = browser(app)  # another device, later
    assert _provider_sign_in(second).status_code == 303

    assert [entry["id"] for entry in second.get(HISTORY).json()] == [audit_id]


# --- Threat row "Sağlayıcıyla giriş": a provider account with an address nobody proved ---


def test_provider_account_with_the_victims_unproven_address_does_not_join_the_account(
    app: FastAPI, storage: MemoryStorage, respx_mock: respx.MockRouter
) -> None:
    victim = register(app, storage, verified=True)
    audit_id = start_audit(victim)
    before = stored_user(storage)
    # Anyone can type any address at a provider; this one was never confirmed there.
    _fake_github(respx_mock, subject=666, email=VICTIM, verified=False)

    attacker = browser(app)
    response = _provider_sign_in(attacker)

    assert response.status_code == 403
    assert SESSION_COOKIE not in response.cookies
    assert attacker.get(HISTORY).status_code == 404
    assert attacker.delete(f"/api/audits/{audit_id}").status_code == 404
    assert attacker.delete("/api/account").status_code == 401
    assert stored_user(storage) == before
    # The victim's password and session still work.
    assert victim.get(HISTORY).status_code == 200
    account = {"email": VICTIM, "password": PASSWORD}
    assert browser(app).post("/auth/login", json=account).status_code == 200


def test_owner_of_a_verified_account_joins_it_and_keeps_password_and_history(
    app: FastAPI, storage: MemoryStorage, respx_mock: respx.MockRouter
) -> None:
    # The honest case next to the attacks: the merge itself has to work.
    with_password = register(app, storage, verified=True)
    audit_id = start_audit(with_password)
    before = stored_user(storage)
    _fake_github(respx_mock, subject=1, email=VICTIM.upper(), verified=True)

    with_provider = browser(app)
    assert _provider_sign_in(with_provider).status_code == 303

    assert stored_user(storage) == before  # same account, password kept
    assert [entry["id"] for entry in with_provider.get(HISTORY).json()] == [audit_id]
    assert with_password.get(HISTORY).status_code == 200


# --- Threat row "Sağlayıcıyla giriş": a sign-in the attacker started (state check) ---


def test_sign_in_the_attacker_started_cannot_be_finished_in_the_victims_browser(
    app: FastAPI, storage: MemoryStorage, respx_mock: respx.MockRouter
) -> None:
    # No provider route is faked: a request to the provider would fail the test.
    attacker = browser(app)
    started = attacker.get("/auth/github")
    state = parse_qs(urlsplit(started.headers["location"]).query)["state"][0]

    # The attacker sends the victim a link to the callback with their own code and state.
    victim = browser(app)
    response = victim.get(
        "/auth/github/callback", params={"code": "attackers-code", "state": state}
    )

    assert response.status_code == 400
    assert SESSION_COOKIE not in response.cookies
    assert victim.delete("/api/account").status_code == 401  # signed in as nobody


# --- The honest case after a deletion: the provider link must not lead back to the emptied row ---


def test_provider_user_who_deleted_the_account_comes_back_to_a_new_verified_one(
    app: FastAPI, storage: MemoryStorage, respx_mock: respx.MockRouter
) -> None:
    _fake_github(respx_mock, subject=7, email=VICTIM, verified=True)
    first = browser(app)
    assert _provider_sign_in(first).status_code == 303
    deleted = stored_user(storage)
    start_audit(first)
    assert first.delete("/api/account").status_code == 204

    again = browser(app)
    assert _provider_sign_in(again).status_code == 303

    reopened = stored_user(storage)  # the address is in use again
    assert reopened.id != deleted.id
    assert reopened.email_verified is True
    audit_id = start_audit(again)  # 202: the new account can audit
    assert [entry["id"] for entry in again.get(HISTORY).json()] == [audit_id]
