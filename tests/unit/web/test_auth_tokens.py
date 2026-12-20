"""E-mail verification and password reset: single-use, expiring tokens by mail."""

import asyncio
import re
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from typing import Any

import aiosmtplib
import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from sitescope.adapters.mail import ConsoleMailer, SmtpMailer
from sitescope.adapters.storage import MemoryStorage
from sitescope.ports.mailer import Mailer
from sitescope.ports.storage import User
from sitescope.web.auth import AuthLimits, Tokens, add_auth, current_user

ORIGIN = "https://testserver"
PUBLIC_URL = "https://sitescope.example"
EMAIL = "ada@example.test"
PASSWORD = "correct horse battery"
NEW_PASSWORD = "a brand new password"
ACCOUNT = {"email": EMAIL, "password": PASSWORD}
LIMITS = AuthLimits(
    registrations_per_ip=10,
    verify_token_lifetime=timedelta(days=1),
    reset_token_lifetime=timedelta(minutes=30),
    mails_per_address=2,
    mail_window=timedelta(hours=1),
    reset_requests_per_ip=5,
)


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


class RecordingMailer:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str, str]] = []

    async def send(self, to: str, subject: str, body: str) -> None:
        self.sent.append((to, subject, body))

    def last_token(self) -> str:
        found = re.search(r"token=([\w-]+)", self.sent[-1][2])
        assert found is not None
        return found.group(1)


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def storage() -> MemoryStorage:
    return MemoryStorage()


@pytest.fixture
def mailer() -> RecordingMailer:
    return RecordingMailer()


@pytest.fixture
def tokens() -> Tokens:
    return Tokens()


@pytest.fixture
def app(
    storage: MemoryStorage, mailer: RecordingMailer, tokens: Tokens, clock: Clock
) -> FastAPI:
    app = FastAPI()

    @app.get("/whoami")
    async def whoami(request: Request) -> dict[str, str | None]:
        user = current_user(request)
        return {"email": user.email if user else None}

    add_auth(
        app,
        storage,
        limits=LIMITS,
        now=clock,
        mailer=mailer,
        public_url=PUBLIC_URL,
        tokens=tokens,
    )
    return app


@pytest.fixture
def client(app: FastAPI) -> TestClient:
    # The session cookie is Secure, so the client has to speak https to send it back.
    return TestClient(app, base_url=ORIGIN)


def _user(storage: MemoryStorage) -> User:
    user = asyncio.run(storage.get_user_by_email(EMAIL))
    assert user is not None
    return user


def _registered(client: TestClient, mailer: RecordingMailer) -> str:
    """Register the account and return the token of its verification mail."""
    assert client.post("/auth/register", json=ACCOUNT).status_code == 201
    return mailer.last_token()


def _reset_token(client: TestClient, mailer: RecordingMailer) -> str:
    assert client.post("/auth/reset", json={"email": EMAIL}).status_code == 200
    return mailer.last_token()


def _reset(client: TestClient, token: str, password: str = NEW_PASSWORD) -> int:
    body = {"token": token, "password": password}
    return client.post("/auth/reset/confirm", json=body).status_code


def test_registering_mails_a_verification_link_under_the_public_address(
    client: TestClient, mailer: RecordingMailer
) -> None:
    token = _registered(client, mailer)

    (to, _subject, body) = mailer.sent[0]
    assert to == EMAIL
    assert f"{PUBLIC_URL}/auth/verify#token={token}" in body


def test_registering_a_known_address_mails_nothing(
    client: TestClient, mailer: RecordingMailer
) -> None:
    _registered(client, mailer)

    client.post("/auth/register", json=ACCOUNT)

    assert len(mailer.sent) == 1


def test_verification_link_marks_the_address_verified(
    client: TestClient, storage: MemoryStorage, mailer: RecordingMailer
) -> None:
    token = _registered(client, mailer)
    assert _user(storage).email_verified is False

    response = client.post("/auth/verify", json={"token": token})

    assert response.status_code == 200
    assert _user(storage).email_verified is True


def test_verification_token_is_refused_on_second_use(
    client: TestClient, mailer: RecordingMailer
) -> None:
    token = _registered(client, mailer)
    assert client.post("/auth/verify", json={"token": token}).status_code == 200

    assert client.post("/auth/verify", json={"token": token}).status_code == 400


def test_verification_token_is_refused_after_its_lifetime(
    client: TestClient, storage: MemoryStorage, mailer: RecordingMailer, clock: Clock
) -> None:
    token = _registered(client, mailer)

    clock.now += LIMITS.verify_token_lifetime

    assert client.post("/auth/verify", json={"token": token}).status_code == 400
    assert _user(storage).email_verified is False


