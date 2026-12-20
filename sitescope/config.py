"""Runtime settings, read from SITESCOPE_* environment variables and .env."""

from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

LLMMode = Literal["off", "mock", "gemini", "claude", "auto"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="SITESCOPE_", env_file=".env", extra="ignore"
    )

    database_url: str = "sqlite+aiosqlite:///sitescope.db"

    # "off" by default so a fresh checkout never calls an AI provider.
    llm: LLMMode = "off"
    gemini_api_key: SecretStr = SecretStr("")
    anthropic_api_key: SecretStr = SecretStr("")
    pagespeed_api_key: SecretStr = SecretStr("")
    # The model the provider library's own examples name.
    # TODO: confirm it is on the project's free tier with the first live run.
    gemini_model: str = "gemini-3.8-flash"
    # Claude Haiku 5.5: the paid fallback and option of accounts with access.
    claude_model: str = "claude-haiku-5-5"
    # Not from the architecture document, which gives no limit for an AI call.
    # TODO: set from the measured duration of live calls.
    llm_timeout_seconds: int = 60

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

    # Tests only: lets the address guard reach local fixture sites.
    allow_private_hosts: bool = False
