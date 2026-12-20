"""One test set for every storage: in memory, SQLite and (when configured) PostgreSQL.

The SQL storages get their schema from the migrations, so those are tested too.
"""

import asyncio
import os
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import select
from sqlalchemy.dialects import sqlite

from sitescope.adapters.storage import MemoryStorage, SqlStorage
from sitescope.adapters.storage.tables import (
    UtcDateTime,
    audit_pages,
    audits,
    metadata,
)
from sitescope.app.tasks.usage import AuditUsage, with_usage
from sitescope.core.models import AuditResult
from sitescope.ports.storage import Session, Storage, User

ROOT = Path(__file__).parents[3]
SAMPLE = ROOT / "tests" / "fixtures" / "sample_audit_result.json"
PG_URL = os.environ.get("SITESCOPE_TEST_PG_URL")
NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)

USER = User(id="u1", email="ada@example.test", display_name="Ada")


def alembic_config(url: str) -> Config:
    config = Config(ROOT / "alembic.ini")
    config.attributes["url"] = url
    return config


async def migrated(url: str) -> AsyncIterator[SqlStorage]:
    config = alembic_config(url)
    # Alembic runs its own event loop, so it needs a thread without one.
    await asyncio.to_thread(command.upgrade, config, "head")
    storage = SqlStorage(url)
    yield storage
    await storage.close()
    await asyncio.to_thread(command.downgrade, config, "base")


@pytest.fixture
async def sqlite_storage(tmp_path: Path) -> AsyncIterator[SqlStorage]:
    async for storage in migrated(f"sqlite+aiosqlite:///{tmp_path / 'test.db'}"):
        yield storage


@pytest.fixture
async def postgres_storage() -> AsyncIterator[SqlStorage]:
    if not PG_URL:
        pytest.skip("SITESCOPE_TEST_PG_URL is not set")
    async for storage in migrated(PG_URL):
        yield storage


@pytest.fixture(params=["memory", "sqlite", "postgres"])
def storage(request: pytest.FixtureRequest) -> Storage:
    if request.param == "memory":
        return MemoryStorage()
    sql: SqlStorage = request.getfixturevalue(f"{request.param}_storage")
    return sql


@pytest.fixture(params=["sqlite", "postgres"])
def sql_storage(request: pytest.FixtureRequest) -> SqlStorage:
    sql: SqlStorage = request.getfixturevalue(f"{request.param}_storage")
    return sql


@pytest.fixture
def result() -> AuditResult:
    return AuditResult.model_validate_json(SAMPLE.read_text(encoding="utf-8"))


def test_both_adapters_satisfy_the_port() -> None:
    assert isinstance(MemoryStorage(), Storage)
    assert isinstance(SqlStorage("sqlite+aiosqlite:///unused.db"), Storage)


async def test_saved_user_is_found_by_id_and_by_email(storage: Storage) -> None:
    await storage.save_user(USER)

    assert await storage.get_user("u1") == USER
    assert await storage.get_user_by_email("ada@example.test") == USER


async def test_unknown_user_is_none(storage: Storage) -> None:
    assert await storage.get_user("nobody") is None
    assert await storage.get_user_by_email("nobody@example.test") is None


async def test_saving_a_user_again_replaces_it(storage: Storage) -> None:
    await storage.save_user(USER)
    changed = USER.model_copy(
        update={
            "email": "ada@new.test",
            "password_hash": "hash",
            "email_verified": True,
            "access": "privileged",
        }
    )

    await storage.save_user(changed)

    assert await storage.get_user("u1") == changed
    assert await storage.get_user_by_email("ada@example.test") is None


async def test_session_round_trips_with_its_expiry(storage: Storage) -> None:
    await storage.save_user(USER)
    session = Session(id="s1", user_id="u1", expires_at=NOW)

    await storage.save_session(session)

    assert await storage.get_session("s1") == session


async def test_session_expiry_in_another_zone_keeps_its_instant(
    storage: Storage,
) -> None:
    await storage.save_user(USER)
    istanbul = NOW.astimezone(timezone(timedelta(hours=3)))
    session = Session(id="s1", user_id="u1", expires_at=istanbul)

    await storage.save_session(session)

    stored = await storage.get_session("s1")
    assert stored is not None
    assert stored.expires_at == NOW
    assert stored.expires_at.utcoffset() is not None


