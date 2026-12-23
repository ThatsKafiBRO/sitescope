"""Accounts with an e-mail address and a password: register, sign in, sign out,
verify the address and reset a forgotten password; or sign in with GitHub or Google.

Passwords are stored as Argon2id hashes. A session lives in the storage and the
browser holds only its random id, in an HttpOnly, Secure, SameSite=Lax cookie.
Every request passes the guard added here: it finds the session's user, refuses
state-changing requests from another origin and keeps unverified accounts from
starting audits. Verification and reset links carry a single-use, expiring
token; only its digest is kept.

A provider sign-in asks for the identity and the e-mail address only, is bound
to the browser that started it by a random state, and drops the provider's token
once the profile is read. A verified provider address joins the account that
already has it; if nobody ever proved that account's address, its password goes.
"""

import asyncio
import hashlib
import re
import secrets
import uuid
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from urllib.parse import urlsplit

import httpx2
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from authlib.integrations.httpx_client import AsyncOAuth2Client, OAuthError
from fastapi import BackgroundTasks, FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import Field
from starlette.types import ASGIApp, Receive, Scope, Send

from sitescope.core.models import Model
from sitescope.ports.mailer import Mailer
from sitescope.ports.storage import Session, Storage, User

SESSION_COOKIE = "sitescope_session"
# "__Host-": browsers take this cookie only from this very host, not a sibling.
OAUTH_STATE_COOKIE = "__Host-sitescope_oauth_state"

_UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
# The request that starts an audit. The home page form starts through the same
# code and is refused there by the quota check, so its page can word the refusal.
_AUDIT_STARTS = {"/api/audits"}
_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
# Bounds the work one request can ask of the hasher.
_MAX_PASSWORD_LENGTH = 1024

_hasher = PasswordHasher()  # Argon2id with the library's recommended parameters
# Unknown addresses are checked against this, so they take as long as known ones.
_DUMMY_HASH = _hasher.hash(secrets.token_urlsafe())

TokenPurpose = Literal["verify", "reset"]
_BAD_TOKEN = "Bağlantı geçersiz ya da süresi dolmuş."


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
    verify_token_lifetime: timedelta = timedelta(days=1)
    reset_token_lifetime: timedelta = timedelta(minutes=30)
    mails_per_address: int = 3  # per kind of mail in the window
    mail_window: timedelta = timedelta(hours=1)
    reset_requests_per_ip: int = 5  # in the mail window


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


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


class Tokens:
    """The single-use, expiring tokens mailed to verify an address or reset a password.

    Only the SHA-256 digest of a token is kept, so whoever reads the store cannot
    use what is in it. The tokens are long and random; a fast hash is enough.

    shortcut: lives in this process, so a restart forgets the open tokens and
    their owners have to ask for a new mail; move to the email_tokens table once
    the storage port has methods for it.
    """

    def __init__(self) -> None:
        # digest -> purpose, user id, end of life
        self._rows: dict[str, tuple[TokenPurpose, str, datetime]] = {}

    def issue(
        self, purpose: TokenPurpose, user_id: str, now: datetime, lifetime: timedelta
    ) -> str:
        # A newer mail replaces the older one, and expired rows go on the way.
        self._rows = {
            digest: row
            for digest, row in self._rows.items()
            if row[2] > now and row[:2] != (purpose, user_id)
        }
        token = secrets.token_urlsafe(32)
        self._rows[_digest(token)] = (purpose, user_id, now + lifetime)
        return token

    def redeem(self, purpose: TokenPurpose, token: str, now: datetime) -> str | None:
        """The user the token was mailed to; None when it is unknown, used or expired."""
        digest = _digest(token)
        row = self._rows.get(digest)
        if row is None or row[0] != purpose:
            return None
        del self._rows[digest]  # no await before this: a token is spent once
        return row[1] if row[2] > now else None


class Identities:
    """Which account a provider's user signs in to.

    shortcut: lives in this process, so after a restart a provider user is found
    again only through the verified address; move to the identities table once
    the storage port has methods for it.
    """

    def __init__(self) -> None:
        self._user_ids: dict[tuple[str, str], str] = {}

    def user_of(self, provider: str, subject: str) -> str | None:
        return self._user_ids.get((provider, subject))

    def link(self, provider: str, subject: str, user_id: str) -> None:
        self._user_ids[(provider, subject)] = user_id


@dataclass(frozen=True)
class OAuthApp:
    """The application registered at a provider for this deployment."""

    client_id: str
    client_secret: str


@dataclass(frozen=True)
class _Profile:
    subject: str  # the provider's own, never changing id of its user
    email: str
    email_verified: bool
    display_name: str


