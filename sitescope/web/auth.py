"""Accounts with an e-mail address and a password: register, sign in, sign out.

Passwords are stored as Argon2id hashes. A session lives in the storage and the
browser holds only its random id, in an HttpOnly, Secure, SameSite=Lax cookie.
Every request passes the guard added here: it finds the session's user, refuses
state-changing requests from another origin and keeps unverified accounts from
starting audits.
"""

import asyncio
import re
import secrets
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import Field
from starlette.types import ASGIApp, Receive, Scope, Send

from sitescope.core.models import Model
from sitescope.ports.storage import Session, Storage, User

SESSION_COOKIE = "sitescope_session"

_UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
# The requests that start an audit: the home page form and the API.
_AUDIT_STARTS = {"/", "/api/audits"}
_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
# Bounds the work one request can ask of the hasher.
_MAX_PASSWORD_LENGTH = 1024

_hasher = PasswordHasher()  # Argon2id with the library's recommended parameters
# Unknown addresses are checked against this, so they take as long as known ones.
_DUMMY_HASH = _hasher.hash(secrets.token_urlsafe())


@dataclass(frozen=True)
class AuthLimits:
    """Limits of the account endpoints.

    TODO: the architecture document names these limits without values; the
    numbers below are placeholders until the team decides them and they move
    to the settings.
    """

    login_attempts: int = 5  # wrong passwords per account and address in the window
    login_window: timedelta = timedelta(minutes=15)
    registrations_per_ip: int = 3
    registration_window: timedelta = timedelta(hours=1)
    session_lifetime: timedelta = timedelta(days=7)
    min_password_length: int = 8


class Attempts:
    """Times of counted events per key, for the sign-in and registration limits.

    shortcut: lives in this process, so a restart forgets the counts and keys
    nobody returns to are never dropped; move to the database once the storage
    has a table for request counters.
    """

    def __init__(self) -> None:
        self._times: dict[str, list[datetime]] = {}

    def count(self, key: str, since: datetime) -> int:
        recent = [at for at in self._times.get(key, []) if at >= since]
        if recent:
            self._times[key] = recent
        else:
            self._times.pop(key, None)
        return len(recent)

    def add(self, key: str, at: datetime) -> None:
        self._times.setdefault(key, []).append(at)

    def clear(self, key: str) -> None:
        self._times.pop(key, None)


class Credentials(Model):
    email: str = Field(max_length=254)
    password: str = Field(max_length=_MAX_PASSWORD_LENGTH)


class Registration(Credentials):
    display_name: str = Field(default="", max_length=100)


def current_user(request: Request) -> User | None:
    """The signed-in user of this request; None for a visitor."""
    user: User | None = getattr(request.state, "user", None)
    return user


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _client_address(request: Request) -> str:
    # Behind a proxy this is the visitor only when the server is started to
    # trust the proxy's forwarded headers; they are not read here, a client can
    # write them itself.
    return request.client.host if request.client else "unknown"


