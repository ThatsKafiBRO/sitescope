"""Runtime settings, read from SITESCOPE_* environment variables and .env."""

from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

LLMMode = Literal["off", "mock", "gemini", "claude", "auto"]
LOCAL_URL = "http://localhost:8000"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="SITESCOPE_", env_file=".env", extra="ignore"
    )

    database_url: str = "sqlite+aiosqlite:///sitescope.db"

    # "off" by default so a fresh checkout never calls an AI provider.
    llm: LLMMode = "off"
    gemini_api_key: SecretStr = SecretStr("")
    anthropic_api_key: SecretStr = SecretStr("")
    # Without a key the timing rules (C1, C2) are not measured.
    pagespeed_api_key: SecretStr = SecretStr("")
    # Not from the architecture document, which gives no limit for a PageSpeed call.
    # TODO: set from the measured duration of live calls.
    pagespeed_timeout_seconds: int = 60
    # Team decision of 23 December 2026, from two measurements with the project's
    # free key: the only model that answered in under a second, and the one with
    # the widest free limits (see docs/adr/0003-gemini-modeli.md).
    gemini_model: str = "gemini-3.5-flash-lite"
    # Claude Haiku 5.5: the paid fallback and option of accounts with access.
    claude_model: str = "claude-haiku-5-5"
    # Not from the architecture document, which gives no limit for an AI call.
    # The longest of the live calls measured on 23 December 2026 took 6.4 s.
    llm_timeout_seconds: int = 60
    # Free tier limits of the default Gemini model, read from AI Studio on
    # 23 December 2026. A call past one of them is refused before it is sent.
    # Set them again for another model or project.
    gemini_requests_per_minute: int = 15
    gemini_tokens_per_minute: int = 250_000
    gemini_requests_per_day: int = 500

    # Characters of one page's main text the AI is sent. The architecture document
    # names the limit without a value; this one is a placeholder, not a measurement.
    # TODO: set from the model's input limit and the measured cost of live calls.
    max_page_text_chars: int = 20_000

    # Starting values from the architecture document.
    max_pages_anonymous: int = 5
    max_pages_member: int = 15
    page_timeout_seconds: int = 15
    member_audit_timeout_seconds: int = 480

    # E-mail addresses of the accounts with access (team and instructor), comma-separated.
    allowlist: str = ""

    # The address visitors open the application at. Mailed links and the providers'
    # return addresses start with it; the Host header of a request is not trusted.
    public_url: str = LOCAL_URL

    # Provider sign-in; a provider without both values is not offered.
    github_client_id: str = ""
    github_client_secret: SecretStr = SecretStr("")
    google_client_id: str = ""
    google_client_secret: SecretStr = SecretStr("")

    # The account the mails go out from; made for Gmail with an app password.
    # Without it the local application prints its mails and a published one sends none.
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: SecretStr = SecretStr("")

    # True only behind a proxy that appends the visitor's address to
    # X-Forwarded-For (Cloud Run); the limits then count that address, and links
    # are written with the scheme in X-Forwarded-Proto. Anywhere else a client
    # could write the headers itself, so they stay unread.
    behind_proxy: bool = False

    # Tests only: lets the address guard reach local fixture sites.
    allow_private_hosts: bool = False