async def _read(client: AsyncOAuth2Client, url: str) -> Any:
    response = await client.get(url)
    response.raise_for_status()
    return response.json()


async def _github_profile(client: AsyncOAuth2Client) -> _Profile:
    user = await _read(client, "https://api.github.com/user")
    emails = await _read(client, "https://api.github.com/user/emails")
    primary = next((entry for entry in emails if entry["primary"]), None)
    if primary is None:
        raise ValueError("the provider named no primary address")
    return _Profile(
        subject=str(user["id"]),
        email=str(primary["email"]),
        email_verified=primary["verified"] is True,
        display_name=str(user.get("name") or user["login"]),
    )


async def _google_profile(client: AsyncOAuth2Client) -> _Profile:
    # Read from Google itself with the fresh token, so no signed token is parsed.
    info = await _read(client, "https://openidconnect.googleapis.com/v1/userinfo")
    email = str(info["email"])
    return _Profile(
        subject=str(info["sub"]),
        email=email,
        email_verified=info.get("email_verified") is True,
        display_name=email.split("@")[0],  # the name would need one more scope
    )


@dataclass(frozen=True)
class _Provider:
    authorize_url: str
    token_url: str
    scope: str  # the identity and the e-mail address, nothing else
    profile: Callable[[AsyncOAuth2Client], Awaitable[_Profile]]


_PROVIDERS = {
    "github": _Provider(
        "https://github.com/login/oauth/authorize",
        "https://github.com/login/oauth/access_token",
        "user:email",
        _github_profile,
    ),
    "google": _Provider(
        "https://accounts.google.com/o/oauth2/v2/auth",
        "https://oauth2.googleapis.com/token",
        "openid email",
        _google_profile,
    ),
}
_STATE_LIFETIME_SECONDS = 600  # time to finish signing in at the provider


class Credentials(Model):
    email: str = Field(max_length=254)
    password: str = Field(max_length=_MAX_PASSWORD_LENGTH)


class Registration(Credentials):
    display_name: str = Field(default="", max_length=100)


class ResetRequest(Model):
    email: str = Field(max_length=254)


class MailedToken(Model):
    token: str = Field(max_length=200)


class NewPassword(MailedToken):
    password: str = Field(max_length=_MAX_PASSWORD_LENGTH)


def current_user(request: Request) -> User | None:
    """The signed-in user of this request; None for a visitor."""
    user: User | None = getattr(request.state, "user", None)
    return user


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _client_address(request: Request) -> str:
    # Behind a proxy this is the visitor only when the application is set to read
    # the address the proxy added; the forwarded headers are not read here, a
    # client can write them itself.
    return request.client.host if request.client else "unknown"


