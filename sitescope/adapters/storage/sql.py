"""SQL storage on SQLAlchemy async: SQLite locally and in tests, PostgreSQL when deployed.

The schema comes from the migrations; this class never creates tables.
"""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Table, delete, insert, select, update
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine

from sitescope.adapters.storage.tables import (
    audit_pages,
    audits,
    sessions,
    user_sites,
    users,
)
from sitescope.core.models import AuditRequest, AuditResult
from sitescope.core.urlguard import normalize
from sitescope.ports.storage import Session, User

POOL_SIZE = 5  # no overflow on top, so this is the most connections ever open
USAGE_KEY = "usage"  # the usage summary in AuditResult.ai_outputs


async def _upsert(
    conn: AsyncConnection, table: Table, key: dict[str, Any], values: dict[str, Any]
) -> None:
    # shortcut: update-then-insert races under concurrent writers of one key;
    # switch to the dialects' ON CONFLICT when that can happen.
    where = [table.c[name] == value for name, value in key.items()]
    updated = await conn.execute(update(table).where(*where).values(**values))
    if updated.rowcount == 0:
        await conn.execute(insert(table).values(**key, **values))


class SqlStorage:
    def __init__(self, database_url: str) -> None:
        self.engine = create_async_engine(
            database_url, pool_size=POOL_SIZE, max_overflow=0
        )

    async def close(self) -> None:
        await self.engine.dispose()

    async def save_user(self, user: User) -> None:
        values = user.model_dump()
        async with self.engine.begin() as conn:
            await _upsert(conn, users, {"id": values.pop("id")}, values)

    async def _one_user(self, *where: Any) -> User | None:
        async with self.engine.connect() as conn:
            row = (await conn.execute(select(users).where(*where))).one_or_none()
        return None if row is None else User.model_validate(row._asdict())

    async def get_user(self, user_id: str) -> User | None:
        return await self._one_user(users.c.id == user_id)

    async def get_user_by_email(self, email: str) -> User | None:
        return await self._one_user(users.c.email == email)

    async def save_session(self, session: Session) -> None:
        values = session.model_dump()
        async with self.engine.begin() as conn:
            await _upsert(conn, sessions, {"id": values.pop("id")}, values)

    async def get_session(self, session_id: str) -> Session | None:
        query = select(sessions).where(sessions.c.id == session_id)
        async with self.engine.connect() as conn:
            row = (await conn.execute(query)).one_or_none()
        return None if row is None else Session.model_validate(row._asdict())

    async def delete_session(self, session_id: str) -> None:
        async with self.engine.begin() as conn:
            await conn.execute(delete(sessions).where(sessions.c.id == session_id))

    async def save_audit(
        self, audit_id: str, user_id: str | None, result: AuditResult
    ) -> None:
        card = result.scorecard
        by_category = {c.category.lower(): c.score for c in card.categories}
        # The AI usage summary of the audit; absent when no AI step ran.
        usage = result.ai_outputs.get(USAGE_KEY)
        if not isinstance(usage, dict):
            usage = {}
        models = usage.get("models")
        if not isinstance(models, list):
            models = []
        values: dict[str, Any] = {
            "user_id": user_id,
            "group_id": result.request.group_id,
            "host": result.site.host,
            "status": "done",
            "categories": result.request.categories,
            "viewport": result.request.viewport,
            "score": card.score,
            "max_score": card.max_score,
            **{f"score_{c}": by_category.get(c) for c in "abcde"},
            "result": result.model_dump(mode="json"),
            "model": ", ".join(str(m) for m in models) or None,
            "input_tokens": usage.get("input_tokens"),
            "output_tokens": usage.get("output_tokens"),
            "cost": usage.get("cost_usd"),
            "finished_at": datetime.now(UTC),
        }
        pages = [
            {
                "audit_id": audit_id,
                "url": page.url,
                "score": page.score,
                "max_score": page.max_score,
                "findings": [
                    f.model_dump(mode="json")
                    for f in result.findings
                    if f.page_url == page.url
                ],
            }
            for page in card.pages
        ]
        async with self.engine.begin() as conn:
            await _upsert(conn, audits, {"id": audit_id}, values)
            await conn.execute(
                delete(audit_pages).where(audit_pages.c.audit_id == audit_id)
            )
            if pages:
                await conn.execute(insert(audit_pages), pages)

    async def get_audit(self, audit_id: str) -> AuditResult | None:
        query = select(audits.c.result).where(audits.c.id == audit_id)
        async with self.engine.connect() as conn:
            stored = (await conn.execute(query)).scalar_one_or_none()
        return None if stored is None else AuditResult.model_validate(stored)

    async def delete_audit(self, audit_id: str) -> None:
        async with self.engine.begin() as conn:
            await conn.execute(
                delete(audit_pages).where(audit_pages.c.audit_id == audit_id)
            )
            await conn.execute(delete(audits).where(audits.c.id == audit_id))

    async def begin_audit(
        self, audit_id: str, user_id: str | None, request: AuditRequest
    ) -> None:
        values = {
            "id": audit_id,
            "user_id": user_id,
            "group_id": request.group_id,
            "host": normalize(request.url).host,
            "status": "queued",
            "categories": request.categories,
            "viewport": request.viewport,
        }
        async with self.engine.begin() as conn:
            await conn.execute(insert(audits).values(**values))

    async def set_audit_status(self, audit_id: str, status: str) -> None:
        async with self.engine.begin() as conn:
            await conn.execute(
                update(audits).where(audits.c.id == audit_id).values(status=status)
            )

    async def unfinished_audits(self) -> list[str]:
        query = select(audits.c.id).where(audits.c.status.not_in(("done", "failed")))
        async with self.engine.connect() as conn:
            return list((await conn.execute(query)).scalars())

    async def audits_of(self, user_id: str) -> list[str]:
        query = (
            select(audits.c.id)
            .where(audits.c.user_id == user_id, audits.c.status == "done")
            .order_by(audits.c.finished_at)
        )
        async with self.engine.connect() as conn:
            return list((await conn.execute(query)).scalars())

    async def record_site(self, user_id: str, host: str, at: datetime) -> None:
        key = {"user_id": user_id, "host": host}
        where = [user_sites.c.user_id == user_id, user_sites.c.host == host]
        async with self.engine.begin() as conn:
            known = (
                await conn.execute(select(user_sites.c.last_audited_at).where(*where))
            ).scalar_one_or_none()
            if known is None or at > known:
                await _upsert(conn, user_sites, key, {"last_audited_at": at})

    async def save_site_pages(
        self, user_id: str, host: str, pages: list[str], at: datetime
    ) -> None:
        where = [user_sites.c.user_id == user_id, user_sites.c.host == host]
        async with self.engine.begin() as conn:
            kept = await conn.execute(
                update(user_sites).where(*where).values(pages=pages)
            )
            if kept.rowcount == 0:
                await conn.execute(
                    insert(user_sites).values(
                        user_id=user_id, host=host, pages=pages, last_audited_at=at
                    )
                )

    async def site_pages(self, user_id: str, host: str) -> list[str] | None:
        query = select(user_sites.c.pages).where(
            user_sites.c.user_id == user_id, user_sites.c.host == host
        )
        async with self.engine.connect() as conn:
            pages: list[str] | None = (await conn.execute(query)).scalar_one_or_none()
        return pages

    async def sites_since(self, user_id: str, since: datetime) -> set[str]:
        query = select(user_sites.c.host).where(
            user_sites.c.user_id == user_id, user_sites.c.last_audited_at >= since
        )
        async with self.engine.connect() as conn:
            return set((await conn.execute(query)).scalars())
