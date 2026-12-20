"""The sign-in settings reach the real application: the public address, the two
providers, the SMTP account and the allowlist."""

import re
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from sitescope.adapters.browser.fake import FakeBrowser
from sitescope.adapters.http.fake import FakeHttp
from sitescope.adapters.mail import smtp
from sitescope.adapters.storage import MemoryStorage
from sitescope.config import Settings
from sitescope.main import build_app

PUBLIC_URL = "https://sitescope.example"
PASSWORD = "correct horse battery"


def _browser(settings: Settings, empty: Path) -> TestClient:
    app = build_app(
        settings, browser=FakeBrowser(empty), http=FakeHttp({}), storage=MemoryStorage()
    )
    # The session cookie is Secure, so the browser speaks https.
    return TestClient(app, base_url="https://testserver", follow_redirects=False)


def _published(**more: Any) -> Settings:
    return Settings(_env_file=None, public_url=PUBLIC_URL, **more)


def test_provider_settings_reach_the_redirect_to_the_provider(tmp_path: Path) -> None:
    client = _browser(
        _published(
            github_client_id="github-id", github_client_secret=SecretStr("secret")
        ),
        tmp_path,
    )

    asked = parse_qs(urlsplit(client.get("/auth/github").headers["location"]).query)

    assert asked["client_id"] == ["github-id"]
    assert asked["redirect_uri"] == [f"{PUBLIC_URL}/auth/github/callback"]
    # Google has no credentials here: it is neither wired nor offered.
    assert client.get("/auth/google").status_code == 404
    page = client.get("/login").text
    assert "/auth/github" in page
    assert "/auth/google" not in page


def test_smtp_settings_carry_the_verification_mail(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    sent: list[dict[str, Any]] = []

    async def send(message: Any, **connection: Any) -> None:
        sent.append({"message": message, **connection})

    monkeypatch.setattr(smtp.aiosmtplib, "send", send)
    client = _browser(
        _published(
            smtp_username="sitescope@example.test",
            smtp_password=SecretStr("app-password"),
        ),
        tmp_path,
    )

    answer = client.post(
        "/auth/register", json={"email": "ada@example.test", "password": PASSWORD}
    )

    assert answer.status_code == 201
    [mail] = sent
    assert mail["hostname"] == "smtp.gmail.com"
    assert mail["port"] == 587
    assert mail["username"] == "sitescope@example.test"
    assert mail["password"] == "app-password"
    assert mail["message"]["To"] == "ada@example.test"
    assert mail["message"]["From"] == "SiteScope <sitescope@example.test>"
    assert f"{PUBLIC_URL}/auth/verify#token=" in mail["message"].get_content()


def test_published_application_without_smtp_prints_no_token(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    client = _browser(_published(), tmp_path)

    client.post(
        "/auth/register", json={"email": "ada@example.test", "password": PASSWORD}
    )

    assert "token=" not in capsys.readouterr().out


def test_local_application_prints_the_verification_mail(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    client = _browser(Settings(_env_file=None), tmp_path)

    client.post(
        "/auth/register", json={"email": "ada@example.test", "password": PASSWORD}
    )

    assert "http://localhost:8000/auth/verify#token=" in capsys.readouterr().out


def test_allowlist_setting_decides_the_account_type(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    client = _browser(Settings(_env_file=None, allowlist="ada@example.test"), tmp_path)
    for email in ("ada@example.test", "bob@example.test"):
        client.post("/auth/register", json={"email": email, "password": PASSWORD})
    # Only a verified address counts as a listed one; the links were printed.
    for token in re.findall(r"#token=(\S+)", capsys.readouterr().out):
        assert client.post("/auth/verify", json={"token": token}).status_code == 200

    def account_of(email: str) -> str:
        client.cookies.clear()
        answer = client.post("/auth/login", json={"email": email, "password": PASSWORD})
        assert answer.status_code == 200
        return client.get("/account").text

    assert "Erişimli hesap" in account_of("ada@example.test")
    assert "Standart üye" in account_of("bob@example.test")
