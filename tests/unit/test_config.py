import os

import pytest
from pydantic import ValidationError

from sitescope.config import Settings


@pytest.fixture(autouse=True)
def _clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in os.environ:
        if name.startswith("SITESCOPE_"):
            monkeypatch.delenv(name)


def _settings() -> Settings:
    # _env_file=None keeps a developer's own .env out of the tests.
    return Settings(_env_file=None)


def test_defaults_build_without_any_environment() -> None:
    settings = _settings()

    assert settings.database_url.startswith("sqlite+aiosqlite://")
    assert settings.llm == "off"
    assert settings.allow_private_hosts is False
    assert settings.max_pages_anonymous == 5
    assert settings.max_pages_member == 15
    assert settings.page_timeout_seconds == 15
    assert settings.member_audit_timeout_seconds == 8 * 60
    assert settings.allowlist == ""


def test_keys_default_to_empty_and_stay_out_of_repr() -> None:
    settings = _settings()
    assert settings.gemini_api_key.get_secret_value() == ""

    with_key = Settings(_env_file=None, gemini_api_key="s3cret")
    assert "s3cret" not in repr(with_key)


def test_values_come_from_prefixed_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SITESCOPE_LLM", "mock")
    monkeypatch.setenv("SITESCOPE_MAX_PAGES_MEMBER", "7")

    settings = _settings()

    assert settings.llm == "mock"
    assert settings.max_pages_member == 7


def test_unknown_llm_mode_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SITESCOPE_LLM", "gpt")

    with pytest.raises(ValidationError):
        _settings()
