"""Scenario: somebody else uses a member's session.

Threat (architecture, "Güvenlik ve kotalar", row "Oturum"): the cookie is stolen,
or another site sends requests with it. The measures tried here: a server-side
session behind an HttpOnly, Secure, SameSite cookie, the origin check on
state-changing requests, and a sign-out that deletes the session on the server.
"""

import asyncio

import pytest
from conftest import (
    AUDIT,
    HISTORY,
    PASSWORD,
    VICTIM,
    browser,
    register,
    start_audit,
    stored_user,
)
from fastapi import FastAPI

from sitescope.adapters.storage import MemoryStorage
from sitescope.web.auth import SESSION_COOKIE

ACCOUNT = {"email": VICTIM, "password": PASSWORD}


def _cookie_attributes(set_cookie: str) -> set[str]:
    return {part.strip().lower() for part in set_cookie.split(";")[1:]}


# --- Threat row "Oturum": cookie theft ---


def test_session_cookie_is_closed_to_scripts_plain_http_and_other_sites(
    app: FastAPI, storage: MemoryStorage
) -> None:
    register(app, storage, verified=True)

    response = browser(app).post("/auth/login", json=ACCOUNT)

    (set_cookie,) = response.headers.get_list("set-cookie")
    assert set_cookie.startswith(f"{SESSION_COOKIE}=")
    assert {"httponly", "secure", "samesite=lax"} <= _cookie_attributes(set_cookie)
    # No Domain attribute: the cookie stays with this host, not its subdomains.
    assert not any(a.startswith("domain") for a in _cookie_attributes(set_cookie))


def test_cookie_holds_only_a_random_id_of_a_session_kept_on_the_server(
    app: FastAPI, storage: MemoryStorage
) -> None:
    register(app, storage, verified=True)
    user = stored_user(storage)

    first = browser(app).post("/auth/login", json=ACCOUNT).cookies[SESSION_COOKIE]
    second = browser(app).post("/auth/login", json=ACCOUNT).cookies[SESSION_COOKIE]

    assert first != second
    for session_id in (first, second):
        assert len(session_id) >= 40
        assert user.id not in session_id
        assert VICTIM not in session_id
        session = asyncio.run(storage.get_session(session_id))
        assert session is not None and session.user_id == user.id


def test_session_id_planted_before_the_sign_in_never_becomes_a_session(
    app: FastAPI, storage: MemoryStorage
) -> None:
    register(app, storage, verified=True)
    victim, attacker = browser(app), browser(app)
    planted = {"Cookie": f"{SESSION_COOKIE}=planted-by-the-attacker"}

    response = victim.post("/auth/login", json=ACCOUNT, headers=planted)

    assert response.status_code == 200
    assert response.cookies[SESSION_COOKIE] != "planted-by-the-attacker"
    assert asyncio.run(storage.get_session("planted-by-the-attacker")) is None
    attacker.cookies.set(SESSION_COOKIE, "planted-by-the-attacker")
    assert attacker.delete("/api/account").status_code == 401


def test_made_up_session_id_is_nobody(app: FastAPI, storage: MemoryStorage) -> None:
    victim = register(app, storage, verified=True)
    start_audit(victim)
    attacker = browser(app)
    attacker.cookies.set(SESSION_COOKIE, stored_user(storage).id)

    assert attacker.get(HISTORY).status_code == 404
    assert attacker.delete("/api/account").status_code == 401


# --- Threat row "Oturum": forged request from another site ---


@pytest.mark.parametrize(
    "origin",
    [
        "https://evil.example",
        "https://testserver.evil.example",
        "https://evil.testserver",  # a sibling host
        "https://testserver:8443",  # the same name on another port
        "null",  # a sandboxed frame or a local file
        "http://[",  # not an address at all
    ],
)
def test_request_another_site_sends_with_the_members_cookie_changes_nothing(
    app: FastAPI, storage: MemoryStorage, origin: str
) -> None:
    victim = register(app, storage, verified=True)
    audit_id = start_audit(victim)
    session_id = victim.cookies[SESSION_COOKIE]
    forged = {"Origin": origin}

    # The victim's browser attaches the cookie; the other site only chooses the request.
    refusals = [
        victim.delete(f"/api/audits/{audit_id}", headers=forged),
        victim.delete("/api/account", headers=forged),
        victim.post("/auth/logout", headers=forged),
        victim.post("/api/audits", json=AUDIT, headers=forged),
    ]

    assert [response.status_code for response in refusals] == [403] * 4
    assert asyncio.run(storage.get_session(session_id)) is not None
    assert stored_user(storage).email == VICTIM
    history = victim.get(HISTORY)
    assert [entry["id"] for entry in history.json()] == [audit_id]


def test_the_members_own_page_can_still_change_things(
    app: FastAPI, storage: MemoryStorage
) -> None:
    # Without this the test above would also pass with a guard that refuses everything.
    victim = register(app, storage, verified=True)
    audit_id = start_audit(victim)
    own = {"Origin": "https://testserver"}

    assert victim.delete(f"/api/audits/{audit_id}", headers=own).status_code == 204


# --- Threat row "Oturum": the session ends on the server at sign-out ---


def test_cookie_copied_before_the_sign_out_is_worth_nothing_after_it(
    app: FastAPI, storage: MemoryStorage
) -> None:
    victim = register(app, storage, verified=True)
    audit_id = start_audit(victim)
    stolen = victim.cookies[SESSION_COOKIE]
    thief = browser(app)
    thief.cookies.set(SESSION_COOKIE, stolen)
    assert (
        thief.get(HISTORY).status_code == 200
    )  # the copy works while the session lives

    response = victim.post("/auth/logout")

    assert response.status_code == 204
    (cleared,) = response.headers.get_list("set-cookie")
    assert cleared.startswith(f'{SESSION_COOKIE}="";')
    assert SESSION_COOKIE not in victim.cookies
    assert asyncio.run(storage.get_session(stolen)) is None
    assert thief.get(HISTORY).status_code == 404
    assert thief.delete(f"/api/audits/{audit_id}").status_code == 404
    assert thief.delete("/api/account").status_code == 401
    assert stored_user(storage).email == VICTIM


def test_sign_out_ends_only_the_session_of_that_browser(
    app: FastAPI, storage: MemoryStorage
) -> None:
    laptop = register(app, storage, verified=True)
    phone = browser(app)
    assert phone.post("/auth/login", json=ACCOUNT).status_code == 200
    start_audit(laptop)

    assert laptop.post("/auth/logout").status_code == 204

    assert laptop.get(HISTORY).status_code == 404
    assert phone.get(HISTORY).status_code == 200
