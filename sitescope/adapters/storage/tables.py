"""The eight tables: four for accounts, four for audits.

Scores are columns so lists and trends never parse JSON; everything else an
audit produced is JSON. Page text is never stored: only scores, findings and
their short code snippets.
"""

from datetime import UTC, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    DateTime,
    Dialect,
    Float,
    ForeignKey,
    Integer,
    MetaData,
    String,
    Table,
    TypeDecorator,
)


class UtcDateTime(TypeDecorator[datetime]):
    """Timezone-aware in and out; SQLite alone would drop the zone."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(
        self, value: datetime | None, dialect: Dialect
    ) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("a stored time needs a timezone")
        return value.astimezone(UTC)

    def process_result_value(
        self, value: datetime | None, dialect: Dialect
    ) -> datetime | None:
        return None if value is None else value.replace(tzinfo=UTC)


def _now() -> datetime:
    return datetime.now(UTC)


metadata = MetaData()

users = Table(
    "users",
    metadata,
    Column("id", String, primary_key=True),
    Column("email", String, nullable=False, unique=True),
    Column("display_name", String, nullable=False),
    Column("password_hash", String),  # null: signed up through a provider
    Column("email_verified", Boolean, nullable=False),
    Column("access", String, nullable=False),
)

identities = Table(
    "identities",
    metadata,
    Column("provider", String, primary_key=True),
    Column("provider_user_id", String, primary_key=True),
    Column("user_id", ForeignKey("users.id"), nullable=False, index=True),
)

sessions = Table(
    "sessions",
    metadata,
    Column("id", String, primary_key=True),
    Column("user_id", ForeignKey("users.id"), nullable=False, index=True),
    Column("expires_at", UtcDateTime, nullable=False),
)

email_tokens = Table(
    "email_tokens",
    metadata,
    Column("token_hash", String, primary_key=True),
    Column("user_id", ForeignKey("users.id"), nullable=False, index=True),
    Column("purpose", String, nullable=False),  # verify | reset
    Column("expires_at", UtcDateTime, nullable=False),
    Column("used_at", UtcDateTime),
)

batches = Table(
    "batches",
    metadata,
    Column("id", String, primary_key=True),
    Column("user_id", ForeignKey("users.id"), nullable=False, index=True),
    Column("hosts", JSON, nullable=False),
    Column("created_at", UtcDateTime, nullable=False, default=_now),
)

audits = Table(
    "audits",
    metadata,
    Column("id", String, primary_key=True),
    Column("user_id", ForeignKey("users.id"), index=True),  # null: anonymous
    Column("batch_id", ForeignKey("batches.id"), index=True),
    Column("group_id", String, index=True),  # the two linked audits of both views
    Column("host", String, nullable=False, index=True),
    Column("status", String, nullable=False),
    Column("categories", JSON, nullable=False),  # the chosen scope
    Column("viewport", String, nullable=False),
    Column("model", String),
    Column("score", Float),
    Column("max_score", Float),
    Column("score_a", Float),
    Column("score_b", Float),
    Column("score_c", Float),
    Column("score_d", Float),
    Column("score_e", Float),
    Column("result", JSON),
    Column("input_tokens", Integer),
    Column("output_tokens", Integer),
    Column("cost", Float),
    Column("created_at", UtcDateTime, nullable=False, default=_now),
    Column("finished_at", UtcDateTime),
)

audit_pages = Table(
    "audit_pages",
    metadata,
    Column("audit_id", ForeignKey("audits.id"), primary_key=True),
    Column("url", String, primary_key=True),
    Column("score", Float, nullable=False),
    Column("max_score", Float, nullable=False),
    Column("findings", JSON, nullable=False),
)

user_sites = Table(
    "user_sites",
    metadata,
    Column("user_id", ForeignKey("users.id"), primary_key=True),
    Column("host", String, primary_key=True),
    Column("pages", JSON),  # the site's fixed page list
    Column("last_audited_at", UtcDateTime, nullable=False),
)