def test_made_up_token_is_refused(client: TestClient) -> None:
    assert client.post("/auth/verify", json={"token": "made-up"}).status_code == 400
    assert _reset(client, "made-up") == 400


def test_only_a_digest_of_the_token_is_kept(
    client: TestClient, mailer: RecordingMailer, tokens: Tokens
) -> None:
    token = _registered(client, mailer)

    kept = repr(vars(tokens))
    assert EMAIL not in kept
    assert token not in kept
    assert len(vars(tokens)["_rows"]) == 1


def test_signed_in_user_can_ask_for_a_new_verification_mail(
    client: TestClient, storage: MemoryStorage, mailer: RecordingMailer
) -> None:
    first = _registered(client, mailer)
    client.post("/auth/login", json=ACCOUNT)

    assert client.post("/auth/verify/send").status_code == 200

    second = mailer.last_token()
    assert second != first
    # The newer mail replaces the older one.
    assert client.post("/auth/verify", json={"token": first}).status_code == 400
    assert client.post("/auth/verify", json={"token": second}).status_code == 200
    assert _user(storage).email_verified is True


def test_verified_user_asking_again_gets_no_second_mail(
    client: TestClient, mailer: RecordingMailer
) -> None:
    token = _registered(client, mailer)
    client.post("/auth/login", json=ACCOUNT)
    assert client.post("/auth/verify", json={"token": token}).status_code == 200

    answer = client.post("/auth/verify/send")

    assert answer.status_code == 200
    assert "zaten doğrulanmış" in answer.json()["detail"]
    assert len(mailer.sent) == 1


def test_visitor_cannot_ask_for_a_verification_mail(
    client: TestClient, mailer: RecordingMailer
) -> None:
    assert client.post("/auth/verify/send").status_code == 401
    assert mailer.sent == []


def test_reset_link_sets_a_new_password(
    client: TestClient, mailer: RecordingMailer
) -> None:
    _registered(client, mailer)
    token = _reset_token(client, mailer)
    assert f"{PUBLIC_URL}/auth/reset#token={token}" in mailer.sent[-1][2]

    assert _reset(client, token) == 200

    assert client.post("/auth/login", json=ACCOUNT).status_code == 401
    renewed = {"email": EMAIL, "password": NEW_PASSWORD}
    assert client.post("/auth/login", json=renewed).status_code == 200


def test_reset_token_is_refused_on_second_use(
    client: TestClient, mailer: RecordingMailer
) -> None:
    _registered(client, mailer)
    token = _reset_token(client, mailer)
    assert _reset(client, token) == 200

    assert _reset(client, token, "yet another password") == 400
    renewed = {"email": EMAIL, "password": NEW_PASSWORD}
    assert client.post("/auth/login", json=renewed).status_code == 200


def test_reset_token_is_refused_after_its_lifetime(
    client: TestClient, mailer: RecordingMailer, clock: Clock
) -> None:
    _registered(client, mailer)
    token = _reset_token(client, mailer)

    clock.now += LIMITS.reset_token_lifetime

    assert _reset(client, token) == 400
    assert client.post("/auth/login", json=ACCOUNT).status_code == 200


def test_verification_token_cannot_reset_a_password(
    client: TestClient, mailer: RecordingMailer
) -> None:
    token = _registered(client, mailer)

    assert _reset(client, token) == 400
    # Refused for the wrong purpose, it still does its own job.
    assert client.post("/auth/verify", json={"token": token}).status_code == 200


def test_refused_password_does_not_use_up_the_reset_token(
    client: TestClient, mailer: RecordingMailer
) -> None:
    _registered(client, mailer)
    token = _reset_token(client, mailer)

    assert _reset(client, token, "short") == 422
    assert _reset(client, token) == 200


def test_reset_signs_out_every_session_of_the_account(
    app: FastAPI, client: TestClient, storage: MemoryStorage, mailer: RecordingMailer
) -> None:
    _registered(client, mailer)
    other = TestClient(app, base_url=ORIGIN)
    for browser in (client, other):
        assert browser.post("/auth/login", json=ACCOUNT).status_code == 200
        assert browser.get("/whoami").json() == {"email": EMAIL}

    assert _reset(TestClient(app, base_url=ORIGIN), _reset_token(client, mailer)) == 200

    for browser in (client, other):
        assert browser.get("/whoami").json() == {"email": None}
    assert vars(storage)["_sessions"] == {}


