"""Use the application URL without interpolating secrets into alembic.ini."""

import asyncio

from alembic import context
from sqlalchemy import Connection, pool
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import get_init_settings
from app.db.base import Base
from app.modules.audit import models as audit_models  # noqa: F401
from app.modules.auth import models as auth_models  # noqa: F401
from app.modules.conversations import models as conversation_models  # noqa: F401
from app.modules.documents import models as document_models  # noqa: F401
from app.modules.evaluations import models as evaluation_models  # noqa: F401
from app.modules.invitations import models as invitation_models  # noqa: F401
from app.modules.usage import models as usage_models  # noqa: F401
from app.modules.workspaces import models as workspace_models  # noqa: F401

url = context.config.attributes.get("database_url") or get_init_settings().database_url


def migrate(connection: Connection | None = None) -> None:
    context.configure(
        connection=connection,
        url=url,
        target_metadata=Base.metadata,
        literal_binds=connection is None,
    )
    with context.begin_transaction():
        context.run_migrations()


async def migrate_online() -> None:
    engine = create_async_engine(
        url,
        poolclass=pool.NullPool,
        hide_parameters=True,
        # Fail and roll back instead of queueing every other query behind a blocked ALTER TABLE.
        connect_args={"server_settings": {"lock_timeout": "5s"}},
    )
    try:
        async with engine.connect() as connection:
            await connection.run_sync(migrate)
    finally:
        await engine.dispose()


if context.is_offline_mode():
    migrate()
else:
    asyncio.run(migrate_online())
