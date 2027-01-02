"""Provision the NOLOGIN role once per PostgreSQL cluster after migrations."""

import asyncio

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.config import get_settings
from app.db.session import create_engine


async def provision() -> None:
    engine = create_engine(get_settings())
    try:
        async with engine.begin() as conn:
            await grant_role(conn)
    finally:
        await engine.dispose()


async def grant_role(conn: AsyncConnection) -> None:
    await conn.exec_driver_sql("""
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'knowledgehub_request')
            THEN
                CREATE ROLE knowledgehub_request NOLOGIN NOINHERIT NOBYPASSRLS;
            END IF;
            IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'knowledgehub_request'
                       AND (rolsuper OR rolbypassrls OR rolcanlogin OR rolinherit
                            OR rolcreaterole OR rolcreatedb OR rolreplication))
            THEN
                RAISE EXCEPTION 'Unsafe knowledgehub_request role';
            END IF;
        END $$
    """)
    await conn.execute(text("GRANT knowledgehub_request TO CURRENT_USER"))
    await conn.execute(text("GRANT USAGE ON SCHEMA public TO knowledgehub_request"))
    await conn.execute(
        text(
            "GRANT SELECT, INSERT, UPDATE, DELETE ON workspaces, workspace_members, "
            "documents, document_versions, document_chunks, ingestion_jobs, "
            "conversations, messages, message_sources, feedback, llm_usage, "
            "budget_reservations, workspace_spend, evaluation_runs, evaluation_results "
            "TO knowledgehub_request"
        )
    )
    await conn.execute(
        text("GRANT SELECT (id, email, created_at) ON users TO knowledgehub_request")
    )


if __name__ == "__main__":
    asyncio.run(provision())