def test_reset_for_an_unknown_address_answers_the_same_and_mails_nothing(
    client: TestClient, mailer: RecordingMailer
) -> None:
    _registered(client, mailer)
    known = client.post("/auth/reset", json={"email": EMAIL})
    sent = len(mailer.sent)

    unknown = client.post("/auth/reset", json={"email": "nobody@example.test"})

    assert (unknown.status_code, unknown.json()) == (known.status_code, known.json())
    assert len(mailer.sent) == sent


def test_reset_mails_to_one_address_are_limited_until_the_window_passes(
    client: TestClient, mailer: RecordingMailer, clock: Clock
) -> None:
    _registered(client, mailer)
    mailer.sent.clear()

    answers = [
        client.post("/auth/reset", json={"email": EMAIL}).status_code
        for _ in range(LIMITS.mails_per_address + 1)
    ]

    # The answer stays the same, so the limit does not tell who has an account.
    assert set(answers) == {200}
    assert len(mailer.sent) == LIMITS.mails_per_address
    clock.now += LIMITS.mail_window + timedelta(seconds=1)
    client.post("/auth/reset", json={"email": EMAIL})
    assert len(mailer.sent) == LIMITS.mails_per_address + 1


def test_reset_requests_from_one_client_are_limited_whatever_the_address(
    client: TestClient, mailer: RecordingMailer, clock: Clock
) -> None:
    def ask(number: int) -> int:
        body = {"email": f"user{number}@example.test"}
        return client.post("/auth/reset", json=body).status_code

    answers = [ask(number) for number in range(LIMITS.reset_requests_per_ip + 1)]

    assert answers == [200] * LIMITS.reset_requests_per_ip + [429]
    clock.now += LIMITS.mail_window + timedelta(seconds=1)
    assert ask(0) == 200


def test_verification_mails_to_one_address_are_limited(
    client: TestClient, mailer: RecordingMailer
) -> None:
    _registered(client, mailer)  # the first mail of the window
    client.post("/auth/login", json=ACCOUNT)

    answers = [
        client.post("/auth/verify/send").status_code
        for _ in range(LIMITS.mails_per_address)
    ]

    assert answers == [200] * (LIMITS.mails_per_address - 1) + [429]
    assert len(mailer.sent) == LIMITS.mails_per_address


def test_opening_the_mailed_link_alone_verifies_nothing(
    client: TestClient, storage: MemoryStorage, mailer: RecordingMailer
) -> None:
    token = _registered(client, mailer)

    # What a mail scanner does with every link it sees.
    client.get("/auth/verify", params={"token": token})

    assert _user(storage).email_verified is False
    assert client.post("/auth/verify", json={"token": token}).status_code == 200


def test_reset_token_cannot_verify_an_address(
    client: TestClient, storage: MemoryStorage, mailer: RecordingMailer
) -> None:
    _registered(client, mailer)
    token = _reset_token(client, mailer)

    assert client.post("/auth/verify", json={"token": token}).status_code == 400
    assert _user(storage).email_verified is False


def test_mailer_needs_the_public_address_for_its_links(storage: MemoryStorage) -> None:
    with pytest.raises(ValueError):
        add_auth(FastAPI(), storage, mailer=RecordingMailer())


def test_console_mailer_prints_the_mail(capsys: pytest.CaptureFixture[str]) -> None:
    mailer: Mailer = ConsoleMailer()

    asyncio.run(mailer.send(EMAIL, "Subject line", "Body text"))

    printed = capsys.readouterr().out
    assert EMAIL in printed
    assert "Subject line" in printed
    assert "Body text" in printed


def test_smtp_mailer_sends_over_starttls_with_the_configured_account(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[EmailMessage, dict[str, Any]]] = []

    async def record(message: EmailMessage, **options: Any) -> None:
        calls.append((message, options))

    monkeypatch.setattr(aiosmtplib, "send", record)
    mailer: Mailer = SmtpMailer(
        host="smtp.example.test",
        port=587,
        username="sender@example.test",
        password="app password",
        sender="SiteScope <sender@example.test>",
    )

    asyncio.run(mailer.send(EMAIL, "Doğrulama", "Bağlantı: https://x.test/?token=t"))

    [(message, options)] = calls
    assert message["To"] == EMAIL
    assert message["From"] == "SiteScope <sender@example.test>"
    assert message["Subject"] == "Doğrulama"
    assert "token=t" in message.get_content()
    assert options == {
        "hostname": "smtp.example.test",
        "port": 587,
        "start_tls": True,
        "username": "sender@example.test",
        "password": "app password",
    }