def _matches(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def _host_of(origin: str) -> str | None:
    try:
        return urlsplit(origin).netloc
    except ValueError:  # not an address at all
        return None


def _refusal(status: int, detail: str) -> JSONResponse:
    return JSONResponse({"detail": detail}, status_code=status)


def add_auth(
    app: FastAPI,
    storage: Storage,
    *,
    limits: AuthLimits | None = None,
    attempts: Attempts | None = None,
    now: Callable[[], datetime] = _utc_now,
) -> None:
    """Add the account endpoints and the request guard to the application."""
    limits = limits or AuthLimits()
    attempts = attempts or Attempts()

    async def session_user(request: Request) -> User | None:
        session_id = request.cookies.get(SESSION_COOKIE)
        session = await storage.get_session(session_id) if session_id else None
        if session is None:
            return None
        if session.expires_at <= now():
            await storage.delete_session(session.id)
            return None
        return await storage.get_user(session.user_id)

    def guard(inner: ASGIApp) -> ASGIApp:
        # Plain ASGI, so the event stream passes through untouched.
        async def guarded(scope: Scope, receive: Receive, send: Send) -> None:
            if scope["type"] != "http":
                await inner(scope, receive, send)
                return
            request = Request(scope)
            unsafe = request.method in _UNSAFE_METHODS
            origin = request.headers.get("origin")
            # Browsers send Origin with every cross-site write; a client without
            # one is not a browser and carries no visitor's cookie. Only the
            # host is compared: behind a TLS proxy the server sees plain http.
            if (
                unsafe
                and origin is not None
                and _host_of(origin) != request.headers.get("host")
            ):
                await _refusal(403, "İstek başka bir siteden geldi.")(
                    scope, receive, send
                )
                return
            user = await session_user(request)
            if (
                unsafe
                and user is not None
                and not user.email_verified
                # The router ignores the server's root path, so the guard does too.
                and request.url.path.removeprefix(scope.get("root_path", ""))
                in _AUDIT_STARTS
            ):
                await _refusal(
                    403, "Denetim başlatmak için önce e-posta adresinizi doğrulayın."
                )(scope, receive, send)
                return
            request.state.user = user
            await inner(scope, receive, send)

        return guarded

    app.add_middleware(guard)

    @app.post("/auth/register", status_code=201)
    async def register(body: Registration, request: Request) -> dict[str, str]:
        email = body.email.strip().lower()
        if not _EMAIL.fullmatch(email):
            raise HTTPException(422, "E-posta adresi geçersiz.")
        if len(body.password) < limits.min_password_length:
            raise HTTPException(
                422, f"Şifre en az {limits.min_password_length} karakter olmalı."
            )
        key = f"register:{_client_address(request)}"
        if attempts.count(key, now() - limits.registration_window) >= (
            limits.registrations_per_ip
        ):
            raise HTTPException(429, "Çok fazla kayıt denemesi. Daha sonra deneyin.")
        attempts.add(key, now())
        # Hashed before the lookup, so a known address takes as long as a new one.
        password_hash = await asyncio.to_thread(_hasher.hash, body.password)
        if await storage.get_user_by_email(email) is None:
            await storage.save_user(
                User(
                    id=str(uuid.uuid4()),
                    email=email,
                    display_name=body.display_name.strip() or email.split("@")[0],
                    password_hash=password_hash,
                )
            )
        # The same answer for a known address: it must not tell who has an account.
        return {
            "detail": "Kayıt alındı. Denetim başlatmak için e-postanızı doğrulayın."
        }

    @app.post("/auth/login")
    async def login(
        body: Credentials, request: Request, response: Response
    ) -> dict[str, str]:
        email = body.email.strip().lower()
        key = f"login:{email}|{_client_address(request)}"
        if attempts.count(key, now() - limits.login_window) >= limits.login_attempts:
            raise HTTPException(429, "Çok fazla giriş denemesi. Daha sonra deneyin.")
        # Counted before the first await, so parallel guesses cannot all slip
        # past the check; a correct password clears the count again.
        attempts.add(key, now())
        user = await storage.get_user_by_email(email)
        known = user.password_hash if user else None
        matches = await asyncio.to_thread(_matches, known or _DUMMY_HASH, body.password)
        if user is None or known is None or not matches:
            raise HTTPException(401, "E-posta ya da şifre hatalı.")
        attempts.clear(key)
        # A new id at every sign-in: an id planted beforehand never becomes a session.
        session = Session(
            id=secrets.token_urlsafe(32),
            user_id=user.id,
            expires_at=now() + limits.session_lifetime,
        )
        await storage.save_session(session)
        response.set_cookie(
            SESSION_COOKIE,
            session.id,
            max_age=int(limits.session_lifetime.total_seconds()),
            httponly=True,
            secure=True,
            samesite="lax",
        )
        return {"display_name": user.display_name}

    @app.post("/auth/logout", status_code=204)
    async def logout(request: Request) -> Response:
        session_id = request.cookies.get(SESSION_COOKIE)
        if session_id:
            await storage.delete_session(session_id)
        response = Response(status_code=204)
        response.delete_cookie(
            SESSION_COOKIE, httponly=True, secure=True, samesite="lax"
        )
        return response