async def test_deleted_session_is_gone(storage: Storage) -> None:
    await storage.save_user(USER)
    await storage.save_session(Session(id="s1", user_id="u1", expires_at=NOW))

    await storage.delete_session("s1")
    await storage.delete_session("s1")  # deleting twice is not an error

    assert await storage.get_session("s1") is None


async def test_audit_round_trips_for_a_user_and_for_an_anonymous_request(
    storage: Storage, result: AuditResult
) -> None:
    await storage.save_user(USER)

    await storage.save_audit("a1", "u1", result)
    await storage.save_audit("a2", None, result)

    assert await storage.get_audit("a1") == result
    assert await storage.get_audit("a2") == result
    assert await storage.get_audit("missing") is None


async def test_deleted_audit_is_gone(storage: Storage, result: AuditResult) -> None:
    await storage.save_audit("a1", None, result)

    await storage.delete_audit("a1")
    await storage.delete_audit("a1")

    assert await storage.get_audit("a1") is None


async def test_audits_of_lists_the_users_stored_audits_oldest_first(
    storage: Storage, result: AuditResult
) -> None:
    await storage.save_user(USER)
    await storage.save_audit("b-first", "u1", result)
    await storage.save_audit("a-second", "u1", result)
    await storage.save_audit("anonymous", None, result)
    await storage.save_audit("deleted", "u1", result)

    await storage.delete_audit("deleted")

    assert await storage.audits_of("u1") == ["b-first", "a-second"]
    assert await storage.audits_of("nobody") == []


async def test_an_audit_is_listed_as_unfinished_until_it_is_stored_or_fails(
    storage: Storage, result: AuditResult
) -> None:
    await storage.save_user(User(id="u1", email="a@x.test", display_name="A"))
    for audit_id in ("finished", "broken", "half", "waiting"):
        await storage.begin_audit(audit_id, "u1", result.request)
    await storage.set_audit_status("half", "running")
    await storage.set_audit_status("broken", "failed")
    await storage.set_audit_status("never-started", "running")  # changes nothing
    await storage.save_audit("finished", "u1", result)

    assert sorted(await storage.unfinished_audits()) == ["half", "waiting"]
    await storage.set_audit_status("half", "interrupted")
    assert sorted(await storage.unfinished_audits()) == ["half", "waiting"]
    # Only a finished audit has a result and counts as the user's stored audit.
    assert await storage.get_audit("half") is None
    assert await storage.audits_of("u1") == ["finished"]
    await storage.delete_audit("half")
    assert await storage.unfinished_audits() == ["waiting"]


async def test_sites_since_counts_distinct_sites_in_the_window(
    storage: Storage,
) -> None:
    await storage.save_user(USER)
    await storage.save_user(User(id="u2", email="bob@example.test", display_name="B"))
    await storage.record_site("u1", "old.test", NOW - timedelta(days=8))
    await storage.record_site("u1", "a.test", NOW - timedelta(days=2))
    await storage.record_site("u1", "a.test", NOW - timedelta(hours=1))
    await storage.record_site("u1", "b.test", NOW - timedelta(hours=2))
    await storage.record_site("u2", "other.test", NOW)

    assert await storage.sites_since("u1", NOW - timedelta(days=1)) == {
        "a.test",
        "b.test",
    }
    assert await storage.sites_since("u1", NOW - timedelta(days=30)) == {
        "old.test",
        "a.test",
        "b.test",
    }
    assert await storage.sites_since("nobody", NOW - timedelta(days=30)) == set()


async def test_recording_an_older_visit_does_not_move_a_site_back(
    storage: Storage,
) -> None:
    await storage.save_user(USER)
    await storage.record_site("u1", "a.test", NOW)
    await storage.record_site("u1", "a.test", NOW - timedelta(days=8))

    assert await storage.sites_since("u1", NOW - timedelta(days=1)) == {"a.test"}


async def test_the_page_list_of_a_site_is_kept_and_read_back(
    storage: Storage,
) -> None:
    pages = ["https://a.test/", "https://a.test/about"]
    await storage.save_user(USER)
    await storage.record_site("u1", "a.test", NOW)
    assert await storage.site_pages("u1", "a.test") is None

    await storage.save_site_pages("u1", "a.test", pages, NOW - timedelta(days=8))
    await storage.save_site_pages("u1", "new.test", ["https://new.test/"], NOW)
    await storage.record_site("u1", "a.test", NOW)

    assert await storage.site_pages("u1", "a.test") == pages
    assert await storage.site_pages("u1", "other.test") is None
    assert await storage.site_pages("nobody", "a.test") is None
    # Keeping the list of a known site does not move its audit time.
    assert await storage.sites_since("u1", NOW - timedelta(days=1)) == {
        "a.test",
        "new.test",
    }