def _matches(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def _password_mark(user: User) -> str:
    # Ends every session id, so a new password leaves all older sessions behind.
    return _digest(user.password_hash or "")[:16]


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
    mailer: Mailer | None = None,
    public_url: str = "",
    tokens: Tokens | None = None,
    providers: Mapping[str, OAuthApp] | None = None,
    identities: Identities | None = None,
) -> None:
    """Add the account endpoints and the request guard to the application.

    Without a mailer no verification or reset mail goes out. With one, the links
    start with public_url: the Host header of a request is not trusted for them.
    The providers ("github", "google") send the visitor back to public_url too.
    """
    if mailer is not None and not public_url:
        raise ValueError("mailed links need the public address of the application")
    providers = providers or {}
    if providers and not public_url:
        raise ValueError("provider sign-in needs the public address of the application")
    if unknown := sorted(set(providers) - set(_PROVIDERS)):
        raise ValueError(f"unknown sign-in providers: {', '.join(unknown)}")
    identities = identities or Identities()
    limits = limits or AuthLimits()
    attempts = attempts or Attempts()
    tokens = tokens or Tokens()
    base = public_url.rstrip("/")

    def check_password(password: str) -> None:
        if len(password) < limits.min_password_length:
            raise HTTPException(
                422, f"Şifre en az {limits.min_password_length} karakter olmalı."
            )

    def mail_token(
        background: BackgroundTasks, user: User, purpose: TokenPurpose
    ) -> bool:
        """Queue the mail with a fresh token; False when the address had too many."""
        if mailer is None:
            return True
        key = f"mail:{purpose}:{user.email}"
        if attempts.count(key, now() - limits.mail_window) >= limits.mails_per_address:
            return False
        attempts.add(key, now())
        if purpose == "verify":
            token = tokens.issue(purpose, user.id, now(), limits.verify_token_lifetime)
            subject = "SiteScope: e-posta adresinizi doğrulayın"
            # The token is after the "#": that part of a link never reaches a
            # server or its logs, and a mail scanner opening the link spends nothing.
            body = (
                "SiteScope hesabınızın e-posta adresini doğrulamak için bu bağlantıyı "
                f"açın:\n\n{base}/auth/verify#token={token}\n\n"
                "Bu hesabı siz açmadıysanız bu e-postayı yok sayabilirsiniz.\n"
            )
        else:
            token = tokens.issue(purpose, user.id, now(), limits.reset_token_lifetime)
            subject = "SiteScope: şifre sıfırlama"
            body = (
                "SiteScope şifrenizi yenilemek için bu bağlantıyı açın:\n\n"
                f"{base}/auth/reset#token={token}\n\n"
                "Bunu siz istemediyseniz bu e-postayı yok sayabilirsiniz; "
                "şifreniz değişmez.\n"
            )
        # Sent after the answer: the answer takes as long with a mail as without.
        background.add_task(mailer.send, user.email, subject, body)
        return True

    async def session_user(request: Request) -> User | None:
        session_id = request.cookies.get(SESSION_COOKIE)
        session = await storage.get_session(session_id) if session_id else None
        if session is None:
            return None
        if session.expires_at <= now():
            await storage.delete_session(session.id)
            return None
        user = await storage.get_user(session.user_id)
        if user is None or not session.id.endswith("." + _password_mark(user)):
            await storage.delete_session(session.id)
            return None
        return user

    async def open_session(response: Response, user: User) -> None:
        # A new id at every sign-in: an id planted beforehand never becomes a session.
        session = Session(
            id=f"{secrets.token_urlsafe(32)}.{_password_mark(user)}",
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
            # Kept when the server marked the request already: the state is the
            # application's own, no client can write it.
            user = current_user(request) or await session_user(request)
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
    async def register(
        body: Registration, request: Request, background: BackgroundTasks
    ) -> dict[str, str]:
        email = body.email.strip().lower()
        if not _EMAIL.fullmatch(email):
            raise HTTPException(422, "E-posta adresi geçersiz.")
        check_password(body.password)
        key = f"register:{_client_address(request)}"
        if attempts.count(key, now() - limits.registration_window) >= (
            limits.registrations_per_ip
        ):
            raise HTTPException(429, "Çok fazla kayıt denemesi. Daha sonra deneyin.")
        attempts.add(key, now())
        # Hashed before the lookup, so a known address takes as long as a new one.
        password_hash = await asyncio.to_thread(_hasher.hash, body.password)
        if await storage.get_user_by_email(email) is None:
            user = User(
                id=str(uuid.uuid4()),
                email=email,
                display_name=body.display_name.strip() or email.split("@")[0],
                password_hash=password_hash,
            )
            await storage.save_user(user)
            mail_token(background, user, "verify")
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
        await open_session(response, user)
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

    @app.post("/auth/verify")
    async def verify(body: MailedToken) -> dict[str, str]:
        user_id = tokens.redeem("verify", body.token, now())
        user = await storage.get_user(user_id) if user_id else None
        if user is None:
            raise HTTPException(400, _BAD_TOKEN)
        await storage.save_user(user.model_copy(update={"email_verified": True}))
        return {"detail": "E-posta adresiniz doğrulandı."}

    @app.post("/auth/verify/send")
    async def send_verification(
        request: Request, background: BackgroundTasks
    ) -> dict[str, str]:
        user = current_user(request)
        if user is None:
            raise HTTPException(401, "Önce giriş yapın.")
        if user.email_verified:
            return {"detail": "E-posta adresiniz zaten doğrulanmış."}
        if not mail_token(background, user, "verify"):
            raise HTTPException(429, "Çok fazla e-posta istendi. Daha sonra deneyin.")
        return {"detail": "Doğrulama e-postası gönderildi."}

    @app.post("/auth/reset")
    async def request_reset(
        body: ResetRequest, request: Request, background: BackgroundTasks
    ) -> dict[str, str]:
        # Per client and whatever the address, so it tells nothing about accounts
        # and one client cannot use up the mail account's sending allowance.
        key = f"reset:{_client_address(request)}"
        if attempts.count(key, now() - limits.mail_window) >= (
            limits.reset_requests_per_ip
        ):
            raise HTTPException(429, "Çok fazla istek. Daha sonra deneyin.")
        attempts.add(key, now())
        user = await storage.get_user_by_email(body.email.strip().lower())
        if user is not None:
            mail_token(background, user, "reset")
        # The same answer for everyone: it must not tell who has an account.
        return {
            "detail": "Bu adresle bir hesap varsa şifre sıfırlama e-postası gönderildi."
        }

    @app.post("/auth/reset/confirm")
    async def reset(body: NewPassword) -> dict[str, str]:
        check_password(body.password)  # before the token: a refusal must not spend it
        user_id = tokens.redeem("reset", body.token, now())
        user = await storage.get_user(user_id) if user_id else None
        if user is None:
            raise HTTPException(400, _BAD_TOKEN)
        password_hash = await asyncio.to_thread(_hasher.hash, body.password)
        # The new hash changes the mark in the session ids, so every session of
        # the account ends here. The token came by mail: the address is proven.
        await storage.save_user(
            user.model_copy(
                update={"password_hash": password_hash, "email_verified": True}
            )
        )
        return {"detail": "Şifreniz değişti. Yeni şifrenizle giriş yapın."}

    async def provider_user(name: str, profile: _Profile) -> User:
        """The account this provider user signs in to; opened or joined if new."""
        known = identities.user_of(name, profile.subject)
        user = await storage.get_user(known) if known else None
        # A deleted account leaves an emptied row under this address; the link to
        # it is dead, and the person comes back through the proven address below.
        if user is not None and not user.email.endswith("@sitescope.invalid"):
            return user
        email = profile.email.strip().lower()
        # Anyone can type any address at a provider; only a proven one opens or
        # joins an account.
        if not profile.email_verified or not _EMAIL.fullmatch(email):
            raise HTTPException(
                403,
                "Sağlayıcıdaki e-posta adresiniz doğrulanmamış. "
                "Önce orada doğrulayın, sonra yeniden deneyin.",
            )
        user = await storage.get_user_by_email(email)
        if user is None:
            user = User(
                id=str(uuid.uuid4()),
                email=email,
                display_name=profile.display_name.strip()[:100] or email.split("@")[0],
                email_verified=True,
            )
            await storage.save_user(user)
        elif not user.email_verified:
            # Nobody proved this address before: whoever registered it may not
            # be its owner. Dropping the password also ends its sessions.
            user = user.model_copy(
                update={"password_hash": None, "email_verified": True}
            )
            await storage.save_user(user)
        identities.link(name, profile.subject, user.id)
        return user

    def add_provider(name: str, registered: OAuthApp) -> None:
        provider = _PROVIDERS[name]

        def oauth_client() -> AsyncOAuth2Client:
            return AsyncOAuth2Client(
                registered.client_id,
                registered.client_secret,
                scope=provider.scope,
                redirect_uri=f"{base}/auth/{name}/callback",
                # Both providers document the credentials in the request body.
                token_endpoint_auth_method="client_secret_post",
            )

        async def start() -> Response:
            async with oauth_client() as client:
                url, state = client.create_authorization_url(
                    provider.authorize_url, state=secrets.token_urlsafe(32)
                )
            response = RedirectResponse(url, status_code=302)
            # The answer must come back to the browser that started here: the
            # state is in its cookie and in the provider's redirect.
            response.set_cookie(
                OAUTH_STATE_COOKIE,
                f"{name}.{state}",
                max_age=_STATE_LIFETIME_SECONDS,
                path="/",
                httponly=True,
                secure=True,
                samesite="lax",
            )
            return response

        async def callback(
            request: Request, code: str | None = None, state: str | None = None
        ) -> Response:
            expected = request.cookies.get(OAUTH_STATE_COOKIE)
            if (
                not code
                or not state
                or not expected
                or not secrets.compare_digest(
                    expected.encode(), f"{name}.{state}".encode()
                )
            ):
                raise HTTPException(400, "Giriş isteği doğrulanamadı. Yeniden deneyin.")
            try:
                # The token lives only inside this block and is stored nowhere.
                async with oauth_client() as client:
                    await client.fetch_token(
                        provider.token_url, code=code, grant_type="authorization_code"
                    )
                    profile = await provider.profile(client)
            except (
                httpx2.HTTPError,
                OAuthError,
                KeyError,
                TypeError,
                ValueError,
                AttributeError,
            ) as error:
                raise HTTPException(
                    502, "Sağlayıcıdan hesap bilgisi alınamadı. Yeniden deneyin."
                ) from error
            user = await provider_user(name, profile)
            response = RedirectResponse(f"{base}/", status_code=303)
            await open_session(response, user)
            response.delete_cookie(
                OAUTH_STATE_COOKIE,
                path="/",
                httponly=True,
                secure=True,
                samesite="lax",
            )
            return response

        app.add_api_route(f"/auth/{name}", start, methods=["GET"])
        app.add_api_route(f"/auth/{name}/callback", callback, methods=["GET"])

    for name, registered in providers.items():
        add_provider(name, registered)
