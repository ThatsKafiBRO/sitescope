"""Alembic environment: runs the migrations over the application's async driver."""

import asyncio

from alembic import context
from sqlalchemy import Connection
from sqlalchemy.ext.asyncio import create_async_engine

from sitescope.adapters.storage.tables import metadata
from sitescope.config import Settings

target_metadata = metadata
# Tests hand over their own database; everyone else uses the settings.
url: str = context.config.attributes.get("url") or Settings().database_url


def run(connection: Connection) -> None:
    # Batch mode lets SQLite, which cannot alter tables, take later migrations.
    context.configure(
        connection=connection, target_metadata=target_metadata, render_as_batch=True
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_online() -> None:
    engine = create_async_engine(url)
    async with engine.connect() as connection:
        await connection.run_sync(run)
    await engine.dispose()


if context.is_offline_mode():
    context.configure(url=url, target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    asyncio.run(run_online())