async def test_audit_scores_are_columns_and_pages_carry_their_findings(
    sql_storage: SqlStorage, result: AuditResult
) -> None:
    await sql_storage.save_audit("a1", None, result)

    async with sql_storage.engine.connect() as conn:
        audit = (await conn.execute(select(audits))).one()
        pages = (
            await conn.execute(select(audit_pages).order_by(audit_pages.c.url))
        ).all()

    assert (audit.host, audit.status, audit.viewport) == (
        "example.com",
        "done",
        "mobile",
    )
    assert audit.categories == ["A", "B", "D"]
    assert (audit.score, audit.max_score) == (10.0, 15.0)
    assert (audit.score_a, audit.score_b, audit.score_d) == (2.5, 5.0, 2.5)
    assert audit.score_c is None  # category C was not in scope
    assert audit.created_at is not None
    assert [(p.url, p.score, p.max_score) for p in pages] == [
        (p.url, p.score, p.max_score) for p in result.scorecard.pages
    ]
    for page in pages:
        assert page.findings == [
            f.model_dump(mode="json") for f in result.findings if f.page_url == page.url
        ]
    assert any(page.findings for page in pages)


async def test_the_ai_usage_of_an_audit_is_kept_in_columns(
    sql_storage: SqlStorage, result: AuditResult
) -> None:
    usage = AuditUsage(
        models=["gemini-x", "claude-y"],
        calls=3,
        input_tokens=1200,
        output_tokens=340,
        cost_usd=0.0125,
    )
    await sql_storage.save_audit("a1", None, with_usage(result, usage))
    await sql_storage.save_audit("a2", None, result)

    query = select(
        audits.c.model, audits.c.input_tokens, audits.c.output_tokens, audits.c.cost
    ).order_by(audits.c.id)
    async with sql_storage.engine.connect() as conn:
        stored = [tuple(row) for row in await conn.execute(query)]

    assert stored == [
        ("gemini-x, claude-y", 1200, 340, 0.0125),
        (None, None, None, None),  # no AI call was made, so nothing is guessed
    ]


async def test_a_linked_audit_keeps_its_group_id_in_a_column(
    sql_storage: SqlStorage, result: AuditResult
) -> None:
    linked = result.request.model_copy(update={"group_id": "g1"})
    await sql_storage.save_audit("a1", None, result)
    await sql_storage.save_audit(
        "a2", None, result.model_copy(update={"request": linked})
    )

    query = select(audits.c.id, audits.c.group_id).order_by(audits.c.id)
    async with sql_storage.engine.connect() as conn:
        stored = [tuple(row) for row in await conn.execute(query)]

    assert stored == [("a1", None), ("a2", "g1")]


async def test_deleting_an_audit_removes_its_pages(
    sql_storage: SqlStorage, result: AuditResult
) -> None:
    await sql_storage.save_audit("a1", None, result)

    await sql_storage.delete_audit("a1")

    async with sql_storage.engine.connect() as conn:
        assert (await conn.execute(select(audit_pages))).all() == []


def test_schema_has_the_eight_tables_of_the_architecture() -> None:
    assert set(metadata.tables) == {
        "users",
        "identities",
        "sessions",
        "email_tokens",
        "audits",
        "audit_pages",
        "user_sites",
        "batches",
    }


async def test_migrations_match_the_table_definitions(
    sql_storage: SqlStorage,
) -> None:
    config = alembic_config(
        sql_storage.engine.url.render_as_string(hide_password=False)
    )

    # Raises when the migrated schema and the tables differ.
    await asyncio.to_thread(command.check, config)


def test_connection_pool_holds_at_most_five(tmp_path: Path) -> None:
    pool = SqlStorage(f"sqlite+aiosqlite:///{tmp_path / 'pool.db'}").engine.pool

    assert pool.size() + pool._max_overflow <= 5  # type: ignore[attr-defined]


def test_a_time_without_a_zone_is_refused_instead_of_being_guessed() -> None:
    column, dialect = UtcDateTime(), sqlite.dialect()

    with pytest.raises(ValueError, match="timezone"):
        column.process_bind_param(datetime(2026, 12, 1, 12, 0), dialect)
    assert column.process_bind_param(None, dialect) is None
